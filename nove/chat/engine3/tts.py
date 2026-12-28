"""Acted voices for chat reels: one free Gemini TTS request per reel, cached; cut into lines with word times.
The key is read at run time (env GEMINI_API_KEY or ~/.config/watch/.env) and never printed."""
import base64, difflib, hashlib, io, json, os, re, subprocess, time, urllib.error, urllib.request, wave
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parent.parent; CACHE = ROOT/"cache3"; SR = 48000
MODELS = [("gemini-3.1-flash-tts-preview", "gen"), ("gemini-3.8-flash-tts", "inter"), ("gemini-2.5-flash-preview-tts", "solo")]   # best acting first; each has its own free daily allowance (10 requests a day, new ones from 9:00 our time); the last one gives two speakers the same voice, so it gets one request per speaker
VOICES = {"GUY": "algenib", "BOT": "puck", "GARY": "algenib", "LINDA": "gacrux"}
GUY = "very fast rapid-fire casual talking with no pauses, deep low voice, completely deadpan, relaxed, unbothered, mumbling like someone reading his own text message out loud"
MAN = "ordinary tired man reading his own text message out loud at home, dry, deadpan, low voice, never surprised"
STYLE = {  # mood -> how the line is acted
 "guy": GUY, "guy_smug": GUY+", smug",
 "hype": "rapid-fire, high-pitched cartoon voice, shouting with joy, hyperactive hype man, no pauses",
 "help": "extremely fast rapid-fire speech with no pauses, high-pitched, bright, bubbly, cheerful, helpful",
 "sus": "fast and breathless with no pauses, high-pitched, taken aback, suspicious, creeped out",
 "wait": "suddenly low, slow, dark, suspicious",
 "clue": "rapid-fire detective putting clues together with no pauses, tense, voice rising, getting faster and more panicked",
 "scream": "screaming at the top of his lungs in total panic, very fast, voice cracking, extremely loud and high",
 "gary": "slow, dim-witted, innocent and happy adult man, deep dopey voice, very simple, not worried at all",
 "linda": "tired bored middle-aged office manager, dry, bureaucratic, completely unimpressed",
 "calm": "bright, warm, friendly, high-pitched helpful assistant, quick",
 "worry": "worried and urgent, high-pitched, fast, trying to stay calm",
 "alarm": "panicking, loud, high-pitched, very fast, voice shaking",
 "report": "calm, neutral, polite customer service voice, high-pitched, even",
 "party": "instantly overjoyed, roaring like a wrestling announcer, maximum volume, very fast, laughing",
 # the human of a story reel (engine3/moods.py)
 "bored": MAN+", bored, flat, in no hurry", "proud": MAN+", quietly proud of himself, a small smile in the voice", "whisper": MAN+", whispering very quietly so that nobody in the next room hears him", "hurry": MAN+", very fast, everything in one breath, slightly out of breath",
 "relieved": MAN+", breathing out with tired relief, slow, content", "detail": MAN+", as if it were nothing important, slow, with a tiny pause after every few words"}
# target tempo in syllables per second (measured on the reference), extra pitch in semitones, loudness of the voiced part (dB RMS)
SHAPE = {"gary": (4.0, -.6, -13.8), "linda": (4.9, 0, -14.5), "calm": (6.0, .3, -14.6), "worry": (6.0, .3, -14.6), "alarm": (6.2, .3, -13.9), "report": (6.0, .3, -14.6), "guy": (6.8, 0, -14.2), "guy_smug": (5.8, 0, -12.6), "hype": (6.4, 0, -13.8), "help": (7.8, 0, -14.6), "sus": (6.5, 0, -16),
         "wait": (5.8, 0, -16.5), "clue": (6.4, 0, -13.8), "scream": (6.0, 0, -12.5), "party": (5.7, 0, -13), "party0": (4.2, 0, -13)}
PITCH = {"guy": (148, 13), "guy_smug": (124, 11), "help": (225, 13), "sus": (235, 13), "clue": (265, 12), "wait": (175, 10), "roar": (333, 12)}      # median pitch (Hz) and melody (semitones, 10th-90th percentile) measured on the reference
GAP = {"gary": .28, "linda": .3, "report": .16, "calm": .14, "worry": .14, "wait": .3, "guy": .14, "guy_smug": .14, "party": .2, "party0": .16}          # longest silence allowed inside a line
CALM = "en-US-AvaMultilingualNeural"      # the AI of a story reel: resonances .4 semitone from the AI of reel2 (measured 27. 12.), free and without a daily limit
TALK = {"calm": (190, 12), "worry": (158, 11), "alarm": (166, 12), "report": (157, 10), "scream": (212, 13)}      # median pitch and melody of that AI: it stays low and calm whatever happens
EMO = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]")

def key():
    k = os.environ.get("GEMINI_API_KEY")
    if not k:
        for l in (Path.home()/".config/watch/.env").read_text(encoding="utf-8").splitlines():
            if l.startswith("GEMINI_API_KEY="): k = l.split("=", 1)[1].strip().strip('"')
    if not k: raise RuntimeError("GEMINI_API_KEY is missing")
    return k

EQ = {"CALM": "highpass=f=85,highshelf=f=6000:g=-2,acompressor=threshold=-20dB:ratio=3:attack=4:release=70:makeup=2", "BOT": "highpass=f=90,equalizer=f=750:t=q:w=1:g=1.5,highshelf=f=3400:g=-4.5,acompressor=threshold=-20dB:ratio=3:attack=4:release=70:makeup=2",
      "GUY": "highpass=f=135,equalizer=f=170:t=q:w=.9:g=-5,equalizer=f=800:t=q:w=.8:g=5,equalizer=f=1500:t=q:w=.9:g=2,highshelf=f=3400:g=-5,acompressor=threshold=-20dB:ratio=3:attack=5:release=80:makeup=2",
      "LINDA": "highpass=f=70,equalizer=f=3600:t=q:w=1:g=2.5,acompressor=threshold=-20dB:ratio=3:attack=4:release=70:makeup=2", "GARY": "highpass=f=70,equalizer=f=130:t=q:w=.9:g=2,acompressor=threshold=-20dB:ratio=2.5:attack=6:release=90:makeup=2"}
class Lost(Exception):
    """the voice model skipped or garbled whole lines"""
def two(lines):
    w = list(dict.fromkeys(l[0] for l in lines)); return (w+[x for x in ("BOT", "GUY") if x not in w])[:2]
def spoken(text, mood):
    s = re.sub(r"\s+", " ", EMO.sub("", text)).strip(); s = re.sub(r"^([-•]|\d\.)\s*", "", s).replace("–", "-")
    if mood in ("sus", "wait", "clue", "help", "calm", "worry", "report"):       # capitals are for the eye; shouted lines keep them
        s = " ".join(w.lower() if len(re.sub(r"\W", "", w)) > 1 and w.isupper() or w == "A" else w for w in s.split()); s = re.sub(r"\bi\b", "I", s); s = s[:1].upper()+s[1:]
    return s

def story_voice(d):
    """which voice speaks a story reel: the script may say "voice": "tempo" / "flat" / "old"; otherwise every script with the new moods gets the changing voice (engine3/moods.py) and the older ones stay as they were"""
    m = {a[0] for t in d["turns"] for a in t["ai"]}; return d.get("voice") or ("tempo" if m & {"hello", "list", "doubt", "panic", "freeze", "flip", "chill"} or any(t.get("mood") for t in d["turns"]) else "old")
def story(lines): return any(l[0] not in ("GUY", "BOT") for l in lines)
def calm_ai(lines):
    """the talking AI of a story reel -> one wav with all its lines"""
    import asyncio, edge_tts; D = CACHE/"tts"; D.mkdir(parents=True, exist_ok=True); F = []; todo = {}
    for _, m, w in lines:
        if not re.search("[a-z]{2}", w): w = re.sub(r"(^|[.!?:]\s+)(\w)", lambda q: q[1]+q[2].upper(), w.lower())      # capitals would be spelled out
        w = re.sub(r"\b(NOT|DO)\b", lambda q: q[0].lower(), w); f = D/f"calm_{hashlib.sha1((CALM+w).encode()).hexdigest()[:14]}.mp3"; F.append(f)
        if not (f.exists() and f.stat().st_size > 2500): todo[f] = w
    async def one(f, w, gate):                             # the service sometimes hangs or sends nothing: short limit, try again
        async with gate:
            for n in range(8):
                try: await asyncio.wait_for(edge_tts.Communicate(w, CALM, rate="+14%").save(str(f)), 12)
                except Exception: await asyncio.sleep(.6*(n+1))
                if f.exists() and f.stat().st_size > 2500: return
                f.unlink(missing_ok=True)
        raise RuntimeError(f"no calm voice for: {w}")
    async def every(): gate = asyncio.Semaphore(4); await asyncio.gather(*[one(f, w, gate) for f, w in todo.items()])
    if todo: asyncio.run(every())
    p = D/f"calm_{hashlib.sha1(' '.join(f.name for f in F).encode()).hexdigest()[:16]}.wav"
    if not p.exists():
        Y = []
        for f in F:
            x = load(f); q = np.where(np.abs(x) > .012)[0]; Y += [x[max(0, q[0]-1400):q[-1]+2400][::2], np.zeros(int(.32*SR/2))]
        with wave.open(str(p), "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR//2); w.writeframes((np.concatenate(Y)*32767).clip(-32767, 32767).astype("<i2").tobytes())
        p.with_suffix(".txt").write_text("calm "+CALM+"\n"+"\n".join("|".join(l) for l in lines), encoding="utf-8")
    return p
def request_all(lines, take=0):
    """max 2 speakers per request: (first speaker + BOT) together, every other speaker alone; the talking AI of a story reel comes from calm_ai()"""
    who = list(dict.fromkeys(l[0] for l in lines)); main = [w for w in who if w != "BOT"][:1]+["BOT"]; groups = [[i for i, l in enumerate(lines) if l[0] in main]]+[[i for i, l in enumerate(lines) if l[0] == w] for w in who if w not in main]
    if story(lines) and not (CACHE/"tts"/f"{ident([lines[i] for i in groups[0]], take)}.wav").exists(): groups[0] = [i for i in groups[0] if lines[i][0] != "BOT" or lines[i][1] == "party"]
    return [(g, good([lines[i] for i in g], take)) for g in groups if g]
def ident(lines, take):
    return hashlib.sha1(json.dumps([[(s, STYLE[m], w) for s, m, w in lines], {k: VOICES[k] for k in sorted(two(lines))}, take], sort_keys=True).encode()).hexdigest()[:16]
LEFT = [10**6]          # how many Gemini requests this run may still send (voice_batch.py --max N)
class Spent(RuntimeError): pass
def post(path, b):
    if LEFT[0] < 1: raise Spent("no voice: the agreed number of Gemini requests is used up")
    LEFT[0] -= 1; return json.load(urllib.request.urlopen(urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/"+path, json.dumps(b).encode(), {"x-goog-api-key": key(), "Content-Type": "application/json"}), timeout=280))
def call(kind, model, lines):
    """one request -> wav bytes (24 kHz mono)"""
    if kind == "inter":
        turns = [{"type": "text", "text": w, "annotations": [{"type": "speech_metadata", "speaker": s, "style": STYLE[m]}]} for s, m, w in lines]; url = "interactions"
        b = {"model": model, "input": [{"type": "user_input", "content": turns}], "response_format": {"type": "audio"}, "generation_config": {"speech_config": {"speakers": [{"speaker": s, "voice": VOICES[s]} for s in two(lines)]}}}
    else:
        a, c = two(lines); url = f"models/{model}:generateContent"
        t = f"Read this dialogue between {a} and {c} exactly as written, every single line, in order. Follow the acting notes in brackets, never read them aloud.\n"+"\n".join(f"{s}: [{STYLE[m]}] {w}" for s, m, w in lines)
        b = {"contents": [{"parts": [{"text": t}]}], "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"multiSpeakerVoiceConfig": {"speakerVoiceConfigs": [{"speaker": s, "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": VOICES[s].capitalize()}}} for s in (a, c)]}}}}
    r = post(url, b)
    if kind == "inter": return next(base64.b64decode(c["data"]) for st in r.get("steps", []) for c in st.get("content", []) if c.get("type") == "audio")
    d = base64.b64decode(r["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]); q = io.BytesIO()
    with wave.open(q, "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(d)
    return q.getvalue()
def solo(model, lines, take=0):
    """one request per speaker (nobody can be swapped), then the lines are put back in order -> wav bytes"""
    parts = [None]*len(lines)
    for s in dict.fromkeys(l[0] for l in lines):
        ix = [i for i, l in enumerate(lines) if l[0] == s]; mine = [lines[i] for i in ix]; p = CACHE/"tts"/f"solo_{s.lower()}_{hashlib.sha1(json.dumps([[STYLE[m], w] for _, m, w in mine]+[model, take]).encode()).hexdigest()[:14]}.wav"
        if not p.exists():
            t = "Voice actor script. Say every line exactly as written, in order, with a short pause after each line. The notes in brackets say how to act, never read them aloud.\n"+"\n".join(f"[{STYLE[m]}] {w}" for _, m, w in mine)
            b = {"contents": [{"parts": [{"text": t}]}], "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": VOICES[s].capitalize()}}}}}
            r = post(f"models/{model}:generateContent", b)
            with wave.open(str(p), "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(base64.b64decode(r["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]))
        x = load(p); cuts, lost = borders(mine, hear(p), x)
        if lost: raise Lost(p, [mine[i] for i in lost])
        for i, a, b in zip(ix, cuts, cuts[1:]): parts[i] = x[int(a*SR):int(b*SR)][::2]
    y = np.concatenate([np.concatenate([x, np.zeros(int(.2*SR/2))]) for x in parts]); q = io.BytesIO()
    with wave.open(q, "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR//2); w.writeframes((y*32767).clip(-32767, 32767).astype("<i2").tobytes())
    return q.getvalue()
def request(lines, take=0):
    """lines [(speaker, mood, words)] -> path of the raw wav"""
    p = CACHE/"tts"/f"{ident(lines, take)}.wav"; p.parent.mkdir(parents=True, exist_ok=True); err = []
    if p.exists(): return p
    for model, kind in MODELS:
        for n in range(3):
            try:
                p.write_bytes(solo(model, lines, take) if kind == "solo" else call(kind, model, lines)); p.with_suffix(".txt").write_text(model+"\n"+"\n".join(f"{s}|{m}|{w}" for s, m, w in lines), encoding="utf-8"); return p
            except urllib.error.HTTPError as e:
                msg = e.read()[:500].decode(errors="replace"); err.append(f"{model}: HTTP {e.code} {msg[:160]}"); w = re.search(r"retry in (\d+)(?:\.\d+)?s", msg)
                if e.code == 429 and w and int(w[1]) < 90 and "per day" not in msg: time.sleep(int(w[1])+2); continue
                if e.code < 500: break
            except Spent as e: raise Spent(f"{e} ("+" | ".join(err)+")")
            except Lost as e: err.append(f"{model}: {len(e.args[1])} lines missing"); e.args[0].unlink(missing_ok=True)      # speak that speaker again
            except Exception as e: err.append(f"{model}: {type(e).__name__} {str(e)[:120]}")
            time.sleep(4)
    raise RuntimeError("no voice: "+" | ".join(err))
def spoken_by(p):
    """which voice model spoke this wav (follows "part of ...")"""
    for _ in range(4):
        f = Path(p).with_suffix(".txt"); h = f.read_text(encoding="utf-8").splitlines()[0] if f.exists() else ""
        if not h.startswith("part of "): return h
        q = f.with_name(h[8:].strip())
        if q == Path(p): return ""
        p = q
    return ""
def right_voices(lines, p):
    """does every speaker talk with his own voice? (the voice model sometimes swaps them) -> (bool, [raw median pitch of every line]); cached next to the wav"""
    j = Path(str(p)+".who.json")
    if not j.exists():
        import parselmouth
        x = load(p); cuts, _ = borders(lines, hear(p), x); f = []
        for a, b in zip(cuts, cuts[1:]):
            s = x[int(a*SR):int(b*SR)]; q = parselmouth.Sound(s, SR).to_pitch_ac(time_step=.01, pitch_floor=70, pitch_ceiling=700).selected_array["frequency"] if len(s) > SR*.12 else np.zeros(1); q = q[q > 0]; f.append(round(float(np.median(q)), 1) if len(q) > 5 else 0)
        j.write_text(json.dumps(f))
    f = json.loads(j.read_text()); lo = [v for v, l in zip(f, lines) if l[0] in ("GUY", "GARY") and v]; hi = [v for v, l in zip(f, lines) if l[0] == "BOT" and l[1] != "wait" and v]
    if not lo or not hi or dict(MODELS).get(spoken_by(p)) == "solo": return True, f      # one request per speaker: nobody can be swapped
    m = np.median(lo); return bool(m < 190 and np.median(hi) > 1.55*m and max(lo) < 2.6*m), f
def good(lines, take=0, tries=3):
    """path of the first take in which nobody lost a line and nobody speaks with the other one's voice"""
    err = []
    for k in range(take, take+tries):
        p = request(lines, k)
        if borders(lines, hear(p), load(p))[1]: err.append(f"take {k}: lines missing"); continue
        ok, f = right_voices(lines, p)
        if ok: return p
        err.append(f"take {k}: voices swapped {[int(v) for v in f]}")
    raise RuntimeError("no usable take: "+" | ".join(err))
def batch(sets, take=0, tries=3):
    """several reels in ONE request (the free allowance counts requests): voices each set of lines and stores it under its own cache name; sets with lost lines or swapped voices go into the next request"""
    out = []
    for k in range(take, take+tries):
        have = lambda l, n: (CACHE/"tts"/f"{ident(l, n)}.wav").exists(); fine = lambda l, n: not borders(l, hear(CACHE/"tts"/f"{ident(l, n)}.wav"), load(CACHE/"tts"/f"{ident(l, n)}.wav"))[1] and right_voices(l, CACHE/"tts"/f"{ident(l, n)}.wav")[0]
        sets = [l for l in sets if not any(have(l, n) and fine(l, n) for n in range(take, take+tries))]; todo = [l for l in sets if not have(l, k)]
        if not todo: continue
        flat = [x for l in todo for x in l]; big = request(flat, k); W = hear(big); x = load(big); cuts, _ = borders(flat, W, x); n = 0
        for l in todo:
            a, b = cuts[n], cuts[n+len(l)]; n += len(l); p = CACHE/"tts"/f"{ident(l, k)}.wav"
            if p == big: out.append(p); continue
            y = (x[int(a*SR):int(b*SR)][::2]*32767).clip(-32767, 32767).astype(np.int16)
            with wave.open(str(p), "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR//2); w.writeframes(y.tobytes())
            Path(str(p)+".words.json").write_text(json.dumps([(q[0]-a, q[1]-a, q[2]) for q in W if q[0] >= a-.05 and q[0] < b-.02])); p.with_suffix(".txt").write_text("part of "+big.name+"\n"+"\n".join("|".join(z) for z in l), encoding="utf-8"); out.append(p)
    return out

def load(p, af="anull"):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-af", af, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).astype(float)

def syllables(s):
    n = 0
    for t in re.findall(r"[a-z']+|\d+", s.lower()):
        n += {1: 1, 2: 3, 3: 4, 4: 5}.get(len(t), 3) if t.isdigit() else max(1, len(re.findall(r"[aeiouy]+", re.sub(r"(?<=[^aeiouyl])e$|(?<=[^td])ed$", "", t))))
    return n
def tighten(x, longest):
    """cut silences inside a line -> (samples, function old time -> new time)"""
    h = 240; e = np.sqrt(np.convolve(x**2, np.ones(720)/720, "same")[::h])+1e-9; q = 20*np.log10(e/np.percentile(e, 95)) < -30; keep = np.ones(len(x), bool); i = 0
    while i < len(q):
        if q[i]:
            j = i
            while j < len(q) and q[j]: j += 1
            if i > 0 and j < len(q) and (j-i)*h/SR > longest: c = int(longest*SR/2); keep[i*h+c:j*h-c] = False
            i = j
        else: i += 1
    m = np.cumsum(keep); edges = np.where(np.diff(keep.astype(int)) == 1)[0]+1; y = x[keep].copy()
    for k in edges:                                      # soft joints
        a = m[k]-1; n = min(144, a, len(y)-a)
        if n > 8: y[a-n:a] *= np.linspace(1, .0, n); y[a:a+n] *= np.linspace(0, 1, n)
    return y, lambda t: float(m[min(len(m)-1, max(0, int(t*SR)))])/SR
def prosody(x, tempo, mood, down=-4.5, calm=False):
    """Praat overlap-add: faster without chopped syllables, pitch and melody of the reference, timbre untouched"""
    import parselmouth; from parselmouth.praat import call
    low = calm or mood.startswith("guy"); man = call(parselmouth.Sound(x, SR), "To Manipulation", .008, 65 if low else 110, 380 if low else 700); pt = call(man, "Extract pitch tier")
    n = call(pt, "Get number of points"); f = np.array([call(pt, "Get value at index", i+1) for i in range(n)])
    if n < 12: return None
    if calm or mood in PITCH:
        want, wide = TALK[mood] if calm else PITCH[mood]; med = np.median(f); have = 12*np.log2(np.percentile(f, 90)/np.percentile(f, 10)); st = np.clip(12*np.log2(want/med), down, 6.5); k = float(np.clip(wide/max(have, 1), .75, 1.7))
        call(pt, "Formula", f"min ({330 if low else 560}, max ({82 if low else 130}, {med*2**(st/12):.3f} * (self / {med:.3f}) ^ {k:.3f}))"); call([pt, man], "Replace pitch tier")
    d = call("Create DurationTier", "d", 0, len(x)/SR); call(d, "Add point", 0, 1/tempo); call([d, man], "Replace duration tier"); return np.asarray(call(man, "Get resynthesis (overlap-add)").values[0], float)
def norm(w): return re.sub(r"[^a-z0-9']", "", w.lower())

ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(); TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
def number(n):
    if n < 20: return [ONES[n]]
    if n < 100: return [TENS[n//10]]+([ONES[n%10]] if n%10 else [])
    if n < 1000: return [ONES[n//100], "hundred"]+(["and"]+number(n%100) if n%100 else [])
    if 1100 <= n < 2100 and n%1000 >= 10: return number(n//100)+(number(n%100) if n%100 else ["hundred"])
    return number(n//1000)+["thousand"]+(number(n%1000) if n%1000 else [])
def digits(W):
    """whisper writes 130, the script says one hundred and thirty -> the same words, times spread evenly"""
    out = []
    for a, b, w in W:
        k = norm(w).replace("'", "")
        if not k.isdigit() or len(k) > 5: out.append((a, b, w)); continue
        z = number(int(k)); out += [(a+(b-a)*i/len(z), a+(b-a)*(i+1)/len(z), " "+x) for i, x in enumerate(z)]
    return out
def hear(p):
    j = Path(str(p)+".words.json")
    if not j.exists():
        from faster_whisper import WhisperModel
        s, _ = WhisperModel("small.en", device="cpu", compute_type="int8", cpu_threads=4).transcribe(str(p), word_timestamps=True, language="en", beam_size=3)
        j.write_text(json.dumps([(w.start, w.end, w.word) for x in s for w in x.words]))
    return digits(json.loads(j.read_text()))

def speak(lines, take=0):
    """all lines in order, whatever the number of speakers"""
    out, ok, n, ps = [None]*len(lines), 0, 0, []
    for g, p in request_all(lines, take):
        v, k = cut_lines([lines[i] for i in g], p); ok += k*len(g); n += len(g); ps.append(p.name)
        for i, x in zip(g, v): out[i] = x
    if story(lines):
        g = [i for i, l in enumerate(lines) if l[0] == "BOT" and l[1] != "party"]; p = calm_ai([lines[i] for i in g]); v, k = cut_lines([lines[i] for i in g], p); ok += k*len(g); n += len(g); ps.append(p.name)
        for i, x in zip(g, v): out[i] = x
    return out, ok/n, " ".join(ps)
def norm_words(s): return [w for w in s.split() if norm(w)]
def borders(lines, W, x):
    """-> ([time where every line starts + the end], [lines the model skipped])"""
    A, hit, db, hop = align(lines, W, x); spans, lost = [], []
    for i in range(len(lines)):
        ks = [k for k, a in enumerate(A) if a[0] == i]; h = [hit[k] for k in ks if k in hit]
        if len(h) < .34*len(ks) and len(ks) > 2: lost.append(i)
        spans.append([W[min(h)][0], W[max(h)][1]] if h else None)
    def between(i):                                      # words whisper heard in the hole where line i should be (it may only have misheard them)
        lo = next((q[1] for q in reversed(spans[:i]) if q), 0); hi = next((q[0] for q in spans[i+1:] if q), 1e9); return sum(1 for w in W if w[0] >= lo-.05 and w[1] <= hi+.05)
    lost = [i for i in lost if between(i) < .6*len(norm_words(lines[i][2])) or (i-1 in lost or i+1 in lost)]
    for i, s in enumerate(spans):                        # a line whisper did not catch lies between its neighbours
        if s is None: spans[i] = [spans[i-1][1]+.1 if i and spans[i-1] else 0, next((q[0] for q in spans[i+1:] if q), len(x)/SR)-.1]
    cuts = [0]
    for a, b in zip(spans, spans[1:]):                    # quietest point between two lines
        lo = max(int((a[1]-.12)*SR/hop), int((cuts[-1]+.12)*SR/hop)); hi = max(lo+3, int((b[0]+.12)*SR/hop)); lo = min(lo, len(db)-4); cuts.append((lo+int(np.argmin(db[lo:hi])))*hop/SR)
    return cuts+[len(x)/SR], lost
def align(lines, W, x):
    A = [(i, norm(w)) for i, (_, _, t) in enumerate(lines) for w in t.split() if norm(w)]; hit = {}
    for a, b, n in difflib.SequenceMatcher(None, [a[1] for a in A], [norm(w[2]) for w in W], autojunk=False).get_matching_blocks():
        for k in range(n): hit[a+k] = b+k
    hop = 480; e = np.sqrt(np.convolve(x**2, np.ones(1440)/1440, "same")[::hop])+1e-9; return A, hit, 20*np.log10(e/np.percentile(e, 95)), hop
def cut_lines(lines, p):
    """-> [{x: samples (48 kHz mono), dur, words: [t of every spoken word], mood}] in the order of `lines`, and the share of words heard correctly"""
    W = hear(p); x = load(p); A, hit, db, hop = align(lines, W, x); cuts, lost = borders(lines, W, x); out = []; calm = spoken_by(p).startswith("calm ")
    if lost: raise Lost(p, [lines[i] for i in lost])
    for i, (sp, mood, text) in enumerate(lines):
        a, b = cuts[i], cuts[i+1]; q = np.where(db[int(a*SR/hop):int(b*SR/hop)+1] > -34)[0]
        if len(q): b = min(b, a+(q[-1]*hop)/SR+.07); a = max(a, a+(q[0]*hop)/SR-.03)
        cut, new = tighten(x[int(a*SR):int(b*SR)], GAP.get("party0" if mood == "party" and (i == 0 or lines[i-1][1] != "party") else mood, .09)); rate, st, lev = SHAPE["party0" if mood == "party" and (i == 0 or lines[i-1][1] != "party") else mood]; f = 2**(st/12)
        slow = .82 if re.match(r"(?i)u+h*m|\.\.", text) else 1; raw_rate = syllables(text)/(len(cut)/SR); sp_ = min(1.7 if sp == "BOT" else 1.5, max(.96, rate*slow/raw_rate)) if not re.search(r"(?i)(\w)\1\1", text) else 1.0      # a stretched OOOOH stays long
        roar = mood == "party" and any(l[0] not in ("GUY", "BOT") for l in lines)      # the story reel ends with a deep roaring announcer (260-330 Hz in the reference), not with a squeak
        body = .9 if roar else 1.0      # a bigger throat: pitch and resonances 1.8 semitones lower
        pro = prosody(cut, sp_, mood, -6, True) if calm else prosody(cut, sp_/body, "roar" if roar else mood, -7 if roar else -4.5) if roar or mood in PITCH or (sp == "BOT" and sp_ > 1.12) else None; eq = EQ["CALM" if calm else "GUY" if mood.startswith("guy") else sp]
        if roar and pro is not None: eq = f"asetrate={int(SR*body)},aresample={SR},"+eq+",equalizer=f=250:t=q:w=1:g=2,equalizer=f=1250:t=q:w=.8:g=6"
        if pro is not None: cut = pro
        seg = subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", "-af",
            ("" if pro is not None else f"asetrate={int(SR*f)},aresample={SR},atempo={sp_/f:.4f},")+eq,
            "-f", "f32le", "-"], input=cut.astype(np.float32).tobytes(), capture_output=True, check=True).stdout
        y = np.frombuffer(seg, np.float32).astype(float); g = np.sqrt(np.mean(y[np.abs(y) > np.abs(y).max()*.05]**2)); y = y*10**(lev/20)/g; y = np.tanh(y*3.2)*.42 if mood == "scream" and not calm else np.tanh(y*(2.3 if roar else 1.7))/1.55 if mood == "party" else np.tanh(y)
        n = int(.008*SR); y[:n] *= np.linspace(0, 1, n); y[-n:] *= np.linspace(1, 0, n)
        ks = [k for k, a_ in enumerate(A) if a_[0] == i]; ts = [new(W[hit[k]][0]-a)/sp_ if k in hit else None for k in ks]
        if ts and ts[0] is None: ts[0] = 0.0
        for k in range(len(ts)):
            if ts[k] is None: nx = next((j for j in range(k+1, len(ts)) if ts[j] is not None), None); z = ts[nx] if nx else len(y)/SR; ts[k] = ts[k-1]+(z-ts[k-1])/((nx or len(ts))-k+1)
        out.append({"x": y, "dur": len(y)/SR, "words": [max(0, t) for t in ts], "mood": mood, "who": sp, "rate": (round(raw_rate, 1), round(sp_, 2), round(syllables(text)/(len(y)/SR), 1)), "text": text})
    return out, len(hit)/max(1, len(A))
