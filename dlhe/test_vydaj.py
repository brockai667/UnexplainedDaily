# -*- coding: utf-8 -*-
"""Skuska vydaj.py bez internetu: falosny YouTube, falosna zasoba, falosny git. Spustenie: python dlhe/test_vydaj.py"""
import contextlib
import datetime as dt
import io
import json
import os
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import requests
import vydaj as V

PLNE = V.PRAVO + "youtube.upload " + V.PRAVO + "youtube.readonly"
LEN_NAHRAVANIE = V.PRAVO + "youtube.upload"
TAJNE = ["tajny-refresh", "tajny-secret", "tajny-pristup", "tajna-adresa"]


class Odpoved:
    def __init__(self, kod, data=None, hlavicky=None, text=""):
        self.status_code, self.d, self.headers, self.text = kod, data, hlavicky or {}, text

    def json(self):
        if self.d is None:
            raise ValueError
        return self.d


class YouTube:
    """Drzi videa kanala a spravne uctuje kusy nahravania."""
    def __init__(self, prava=PLNE, kanal=V.KANAL):
        self.prava, self.kanal, self.videa, self.nahlady, self.vlozenia = prava, kanal, [], [], 0
        self.token_kod, self.vypadky, self.nahlad_kod, self.po_nahrati = 200, 0, 200, None
        self.rozpis, self.rss_funguje = None, True

    def post(self, url, params=None, data=None, json=None, headers=None, timeout=None):
        if "oauth2" in url:
            assert data["refresh_token"] == "tajny-refresh"
            return Odpoved(200, {"access_token": "tajny-pristup", "scope": self.prava}) if self.token_kod == 200 else Odpoved(400, {"error": "invalid_grant"})
        if url.endswith("/videos"):
            assert set(params["part"].split(",")) == set(json) == {"snippet", "status", "paidProductPlacementDetails"}
            assert json["status"]["privacyStatus"] == "private" and json["status"]["selfDeclaredMadeForKids"] is False and json["snippet"]["categoryId"] == "24"
            self.vlozenia += 1
            self.rozpis = {"telo": json, "n": int(headers["X-Upload-Content-Length"]), "mam": 0}
            return Odpoved(200, None, {"Location": "https://upload/tajna-adresa"})
        if url.endswith("thumbnails/set"):
            if self.nahlad_kod == 200:
                self.nahlady.append(params["videoId"])
            return Odpoved(self.nahlad_kod, {"error": {"message": "The authenticated user doesn't have permissions", "errors": [{"reason": "forbidden"}]}})
        raise AssertionError(url)

    def put(self, url, data=None, timeout=None, allow_redirects=None, headers=None):
        r, roz = self.rozpis, headers["Content-Range"]
        if self.vypadky and not roz.startswith("bytes */"):
            self.vypadky -= 1
            r["mam"] += len(data) // 2 // 262144 * 262144            # cast kusu dorazila, potom spojenie spadlo
            raise requests.ConnectionError("spojenie na https://upload/tajna-adresa spadlo")
        if not roz.startswith("bytes */"):
            od, do = map(int, roz.split()[1].split("/")[0].split("-"))
            assert od == r["mam"] and do - od + 1 == len(data), "kus na zlom mieste"
            r["mam"] = do + 1
        if r["mam"] < r["n"]:
            return Odpoved(308, None, {"Range": f"bytes=0-{r['mam'] - 1}"} if r["mam"] else {})
        vid = f"vid{len(self.videa) + 1}"
        self.videa.insert(0, {"id": vid, **r["telo"]})
        if self.po_nahrati:
            self.po_nahrati()
        return Odpoved(200, {"id": vid, "snippet": {"channelId": self.kanal, "channelTitle": "X"}, "status": {"publishAt": r["telo"]["status"]["publishAt"]}})

    def get(self, url, params=None, headers=None, timeout=None):
        if "feeds" in url:
            t = "".join(f"<entry><yt:videoId>{v['id']}</yt:videoId><title>{v['snippet']['title']}</title></entry>" for v in self.videa if self.verejne(v))
            return Odpoved(200, None, None, "<feed>" + t) if self.rss_funguje else Odpoved(500)
        assert self.prava == PLNE, "tento token citat nesmie"
        co = url.rsplit("/", 1)[1]
        if co == "channels":
            return Odpoved(200, {"items": [{"id": self.kanal, "snippet": {"title": "UnexplainedDaily" if self.kanal == V.KANAL else "Iny"},
                                            "contentDetails": {"relatedPlaylists": {"uploads": "UU"}}}]})
        if co == "playlistItems":
            return Odpoved(200, {"items": [{"contentDetails": {"videoId": v["id"]}} for v in self.videa]})
        return Odpoved(200, {"items": [{**v, "snippet": {"publishedAt": "", **v["snippet"]}} for v in self.videa if v["id"] in params["id"].split(",")]})

    @staticmethod
    def verejne(v):
        return dt.datetime.fromisoformat(v["status"]["publishAt"].replace("Z", "+00:00")) <= V.teraz()


class Svet:
    """Jeden pokusny svet: cas, zasoba, stav na GitHube (co prezije pad behu)."""
    def __init__(self, yt=None, cas="2026-12-25T22:40", epizody=("heist-001-raccoon", "heist-002-night-train")):
        self.d = Path(tempfile.mkdtemp())
        self.yt, self.cas = yt or YouTube(), dt.datetime.fromisoformat(cas).replace(tzinfo=V.PASMO)
        self.release, self.zapisy, self.push_funguje = {}, [], True
        for e in epizody:
            self.pridaj(e)
        V.STAV = self.d / "stav.json"
        V.teraz, V.spi, V.gh, V.uloz = (lambda: self.cas), (lambda s: None), self.gh, self.uloz
        V.requests.get, V.requests.post, V.requests.put = self.yt.get, self.yt.post, self.yt.put
        self.git = None
        os.environ.update(GITHUB_REF="refs/heads/main", YOUTUBE_CLIENT_ID="id", YOUTUBE_CLIENT_SECRET="tajny-secret", YOUTUBE_REFRESH_TOKEN="tajny-refresh")

    def pridaj(self, slug, **zmena):
        t = f"Title of {slug}\n\nPictures were made with AI tools.\n0:00 One\n2:00 Two\n4:00 Three\n"
        mp4 = b"\0\0\0\x18ftypisom" + b"\0" * 16 + b"mvhd" + struct.pack(">IIIII", 0, 0, 0, 1000, 500_000) + os.urandom(37_000_000)
        jpg = b"\xff\xd8\xff\xe0" + struct.pack(">H", 4) + b"ab" + b"\xff\xc0" + struct.pack(">HBHH", 17, 8, 720, 1280) + b"\0" * 5000
        self.release.update({f"{slug}.mp4": mp4, f"{slug}.jpg": jpg, f"{slug}.txt": t.encode()})
        self.release.update({f"{slug}.{k}": v for k, v in zmena.items() if v is not None})
        for k, v in zmena.items():
            if v is None:
                del self.release[f"{slug}.{k}"]

    def gh(self, *a):
        class R:
            returncode, stdout, stderr = 0, "", ""
        if a[1] == "view":
            if not self.release:
                R.returncode, R.stderr = 1, "release not found"
            R.stdout = json.dumps({"assets": [{"name": n, "size": len(b), "state": "uploaded"} for n, b in self.release.items()]})
        else:
            for i, x in enumerate(a):
                if x == "--pattern":
                    Path(a[a.index("--dir") + 1], a[i + 1]).write_bytes(self.release[a[i + 1]])
        return R

    def uloz(self, st, sprava):
        if not self.push_funguje:
            raise V.Chyba("stav sa nepodarilo ulozit do repozitara")
        V.STAV.write_text(json.dumps(st), encoding="utf-8")
        self.zapisy.append(sprava)

    def bez(self, rezim="video"):
        """(navratovy kod, vypis)"""
        von = io.StringIO()
        sys.argv = ["vydaj.py", rezim]
        with contextlib.redirect_stdout(von):
            try:
                kod = V.main()
            except KeyboardInterrupt:
                kod = "pad"
        von = von.getvalue()
        assert not any(t in von for t in TAJNE), "vo vypise je tajny udaj"
        return kod, von

    @property
    def stav(self):
        return V.nacitaj()

    def vydane(self):
        return [(v["slug"], v["id"], v["sobota"], v["nahlad"]) for v in self.stav["vydane"]]


def pad():
    raise KeyboardInterrupt


def test_bezny_tyzden():
    s = Svet()
    assert s.bez()[0] == 0 and s.vydane() == [("heist-001-raccoon", "vid1", "2026-12-26", True)] and s.stav["rozrobene"] is None
    assert s.yt.videa[0]["status"]["publishAt"] == "2026-12-26T15:00:00Z" and s.zapisy[0].startswith("zacinam nahravat")
    s.cas += dt.timedelta(hours=9)                                 # zalozny beh v sobotu rano nerobi nic
    kod, von = s.bez()
    assert kod == 0 and "uz je heist-001" in von and s.yt.vlozenia == 1
    s.cas += dt.timedelta(days=7)
    assert s.bez()[0] == 0 and s.vydane()[1][:3] == ("heist-002-night-train", "vid2", "2027-01-02")
    s.cas += dt.timedelta(days=7)                                  # zasoba dosla
    kod, von = s.bez()
    assert kod == 1 and "prazdna" in von and s.yt.vlozenia == 2


def test_letny_cas():
    s = Svet(cas="2027-07-02T22:00")
    s.bez()
    assert s.yt.videa[0]["status"]["publishAt"] == "2027-07-03T14:00:00Z"


def test_pad_po_nahrati_s_pravom_citat():
    s = Svet()
    s.yt.po_nahrati = pad                                          # video na YouTube je, zapis uz nie
    assert s.bez()[0] == "pad" and s.stav["rozrobene"]["slug"] == "heist-001-raccoon" and not s.vydane()
    s.yt.po_nahrati, s.cas = None, s.cas + dt.timedelta(hours=9)
    assert s.bez()[0] == 0 and s.vydane() == [("heist-001-raccoon", "vid1", "2026-12-26", True)] and s.yt.vlozenia == 1


def test_pad_po_nahrati_bez_prava_citat():
    s = Svet(YouTube(LEN_NAHRAVANIE))
    s.yt.po_nahrati = pad
    s.bez()
    s.yt.po_nahrati, s.cas = None, s.cas + dt.timedelta(hours=9)
    kod, von = s.bez()                                             # este nie je verejne: nevie, nenahrava, kricí
    assert kod == 1 and "YouTube Studio" in von and s.yt.vlozenia == 1
    s.cas += dt.timedelta(days=7)                                  # o tyzden ho najde medzi verejnymi a ide dalej
    assert s.bez()[0] == 0 and [v[1] for v in s.vydane()] == ["vid1", "vid2"] and s.yt.nahlady == ["vid1", "vid2"]


def test_pad_pred_nahratim():
    s = Svet()
    povodne, s.yt.put = s.yt.put, lambda *a, **k: pad()
    V.requests.put = s.yt.put
    assert s.bez()[0] == "pad" and s.stav["rozrobene"] and not s.yt.videa
    V.requests.put = povodne
    s.cas += dt.timedelta(minutes=5)                               # prilis cerstve, zoznam kanala este nemusi byt uplny
    assert s.bez()[0] == 1 and s.yt.vlozenia == 1
    s.cas += dt.timedelta(hours=9)
    assert s.bez()[0] == 0 and s.vydane()[0][:2] == ("heist-001-raccoon", "vid1")


def test_vypadky_spojenia():
    s = Svet()
    s.yt.vypadky = 5
    assert s.bez()[0] == 0 and s.yt.vlozenia == 1 and len(s.yt.videa) == 1
    s = Svet()
    s.yt.vypadky = 10 ** 6
    V.requests.put = lambda *a, **k: (_ for _ in ()).throw(requests.Timeout("https://upload/tajna-adresa"))
    kod, von = s.bez()
    assert kod == 1 and s.stav["rozrobene"] and "nie je iste" in von


def test_youtube_odmietne():
    s = Svet()
    povodne = s.yt.post
    V.requests.post = lambda url, **k: Odpoved(400, {"error": {"message": "limit", "errors": [{"reason": "uploadLimitExceeded"}]}}) if url.endswith("/videos") else povodne(url, **k)
    kod, von = s.bez()
    assert kod == 1 and "uploadLimitExceeded" in von and s.stav["rozrobene"] is None and not s.vydane()
    V.requests.post = povodne
    assert s.bez()[0] == 0 and len(s.yt.videa) == 1


def test_zapis_nefunguje():
    s = Svet()
    s.push_funguje = False
    assert s.bez()[0] == 1 and s.yt.vlozenia == 0                   # bez znacky v repozitari sa nenahrava


def test_token_a_kanal():
    s = Svet()
    s.yt.token_kod = 400
    kod, von = s.bez("kontrola")
    assert kod == 1 and "invalid_grant" in von
    for rezim in ("kontrola", "video"):
        s = Svet(YouTube(kanal="UCiny"))
        kod, von = s.bez(rezim)
        assert kod == 1 and "nie UnexplainedDaily" in von and s.yt.vlozenia == 0
    s = Svet(YouTube(LEN_NAHRAVANIE, "UCiny"))                      # bez prava citat sa to ukaze az pri nahrati
    kod, von = s.bez()
    assert kod == 1 and "POZOR" in von and s.vydane()[0][1] == "vid1"


def test_nahlad():
    s = Svet()
    s.yt.nahlad_kod = 403
    kod, von = s.bez()
    assert kod == 1 and "youtube.com/verify" in von and s.vydane()[0][3] is False
    s.yt.nahlad_kod, s.cas = 200, s.cas + dt.timedelta(hours=9)
    assert s.bez()[0] == 0 and s.vydane()[0][3] is True and s.yt.vlozenia == 1


def test_oneskoreny_beh():
    s = Svet(cas="2026-12-26T18:20")                               # sobota po 16:00: vyjde este dnes o hodinu
    assert s.bez()[0] == 0 and s.vydane()[0][2] == "2026-12-26" and s.yt.videa[0]["status"]["publishAt"] == "2026-12-26T18:20:00Z"
    assert V.termin(dt.datetime(2026, 12, 26, 22, 0, tzinfo=V.PASMO))[0] == "2027-01-02"
    assert V.termin(dt.datetime(2026, 12, 29, 9, 0, tzinfo=V.PASMO))[0] == "2027-01-02"


def test_uz_je_na_kanali():
    s = Svet()                                                     # epizoda nahrata rucne, stav o nej nevie
    s.yt.videa = [{"id": "rucne", "snippet": {"title": "Title of heist-001-raccoon"}, "status": {"privacyStatus": "public", "publishAt": "2026-12-20T15:00:00Z"}}]
    assert s.bez()[0] == 0 and s.vydane()[0][:2] == ("heist-001-raccoon", "rucne") and s.yt.vlozenia == 0


def test_zla_epizoda():
    for zmena, slovo in (({"txt": b"Title one two\n\nNo note.\n0:00 A\n1:00 B\n2:00 C"}, "AI"), ({"txt": b"T" * 96 + b"\n\nAI\n0:00 A\n1:00 B\n2:00 C"}, "96 znakov"),
                         ({"txt": b"Title one two\n\nAI <b>\n0:00 A\n1:00 B\n2:00 C"}, "znaky"), ({"txt": b"Title one two\n\nAI\n0:05 A\n1:00 B\n2:00 C"}, "kapitoly"),
                         ({"jpg": b"\x89PNG" + b"\0" * 99}, "JPG"), ({"mp4": b"x" * 30_000_000}, "poskodene")):
        s = Svet(epizody=())
        s.pridaj("heist-001-raccoon", **zmena)
        kod, von = s.bez()
        assert kod == 1 and slovo in von and s.yt.vlozenia == 0, von
    s = Svet()
    s.pridaj("heist-001-raccoon", jpg=None)                        # neuplna epizoda sa preskoci
    kod, von = s.bez()
    assert kod == 0 and "chyba jpg" in von and s.vydane()[0][0] == "heist-002-night-train"


def test_kontrola_nic_nemeni():
    for yt in (YouTube(), YouTube(LEN_NAHRAVANIE)):
        s = Svet(yt)
        kod, von = s.bez("kontrola")
        assert kod == 0 and "heist-001-raccoon" in von and not s.zapisy and not yt.vlozenia and not yt.nahlady and "so 26. 12. 2026 16:00" in von, von
    s = Svet(epizody=())
    kod, von = s.bez("kontrola")
    assert kod == 0 and "prazdna" in von
    os.environ["GITHUB_REF"] = "refs/heads/dlhe"
    assert Svet().bez("kontrola")[0] == 0
    s = Svet()
    os.environ["GITHUB_REF"] = "refs/heads/dlhe"
    assert s.bez("video")[0] == 1 and not s.yt.vlozenia


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok ", n)
