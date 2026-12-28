# -*- coding: utf-8 -*-
"""Jeden scenar -> hotovy chat reel. Bezi v GitHub Actions (nove-sklad.yml) aj na PC.

    python nove/vyrob.py <slug> --out out        # slug = subor nove/epizody/<slug>.json
      [--zvuk]     len hlas, zvuk a tabulka riadkov (bez prehliadaca)
      [--zabery]   navyse par snimok v plnej velkosti (out/<slug>-zabery/)

Vysledok: <slug>.mp4, <slug>.txt (titulok, prazdny riadok, popis), <slug>.jpg (obal = prva sprava), <slug>-prehlad.jpg (cela casova os), <slug>-kontrola.json.
Ked neprejde kontrola (nove/chat/kontrola.py), skonci kodom 1 a video sa do zasoby nedostane."""
import argparse
import json
import re
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TU = Path(__file__).resolve().parent
sys.path[:0] = [str(TU / "chat"), str(TU / "chat" / "engine3")]
import hlas                                                # noqa: E402
import kontrola                                            # noqa: E402
import kresli                                              # noqa: E402
import strih                                               # noqa: E402
from engine3 import moods                                  # noqa: E402

CIEL, STROP = 54.0, 57.0                                   # sekundy: od CIEL sa skracuju pauzy a zrychluje rec, nad STROP uz treba skratit scenar
ZNACKY = ["#funny", "#storytime", "#darkhumor", "#aichat"]


def nacitaj(slug):
    f = TU / "epizody" / f"{slug}.json"
    if not f.exists():
        sys.exit(f"::error::scenar {f} neexistuje")
    d = json.loads(f.read_text(encoding="utf-8"))
    zle = [k for k in ("title", "caption", "turns") if not d.get(k)]
    zle += [f"turns[{i}]" for i, t in enumerate(d.get("turns", [])) if not t.get("who") or not t.get("user") or not t.get("ai")]
    neznam = sorted({m for t in d.get("turns", []) for m in [t.get("mood", "bored"), *[a[0] for a in t.get("ai", [])]] if m not in moods.MOOD and m not in moods.OLD})
    if zle:
        sys.exit(f"::error::{slug}: v scenari chyba {', '.join(zle)}")
    if neznam:
        print(f"::warning::{slug}: neznama nalada {', '.join(neznam)} (viem: {', '.join(moods.MOOD)})")
    return d


def titulok(d):
    """titulok pre siete do 60 znakov: "titulok" zo scenara, inak prva veta prveho chlapikovho odkazu + kratky nazov (a bear is sleeping in my bed | bear problem)"""
    n = re.sub(r"\s+", " ", d["title"]).strip()
    t = re.sub(r"\s+", " ", d.get("titulok", "")).strip()
    if not t:
        prva = strih.EMO.sub("", re.split(r"(?<=[.!?])\s", d["turns"][0]["user"])[0]).strip().rstrip(".")
        t = f"{prva} | {n}" if len(n) <= 24 and len(prva) + 3 + len(n) <= 60 else n if len(n) > 24 or len(prva) > 60 else prva
    return t if len(t) <= 60 else t[:60].rsplit(" ", 1)[0]


def popis(d):
    """titulok, prazdny riadok, popis s 3 az 5 hashtagmi"""
    c = re.sub(r"\s*#\w+", "", d["caption"]).strip()
    z = [("#" + re.sub(r"\W", "", q)).lower() for q in (d.get("tags") or re.findall(r"#\w+", d["caption"]))]
    z = list(dict.fromkeys(z + ZNACKY))[:max(4, min(5, len(z)))]
    return f"{titulok(d)}\n\n{c}\n\n{' '.join(z)}\n"


def vyrob(slug, out, len_zvuk=False, zabery=False):
    t0 = time.time()
    krok = lambda s: print(f"[{time.time() - t0:5.0f} s] {s}", flush=True)
    d = nacitaj(slug)
    cislo = int((re.search(r"\d+", slug) or [0])[0])
    praca = TU / "chat" / "cache3" / "praca" / slug
    shutil.rmtree(praca, ignore_errors=True)
    (praca / "s").mkdir(parents=True)
    out.mkdir(parents=True, exist_ok=True)

    krok("hlasy")
    V, odkial = hlas.povedz(strih.riadky(d))
    tab, mer = moods.table(V)
    print(tab)
    for p in moods.check(V, mer):
        print("  pozor:", p)
    g = 1.0
    tl, telo, H, fx, mus, plan = strih.postav(d, V, g)
    krok(f"hlasy {odkial}, {sum(len(v['words']) for v in V)} slov, {tl['dur']:.1f} s")
    if tl["dur"] > CIEL:                                   # dlhy scenar: kratsie pauzy, potom o par percent rychlejsia rec
        g = .8
        tl, telo, H, fx, mus, plan = strih.postav(d, V, g)
        if tl["dur"] > CIEL + 1:
            f = min(1.1, tl["dur"] / CIEL)
            V = strih.zrychli(V, f)
            tl, telo, H, fx, mus, plan = strih.postav(d, V, g)
            krok(f"rec zrychlena {f:.2f}x, {tl['dur']:.1f} s")
    if tl["dur"] > STROP:
        sys.exit(f"::error::{slug}: {tl['dur']:.0f} s je privela, skrat scenar asi o {int((tl['dur'] - 52) * 2.6)} slov")

    farba, cisla = strih.FARBY[(cislo - 1) % len(strih.FARBY)]
    hudba = d.get("hudba") or list(strih.HUDBA)[(cislo - 1) % len(strih.HUDBA)]
    podklad = d.get("bed") or ("horror", "sneaky")[(cislo - 1) % 2]
    tl["beat"] = 60 / strih.HUDBA[hudba]["bpm"]
    krok(f"farba {farba}, podklad {podklad}, hudba {hudba}")
    if len_zvuk:
        lu, tp = strih.zmiesaj(tl, H, fx, mus, podklad, hudba, out / f"{slug}.wav", praca / "hlas.wav")
        krok(f"zvuk {lu} LUFS, spicka {tp} dB")
        return []

    v = {"PISMO": (TU / "chat" / "pismo" / "Roboto.ttf").as_uri(), "FARBA": farba, "CISLA": cisla, "TELO": telo, "TITUL": strih.bohato(d["title"]) if len(d["title"]) <= 30 else "", "OBAL": strih.bohato(d["turns"][0]["user"]), "OS": json.dumps(tl)}
    stranka = praca / "stranka.html"
    stranka.write_text(re.sub(r"\{\{(\w+)\}\}", lambda m: v[m[1]], (TU / "chat" / "stranka.html").read_text(encoding="utf-8")), encoding="utf-8")
    idx, uniq, sprava = kresli.rozvrh(stranka, tl["dur"], out / f"{slug}.jpg")
    krok(f"{len(idx)} snimok, {len(uniq)} roznych, pismo {sprava['ai']}")
    (praca / "plan.json").write_text(json.dumps({"dur": tl["dur"], "ex": tl["ex"], "riadky": plan, "efekty": [[a, b, c] for a, b, c in fx], "hudba": mus, "sprava": sprava}), encoding="utf-8")
    with ThreadPoolExecutor(1) as ex:                      # zvuk sa miesa popri kresleni
        zv = ex.submit(strih.zmiesaj, tl, H, fx, mus, podklad, hudba, praca / "a.wav", praca / "hlas.wav")
        kresli.vsetky(stranka, uniq, praca / "s", kresli.pocet_pracovnikov())
        krok("snimky hotove")
        krok("zvuk %.1f LUFS, spicka %.1f dB" % zv.result())
    mp4 = out / f"{slug}.mp4"
    kresli.zakoduj(idx, praca / "s", praca / "a.wav", mp4)
    kresli.prehlad(mp4, out / f"{slug}-prehlad.jpg", tl["dur"])
    if zabery:
        kam = out / f"{slug}-zabery"
        kam.mkdir(exist_ok=True)
        for i, x in enumerate(tl["ex"]):
            for meno, t in (("a", (x["t0"] + x["tb"]) / 2), ("b", x["t1"] - .08)):
                shutil.copyfile(praca / "s" / f"{idx[min(len(idx) - 1, int(t * kresli.FPS))]:06d}.jpg", kam / f"{i:02d}{meno}-{t:05.1f}s.jpg")
        shutil.copyfile(praca / "plan.json", kam / "plan.json")
    (out / f"{slug}.txt").write_text(popis(d), encoding="utf-8", newline="\n")
    krok(f"video {mp4.stat().st_size / 1e6:.1f} MB")
    zle = kontrola.skontroluj(slug, out, praca)
    krok("hotovo")
    return zle


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("slug")
    ap.add_argument("--out", default="out")
    ap.add_argument("--zvuk", action="store_true")
    ap.add_argument("--zabery", action="store_true")
    a = ap.parse_args()
    sys.exit(1 if vyrob(a.slug, Path(a.out), a.zvuk, a.zabery) else 0)


if __name__ == "__main__":
    main()
