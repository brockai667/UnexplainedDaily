# -*- coding: utf-8 -*-
"""Obraz chat reelu: stranka.html -> snimky (len tie, ktore sa lisia) -> mp4. Chromium cez Playwright, vsetko deterministicke."""
import base64
import multiprocessing as mp
import os
import subprocess
from pathlib import Path

W, H, FPS = 1080, 1920, 30


def otvor(p, stranka):
    from playwright.sync_api import Error
    chyba = None
    for kanal in (None, "chrome", "msedge"):
        try:
            b = p.chromium.launch(channel=kanal, headless=True, args=["--force-color-profile=srgb", "--font-render-hinting=none", "--disable-lcd-text"])
            break
        except Error as e:
            chyba = str(e).splitlines()[0]
    else:
        raise RuntimeError(f"ziadny prehliadac: python -m playwright install chromium ({chyba})")
    pg = b.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
    zle = []
    pg.on("pageerror", lambda e: zle.append(str(e)))
    pg.goto(Path(stranka).as_uri())
    try:
        sprava = pg.evaluate("window.ready")
    except Exception as e:
        raise RuntimeError(f"chyba v stranke: {zle or e}")
    return b, pg, sprava


def _fotka(cdp, kam):
    r = cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": 96, "optimizeForSpeed": True})
    Path(kam).write_bytes(base64.b64decode(r["data"]))


def rozvrh(stranka, dlzka, obal):
    """-> (cislo jedinecneho obrazka pre kazdu snimku, snimky jedinecnych obrazkov, sprava o rozlozeni); popri tom odfoti obal"""
    from playwright.sync_api import sync_playwright
    n = round(dlzka * FPS)
    with sync_playwright() as p:
        b, pg, sprava = otvor(p, stranka)
        sig = pg.evaluate("([n,f])=>signatures(n,f)", [n, FPS])
        pg.evaluate("cover()")
        _fotka(pg.context.new_cdp_session(pg), obal)
        b.close()
    videne, idx, uniq = {}, [], []
    for i, s in enumerate(sig):
        if s not in videne:
            videne[s] = len(uniq)
            uniq.append(i)
        idx.append(videne[s])
    return idx, uniq, sprava


def fotky(stranka, ulohy, kam):
    """ulohy: [(cislo suboru, cislo snimky)]"""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b, pg, _ = otvor(p, stranka)
        cdp = pg.context.new_cdp_session(pg)
        for u, f in ulohy:
            pg.evaluate("t=>apply(t)", f / FPS)
            _fotka(cdp, Path(kam) / f"{u:06d}.jpg")
        b.close()


def vsetky(stranka, uniq, kam, pracovnici):
    ulohy = list(enumerate(uniq))
    for _ in range(3):                                     # co niektory prehliadac nestihol, dorobi dalsie kolo
        zostava = [j for j in ulohy if not ((Path(kam) / f"{j[0]:06d}.jpg").exists() and (Path(kam) / f"{j[0]:06d}.jpg").stat().st_size > 1000)]
        if not zostava:
            return
        n = max(1, min(pracovnici, len(zostava) // 20 + 1))
        P = [mp.get_context("spawn").Process(target=fotky, args=(stranka, zostava[k::n], kam), daemon=True) for k in range(n)]
        for q in P:
            q.start()
        for q in P:
            q.join(420)
            if q.is_alive():
                q.kill()
    if any(not (Path(kam) / f"{j[0]:06d}.jpg").exists() for j in ulohy):
        raise RuntimeError("prehliadac nedodal vsetky snimky")


def zakoduj(idx, kam, wav, out, vlakna=0):
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(FPS), "-i", "-", "-i", str(wav), "-map", "0:v", "-map", "1:a",
           "-vf", "scale=in_range=full:out_range=tv:in_color_matrix=bt601:out_color_matrix=bt709,format=yuv420p",
           "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-maxrate", "17M", "-bufsize", "24M", "-profile:v", "high", "-g", "30", "-threads", str(vlakna),
           "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
           "-c:a", "aac", "-b:a", "224k", "-ar", "48000", "-ac", "2", "-t", f"{len(idx) / FPS:.4f}", "-movflags", "+faststart", str(out)]
    pr = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    cur, data = -1, b""
    try:
        for u in idx:
            if u != cur:
                cur, data = u, (Path(kam) / f"{u:06d}.jpg").read_bytes()
            pr.stdin.write(data)
        pr.stdin.close()
    except (BrokenPipeError, OSError):
        pass
    err = pr.stderr.read().decode(errors="replace")
    if pr.wait():
        raise RuntimeError("ffmpeg: " + err[-600:])


def prehlad(mp4, out, dlzka, n=42, stlpce=7, sirka=300):
    """kontaktny list: cela casova os v citatelnej velkosti"""
    import numpy as np
    from PIL import Image, ImageDraw
    vyska = round(sirka * H / W / 2) * 2
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(mp4), "-vf", f"fps={n / dlzka:.6f}:start_time=0:round=down,scale={sirka}:{vyska}", "-frames:v", str(n), "-f", "rawvideo",
                        "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    F = np.frombuffer(r, np.uint8).reshape(-1, vyska, sirka, 3)
    list_ = Image.new("RGB", (stlpce * (sirka + 6), -(-len(F) // stlpce) * (vyska + 24)), "#444")
    d = ImageDraw.Draw(list_)
    for i, f in enumerate(F):
        x, y = i % stlpce * (sirka + 6), i // stlpce * (vyska + 24)
        list_.paste(Image.fromarray(f), (x, y + 20))
        d.text((x + 6, y + 5), f"{i * dlzka / n:.1f} s", fill="yellow")
    list_.save(out, quality=88)


def pocet_pracovnikov():
    return max(1, min(5, int(os.environ.get("PREHLIADACE", 0)) or (os.cpu_count() or 2)))
