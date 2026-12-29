# -*- coding: utf-8 -*-
"""UnexplainedDaily: jedno dlhe video "najdi rozdiel" tyzdenne, v sobotu o 16:00, rovno na YouTube. Bezi v GitHub Actions, bez PC.
Povodne to malo ist na iny kanal, ten ale nema overeny telefon (30. 12. 2026 presunute sem).

  zasoba = GitHub Release 'zasoba-dlhe' v repozitari EntropyFactory (verejny, len sa z neho cita): <slug>.mp4, <slug>.jpg (nahlad 1280x720), <slug>.txt
           (1. riadok titulok, prazdny riadok, popis). Slug ako heist-002-night-train; poradie = cislo v slugu.
  stav   = dlhe/stav.json {"vydane": [...], "vyradene": [slug...], "rozrobene": {...}}

    python dlhe/vydaj.py kontrola    # len cita: token, kanal, zasoba, najblizsi termin
    python dlhe/vydaj.py video       # nahra dalsiu epizodu na najblizsiu sobotu (len na vetve main)

Preco to nikdy nenahra tu istu epizodu dvakrat: este PRED nahravanim sa do stavu na GitHube zapise "rozrobene".
Ak beh spadne medzi nahratim a zapisom, dalsi beh tuto znacku najde a najprv zisti, ci video na kanali je. Ked sa to
zistit neda, nenahra nic a beh je cerveny. Tokeny, adresa nahravania ani texty sietovych chyb sa nikdy nevypisuju."""
import argparse
import datetime as dt
import html
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

TU = Path(__file__).resolve().parent
STAV = TU / "stav.json"
REPO = "brockai667/EntropyFactory"       # kde lezi zasoba; stav a beh su v tomto repozitari
ZASOBA = "zasoba-dlhe"
KANAL = "UCBPgjmP9s1daq5b_0w1CRlQ"        # UnexplainedDaily, @unexplaineddaily667
PASMO = ZoneInfo("Europe/Bratislava")
API = "https://www.googleapis.com/youtube/v3/"
NAHRAJ = "https://www.googleapis.com/upload/youtube/v3/"
PRAVO = "https://www.googleapis.com/auth/"
CITANIE = {PRAVO + "youtube", PRAVO + "youtube.readonly", PRAVO + "youtube.force-ssl"}
NAHRAVANIE = {PRAVO + "youtube", PRAVO + "youtube.upload", PRAVO + "youtube.force-ssl"}
TAGY = ["spot the difference", "find the difference", "picture puzzle", "observation test", "eye test", "brain teaser",
        "puzzle for adults", "hidden differences"]
KUS = 16 * 1024 * 1024                    # nasobok 256 kB
SLUG = re.compile(r"[a-z]+-\d{3}-[a-z0-9-]+")


class Chyba(RuntimeError):
    """Ocakavany problem: beh je cerveny a text povie, co s tym."""


class Nenahrate(Chyba):
    """Nahravanie sa urcite nepodarilo (video na YouTube nevzniklo)."""


def teraz():
    return dt.datetime.now(PASMO)


def spi(s):
    time.sleep(s)


def varuj(text):
    print(f"::warning::{text}", flush=True)


# ------------------------------------------------------------------ stav
def nacitaj():
    st = json.loads(STAV.read_text(encoding="utf-8")) if STAV.exists() else {}
    st.setdefault("vydane", []); st.setdefault("vyradene", []); st.setdefault("rozrobene", None)
    return st


def git(*a):
    return subprocess.run(["git", *a], cwd=TU.parent, capture_output=True, text=True, encoding="utf-8")


def uloz(st, sprava):
    """Zapise stav a v Actions ho hned posle do repozitara. Ked sa to nepodari, vyhodi chybu."""
    STAV.write_text(json.dumps(st, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    git("config", "user.name", "github-actions[bot]")
    git("config", "user.email", "github-actions[bot]@users.noreply.github.com")
    git("add", "dlhe/stav.json")
    if git("diff", "--cached", "--quiet").returncode:
        git("commit", "-qm", f"dlhe: {sprava}")
    for _ in range(5):
        if not git("pull", "--rebase", "--autostash", "-q").returncode and not git("push", "-q").returncode:
            return
        spi(8)
    raise Chyba("stav sa nepodarilo ulozit do repozitara")


# ------------------------------------------------------------------ zasoba
def gh(*a):
    return subprocess.run(["gh", *a, "-R", REPO], capture_output=True, text=True, encoding="utf-8")


def zasoba():
    """{slug: {"mp4": bajty, "jpg": bajty, "txt": bajty}} podla Release; {} = Release este nie je."""
    r = gh("release", "view", ZASOBA, "--json", "assets")
    if r.returncode:
        if "not found" in (r.stderr or "").lower():
            return {}
        raise Chyba("zasobu sa nepodarilo precitat (GitHub)")
    z = {}
    for a in json.loads(r.stdout)["assets"]:
        m = re.fullmatch(rf"({SLUG.pattern})\.(mp4|jpg|txt)", a["name"])
        if m and a.get("state", "uploaded") == "uploaded":
            z.setdefault(m[1], {})[m[2]] = a["size"]
        elif not m:
            print(f"  (v zasobe je subor, ktory sem nepatri: {a['name']})")
    return z


def poradie(st, z):
    """Epizody, ktore este nevysli a maju vsetky tri subory."""
    preskoc = {v["slug"] for v in st["vydane"]} | set(st["vyradene"])
    for s in sorted(set(z) - preskoc):
        if len(z[s]) < 3:
            varuj(f"{s}: v zasobe chyba {', '.join(sorted({'mp4', 'jpg', 'txt'} - set(z[s])))}, epizoda sa preskakuje")
    return [s for s in sorted(z) if s not in preskoc and len(z[s]) == 3]


def stiahni(slug, kam, pripony):
    a = [x for p in pripony for x in ("--pattern", f"{slug}.{p}")]
    if gh("release", "download", ZASOBA, "--dir", str(kam), "--clobber", *a).returncode:
        raise Chyba(f"{slug}: subory zo zasoby sa nepodarilo stiahnut")
    return [Path(kam) / f"{slug}.{p}" for p in pripony]


def text(p):
    """(titulok, popis, zoznam chyb) zo suboru .txt"""
    s = p.read_text(encoding="utf-8-sig").replace("\r\n", "\n").strip("\n")
    titulok, _, popis = s.partition("\n")
    titulok, popis, zle = titulok.strip(), popis.strip(), []
    if not 5 <= len(titulok) <= 95:
        zle.append(f"titulok ma {len(titulok)} znakov (treba 5 az 95)")
    if not popis or len(popis.encode("utf-8")) > 4900:
        zle.append("popis chyba alebo je pridlhy")
    if "<" in s or ">" in s:
        zle.append("YouTube v texte nedovoli znaky < a >")
    if not re.search(r"\bAI\b", popis):
        zle.append("v popise chyba veta, ze obrazky vznikli pomocou AI")
    kap = [sum(int(x) * 60 ** i for i, x in enumerate(reversed(c.split(":")))) for c in re.findall(r"^(\d+(?::\d\d){1,2}) ", popis, re.M)]
    if len(kap) < 3 or kap[0] or any(b - a < 10 for a, b in zip(kap, kap[1:])):
        zle.append("kapitoly: treba aspon tri, prva 0:00, kazda aspon 10 sekund")
    return titulok, popis, zle


def obrazok(p):
    """Chyby nahladu: YouTube chce JPG 1280x720, my ho drzime pod 2 MB."""
    b, i = p.read_bytes(), 2
    if b[:2] != b"\xff\xd8":
        return ["nahlad nie je JPG"]
    while i + 9 < len(b) and b[i] == 0xFF:
        if 0xC0 <= b[i + 1] <= 0xCF and b[i + 1] not in (0xC4, 0xC8, 0xCC):
            v, s = struct.unpack(">HH", b[i + 5:i + 9])
            return ([] if (s, v) == (1280, 720) else [f"nahlad ma {s}x{v}, treba 1280x720"]) + ([] if len(b) < 2_000_000 else ["nahlad ma nad 2 MB"])
        i += 2 + struct.unpack(">H", b[i + 2:i + 4])[0]
    return ["nahlad sa neda precitat"]


def dlzka(p):
    """Dlzka videa v sekundach z hlavicky mp4; 0 = subor je poskodeny alebo nema hlavicku na zaciatku."""
    with p.open("rb") as f:
        b = f.read(8_000_000)
    i = b.find(b"mvhd")
    if b[4:8] != b"ftyp" or i < 0:
        return 0
    krok, trva = struct.unpack(">II", b[i + 16:i + 24]) if b[i + 4] == 0 else struct.unpack(">IQ", b[i + 24:i + 36])
    return trva / max(1, krok)


# ------------------------------------------------------------------ YouTube
def dovod(r):
    try:
        e = r.json()["error"]
        return f"HTTP {r.status_code} {(e.get('errors') or [{}])[0].get('reason', '')}: {re.sub('<[^>]+>', '', e.get('message', ''))[:200]}"
    except Exception:
        return f"HTTP {r.status_code}"


def token():
    """(pristupovy token, jeho prava)"""
    t = {k: os.environ.get("YOUTUBE_" + k.upper(), "").strip() for k in ("client_id", "client_secret", "refresh_token")}
    if not all(t.values()):
        raise Chyba("v repozitari chyba tajomstvo " + ", ".join("YOUTUBE_" + k.upper() for k, v in t.items() if not v))
    for i in range(4):
        try:
            r = requests.post("https://oauth2.googleapis.com/token", data={**t, "grant_type": "refresh_token"}, timeout=60)
        except requests.RequestException:
            r = None
        if r is not None and r.status_code < 500:
            break
        spi(5 * (i + 1))
    if r is None or r.status_code >= 500:
        raise Chyba("Google neodpoveda, token sa neda overit")
    d = r.json()
    if r.status_code != 200:
        k = d.get("error", "")
        raise Chyba(f"YouTube token neplati ({k}). " + ("Treba novy token uctu kanala UnexplainedDaily v tajomstve "
                    "YOUTUBE_REFRESH_TOKEN (na PC: fabriky/zapni.py)." if k == "invalid_grant" else "Skontroluj tajomstva YOUTUBE_CLIENT_ID a YOUTUBE_CLIENT_SECRET."))
    return d["access_token"], set((d.get("scope") or "").split())


def citaj(tok, cesta, **p):
    for i in range(4):
        try:
            r = requests.get(API + cesta, params=p, headers={"Authorization": "Bearer " + tok}, timeout=60)
        except requests.RequestException:
            r = None
        if r is not None and r.status_code < 500 and r.status_code != 429:
            break
        spi(4 * (i + 1))
    if r is None:
        raise Chyba(f"YouTube neodpoveda ({cesta})")
    if r.status_code != 200:
        raise Chyba(f"YouTube {cesta}: {dovod(r)}")
    return r.json()


def moj_kanal(tok):
    """Kanal, ku ktoremu token patri. Iny kanal ako UnexplainedDaily = chyba."""
    k = citaj(tok, "channels", part="snippet,contentDetails,status,statistics", mine="true").get("items") or []
    if not k or k[0]["id"] != KANAL:
        raise Chyba(f"token patri kanalu {k[0]['snippet']['title'] if k else '(ziadny)'}, nie UnexplainedDaily; nic sa nenahrava")
    return k[0]


def moje_videa(tok, kanal):
    """Poslednych 100 videi kanala aj so sukromnymi a naplanovanymi (treba pravo na citanie)."""
    ids, dalej = [], None
    for _ in range(2):
        d = citaj(tok, "playlistItems", part="contentDetails", maxResults=50, playlistId=kanal["contentDetails"]["relatedPlaylists"]["uploads"],
                  **({"pageToken": dalej} if dalej else {}))
        ids += [x["contentDetails"]["videoId"] for x in d.get("items", [])]
        dalej = d.get("nextPageToken")
        if not dalej:
            break
    return [v for i in range(0, len(ids), 50) for v in citaj(tok, "videos", part="snippet,status", id=",".join(ids[i:i + 50])).get("items", [])]


def verejne():
    """{titulok: id} poslednych verejnych videi kanala (RSS, bez tokenu). None = neda sa precitat."""
    for i in range(3):
        try:
            r = requests.get("https://www.youtube.com/feeds/videos.xml", params={"channel_id": KANAL}, timeout=30)
            if r.status_code == 200 and "<feed" in r.text:
                return {html.unescape(t).strip(): v for v, t in re.findall(r"<entry>.*?<yt:videoId>(.*?)</yt:videoId>.*?<title>(.*?)</title>", r.text, re.S)}
        except requests.RequestException:
            pass
        spi(5 * (i + 1))
    return None


def znacka(slug):
    return "spot-difference-" + slug


def najdi(tok, kanal, slug, titulok, termin=None):
    """id videa na kanali; "" = urcite tam nie je; None = neda sa zistit."""
    if kanal:
        for v in moje_videa(tok, kanal):
            if znacka(slug) in v["snippet"].get("tags", []) or v["snippet"]["title"].strip() == titulok:
                return v["id"]
        return ""
    v = verejne()
    if v is None:
        return None
    if titulok in v:
        return v[titulok]
    return "" if termin and teraz() > termin + dt.timedelta(hours=3) else None      # po termine by uz bolo verejne


def nahraj(tok, mp4, telo):
    """Nahra video po kusoch a vrati odpoved YouTube. Po vypadku sa pyta, kolko uz dorazilo; druhe nahravanie nikdy nezacne."""
    n = mp4.stat().st_size
    try:
        r = requests.post(NAHRAJ + "videos", params={"uploadType": "resumable", "part": ",".join(telo)}, json=telo, timeout=60,
                          headers={"Authorization": "Bearer " + tok, "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(n)})
    except requests.RequestException as e:
        raise Nenahrate(f"nahravanie sa nezacalo ({type(e).__name__})") from None
    if r.status_code != 200 or "Location" not in r.headers:
        raise Nenahrate(f"YouTube nahravanie odmietol: {dovod(r)}")
    adresa, od, pokus = r.headers["Location"], 0, 0

    def posli(data, rozsah):
        try:
            return requests.put(adresa, data=data, timeout=(20, 600), allow_redirects=False,
                                headers={"Authorization": "Bearer " + tok, "Content-Type": "video/mp4", "Content-Range": rozsah})
        except requests.RequestException:
            return None
    with mp4.open("rb") as f:
        while True:
            f.seek(od)
            kus = f.read(KUS)
            r = posli(kus, f"bytes {od}-{od + len(kus) - 1}/{n}") if kus else posli(b"", f"bytes */{n}")
            while r is None or r.status_code >= 500 or r.status_code == 429:         # vypadok: kolko z videa uz YouTube ma?
                pokus += 1
                if pokus > 10:
                    raise Chyba("spojenie s YouTube padalo, nie je iste, ci sa video nahralo; dalsi beh to najprv zisti")
                spi(min(60, 2 ** pokus))
                r = posli(b"", f"bytes */{n}")
            if r.status_code in (200, 201):
                return r.json()
            if r.status_code != 308:
                raise (Chyba if od + len(kus) >= n else Nenahrate)(f"YouTube prerusil nahravanie: {dovod(r)}")
            novy = int(r.headers["Range"].split("-")[1]) + 1 if "Range" in r.headers else 0
            pokus = 0 if novy > od else pokus + 1
            if pokus > 10:
                raise Nenahrate("nahravanie sa zaseklo")
            od = novy
            print(f"  nahrate {od / n:.0%}", flush=True)


def nahlad(tok, vid, jpg):
    """None = nastaveny, inak dovod."""
    for i in range(4):
        try:
            r = requests.post(NAHRAJ + "thumbnails/set", params={"videoId": vid, "uploadType": "media"}, data=jpg.read_bytes(), timeout=120,
                              headers={"Authorization": "Bearer " + tok, "Content-Type": "image/jpeg"})
        except requests.RequestException:
            r = None
        if r is not None and r.status_code == 200:
            return None
        if r is not None and r.status_code == 403:
            return dovod(r) + ". Vlastne nahlady treba na kanali povolit overenim telefonu: youtube.com/verify"
        spi(10 * (i + 1))
    return dovod(r) if r is not None else "YouTube neodpoveda"


# ------------------------------------------------------------------ kedy
def termin(t):
    """(sobota, na ktoru video patri; cas zverejnenia). Ked sobotny beh pride neskoro, video vyjde este v ten den o hodinu."""
    s = (t + dt.timedelta(days=(5 - t.weekday()) % 7)).replace(hour=16, minute=0, second=0, microsecond=0)
    if s - t >= dt.timedelta(minutes=45):
        return s.date().isoformat(), s
    if t.weekday() == 5 and t.hour < 21:
        return s.date().isoformat(), (t + dt.timedelta(hours=1)).replace(second=0, microsecond=0)
    s += dt.timedelta(days=7)
    return s.date().isoformat(), s


def pekne(t):
    return f"{('po', 'ut', 'st', 'st', 'pi', 'so', 'ne')[t.weekday()]} {t.day}. {t.month}. {t.year} {t:%H:%M}"


# ------------------------------------------------------------------ rezimy
def kontrola():
    """Nic nezapisuje a na YouTube nic nemeni."""
    st, zle = nacitaj(), []
    tok, prava = token()
    print("TOKEN    plati, prava:", ", ".join(sorted(p.replace(PRAVO, "") for p in prava)) or "(Google ich neuviedol)")
    if prava and not prava & NAHRAVANIE:
        zle.append("token nema pravo nahravat videa")
    if prava & CITANIE:
        k = moj_kanal(tok)
        s = k.get("statistics", {})
        print(f"KANAL    {k['snippet']['title']} ({k['snippet'].get('customUrl', '')}), odberatelia {s.get('subscriberCount', '?')}, videi {s.get('videoCount', '?')}, "
              f"dlhe videa: {k.get('status', {}).get('longUploadsStatus', '?')}")
        for v in moje_videa(tok, k)[:5]:
            print(f"         {v['id']}  {v['status']['privacyStatus']:8} {v['status'].get('publishAt', v['snippet']['publishedAt'])}  {v['snippet']['title'][:70]}")
    else:
        print("KANAL    token vie len nahravat, precitat kanal cez API nesmie. Ze ide o UnexplainedDaily, potvrdi az odpoved na prve nahratie")
        v = verejne()
        print("         verejne videa kanala UnexplainedDaily:", "neda sa precitat" if v is None else f"{len(v)}, posledne: {next(iter(v), '-')}")
    if st["rozrobene"]:
        varuj(f"nedokoncene nahravanie: {st['rozrobene']['slug']}; najblizsi beh 'video' ho najprv overi")
    z = zasoba()
    rad = poradie(st, z)
    print(f"ZASOBA   {len(rad)} epizod caka, {len(st['vydane'])} uz vyslo" + (f", vyradene: {', '.join(st['vyradene'])}" if st["vyradene"] else ""))
    with tempfile.TemporaryDirectory() as d:
        for slug in rad:
            txt, jpg = stiahni(slug, d, ("txt", "jpg"))
            titulok, _, ch = text(txt)
            ch += obrazok(jpg) + (["video je podozrivo male"] if z[slug]["mp4"] < 20_000_000 else [])
            print(f"         {slug}: {titulok} ({z[slug]['mp4'] / 1e6:.0f} MB)" + (" CHYBA: " + "; ".join(ch) if ch else " v poriadku"))
            zle += [f"{slug}: {c}" for c in ch]
    sobota, kedy = termin(teraz())
    ma = next((v["slug"] for v in st["vydane"] if v["sobota"] == sobota), None)
    print(f"TERMIN   {pekne(kedy)}: " + (f"uz je naplanovana {ma}" if ma else rad[0] if rad else "nic, zasoba je prazdna"))
    if not rad:
        varuj("zasoba dlhych videi je prazdna, v sobotu nevyjde nic")
    if zle:
        raise Chyba("; ".join(zle))


def dopln_nahlady(st, tok, d):
    zle = []
    for v in st["vydane"]:
        if v.get("nahlad") is False:
            jpg, = stiahni(v["slug"], d, ("jpg",))
            ch = nahlad(tok, v["id"], jpg)
            if ch:
                zle.append(f"{v['slug']}: nahlad sa nenastavil ({ch})")
            else:
                v["nahlad"] = True
                uloz(st, f"nahlad {v['slug']}")
    return zle


def video():
    if os.environ.get("GITHUB_REF") != "refs/heads/main":
        raise Chyba("rezim video smie bezat len na vetve main")
    st = nacitaj()
    tok, prava = token()
    kanal = moj_kanal(tok) if prava & CITANIE else None
    with tempfile.TemporaryDirectory() as d:
        r = st["rozrobene"]
        if r:                                                      # predosly beh spadol uprostred
            vid = najdi(tok, kanal, r["slug"], r["titulok"], dt.datetime.fromisoformat(r["termin"]))
            if vid == "" and teraz() - dt.datetime.fromisoformat(r["zaciatok"]) < dt.timedelta(minutes=20):
                vid = None                                         # cerstve video sa v zozname kanala ukaze az o chvilu
            if vid is None:
                raise Chyba(f"neviem, ci sa {r['slug']} minule nahralo, preto nenahravam nic. Pozri YouTube Studio, zalozka Obsah: ak tam video je, "
                            "netreba nic (po zverejneni ho dalsi beh najde sam). Ak tam nie je, zmaz v dlhe/stav.json obsah polozky rozrobene (nech je null)")
            if vid:
                st["vydane"].append({"slug": r["slug"], "id": vid, "titulok": r["titulok"], "sobota": r["sobota"], "termin": r["termin"], "nahlad": False})
            st["rozrobene"] = None
            uloz(st, f"{r['slug']} je na kanali" if vid else f"{r['slug']} sa minule nenahralo")
        zle = dopln_nahlady(st, tok, d)
        sobota, kedy = termin(teraz())
        ma = next((v for v in st["vydane"] if v["sobota"] == sobota), None)
        if ma:
            print(f"Na sobotu {sobota} uz je {ma['slug']} (https://youtu.be/{ma['id']}), nerobim nic.")
        else:
            zle += nova_epizoda(st, tok, kanal, d, sobota, kedy)
    if zle:
        raise Chyba("; ".join(zle))


def nova_epizoda(st, tok, kanal, d, sobota, kedy):
    rad = poradie(st, zasoba())
    if not rad:
        raise Chyba("zasoba dlhych videi je prazdna, v sobotu nevyjde nic. Nove epizody treba nahrat do Release " + ZASOBA)
    slug = rad[0]
    mp4, jpg, txt = stiahni(slug, d, ("mp4", "jpg", "txt"))
    titulok, popis, ch = text(txt)
    ch += obrazok(jpg)
    if dlzka(mp4) < 60:
        ch.append("video je poskodene")
    if ch:
        raise Chyba(f"{slug}: {'; '.join(ch)}. Nic sa nenahralo")
    zaznam = {"slug": slug, "id": None, "titulok": titulok, "sobota": sobota, "termin": kedy.isoformat(timespec="minutes"), "nahlad": False}
    uz = najdi(tok, kanal, slug, titulok)
    if uz:
        varuj(f"{slug} uz na kanali je ({uz}), len ho zapisujem")
        st["vydane"].append({**zaznam, "id": uz})
        uloz(st, f"{slug} uz na kanali bolo")
        return dopln_nahlady(st, tok, d)
    print(f"{slug}: {titulok}\n  {mp4.stat().st_size / 1e6:.0f} MB, {dlzka(mp4) / 60:.1f} min, vyjde {pekne(kedy)}", flush=True)
    st["rozrobene"] = {k: zaznam[k] for k in ("slug", "titulok", "sobota", "termin")} | {"zaciatok": teraz().isoformat(timespec="seconds")}
    uloz(st, f"zacinam nahravat {slug}")                          # bez tejto znacky v repozitari sa nenahrava
    try:
        o = nahraj(tok, mp4, {
            "snippet": {"title": titulok, "description": popis, "tags": TAGY + [znacka(slug)], "categoryId": "24", "defaultLanguage": "en"},
            # kreslene obrazky si nikto nepomyli so skutocnostou, preto False; ze su z AI, hovori popis
            "status": {"privacyStatus": "private", "publishAt": kedy.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                       "selfDeclaredMadeForKids": False, "containsSyntheticMedia": False, "embeddable": True, "license": "youtube"},
            "paidProductPlacementDetails": {"hasPaidProductPlacement": False}})
    except Nenahrate:
        st["rozrobene"] = None
        uloz(st, f"{slug} sa nenahralo")
        raise
    zaznam["id"] = o["id"]
    st["rozrobene"] = None
    st["vydane"].append(zaznam)
    uloz(st, f"nahrate {slug}, vyjde {pekne(kedy)}")
    print(f"  hotovo: https://youtu.be/{o['id']}", flush=True)
    zle = []
    if o.get("snippet", {}).get("channelId") not in (None, KANAL):
        zle.append(f"POZOR: video {o['id']} islo na iny kanal ({o['snippet'].get('channelTitle')}), token nepatri UnexplainedDaily. Zmaz ho v YouTube Studiu pred {pekne(kedy)}")
    if not o.get("status", {}).get("publishAt"):
        varuj(f"YouTube nepotvrdil cas zverejnenia videa {o['id']}, skontroluj ho v Studiu")
    return zle + dopln_nahlady(st, tok, d)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("rezim", nargs="?", default="kontrola", choices=["kontrola", "video"])
    try:
        {"kontrola": kontrola, "video": video}[p.parse_args().rezim]()
    except Chyba as e:
        print(f"::error::{e}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
