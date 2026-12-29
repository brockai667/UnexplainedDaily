# -*- coding: utf-8 -*-
"""Hlasy chat reelu v cloude. Vsetko hra engine3/moods.py (kopia z PC, nemenit): edge-tts, zadarmo a bez kluca.
Ked existuje tajomstvo GEMINI_API_KEY, ludske riadky a oslava na konci dostanu lepsie zahrany hlas z Gemini (najviac 3 poziadavky na reel,
zadarmo je 10 denne na model). Ked Gemini neda, co treba, reel ide dalej s edge-tts: kvoli hlasu sa vyroba nikdy nezastavi.
Kluc sa nikdy nevypisuje.

tts.hear (casy slov v nahravke) je tu bez rozpoznavaca reci, aby sa nemusel stahovat model: text pozname, preto sa nahravka prilozi casovou osou
(DTW nad spektrom) k tej istej vete z edge-tts, ktory casy slov posiela sam."""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

TU = Path(__file__).resolve().parent
for _p in (str(TU), str(TU / "engine3")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
from engine3 import moods, tts                             # noqa: E402

SR = tts.SR
MAX_POZIADAVIEK = 3
# ked sluzba niektory hlas prave nedava, hovori jeho nahradnik: (hlas, prirodzena vyska Hz, slabiky za sekundu)
NAHRADA = {"BOT": [("en-US-EmmaMultilingualNeural", 180, 4.9), ("en-US-JennyNeural", 182, 4.8)], "GUY": [("en-US-BrianMultilingualNeural", 125, 5.8), ("en-US-SteffanNeural", 125, 5.0)],
           "GARY": [("en-US-RogerNeural", 130, 4.8), ("en-US-ChristopherNeural", 116, 4.8)], "LINDA": [("en-US-JennyNeural", 182, 4.8), ("en-US-AriaNeural", 207, 4.8)]}


class Dost(BaseException):
    """vycerpane poziadavky na tento reel (BaseException: motor ju nesmie zhltnut a skusat dalej)"""


# ------------------------------------------------------------------ casy slov bez rozpoznavaca
def _priznaky(x):
    """MFCC po 10 ms, znormovane, aby sa dali porovnat dva rozne hlasy"""
    from scipy.fft import dct
    x = np.asarray(x)[::3]
    sr, n, h = SR // 3, 512, 160
    x = np.append(x[0], x[1:] - .97 * x[:-1])
    k = 1 + max(0, len(x) - n) // h
    F = np.abs(np.fft.rfft(np.stack([x[i * h:i * h + n] for i in range(k)]) * np.hanning(n), axis=1)) ** 2
    mel = lambda f: 2595 * np.log10(1 + f / 700)
    ed = 700 * (10 ** (np.linspace(mel(100), mel(7200), 28) / 2595) - 1)
    f = np.fft.rfftfreq(n, 1 / sr)
    B = np.stack([np.clip(np.minimum((f - a) / (b - a), (c - f) / (c - b)), 0, None) for a, b, c in zip(ed, ed[1:], ed[2:])])
    C = dct(np.log(F @ B.T + 1e-7), type=2, axis=1, norm="ortho")[:, :13]
    ener = C[:, 0]
    rec = ener > np.percentile(ener, 95) - 14
    C = (C - C[rec].mean(0)) / (C[rec].std(0) + 1e-6)
    C[:, 0] = np.clip((ener - np.percentile(ener, 95)) / 6, -3, 0) * 1.4             # ticho k tichu
    C[~rec, 1:] *= .25
    D = np.zeros_like(C)
    D[2:-2] = (C[4:] - C[:-4]) / 2
    return np.hstack([C, .6 * D]).astype(np.float32)


def _osa(R, G, pokuta=1.5):
    """DTW: pre kazdy usek referencie R cislo useku nahravky G"""
    n, m = len(R), len(G)
    R2, G2 = (R ** 2).sum(1), (G ** 2).sum(1)
    D = np.full(m + 1, np.inf, np.float32)
    D[0] = 0
    krok = np.zeros((n, m), np.uint8)
    for i in range(n):
        c = np.sqrt(np.maximum(0, R2[i] + G2 - 2 * (G @ R[i]))) + .05
        diag, hore = D[:-1], D[1:] + pokuta                 # hore = referencia ide, nahravka stoji
        E = np.where(diag <= hore, diag, hore) + c
        st = np.where(diag <= hore, 0, 1).astype(np.uint8)
        s = np.cumsum(c + pokuta)                           # vlavo = nahravka ide, referencia stoji
        N = np.minimum.accumulate(E - s) + s
        st[N < E - 1e-4] = 2
        krok[i] = st
        D = np.concatenate([[np.inf], N]).astype(np.float32)
    i, j, out = n - 1, m - 1, np.zeros(n, int)
    while i >= 0:
        out[i] = j
        k = krok[i, j]
        if k == 2 and j > 0:
            j -= 1
            continue
        if k == 0 and j > 0:
            j -= 1
        i -= 1
    return out


def priloz(p, lines):
    """casy slov nahravky p, o ktorej vieme, co ma hovorit: [(od, do, slovo)]"""
    Y, W, t = [], [], 0.0
    ulohy = [(*moods.EDGE.get(s, moods.EDGE["GUY"])[:1], 0, 0, moods.prepare(w)[0]) for s, _, w in lines]
    moods.fetch(ulohy)
    casti = []
    for u in ulohy:                                        # ta ista reca z edge-tts, riadky za sebou s kratkym tichom
        x, B = moods.base(u)
        e = np.where(np.abs(x) > .008)[0]
        a, b = max(0, e[0] - 960), min(len(x), e[-1] + 2400)
        w = [(t + max(0, q[0] - a / SR), t + max(.02, q[1] - a / SR), " " + s) for q, s in zip(B, moods.tokens(u[3]))]
        W += w
        casti.append(len(w))
        Y += [x[a:b], np.zeros(int(.32 * SR))]
        t += (b - a + int(.32 * SR)) / SR
    osa = _osa(_priznaky(np.concatenate(Y)), _priznaky(tts.load(p)))
    cas = lambda z: float(osa[min(len(osa) - 1, max(0, int(round(z * 100 - 1.2))))] + 1.2) / 100
    k, dlz = 0, []
    for n in casti:
        g = [(cas(a), cas(b), s) for a, b, s in W[k:k + n]]
        dlz.append(((g[-1][1] - g[0][0]) / max(.1, W[k + n - 1][1] - W[k][0]), g))
        k += n
    med = float(np.median([d for d, _ in dlz]))
    # riadok, ktory sa na osi stlacil do nicoho, v nahravke chyba: jeho slova sa neohlasia a motor ho vyradi
    return [(round(a, 3), round(max(b, a + .03), 3), s) for d, g in dlz if d >= .34 * med for a, b, s in g]


def pocuj(vsetky):
    """nahrada za tts.hear"""
    def hear(p):
        j = Path(str(p) + ".words.json")
        if not j.exists():
            f = Path(p).with_suffix(".txt")
            r = [tuple(z.split("|", 2)) for z in f.read_text(encoding="utf-8").splitlines()[1:]] if f.exists() else []
            r = [z for z in r if len(z) == 3]
            m = re.match(r"solo_([a-z]+)_", Path(p).name)
            r = r or [z for z in vsetky if m and z[0].lower() == m[1]]
            k = Path(p).name.split(".")[0]                 # motor si jeden riadok vypocuje aj samostatne: line_<riadok>.part.wav, alone_<riadok>.wav
            r = r or [z for z in vsetky if k in (moods.slot(*z[:3]).stem, f"alone_{moods.sha(*z[:3])}")][:1]
            if not r:
                raise RuntimeError(f"neviem, co hovori {Path(p).name}")
            j.write_text(json.dumps(priloz(p, r)), encoding="utf-8")
        return tts.digits(json.loads(j.read_text(encoding="utf-8")))
    return hear


# ------------------------------------------------------------------ hlasy
def hlasky():
    """zahrate riadky z Gemini, ktore uz na PC vyrobil voice_batch.py a _sync.py ich ulozil do repa"""
    moods.D.mkdir(parents=True, exist_ok=True)
    for f in (TU / "hlasky").glob("*.ogg"):
        p = moods.D / f"{f.stem}.wav"
        if not p.exists():
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(f), "-ac", "1", "-ar", "24000", str(p)], check=True)
            shutil.copyfile(f.with_suffix(".json"), p.with_suffix(".json"))


def dohraj(lines):
    """chybajuce ludske riadky a oslava z Gemini -> poznamka do vypisu; nikdy nezastavi vyrobu"""
    if not os.environ.get("GEMINI_API_KEY", "").strip():
        return "bez GEMINI_API_KEY, hovori edge-tts"
    n = [0]
    povodny = tts.urllib.request.urlopen

    def urlopen(*a, **k):
        if n[0] >= MAX_POZIADAVIEK:
            raise Dost()
        n[0] += 1
        return povodny(*a, **k)
    tts.urllib.request.urlopen, tts.hear = urlopen, pocuj(lines)
    try:
        chyba = moods.ask([lines], tries=2)
        return f"Gemini: {n[0]} poziadavky, chyba {len(chyba)} riadkov"
    except (Exception, Dost) as e:
        return f"Gemini nedal vsetko po {n[0]} poziadavkach ({'dosiahnuty strop' if isinstance(e, Dost) else re.sub('key=[^ &]+', 'key=...', str(e))[:200]})"
    finally:
        tts.urllib.request.urlopen = povodny


def povedz(lines):
    """[(kto, nalada, text)] -> (riadky {x, dur, words, mood, who, rate, text}, odkial su hlasy)"""
    hlasky()
    print("  hlas:", dohraj(lines) if any(moods.wanted(r) and not moods.slot(*r).exists() for r in lines) else "vsetky zahrate riadky uz mam", flush=True)
    for pokus in range(4):
        try:
            V, _, odkial = moods.perform(lines, "tempo", "store")
            return V, odkial
        except RuntimeError as e:                          # edge-tts neodpoveda: pocka, potom vymeni hlas, ktory nejde
            print(f"::warning::{str(e)[:160]}", flush=True)
            if pokus == 3:
                raise
            kto = next((r[0] for r in lines if moods.prepare(r[2])[0] in str(e)), "BOT")
            if pokus and NAHRADA.get(kto):
                moods.EDGE[kto] = NAHRADA[kto].pop(0)
                print(f"  hlas: {kto} teraz hovori {moods.EDGE[kto][0]}", flush=True)
            else:
                time.sleep(25)
