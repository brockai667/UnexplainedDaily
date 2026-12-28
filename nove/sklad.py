# -*- coding: utf-8 -*-
"""Zasoba hotovych videi. Ten isty subor je vo vsetkych fabrikach. Bezi v GitHub Actions (nove-sklad.yml), bez PC, zadarmo.

  scenare = nove/epizody/<slug>.json (poradie = abeceda; slug napr. ring-004-paper-storm)
  zasoba  = GitHub Release 'zasoba': <slug>.mp4 + <slug>.txt (1. riadok titulok, prazdny riadok, popis) + <slug>.jpg (obal)
  vydane  = nove/stav.json (pise ho len denne.py; tento skript nikdy nic necommituje, takze sa behy nemozu pobit)

    python nove/sklad.py plan [--ciel 5] [--max 2] [--slug X]   # co treba vyrobit -> GITHUB_OUTPUT slugy=["..."]
    python nove/sklad.py pridaj <slug> <priecinok> [--nasucho]  # kontrola troch suborov a nahratie do zasoby

Rucne vyradene video: slug do nove/stav.json -> "vyradene". Nic sa nikdy nemaze."""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

TU = Path(__file__).resolve().parent
REPO = os.environ.get("GITHUB_REPOSITORY", "")
PRIPONY = ("mp4", "txt", "jpg")
MAX_MBIT = 20.5                     # Instagram Reels prijme najviac 25 Mbit/s
MALO = 5                            # pri tolkych a menej nevyrobenych scenaroch varovanie


def varuj(text):
    print(f"::warning::{text}", flush=True)


def gh(*args):
    return subprocess.run(["gh", *map(str, args), "-R", REPO], capture_output=True, text=True, encoding="utf-8")


def hotove():
    """Slugy, ktore maju v Release 'zasoba' vsetky tri subory."""
    r = gh("release", "view", "zasoba", "--json", "assets")
    if r.returncode:
        if "not found" in (r.stderr or "").lower():
            return set()
        raise SystemExit(f"::error::zasobu sa nepodarilo precitat: {(r.stderr or r.stdout).strip()[:200]}")
    mena = {a["name"] for a in json.loads(r.stdout)["assets"]}
    return {m[:-4] for m in mena if m.endswith(".mp4") and all(f"{m[:-4]}.{p}" in mena for p in PRIPONY)}


def plan(ciel, maxi, slug):
    st = json.loads((TU / "stav.json").read_text(encoding="utf-8"))
    vydane = {v["slug"] for v in st["vydane"]}
    vyradene = set(st.get("vyradene", []))
    mam = hotove()
    caka = (mam | set(st["fronta"])) - vydane - vyradene
    scenare = sorted(p.stem for p in (TU / "epizody").glob("*.json"))
    volne = [s for s in scenare if s not in mam | vydane | vyradene | set(st["fronta"])]
    chyba = max(0, ciel - len(caka))
    treba = [slug] if slug else volne[:min(chyba, maxi)]
    if slug and slug not in scenare:
        raise SystemExit(f"::error::scenar {slug} neexistuje")
    print(f"v zasobe caka {len(caka)} (ciel {ciel}), nevyrobenych scenarov {len(volne)}, vyrobim: {treba or 'nic'}")
    if len(volne) <= MALO:
        varuj(f"zostava len {len(volne)} nevyrobenych scenarov - treba dopisat nove/epizody/")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"slugy={json.dumps(treba)}\n")


def chyby_suborov(slug, kde):
    mp4, txt, jpg = (Path(kde) / f"{slug}.{p}" for p in PRIPONY)
    zle = [f"chyba {p.name}" for p in (mp4, txt, jpg) if not p.exists()]
    if zle:
        return zle
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,codec_type,width,height,pix_fmt,sample_rate"
                        ":format=duration,bit_rate", "-of", "json", str(mp4)], capture_output=True, text=True)
    if r.returncode:
        return [f"ffprobe: {r.stderr.strip()[:200]}"]
    d = json.loads(r.stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), {})
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), {})
    sek, mbit = float(d["format"]["duration"]), int(d["format"]["bit_rate"]) / 1e6
    print(f"{slug}: {sek:.1f} s, {mbit:.1f} Mbit/s, {mp4.stat().st_size / 1e6:.1f} MB, {v.get('width')}x{v.get('height')} "
          f"{v.get('codec_name')}/{a.get('codec_name')}")
    if (v.get("width"), v.get("height")) != (1080, 1920):
        zle.append("rozmer nie je 1080x1920")
    if v.get("codec_name") != "h264" or v.get("pix_fmt") not in ("yuv420p", "yuvj420p"):
        zle.append(f"obraz {v.get('codec_name')}/{v.get('pix_fmt')} (ma byt h264/yuv420p)")
    if a.get("codec_name") != "aac":
        zle.append("chyba zvuk AAC")
    if not 5 <= sek <= 175:
        zle.append(f"dlzka {sek:.1f} s")
    if mbit > MAX_MBIT:
        zle.append(f"{mbit:.1f} Mbit/s je nad {MAX_MBIT}")
    r = txt.read_text(encoding="utf-8").replace("\r\n", "\n").split("\n", 1)
    if not 3 <= len(r[0].strip()) <= 90 or len(r) < 2 or not 10 <= len(r[1].strip()) <= 1900:
        zle.append("txt: 1. riadok titulok (do 90 znakov), potom popis")
    if jpg.stat().st_size < 15_000:
        zle.append("obal je podozrivo maly")
    return zle


def pridaj(slug, kde, nasucho):
    zle = chyby_suborov(slug, kde)
    if zle:
        raise SystemExit(f"::error::{slug} nejde do zasoby: " + "; ".join(zle))
    if nasucho:
        print("nasucho: subory su v poriadku, nic nenahravam")
        return
    if gh("release", "view", "zasoba").returncode:
        gh("release", "create", "zasoba", "--title", "Zasoba hotovych videi", "--notes", "Vydava nove/denne.py", "--prerelease")
    for p in ("mp4", "jpg", "txt"):            # txt posledny: az potom je video v zasobe uplne
        r = gh("release", "upload", "zasoba", Path(kde) / f"{slug}.{p}", "--clobber")
        if r.returncode:
            raise SystemExit(f"::error::nahratie {slug}.{p} zlyhalo: {r.stderr.strip()[:200]}")
    print(f"{slug} je v zasobe")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="co", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--ciel", type=int, default=5)
    p.add_argument("--max", type=int, default=2)
    p.add_argument("--slug", default="")
    p = sub.add_parser("pridaj")
    p.add_argument("slug")
    p.add_argument("priecinok")
    p.add_argument("--nasucho", action="store_true")
    a = ap.parse_args()
    if a.co == "plan":
        plan(a.ciel, a.max, a.slug.strip())
    else:
        pridaj(a.slug, a.priecinok, a.nasucho)


if __name__ == "__main__":
    main()
