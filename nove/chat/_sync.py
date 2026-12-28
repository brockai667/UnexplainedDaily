# -*- coding: utf-8 -*-
"""Prenesie z PC najnovsi hlasovy motor chat reelov a podklady, ktore cloud potrebuje. Spusta sa len na PC:

    python -X utf8 nove/chat/_sync.py [--scenare] [--pc D:/Praca/praca/nove-formaty/ai-chat-reels]

  --scenare  navyse prida nove scenare z PC (scripts3/pribehy/*.json) ako nove/epizody/chat-<dalsie cislo>-<meno>.json;
             scenar, ktory tu uz je, sa len obnovi (cislo mu ostane), ak este nevysiel

  engine3/  tts.py, moods.py, sfx.py, synth.py = doslovna kopia, nikdy tu neupravovat (upravy patria do priecinka na PC)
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
from pathlib import Path

TU = Path(__file__).resolve().parent
# melodia: (zaciatok dropu v s, tempo) - podla sekcii v hudba/make_music.py
HUDBA = {"can_can": (22.5, 128), "turkish_march": (25.16, 124), "ode_to_joy": (22.86, 126), "mountain_king": (22.86, 126)}


def kopia(a, b):
    b.parent.mkdir(parents=True, exist_ok=True)
    if not a.exists():
        print("CHYBA", a)
        return False
    if not b.exists() or a.read_bytes() != b.read_bytes():
        shutil.copyfile(a, b)
        print("nove ", b.relative_to(TU))
    return True


def scenare(pc):
    E = TU.parent / "epizody"
    E.mkdir(exist_ok=True)
    st = json.loads((TU.parent / "stav.json").read_text(encoding="utf-8"))
    vysli = {v["slug"] for v in st["vydane"]} | set(st["fronta"])
    for f in sorted((pc / "scripts3" / "pribehy").glob("*.json"), key=lambda f: (round(f.stat().st_mtime / 600), f.name)):
        if f.name.startswith("_"):
            continue
        d = json.loads(f.read_text(encoding="utf-8"))
        mam = {q.stem.split("-", 2)[2]: q for q in E.glob("chat-*.json")}
        cislo = max([int(q.stem.split("-")[1]) for q in mam.values()], default=0) + 1
        ciel = mam.get(f.stem) or E / f"chat-{cislo:03d}-{f.stem}.json"
        nove = json.dumps(d, ensure_ascii=False, indent=1) + "\n"
        if ciel.exists() and (ciel.stem in vysli or ciel.read_text(encoding="utf-8") == nove):
            continue
        print("scenar", "obnoveny" if ciel.exists() else "novy", ciel.stem)
        ciel.write_text(nove, encoding="utf-8", newline="\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--pc", default="D:/Praca/praca/nove-formaty/ai-chat-reels")
    ap.add_argument("--scenare", action="store_true")
    a = ap.parse_args()
    pc = Path(a.pc)
    ok = all([kopia(pc / "engine3" / f, TU / "engine3" / f) for f in ("tts.py", "moods.py", "sfx.py")])
    ok &= kopia(pc.parent / "hudba" / "synth.py", TU / "engine3" / "synth.py")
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
    n = 0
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
            if q and not (TU / "hlasky" / f"{p.stem}.ogg").exists():
                (TU / "hlasky").mkdir(exist_ok=True)
                subprocess.run(["ffmpeg", "-v", "error", "-i", str(q), "-c:a", "libvorbis", "-q:a", "6", str(TU / "hlasky" / f"{p.stem}.ogg")], check=True)
                shutil.copyfile(q.with_suffix(".json"), TU / "hlasky" / f"{p.stem}.json")
                n += 1
    print("hlasky z Gemini nove:", n, "| motor:", "v poriadku" if ok else "NEUPLNY")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
