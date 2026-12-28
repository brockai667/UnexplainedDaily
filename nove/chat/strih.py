# -*- coding: utf-8 -*-
"""Casova os a zvuk chat reelu (vychadza z make_reel3.build_story / mix z PC, len styl "story").

  riadky(d)      scenar -> [(kto, nalada, text na precitanie)]
  postav(d, V)   hlasy -> casova os, HTML sprav, hlas a efekty s casmi
  zmiesaj(...)   zvuk (hlas, podklad, efekty, hudba na konci) -> stereo wav; samotny hlas zvlast pre kontrolu"""
import html
import json
import re
import subprocess
import sys
import urllib.request
import wave
from pathlib import Path

import numpy as np

TU = Path(__file__).resolve().parent
for _p in (str(TU), str(TU / "engine3")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import synth as S                                          # noqa: E402
from engine3 import sfx, tts                               # noqa: E402

SR = 48000
LUFS = -14.6
AAC = ["-c:a", "aac", "-b:a", "224k", "-ar", str(SR), "-ac", "2"]
KONIEC_VETY = re.compile(r"[.!?…][\"')]*$")
EMO = re.compile("(?:[\U0001F1E6-\U0001F1FF]{2}|[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u203C\u2049]\uFE0F?[\U0001F3FB-\U0001F3FF]?(?:\u200D[\U0001F000-\U0001FAFF\u2600-\u27BF]\uFE0F?)*)")
KRIK = ("scream", "party", "party0")                       # nalady pisane tucne
FARBY = [("#173d77", "#8fb6ff"), ("#14532d", "#86d9a4"), ("#4c2182", "#c5a5ff"), ("#7a2e12", "#ffb38f"), ("#0d4f5c", "#7fd8e6"), ("#6d1a3d", "#ff9dc0"), ("#5a4300", "#f0cd6a"), ("#34357f", "#adb0ff")]
HUDBA = json.loads((TU / "hudba" / "hudba.json").read_text(encoding="utf-8"))            # nove/chat/hudba/<meno>.ogg, zacina dropom


def pauza(nalada, dalsia):
    """ticho za riadkom chatu: kratke, lebo reel musi ist rychlo, dlhsie len tam, kde ho potrebuje vtip (cisla z motora na PC)"""
    if dalsia == "freeze":
        return .32
    if dalsia is None:
        return {"scream": .42, "freeze": .42, "doubt": .24}.get(nalada, .17)
    return {"list": .1, "panic": .06, "scream": .42, "freeze": .34, "doubt": .2, "flip": .26, "chill": .18, "party": .13, "report": .16, "calm": .13}.get(nalada, .09)


# ------------------------------------------------------------------ text
def emoji(e):
    """nas obrazok emoji; ked chyba, skusi sa stiahnut z volnej sady Fluent, inak ho nakresli systemove pismo"""
    c = "-".join(f"{ord(x):x}" for x in e if x != "\ufe0f")
    p = TU / "emoji" / f"{c}.webp"
    for n in (c, c + "-fe0f"):
        if p.exists():
            break
        try:
            r = urllib.request.Request(f"https://cdn.jsdelivr.net/npm/@lobehub/fluent-emoji-3d@latest/assets/{n}.webp", headers={"User-Agent": "asset-fetch/1.0"})
            z = urllib.request.urlopen(r, timeout=20).read()
            if z[:4] == b"RIFF":
                p.parent.mkdir(exist_ok=True)
                p.write_bytes(z)
        except Exception:
            pass
    return f'<i style="background-image:url({p.as_uri()})"></i>' if p.exists() else html.escape(e)


def bohato(s):
    """text -> HTML; emoji sa drzi slova pred nim, aby neostalo same na dalsom riadku"""
    def cast(w):
        o, k = [], 0
        for m in EMO.finditer(w):
            o += [html.escape(w[k:m.start()], False), emoji(m.group())]
            k = m.end()
        return "".join(o) + html.escape(w[k:], False)
    S = []
    for w in s.split():
        if S and EMO.match(w):
            S[-1].append(cast(w))
        else:
            S.append([cast(w)])
    return " ".join(q[0] if len(q) == 1 else f'<span class="w">{" ".join(q)}</span>' for q in S)


def vety(kusy, holy=lambda q: q, html_=bohato):
    """kusky textu -> HTML, kde veta drzi pokope: ked sa sprava nezmesti do jedneho riadka, lame sa najprv medzi vetami"""
    V, nova = [], True
    for q in kusy:
        s = holy(q)
        if nova and not (V and not je_slovo(s)):           # emoji za bodkou patri este k predoslej vete
            V.append([])
        V[-1].append(html_(q))
        z = EMO.sub("", s).strip()
        nova = nova if not z else bool(KONIEC_VETY.search(z)) and not z.endswith("...")
    return " ".join(f'<span class="v">{" ".join(v)}</span>' for v in V)


def je_slovo(w):
    return any(ch.isalnum() for ch in w)


def kusky(text, casy):
    """text po 2 az 3 slovach s casom prveho slova kazdeho kusku"""
    out, cur, n, t0, k = [], [], 0, None, 0
    for w in text.split():
        if je_slovo(w):
            t = casy[min(k, len(casy) - 1)] if casy else 0
            k += 1
            if n and (n >= 3 or sum(map(len, cur)) > 15 or re.search(r"[.,!?:]\W*$", " ".join(cur))):
                out.append((" ".join(cur), t0))
                cur, n, t0 = [], 0, None
            n += 1
            t0 = t if t0 is None else t0
        cur.append(w)
    if cur:
        out.append((" ".join(cur), t0 or 0))
    return out


def riadky(d):
    """scenar -> [(kto, nalada, text na precitanie)] v poradi"""
    L = []
    for t in d["turns"]:
        L.append((t["who"], t.get("mood") or ("detail" if t.get("final") else "bored"), t.get("say") or tts.spoken(t["user"], "guy")))
        L += [("BOT", a[0], a[2] if len(a) > 2 else tts.spoken(a[1], "party")) for a in t["ai"]]
    return L


# ------------------------------------------------------------------ casova os
def zrychli(V, f):
    """cely rozhovor o par percent rychlejsie, vyska hlasu ostava"""
    out = []
    for v in V:
        r = subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", "-af", f"atempo={f:.4f}", "-f", "f32le", "-"],
                           input=v["x"].astype(np.float32).tobytes(), capture_output=True, check=True).stdout
        x = np.frombuffer(r, np.float32).astype(float)
        out.append({**v, "x": x, "dur": len(x) / SR, "words": [w / f for w in v["words"]]})
    return out


def postav(d, V, g=1.0):
    """hlasy -> (casova os, HTML sprav, hlas, efekty, hudobne znacky, plan pre kontrolu); g = nasobok pauz"""
    it = iter(V)
    t = zvysok = 0.0                                       # zvysok = ticho, ktore uz stoji za poslednym riadkom
    hlas, fx, mus, ex, body, plan = [], [], [("bed", 0.0)], [], [], []
    turns, oslava, po = d["turns"], None, False            # po = sprava az po obrate
    for k, tn in enumerate(turns):
        u = next(it)
        final = bool(tn.get("final"))
        if final and ex:                                   # pred dobrou spravou stichne aj hudba
            mus.append(("stop", t + .05))
        if (final or tn.get("pause")) and ex:              # "pause" = cele ticho pred spravou v sekundach; obrazovka ostane na otazke, na ktoru nikto neodpovedal
            p = max(0, float(tn.get("pause") or .5) - zvysok)
            zvuk = tn.get("snd0")
            p = p if zvuk else min(p, 1.2)
            if not final:
                mus.append(("hush", max(0, t - .25)))
            t += p
            if zvuk == "burp" and p > 1.9:                 # zuvanie v tme, potom grgnutie
                fx.append((t - 1.95, "crunch", 1.0))
            if zvuk:
                fx.append((t - min(.92, p), zvuk, .9))
        st = t
        if ex:
            ex[-1]["t1"] = round(st, 3)
        if po and oslava is not None:                      # oslava zmlkne, ked pride este jedna sprava: posledny vtip padne do ticha
            mus.append(("koniec", st))
            oslava = None
        zac = t + .04
        hlas.append((zac, u))
        koniec = zac + u["dur"]
        nal0 = tn["ai"][0][0]
        slov = len(u["words"])
        beat = float(tn.get("beat") or 0)                  # "beat" = ticho pred odpovedou v sekundach, ked ho autor chce presne
        if final:
            t = koniec + max(.3, beat or 1.2)
            tb = koniec + min(.3, (t - koniec) / 4)
        else:
            t = koniec + max(.3, beat or ((.46 if slov < 5 else .38) + {"doubt": .16, "freeze": .3}.get(nal0, 0) + (.3 if tn.get("snd") else 0)) * g)
            tb = koniec + .06
        if t - tb > .85:                                   # chat zacne pisat, zarazi sa a zacne znova
            bodky = [[tb + .1, tb + .1 + (t - tb - .32) / 2], [t - .02 - (t - tb - .32) / 2, t - .02]]
        else:
            bodky = [[tb + .06, t - .02]]
        if tn.get("snd"):
            fx.append((koniec - .12, tn["snd"], 1.6))
        fx.append((tb, "pop", .3))
        dlha = len(tn["user"]) > 90
        cc = kusky(tn["user"], [zac + w for w in u["words"]]) if dlha else None
        ub = " ".join(f'<span class="c">{bohato(q[0])}</span>' for q in cc) if dlha else sprava(tn["user"])
        plan.append({"od": round(zac, 3), "do": round(koniec, 3), "kto": tn["who"], "nalada": u["mood"], "text": tn["user"], "ex": k, "c": None, "slova": [round(zac + z, 3) for z in u["words"]]})
        cs, hs, trasie, party = [], [], None, None
        for j, a in enumerate(tn["ai"]):
            v = next(it)
            mood, text = a[0], a[1]
            dalsia = tn["ai"][j + 1][0] if j + 1 < len(tn["ai"]) else None
            if mood == "scream":
                trasie = t if trasie is None else trasie
                fx.append((t - .05, "boom", 1.4))
            if mood == "freeze":
                mus.append(("dip", t - .12, t + v["dur"] + .2))
            # hudba zacne oslavou, alebo hned za obratom, ked nikto neoslavuje
            if oslava is None and not po and (mood == "party" or final and mood != "flip" and any(x[0] == "flip" for x in tn["ai"][:j]) and not any(x[0] == "party" for x in tn["ai"][j:])):
                oslava = t
                mus.append(("party", t - .03))
            if oslava is not None and party is None:
                party = max(oslava, st)
            hlas.append((t, v))
            m = re.match(r"^([•\-]|\d\.)\s*(.*)", text)
            w = kusky(m[2] if m else text, v["words"])
            q = [round(t + z[1] - .06, 3) for z in w]
            i0 = len(cs)
            cs += ([q[0]] if m else []) + q
            plan.append({"od": round(t, 3), "do": round(t + v["dur"], 3), "kto": "BOT", "nalada": mood, "text": text, "ex": k, "c": [i0, len(cs)], "slova": [round(t + z, 3) for z in v["words"]]})
            hs.append(f'<div class="l{" n" if m else ""}{" k" if mood in KRIK else ""}">' + (f'<b class="c">{m[1].replace("-", "•")}</b>' if m else "")
                      + vety(w, lambda z: z[0], lambda z: f'<span class="c">{bohato(z[0])}</span>') + "</div>")
            zvysok = pauza(mood, dalsia) * g
            t += v["dur"] + zvysok
        po = po or final
        bodky[-1][1] = min(bodky[-1][1], cs[0] - .035)     # bodky zmiznu skor, ako sa ukaze prve slovo
        if k == len(turns) - 1:
            t += .4
        ex.append({"t0": round(st, 3), "tb": round(tb, 3), "t1": round(t, 3), "c": cs, "d": [[round(a, 3), round(b, 3)] for a, b in bodky if b - a > .12],
                   "u": [round(z[1] - .06, 3) for z in cc] if dlha else None, "party": party and round(party, 3), "shake": trasie and round(trasie, 3)})
        body.append(f'<div class="ex{" long" if dlha else ""}" id="e{k}"><div class="bub big">{ub}</div>'
                    + f'<div class="bub sm">{sprava(skrat(tn["user"]))}</div><div class="ai">{"".join(hs)}</div><div class="dots"><s></s><s></s><s></s></div></div>')
    return {"dur": round(t, 3), "ex": ex}, "".join(body), hlas, fx, mus, plan


def sprava(s):
    """text bubliny -> HTML s vetami pokope"""
    return vety(re.split(r"(?<=[.!?…])\s+", s.strip()))


def skrat(s, n=64):
    """dlha sprava sa pri odpovedi ukaze len zaciatkom"""
    if len(s) <= n:
        return s
    return s[:n].rsplit(" ", 1)[0].rstrip(".,!?") + "…"


# ------------------------------------------------------------------ zvuk
def pop():
    """odoslana sprava: kratke tiche bubnutie"""
    n = int(.09 * SR)
    t = np.arange(n) / SR
    x = np.sin(2 * np.pi * np.cumsum(420 + 520 * np.clip(t / .05, 0, 1)) / SR) * np.exp(-t / .022) * np.clip(t / .003, 0, 1)
    return sfx.norm(np.stack([x, x]), -25)


def klop(k=3):
    """tri tupe klopnutia na dvere"""
    y = np.zeros(int(1.1 * SR))
    for i in range(k):
        n = int(.12 * SR)
        t = np.arange(n) / SR
        b = np.sin(2 * np.pi * (150 * t + 3 * (1 - np.exp(-t / .01)))) * np.exp(-t / .03) + .4 * np.sin(2 * np.pi * 410 * t) * np.exp(-t / .012)
        j = int((.05 + .24 * i) * SR)
        y[j:j + n] += b
    return sfx.norm(sfx.verb(y, .2, .6, .2), -16)


def zvonek():
    """ding dong"""
    y = np.zeros(int(1.6 * SR))
    for at, f in ((0, 659.3), (.42, 523.3)):
        n = int(1.1 * SR)
        t = np.arange(n) / SR
        b = sum(np.sin(2 * np.pi * f * h * t) * a for h, a in ((1, 1), (2.01, .35), (3.9, .12))) * np.exp(-t / .35)
        j = int(at * SR)
        y[j:j + n] += b[:len(y) - j]
    return sfx.norm(sfx.verb(y, .2, .8, .3), -18)


EFEKTY = {"growl": lambda: sfx.growl(), "growl2": lambda: sfx.growl(1.15, 2.1), "burp": lambda: sfx.burp(), "crunch": lambda: sfx.crunch(), "boom": lambda: sfx.boom(),
          "sting": lambda: sfx.sting() * .8, "scratch": lambda: sfx.scratch(), "silence": lambda: sfx.cricket(), "cricket": lambda: sfx.cricket(),
          "pop": pop, "knock": klop, "doorbell": zvonek}


def efekt(meno):
    """efekt z motora podla mena; neznamy sa vynecha (nahodna rana by pokazila vtip)"""
    if meno in EFEKTY:
        return EFEKTY[meno]()
    f = getattr(sfx, meno, None)
    if callable(f) and meno not in ("norm", "verb", "chord", "beat", "bed", "horror", "formant", "pulses"):
        try:
            return f()
        except TypeError:
            pass
    print(f"::warning::zvuk '{meno}' nepoznam, vynechavam (viem: {', '.join(sorted(EFEKTY))})")
    return None


def nacitaj(p, od, sek, af="anull"):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-stream_loop", "-1", "-ss", str(od), "-t", str(sek), "-i", str(p), "-af", af, "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2).T.astype(float)


def zapis(p, y):
    with wave.open(str(p), "wb") as f:
        f.setnchannels(y.shape[0])
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes((np.clip(y.T, -1, 1) * 32767).astype("<i2").tobytes())


def zmeraj(p):
    """-> (LUFS, skutocna spicka dB)"""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(p), "-map", "0:a", "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace").stderr
    r = r[r.rfind("Summary:"):]
    return float(re.search(r"I:\s*(-?[\d.]+|-inf)", r)[1]), float(re.search(r"Peak:\s*(-?[\d.]+|-inf)", r)[1])


def zmiesaj(tl, hlas, fx, mus, podklad, hudba, out, stem):
    n = int(tl["dur"] * SR)
    y, vo = np.zeros((2, n)), np.zeros(n)

    def pridaj(x, at, kam=y):
        i = int(round(at * SR))
        if i < 0:
            x, i = x[..., -i:], 0
        m = min(x.shape[-1], n - i)
        if m > 0:
            kam[..., i:i + m] += x[..., :m]
    for at, v in hlas:
        pridaj(v["x"], at, vo)
    for at, meno, sek in fx:
        x = efekt(meno)
        if x is None:
            continue
        x = x[:, :int((sek + .22) * SR)].copy()
        f = min(int(.25 * SR), x.shape[1])
        x[:, -f:] *= np.linspace(1, 0, f)
        pridaj(x, at)
    # podklad pod rozhovorom: v tichych miestach (hush, dip) stichne, pred obratom (stop) zmizne
    end = next((z[1] for z in mus if z[0] == "stop"), tl["dur"])
    x = sfx.horror(end) if podklad == "horror" else sfx.bed(end)
    q = np.arange(x.shape[1]) / SR
    for z in mus:
        if z[0] == "dip":
            x = x * (1 - .9 * np.clip(np.minimum((q - z[1]) / .1 + 1, (z[2] - q) / .35 + 1), 0, 1))
        elif z[0] == "hush" and z[1] < end:
            x = x * np.interp(q, [z[1], z[1] + .5, z[1] + 1.6, z[1] + 4.6], [1, .08, .08, .85])
    f = min(int(.25 * SR), x.shape[1])
    x[:, -f:] *= np.linspace(1, 0, f)
    pridaj(x, 0)
    for z in mus:                                          # hudba po obrate: plna sila po prve slovo, potom asi 7 dB pod hlasom
        if z[0] != "party":
            continue
        at = z[1]
        kon = next((q[1] for q in mus if q[0] == "koniec" and q[1] > at), None)
        x = nacitaj(TU / "hudba" / f"{hudba}.ogg", 0, (kon or tl["dur"]) - at + .02, "equalizer=f=1700:t=q:w=.55:g=-7")
        e = np.convolve(np.abs(vo[int(at * SR):int(at * SR) + x.shape[1]]), np.ones(4800) / 4800, "same")
        e = np.pad(e, (0, max(0, x.shape[1] - len(e))))[:x.shape[1]]
        sp = np.where(e > .01)[0]
        a, b = (sp[0], sp[-1]) if len(sp) else (len(e), len(e))
        g = np.full(len(e), 1.15)
        g[a:b] = .42
        x = x * np.convolve(np.pad(g, 2400, "edge"), np.ones(4801) / 4801, "valid")[:x.shape[1]]
        k = min(int((.07 if kon else .45) * SR), x.shape[1])                # pred poslednou spravou sa hudba utne
        x[:, :240] *= np.linspace(0, 1, 240)
        x[:, -k:] *= np.linspace(1, 0, k) ** .7
        pridaj(x, at)
    zapis(stem, vo[None, :] * .6)
    y += vo
    raw = Path(str(out) + ".raw.wav")
    zapis(raw, y * .6)
    lu, _ = zmeraj(raw)
    zisk, strop = LUFS - lu, -3.0
    aac = Path(str(out) + ".m4a")
    for _ in range(6):                                     # hlasitost a spicka sa meraju na stlacenom zvuku, aky pojde do videa: AAC spicky dviha aj o 1.6 dB
        af = f"volume={zisk:.2f}dB,aresample=192000,alimiter=limit={10 ** (strop / 20):.4f}:attack=3:release=60:level=false,aresample={SR}"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-af", af, "-ar", str(SR), "-ac", "2", str(out)], check=True)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(out), *AAC, str(aac)], check=True)
        lu, tp = zmeraj(aac)
        if abs(lu - LUFS) < .35 and tp <= -2:
            break
        zisk += LUFS - lu
        if tp > -2:
            strop -= tp + 2.3
    raw.unlink()
    aac.unlink()
    return lu, tp
