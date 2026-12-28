# -*- coding: utf-8 -*-
"""Brana chat reelu: hotove video sa porovna s planom. Ked nieco nesedi, skonci kodom 1 a video sa do zasoby nedostane.

    python nove/chat/kontrola.py <slug> --out out        (plan a samotny hlas necha vyrob.py v nove/chat/cache3/praca/<slug>/)

Meria: format, dlzku, hlasitost, prvu snimku, bezpecnu plochu, ticho, ci zaznel kazdy riadok, ci slova na obrazovke sedia s hlasom, obal a popis."""
import argparse
import json
import re
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

TU = Path(__file__).resolve().parent
SR = 48000
DOLE, VPRAVO = 1920 - 380, 1080 - 130      # tu maju aplikacie popis a tlacidla
ZAKAZANE = r"(?i)\b(chatgpt|openai|gemini|siri|alexa|copilot|tiktok|instagram|youtube|subscribe|like and|like this video|smash (that|the) like|follow (for|me|us)|comment (below|down|if))\b"


def pusti(cmd):
    return subprocess.run([str(c) for c in cmd], capture_output=True)


def obalka(x, h=480):
    """hlasitost po 10 ms v dB"""
    n = len(x) // h
    return 20 * np.log10(np.sqrt(np.mean(x[:n * h].reshape(n, h) ** 2, axis=1)) + 1e-9)


def najdlhsie(maska):
    """-> (dlzka, zaciatok) najdlhsieho suvisleho useku True"""
    m = np.flatnonzero(np.diff(np.concatenate([[0], np.asarray(maska, int), [0]])))
    if not len(m):
        return 0, 0
    d = m[1::2] - m[::2]
    return int(d.max()), int(m[::2][d.argmax()])


def format_(mp4, zle, R):
    r = pusti(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", mp4])
    if r.returncode:
        zle.append("video sa neda precitat")
        return 0
    d = json.loads(r.stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), {})
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), {})
    sek, mbit = float(d["format"]["duration"]), int(d["format"]["bit_rate"]) / 1e6
    R.update(sekund=round(sek, 2), mbit=round(mbit, 2), fps=v.get("avg_frame_rate"))
    for ok, text in ((f"{v.get('width')}x{v.get('height')}" == "1080x1920", f"rozmer {v.get('width')}x{v.get('height')}"),
                     (v.get("avg_frame_rate") == "30/1" and v.get("r_frame_rate") == "30/1", f"snimky {v.get('avg_frame_rate')}"),
                     (v.get("codec_name") == "h264" and v.get("pix_fmt") == "yuv420p", f"obraz {v.get('codec_name')}/{v.get('pix_fmt')}"),
                     (a.get("codec_name") == "aac" and a.get("sample_rate") == "48000" and a.get("channels") == 2, f"zvuk {a.get('codec_name')} {a.get('sample_rate')} Hz {a.get('channels')} kanaly"),
                     (30 <= sek <= 58, f"dlzka {sek:.1f} s (ma byt 30 az 58)"),
                     (mbit <= 20, f"{mbit:.1f} Mbit/s"),
                     (abs(float(v.get("duration", 0)) - float(a.get("duration", 0))) < .12, "obraz a zvuk nie su rovnako dlhe")):
        if not ok:
            zle.append(text)
    return sek


def hlasitost(mp4, zle, R):
    import strih
    lu, tp = strih.zmeraj(mp4)
    R.update(lufs=lu, spicka_db=tp)
    if not -16 <= lu <= -14:
        zle.append(f"hlasitost {lu} LUFS (ma byt -16 az -14)")
    if tp > -1.5:
        zle.append(f"spicka {tp} dB (najviac -1.5)")


def zvuk(mp4, plan, stem, zle, R):
    """hlas v hotovom videu proti samotnemu hlasu: kazdy riadok musi zazniet, v case, ktory hovori plan"""
    f = np.frombuffer(pusti(["ffmpeg", "-v", "error", "-i", mp4, "-ac", "1", "-ar", SR, "-f", "f32le", "-"]).stdout, np.float32).astype(float)
    with wave.open(str(stem)) as w:
        s = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(float) / 32768
    n = min(len(f), len(s))
    f, s = f[:n], s[:n]
    es, ef = obalka(s), obalka(f)
    top = np.percentile(es, 95)
    slabe, posun = [], []
    for r in plan["riadky"]:
        a, b = int(r["od"] * SR), min(n, int(r["do"] * SR))
        meno = f"{r['kto']} {r['od']:.1f} s '{r['text'][:32]}'"
        x = s[a:b]
        if b - a < .08 * SR or np.mean(es[a // 480:b // 480] > top - 34) < .45:
            zle.append(f"riadok nezaznel: {meno}")
            continue
        m = 2880                                           # posun do 60 ms na obe strany
        c = np.array([np.dot(f[max(0, a + k):a + k + len(x)][:len(x)], x[max(0, -(a + k)):][:len(f[max(0, a + k):a + k + len(x)])]) for k in range(-m, m + 1, 24)])
        k = int(np.argmax(np.abs(c)))
        lag = (k * 24 - m) / SR
        y = f[max(0, a + k * 24 - m):][:len(x)]
        x = x[:len(y)]
        kor = abs(np.dot(y, x)) / (np.linalg.norm(y) * np.linalg.norm(x) + 1e-9)
        posun.append(lag)
        slabe.append((round(float(kor), 2), meno))
        if kor < .3 or abs(lag) > .04:
            zle.append(f"hlas sa v hotovom zvuku strca alebo je posunuty (zhoda {kor:.2f}, posun {lag * 1000:.0f} ms): {meno}")
        z = r["slova"]
        ticho = [i for i, t in enumerate(z) if np.max(es[int(max(0, t - .03) * 100):int(min(r["do"], (z[i + 1] if i + 1 < len(z) else r["do"]) + .05) * 100) + 1], initial=-99) < top - 32]
        if len(ticho) > max(1, .2 * len(z)):
            zle.append(f"{len(ticho)} z {len(z)} slov ma na svojom mieste ticho: {meno}")
        if z != sorted(z):
            zle.append(f"slova nejdu po sebe: {meno}")
    R["zhoda_hlasu_najslabsia"] = min(slabe) if slabe else None
    R["posun_hlasu_ms"] = round(1000 * float(np.median(posun)), 1) if posun else None
    # ticho: hlas ani efekt; hudba a podklad sa ratat nemaju
    zaplnene = es > top - 38
    for at, meno, sek in plan["efekty"]:
        if meno != "pop":
            zaplnene[int(max(0, at) * 100):int((at + sek) * 100)] = True
    d, od = najdlhsie(~zaplnene[:int(plan["dur"] * 100)])
    R["najdlhsie_ticho"] = [round(d / 100, 2), round(od / 100, 1)]
    if d > 160:
        zle.append(f"{d / 100:.1f} s bez hlasu a efektu od {od / 100:.1f} s (najviac 1.6)")
    d, od = najdlhsie(ef < -52)
    if d > 160:
        zle.append(f"{d / 100:.1f} s uplneho ticha od {od / 100:.1f} s")


def jas(f, q):
    """priemerny jas kusku textu; ked je zlomeny na dva riadky, rata sa kazdy riadok zvlast"""
    c = [f[max(0, y0) // 2:y1 // 2 + 1, max(0, x0) // 2:x1 // 2 + 1] for x0, y0, x1, y1 in q]
    return sum(float(z.sum()) for z in c) / max(1, sum(z.size for z in c))


def obraz(mp4, plan, zle, R):
    """prvá snimka, prazdne miesta, bezpecna plocha a cas, kedy sa ktory kusok textu naozaj objavil"""
    w, h = 540, 960
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(mp4), "-vf", f"scale={w}:{h}:flags=area", "-pix_fmt", "gray", "-f", "rawvideo", "-"], stdout=subprocess.PIPE)
    EX, BOX = plan["ex"], plan["sprava"]["box"]
    S = [[] for _ in EX]
    prazdne, vonku, i = [], [], 0
    while True:
        b = p.stdout.read(w * h)
        if len(b) < w * h:
            break
        f = np.frombuffer(b, np.uint8).reshape(h, w)
        t = i / 30
        prazdne.append(float((f > 40).mean()))
        von = [k for k, z in (("dole", f[DOLE // 2 + 2:]), ("vpravo", f[:, VPRAVO // 2 + 6:]), ("hore", f[:100]), ("vlavo", f[:, :16])) if (z > 60).sum() > 6]
        if von:
            vonku.append((round(t, 2), von))
        e = next((k for k, x in enumerate(EX) if x["t0"] <= t + 1e-6 < x["t1"]), None)
        if e is not None and t + 1e-6 >= EX[e]["tb"]:
            pis = any(a - .01 <= t <= b_ + .01 for a, b_ in EX[e]["d"])          # tri bodky stoja na mieste prveho riadku
            S[e].append((t, [0 if pis else jas(f, q) for q in BOX[e]]))
        i += 1
    p.wait()
    R["snimok"], R["prva_snimka"] = i, round(prazdne[0], 3)
    if abs(i - plan["dur"] * 30) > 2:
        zle.append(f"{i} snimok, plan je {plan['dur'] * 30:.0f}")
    if prazdne[0] < .02:
        zle.append("prva snimka je prazdna")
    d, od = najdlhsie(np.array(prazdne) < .004)
    if d > 6:
        zle.append(f"prazdny obraz {d / 30:.1f} s od {od / 30:.1f} s")
    if vonku:
        zle.append(f"obraz zasahuje mimo bezpecnej plochy na {len(vonku)} snimkach, prva {vonku[0]}")
    odchylky = []
    for e, x in enumerate(EX):
        if not S[e]:
            zle.append(f"odpoved {e} nie je vidno")
            continue
        T = np.array([q[0] for q in S[e]])
        B = np.array([q[1] for q in S[e]])
        for j, c in enumerate(x["c"]):
            kon = np.median(B[-4:, j])
            if kon < 6:
                zle.append(f"text v case {c:.1f} s sa neobjavil")
                continue
            tma = np.flatnonzero(B[:, j] <= kon * .5)              # od poslednej tmavej snimky; predtym cez to miesto preletela bublina
            odchylky.append((float(T[min(len(T) - 1, tma[-1] + 1 if len(tma) else 0)] - c - .05), c))
    if odchylky:
        m = max(odchylky, key=lambda q: abs(q[0]))
        R["slovo_na_obraze_max_odchylka"] = [round(m[0], 2), round(m[1], 1)]
        n = sum(abs(q[0]) > .13 for q in odchylky)
        if n:
            zle.append(f"{n} z {len(odchylky)} kuskov textu sa neobjavilo so svojim slovom, najhorsi o {m[0]:+.2f} s v {m[1]:.1f} s")


def ostatne(slug, out, plan, zle, R):
    s = plan["sprava"]
    R["velkost_pisma"] = {"sprava": s["big"], "odpoved": s["ai"], "obal": s["cover"]}
    if s["over"]:
        zle.append(f"text sa nezmestil v castiach {s['over']} (skrat odpoved)")
    if s["bad"]:
        zle.append(f"obrazky emoji sa nenacitali: {[Path(b).name for b in s['bad']]}")
    from PIL import Image
    j = out / f"{slug}.jpg"
    if not j.exists() or j.stat().st_size < 15000 or Image.open(j).size != (1080, 1920):
        zle.append("obal chyba alebo nema 1080x1920")
    elif (np.asarray(Image.open(j).convert("L")) > 200).mean() < .01:
        zle.append("na obale nie je vidno text")
    r = (out / f"{slug}.txt").read_text(encoding="utf-8").split("\n")
    if not 3 <= len(r[0]) <= 60 or len(r) < 3 or r[1].strip():
        zle.append("txt: titulok do 60 znakov, prazdny riadok, popis")
    k = re.findall(r"#\w+", "\n".join(r[2:]))
    if not 3 <= len(k) <= 5:
        zle.append(f"popis ma {len(k)} hashtagov (ma mat 3 az 5)")
    m = re.search(ZAKAZANE, " ".join([q["text"] for q in plan["riadky"]] + r))
    if m:
        zle.append(f"znacka alebo ziadost o odber v texte: '{m.group()}'")


def skontroluj(slug, out, praca):
    out, praca = Path(out), Path(praca)
    zle, R = [], {"slug": slug}
    mp4 = out / f"{slug}.mp4"
    plan = json.loads((praca / "plan.json").read_text(encoding="utf-8"))
    if format_(mp4, zle, R):
        for krok in (lambda: hlasitost(mp4, zle, R), lambda: zvuk(mp4, plan, praca / "hlas.wav", zle, R), lambda: obraz(mp4, plan, zle, R), lambda: ostatne(slug, out, plan, zle, R)):
            krok()
    R["chyby"] = zle
    (out / f"{slug}-kontrola.json").write_text(json.dumps(R, indent=1, ensure_ascii=False), encoding="utf-8")
    print("KONTROLA", json.dumps({k: v for k, v in R.items() if k != "chyby"}, ensure_ascii=False))
    for z in zle:
        print(f"::error::{slug}: {z}")
    print("KONTROLA:", "NEPRESLO" if zle else "v poriadku", flush=True)
    return zle


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("slug")
    ap.add_argument("--out", default="out")
    a = ap.parse_args()
    sys.path[:0] = [str(TU), str(TU / "engine3")]
    sys.exit(1 if skontroluj(a.slug, a.out, TU / "cache3" / "praca" / a.slug) else 0)
