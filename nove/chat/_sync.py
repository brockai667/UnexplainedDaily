# -*- coding: utf-8 -*-
"""Prenesie z PC najnovsi hlasovy motor chat reelov a podklady, ktore cloud potrebuje. Spusta sa len na PC:

    python -X utf8 nove/chat/_sync.py [--scenare] [--pc D:/Praca/praca/nove-formaty/ai-chat-reels]

  --scenare  navyse prenesie scenare z PC (scripts3/pribehy/*.json) ako nove/epizody/chat-<cislo>-<meno>.json. Poradie: tiger-door je vzdy 001,
             potom zoznam v scripts3/pribehy/poradie.json (id od najlepsieho), potom zvysok podla abecedy. Co uz vyslo, caka vo fronte, je vyradene
             alebo lezi v zasobe, ma cislo aj text navzdy; ostatne sa mozu precislovat.

  engine3/  tts.py, moods.py, sfx.py, synth.py = doslovna kopia, nikdy tu neupravovat (upravy patria do priecinka na PC);
            prenesie sa, len ked prejde skuskou (umely hlas vo vsetkych naladach), aby sa sem nedostala rozrobena verzia
  pismo/    Roboto (OFL)
  emoji/    obrazky emoji zo vsetkych scenarov v nove/epizody
  hudba/    konce reelov: 28 s od dropu nasich vlastnych nahravok starych melodii (volne diela)
  hlasky/   lepsie zahrate riadky z Gemini, ak ich na PC uz vyrobil voice_batch.py (cloud ich pouzije aj bez kluca)

Vlastny kod cloudu (hlas.py, strih.py, stranka.html, kresli.py, kontrola.py) sa nikdy neprepisuje."""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

TU = Path(__file__).resolve().parent
REPO, PRVY = "brockai667/UnexplainedDaily", "tiger-door"
# melodia: (zaciatok dropu v s, tempo) - podla sekcii v hudba/make_music.py
HUDBA = {"can_can": (22.5, 128), "turkish_march": (25.16, 124), "ode_to_joy": (22.86, 126), "mountain_king": (22.86, 126)}


SKUSKA = """
import sys
sys.path[:0] = [sys.argv[1], sys.argv[1] + "/engine3"]
import numpy as np
from engine3 import moods, sfx, tts
SR = moods.SR
t = np.arange(int(1.95 * SR)) / SR
f = np.cumsum(130 + 20 * np.sin(4.4 * t)) / SR
W = [(.1 + .36 * i, .38 + .36 * i) for i in range(5)]
x = .2 * sum(np.sin(2 * np.pi * k * f) / k for k in range(1, 18)) * sum(np.clip(np.minimum((t - a) / .03, (b - t) / .05), 0, 1) for a, b in W)
for m in moods.MOOD:
    for kto in ("GUY", "BOT"):
        v = moods.shape(x, W, "the Tiger is VERY soft", m, kto)
        assert np.isfinite(v["x"]).all() and .3 < v["dur"] < 9 and len(v["words"]) == 5, (m, kto, v["dur"])
for z in (sfx.boom(), sfx.pop() if hasattr(sfx, "pop") else sfx.burp(), sfx.horror(3), sfx.bed(3)):
    assert np.isfinite(z).all()
assert all(callable(getattr(moods, n)) for n in ("perform", "table", "check", "wanted", "slot", "ask", "fetch", "base", "prepare", "tokens")) and all(callable(getattr(tts, n)) for n in ("spoken", "hear", "load", "digits", "syllables", "tighten"))
print("ok", len(moods.MOOD), "nalad")
"""


def motor(pc):
    """hlasovy motor z PC -> engine3/, ale len ked funguje"""
    zdroje = {**{f: pc / "engine3" / f for f in ("tts.py", "moods.py", "sfx.py")}, "synth.py": pc.parent / "hudba" / "synth.py"}
    chyba = [str(q) for q in zdroje.values() if not q.exists()]
    if chyba:
        print("CHYBA", *chyba)
        return False
    if all((TU / "engine3" / f).exists() and (TU / "engine3" / f).read_bytes() == q.read_bytes() for f, q in zdroje.items()):
        return True
    with tempfile.TemporaryDirectory() as tmp:
        K = Path(tmp) / "engine3"
        K.mkdir()
        (K / "__init__.py").touch()
        for f, q in zdroje.items():
            shutil.copyfile(q, K / f)
        r = subprocess.run([sys.executable, "-X", "utf8", "-c", SKUSKA, tmp.replace("\\", "/")], capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=tmp)
        if r.returncode:
            print("POZOR: motor na PC je prave rozrobeny alebo pokazeny, ostava tu stara verzia:", (r.stderr.strip().splitlines() or ["?"])[-1][:200])
            return False
        print("motor: skuska", r.stdout.strip())
        return all([kopia(K / f, TU / "engine3" / f) for f in zdroje])


def kopia(a, b):
    b.parent.mkdir(parents=True, exist_ok=True)
    if not a.exists():
        print("CHYBA", a)
        return False
    if not b.exists() or a.read_bytes() != b.read_bytes():
        shutil.copyfile(a, b)
        print("nove ", b.relative_to(TU))
    return True


def drzane():
    """slugy, ktorym cislo ostava navzdy (vydane, vo fronte, vyradene, v zasobe); None = teraz sa to neda zistit"""
    gh = lambda *x: subprocess.run(["gh", *x], capture_output=True, text=True, encoding="utf-8", errors="replace")
    stavy = [json.loads((TU.parent / "stav.json").read_text(encoding="utf-8"))]
    r = gh("api", f"repos/{REPO}/contents/nove/stav.json?ref=main", "-H", "Accept: application/vnd.github.raw+json")
    z = gh("release", "view", "zasoba", "-R", REPO, "--json", "assets", "--jq", ".assets[].name")
    if r.returncode and "404" not in r.stdout + r.stderr or z.returncode and "not found" not in z.stderr.lower():
        return None
    if not r.returncode:
        stavy.append(json.loads(r.stdout))
    S = {s for st in stavy for s in [*(v["slug"] for v in st["vydane"]), *st["fronta"], *st.get("vyradene", [])]}
    return S | {n.rsplit(".", 1)[0] for n in (z.stdout or "").split()} if not z.returncode else S


def scenare(pc):
    E, P = TU.parent / "epizody", pc / "scripts3" / "pribehy"
    E.mkdir(exist_ok=True)
    zdroj, idcka = {}, {}
    for f in sorted(P.glob("*.json")):
        if f.name.startswith("_") or f.name == "poradie.json":
            continue
        zdroj[f.stem] = f.read_text(encoding="utf-8").replace("\r\n", "\n").rstrip() + "\n"
        idcka[json.loads(zdroj[f.stem]).get("id", f.stem)] = f.stem
    mam = {q.stem.split("-", 2)[2]: q for q in E.glob("chat-*.json")}
    drz = drzane()
    if drz is None:
        print("POZOR: neviem zistit, co uz vyslo (gh neodpoveda). Cisla ostavaju, nove scenare idu na koniec.")
    pevne = {m: q for m, q in mam.items() if drz is None or q.stem in drz or m == PRVY}
    zoznam = P / "poradie.json"
    por = [idcka.get(x, x) for x in json.loads(zoznam.read_text(encoding="utf-8"))] if zoznam.exists() else []
    znam = set(zdroj) | set(mam)
    if set(por) - znam:
        print("POZOR: v poradie.json je meno, ku ktoremu nie je scenar:", ", ".join(sorted(set(por) - znam)))
    obsadene, cislo, obsah = {int(q.stem.split("-")[1]) for q in pevne.values()}, 1, {}
    for m in [*dict.fromkeys(x for x in por if x in znam), *sorted(znam - set(por))]:
        if m in pevne:
            slug = pevne[m].stem
        else:
            while cislo in obsadene:
                cislo += 1
            obsadene.add(cislo)
            slug = f"chat-{cislo:03d}-{m}"
        obsah[slug] = zdroj[m] if m in zdroj and slug not in (drz or ()) else mam[m].read_text(encoding="utf-8")
    for q in E.glob("chat-*.json"):
        if q.stem not in obsah:
            q.unlink()
    for slug, text in sorted(obsah.items()):
        q, stary = E / f"{slug}.json", mam.get(slug.split("-", 2)[2])
        if not q.exists() or q.read_text(encoding="utf-8") != text:
            print("scenar", slug, "(novy)" if stary is None else f"(bol {stary.stem[:8]})" if stary.stem != slug else "(obnoveny)")
            q.write_text(text, encoding="utf-8", newline="\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--pc", default="D:/Praca/praca/nove-formaty/ai-chat-reels")
    ap.add_argument("--scenare", action="store_true")
    a = ap.parse_args()
    pc = Path(a.pc)
    ok = motor(pc)
    (TU / "engine3" / "__init__.py").touch()
    for f in ("Roboto.ttf", "Roboto-OFL.txt"):
        ok &= kopia(pc / "assets3" / "fonts" / f, TU / "pismo" / f)
    for meno, (od, bpm) in HUDBA.items():
        b = TU / "hudba" / f"{meno}.ogg"
        if not b.exists():
            b.parent.mkdir(exist_ok=True)
            subprocess.run(["ffmpeg", "-v", "error", "-ss", str(od), "-t", "28", "-i", str(pc.parent / "hudba" / "out" / f"{meno}.wav"), "-c:a", "libvorbis", "-q:a", "6", str(b)], check=True)
            print("nove ", b.relative_to(TU))
    (TU / "hudba" / "hudba.json").write_text(json.dumps({k: {"bpm": v[1]} for k, v in HUDBA.items()}, indent=1), encoding="utf-8", newline="\n")
    if a.scenare:
        scenare(pc)
    # emoji a hlasky podla scenarov
    sys.path.insert(0, str(TU))
    import strih
    from engine3 import moods, tts
    n, pouzite = 0, set()
    for f in sorted((TU.parent / "epizody").glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        for e in {m.group() for t in d["turns"] for s in [t["user"], *[a[1] for a in t["ai"]]] for m in strih.EMO.finditer(s)}:
            c = "-".join(f"{ord(x):x}" for x in e if x != "\ufe0f") + ".webp"
            if (pc / "assets3" / "emoji" / c).exists():
                kopia(pc / "assets3" / "emoji" / c, TU / "emoji" / c)
            elif not (TU / "emoji" / c).exists():
                print("stahujem emoji", c, "->", "ok" if strih.emoji(e).startswith("<i") else "nie je v sade, nakresli ho pismo")
        for r in strih.riadky(d):
            if not moods.wanted(r):
                continue
            p = moods.slot(*r)                             # riadok zahral voice_batch.py na PC alebo skuska v tomto klone
            q = next((k for k in (pc / "cache3" / "tts" / p.name, p) if k.exists() and k.with_suffix(".json").exists()), None)
            pouzite.add(p.stem)
            o, j = TU / "hlasky" / f"{p.stem}.ogg", TU / "hlasky" / f"{p.stem}.json"
            if q and not (o.exists() and j.exists() and j.read_bytes() == q.with_suffix(".json").read_bytes()):    # nova nahravka toho isteho riadku ma ine casy slov
                o.parent.mkdir(exist_ok=True)
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(q), "-c:a", "libvorbis", "-q:a", "6", str(o)], check=True)
                shutil.copyfile(q.with_suffix(".json"), j)
                n += 1
    stare = [k for k in (TU / "hlasky").glob("line_*") if k.stem not in pouzite]          # patrili k textom, ktore uz v ziadnom scenari nie su
    for k in stare:
        k.unlink()
    print("hlasky z Gemini nove:", n, "| nepotrebne prec:", len(stare) // 2, "| motor:", "v poriadku" if ok else "NEUPLNY")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
