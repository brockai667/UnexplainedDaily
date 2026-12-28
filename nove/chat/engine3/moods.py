"""Voices with moods for STORY chat reels: every mood has its own tempo, pitch, loudness AND a curve of them inside the line.
Free, no key, no GPU, no speech recognition: edge-tts (voice + word times) -> Praat (tempo and pitch curves) -> numpy/ffmpeg (effort, breath, colour). Runs on plain Linux.
    V, ok, src = moods.perform([("GUY", "bored", "there is a bear in my kitchen"), ("BOT", "hello", "Hi! A bear?"), ...])
    v = moods.say("BOT", "panic", "GET OUT of the kitchen!")        -> {"x": 48 kHz mono, "dur": s, "words": [start of every word], "mood", "who", "rate", "text"}
    moods.table(V) / moods.check(V)                                  -> measured table / list of problems
The better human voice (Gemini Algenib) and the roaring ending (Puck) are used when voice_batch.py has put them into the store before; otherwise edge-tts speaks them too."""
import asyncio, hashlib, json, os, re, subprocess, threading, wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
from . import tts
SR = tts.SR; D = tts.CACHE/"tts"; WORK = threading.BoundedSemaphore(3)          # never more than 3 lines are shaped at once, however many reels run
# voice, its natural median pitch (Hz), natural tempo (syllables a second without pauses)
EDGE = {"BOT": ("en-US-AvaMultilingualNeural", 184, 4.9), "GUY": ("en-US-AndrewNeural", 103, 5.8), "GARY": ("en-US-SteffanNeural", 125, 5.0), "LINDA": ("en-US-MichelleNeural", 190, 4.8)}
# sps = syllables a second (curve from the start to the end of the line), hz = median pitch, st = pitch curve (semitones), wide = melody (semitones, 10th-90th percentile), db = level of the voiced part, vol = loudness curve (dB),
# eff = vocal effort (-1 soft .. 1 shouting: spectral tilt), air = share of whisper, gap = longest silence inside, word = silence put between words, size = mouth (above 1 = smile, smaller), keep = how much of the natural falling melody stays, even = how much of the natural hurrying and dragging is evened out (more than .5 sounds like a robot)
def M(sps, hz, st, wide, db, eff=(0,), gap=.10, word=0, size=1.0, air=(0,), vol=(0,), keep=1.0, drive=0, even=.2): return dict(sps=sps, hz=hz, st=st, wide=wide, db=db, eff=eff, gap=gap, word=word, size=size, air=air, vol=vol, keep=keep, drive=drive, even=even)
MOOD = {
 "hello":  M((4.7, 5.4, 4.8), 218, (0, .5, 0), 12, -14.4, (.2,), .12, size=1.04, keep=.9),
 "calm":   M((4.4, 4.9, 4.4), 204, (0,), 10, -15.2, (0,), .13, size=1.02),
 "list":   M((5.8, 5.9, 6.0), 212, (.3, 0, -.6), 8, -14.8, (.2,), .05),
 "doubt":  M((3.7, 3.3, 3.0), 166, (-.8, -1, 1.8), 8, -16.4, (-.35,), .16, .075, .985, keep=.6),
 "worry":  M((5.0, 5.9, 6.8), 240, (-.5, .2, 1), 11, -14.0, (.35, .5), .06, keep=.7, even=.35),
 "panic":  M((5.3, 7.4, 9.8), 288, (-2.5, 0, 3.2), 11, -13.0, (.6, .9), .03, size=1.02, vol=(-1, 0, 1), keep=.5, drive=1.1, even=.5),
 "scream": M((6.0, 5.4, 4.4), 360, (-.5, .5, 1), 10, -12.2, (1,), .04, size=1.03, keep=.6, drive=2),
 "freeze": M((3.4, 3.0, 2.7), 144, (.5, 0, -1), 5, -18.6, (-.9,), .22, .045, .98, (.35,)),
 "flip":   M((1.8, 3.7, 6.0, 6.8), 222, (-5, -1.2, 2, 3), 11, -13.8, (-.9, -.2, .4, .6), .34, size=1.02, air=(.25, 0, 0, 0), vol=(-5.5, -2, 0, .8), keep=.6),
 "chill":  M((3.9, 3.4, 2.9), 186, (.8, .4, -1.2), 12, -15.6, (-.2,), .22),
 "party0": M((3.4, 2.4), 264, (-3, 1.5, 0), 10, -12.2, (.9,), .06, size=.97, keep=.3, drive=1.8),
 "party":  M((6.0, 6.5, 5.4), 288, (0, .4, 1), 12, -12.2, (.8,), .06, size=.97, keep=.7, drive=1.7),
 "report": M((5.4, 5.4, 5.4), 184, (0,), 4, -15.6, (-.1,), .12, keep=.6),
 # the human: dry, a little tired. "detail" = the good detail that turns the story, said as if it were nothing (used by itself for the last message)
 "bored":    M((4.3, 4.0, 3.6), 122, (.6, 0, -1.2), 6, -14.8, (-.15,), .15),
 "proud":    M((4.6, 4.2, 3.6), 138, (0, .5, 1), 10, -14.2, (.15,), .16, size=1.02, keep=.6),
 "whisper":  M((4.4, 4.2, 3.8), 118, (0,), 5, -19.0, (-.7,), .16, air=(.92,)),
 "hurry":    M((5.5, 6.1, 6.6), 148, (-.8, 0, 1), 8, -13.6, (.3,), .035, keep=.5),
 "relieved": M((3.2, 3.6, 3.0), 116, (2.5, 0, -2.5), 8, -15.6, (-.45,), .26, air=(.28, .08, .15)),
 "detail":   M((3.4, 3.1, 2.8), 142, (0, 0, -.8), 7, -14.8, (0,), .24, .07)}
OLD = {"alarm": "panic", "guy": "bored", "guy_smug": "proud", "gary": "bored", "linda": "report", "hype": "hello", "help": "calm", "sus": "doubt", "wait": "freeze", "clue": "worry"}      # moods of the older reels
FLAT = {"hello": "calm", "list": "calm", "doubt": "worry", "panic": "alarm", "freeze": "worry", "flip": "calm", "chill": "calm"}      # the old low and calm voice, for comparison
ROW = {"list": ((1, 1.12, .96, 1.1), (0, 1.5, -1, .8)), "panic": ((.92, 1.12, .94, 1.14), (0, 2.2, 1.1, 3)), "worry": ((1, 1.14, 1, 1.14), (0, 1, .5, 1.5)), "hello": ((1, .86, 1.04, .9), (0, -1.5, 1, -1)), "calm": ((1, 1.14, .97), (0, 1, -1)), "doubt": ((1, .86, .98), (0, -1.2, .5)),
       "freeze": ((1, .86, 1), (0, -1, -.5)), "report": ((1, 1.14, .98, 1.15), (0, -.6, .6, 0)), "party": ((1, 1.1, .95), (0, 1.2, .5)), "chill": ((1, 1.15, .95), (0, 1.2, -.8)), "scream": ((1, .9), (0, 1.5))}      # several lines of the same mood in a row: tempo x, semitones +
SMALL = set("a an the of to in on at is it's its i my your his her he she and or do does you we they this that there was be are am i'm not".split())
ACRONYM = set("AI TV USB DNA ID GPS CEO HR UFO VIP DJ PIN ATM SUV PDF OK FAQ USA UK EU DIY CCTV".split())
EQ = {"BOT": tts.EQ["CALM"], "LINDA": tts.EQ["LINDA"],
      "edge": "highpass=f=105,equalizer=f=190:t=q:w=.9:g=-3,equalizer=f=900:t=q:w=.8:g=2.5,highshelf=f=5200:g=-5,acompressor=threshold=-21dB:ratio=2.5:attack=6:release=90:makeup=2",      # a man with a phone in his kitchen, not a studio
      "gemini": tts.EQ["GUY"]}
def sha(*a): return hashlib.sha1(json.dumps(a).encode()).hexdigest()[:16]
def curve(c, u): return np.interp(u, np.linspace(0, 1, len(c)), c) if len(c) > 1 else np.full(np.shape(u), float(c[0]))
def mean(c): u = np.linspace(0, 1, 41); return 1/float(np.mean(1/curve(c, u)))
def tokens(s): return [w for w in s.split() if tts.norm(w)]

# ---------- text ----------
def excited(text, mood):
    """the exclamation mark makes the voice itself act; the picture still shows the written text"""
    return re.sub(r"\.(?=\s|$)", "!", text) if mood in ("hello", "worry", "panic", "scream", "party", "party0") and "..." not in text else text
def prepare(text):
    """-> (text for the voice, [loud word?], [how many times longer]) per spoken word; CAPITALS become an accent, OOOH a long vowel"""
    W = text.split(); core = [re.sub(r"[^A-Za-z']", "", w) for w in W]; big = [len(c) > 1 and c.isupper() and c not in ACRONYM for c in core]; every = sum(big) >= .7*max(1, sum(len(c) > 1 for c in core)); out, loud, long = [], [], []; start = True
    for w, c, b in zip(W, core, big):
        m = max((len(q.group()) for q in re.finditer(r"([A-Za-z])\1{2,}", w)), default=0); extra = sum(len(q.group())-1 for q in re.finditer(r"([A-Za-z])\1{2,}", w))
        if m: w = re.sub(r"([A-Za-z])\1{2,}", r"\1", w)
        if b: w = w.lower(); w = re.sub(r"\bi\b", "I", w)
        if c == "A": w = w.lower()
        if start and w[:1].isalpha(): w = w[0].upper()+w[1:]
        start = bool(re.search(r"[.!?…:]\W*$", w)); out.append(w)
        if tts.norm(w): loud.append(bool(b and not every)); long.append(1+min(2.4, .4*extra) if m else 1.0)
    return " ".join(out), loud, long

# ---------- edge-tts ----------
def fetch(jobs):
    """[(voice, rate %, pitch Hz, text)] -> mp3 + word times in the cache; 5 at once (10 are refused), a silent or hanging answer is asked again"""
    import edge_tts; D.mkdir(parents=True, exist_ok=True); todo = {}
    for j in jobs:
        f = D/f"edge_{sha(*j)}.mp3"
        if not (f.exists() and f.with_suffix(".json").exists()): todo[f] = j
    async def one(f, j, gate):
        voice, rate, pitch, text = j; err = ""
        async with gate:
            for n in range(20):
                try:
                    A, W = bytearray(), []
                    async def take():
                        async for c in edge_tts.Communicate(text, voice, rate=f"{rate:+d}%", pitch=f"{pitch:+d}Hz", boundary="WordBoundary").stream():
                            if c["type"] == "audio": A.extend(c["data"])
                            elif c["type"] == "WordBoundary": W.append((c["offset"]/1e7, (c["offset"]+c["duration"])/1e7, c["text"]))
                    await asyncio.wait_for(take(), 20)
                    if len(A) > 2500 and W: q = f.with_suffix(f".{os.getpid()}.part"); q.write_bytes(bytes(A)); f.with_suffix(".json").write_text(json.dumps(W), encoding="utf-8"); q.replace(f); return
                    err = "empty answer"
                except Exception as e: err = type(e).__name__
                await asyncio.sleep(min(6, .5*(n+1)))
        raise RuntimeError(f"edge-tts did not speak ({err}): {text}")
    async def every(): gate = asyncio.Semaphore(5); await asyncio.gather(*[one(f, j, gate) for f, j in todo.items()])
    if todo: asyncio.run(every())
def base(j):
    """-> (samples, [(start, end) of every spoken word])"""
    import parselmouth; f = D/f"edge_{sha(*j)}.mp3"; fetch([j]) if not f.exists() else None; x = parselmouth.Sound(str(f)).resample(SR, 30).values[0].astype(float); B = json.loads(f.with_suffix(".json").read_text(encoding="utf-8")); T = j[3].lower(); pos = 0; at = {}; own = []; k = -1; e = np.sqrt(np.convolve(x**2, np.ones(480)/480, "same")); lag = float(np.clip(np.argmax(e > e.max()*.03)/SR-B[0][0], 0, .11))      # the sound starts later than the word times say, by 0 to 110 ms (each voice differently)
    for w in re.finditer(r"\S+", j[3]):                  # which spoken word does every letter belong to
        k += bool(tts.norm(w.group())); own.append((w.start(), w.end(), k))
    for a, b, w in B:
        i = T.find(w.lower(), pos)
        if i < 0: continue
        pos = i+len(w); k = next((q[2] for q in own if q[0] <= i < q[1]), None)
        if k is not None: at[k] = (at[k][0] if k in at else a+lag, b+lag)
    return x, fill(at, len(tokens(j[3])), len(x)/SR)
def fill(at, n, end):
    """a word whose time is unknown lies evenly between its neighbours"""
    out = [at.get(k) for k in range(n)]
    for k in range(n):
        if out[k] is None:
            a = out[k-1][1] if k else 0.0; j = next((q for q in range(k+1, n) if at.get(q)), None); b = at[j][0] if j is not None else end; m = (j if j is not None else n)-k; out[k] = (a, a+max(.02, (b-a)/m))
    return out

def trim(x, B):
    """a word is as long as its voice: a heard time that runs over a silence is cut to its loudest part"""
    e = np.sqrt(np.convolve(x**2, np.ones(960)/960, "same")); on = e > e.max()*.05; out = []
    for p, r in B:
        a, b = int(max(0, p)*SR), int(r*SR); k = np.where(on[a:b])[0]
        if b-a < .25*SR or len(k) < 960: out.append((p, r)); continue
        q = max(np.split(k, np.where(np.diff(k) > .12*SR)[0]+1), key=lambda z: float((e[a+z]**2).sum())); out.append((max(p, (a+q[0])/SR-.02), min(r, (a+q[-1])/SR+.05)))
    return out
def odd(t, text):
    """heard times nobody can speak: three words in a row faster than 14 syllables a second"""
    s = [max(1, tts.syllables(w)) for w in tokens(prepare(text)[0])]; return len(s) == len(t) and any(sum(s[k:k+3]) > 14*max(.01, t[k+2][1]-t[k][0]) for k in range(len(t)-2))

# ---------- shaping ----------
def bend(x, u, factor, target, k, keep, lo, hi, accent):
    """Praat overlap-add. u(t) = place in the line 0..1, factor(t) = how many times longer, target(u) = wanted pitch in Hz, k = melody x -> (samples, old time -> new time)"""
    import parselmouth; from parselmouth.praat import call          # above hi*.62 the pitch rises only half as fast: an accent at the end of a shout must not squeak
    man = call(parselmouth.Sound(x, SR), "To Manipulation", .008, lo, hi); pt = call(man, "Extract pitch tier"); n = call(pt, "Get number of points"); T = len(x)/SR
    if n > 6:
        t = np.array([call(pt, "Get time from index", i+1) for i in range(n)]); st = 12*np.log2(np.array([call(pt, "Get value at index", i+1) for i in range(n)])); med = np.median(st); st = np.clip(st, med-9, med+10); uu = u(t)
        if len(t) > 12 and np.ptp(uu) > .3: p = np.polyfit(uu, st, 1); st = st-(1-keep)*p[0]*(uu-uu.mean())
        aim = target(uu); new = aim*2**(k(st-np.median(st))/12); w = factor(t); mid = lambda z: z[np.argsort(z)][np.searchsorted(np.cumsum(w[np.argsort(z)]), w.sum()/2)]; new = np.clip(new*np.clip(mid(aim)/mid(new), .8, 1.25)*2**(accent(t)/12), 62, 620); z = hi*.62; new = np.where(new > z, z*(new/z)**.5, new); q = call("Create PitchTier", "p", 0, T)
        for a, b in zip(t, new): call(q, "Add point", float(a), float(b))
        call([q, man], "Replace pitch tier")
    g = np.linspace(0, T, max(8, int(T/.02))); fac = factor(g); d = call("Create DurationTier", "d", 0, T)
    for a, b in zip(g, fac): call(d, "Add point", float(a), float(b))
    call([d, man], "Replace duration tier"); y = np.asarray(call(man, "Get resynthesis (overlap-add)").values[0], float); c = np.concatenate([[0], np.cumsum((fac[1:]+fac[:-1])/2*np.diff(g))]); c *= len(y)/SR/c[-1]; return y, lambda z: float(np.interp(z, g, c))
def throat(x, eff, air, seed=3):
    """effort (a loud voice is brighter, a soft one darker) and whisper (the same mouth over noise instead of a voice); eff and air = values along the line"""
    N, H = 1536, 384; w = np.sqrt(np.hanning(N+1)[:N]); P = np.concatenate([np.zeros(N), x, np.zeros(N)]); F = 1+(len(P)-N)//H; X = np.fft.rfft(np.stack([P[i*H:i*H+N]*w for i in range(F)]), axis=1); f = np.fft.rfftfreq(N, 1/SR); u = np.clip((np.arange(F)*H-N/2)/max(1, len(x)), 0, 1); e = np.interp(u, np.linspace(0, 1, len(eff)), eff)[:, None]; a = np.interp(u, np.linspace(0, 1, len(air)), air)[:, None]
    lf = np.log2(np.maximum(f, 40)); up = np.interp(lf, np.log2([40, 200, 500, 1200, 2600, 4500, 8000, 20000]), [-5, -4, -1.5, 2, 5, 3, 0, -2]); down = np.interp(lf, np.log2([40, 200, 700, 1800, 4000, 9000, 20000]), [0, 1, 0, -3, -6, -8, -9]); Y = X*10**((np.maximum(e, 0)*up+np.maximum(-e, 0)*down)/20)
    if np.max(a) > .01:
        L = np.log(np.abs(X)+1e-7); c = np.fft.irfft(L, axis=1); q = int(.0019*SR); c[:, q:-q] = 0; env = np.exp(np.fft.rfft(c, axis=1).real); tilt = 10**(np.interp(lf, np.log2([40, 300, 700, 1500, 4000, 8000, 20000]), [-26, -16, -7, 0, 2, 0, -4])/20)
        Z = env*tilt*np.exp(2j*np.pi*np.random.default_rng(seed).random(X.shape)); r = lambda q: np.sqrt((np.abs(q)**2).sum(1, keepdims=True)+1e-9); Y = Y*np.sqrt(1-a)+Z*np.minimum(1, .75*np.sqrt((r(X)**2).mean())/np.sqrt((r(Z)**2).mean()))*np.sqrt(a)
    y = np.fft.irfft(Y, N, axis=1)*w; o = np.zeros(len(P)); s = np.zeros(len(P))
    for i in range(F): o[i*H:i*H+N] += y[i]; s[i*H:i*H+N] += w*w
    return (o/np.maximum(s, 1e-3))[N:N+len(x)]
def level(y): k = np.abs(y); return 20*np.log10(np.sqrt(np.mean(y[k > k.max()*.05]**2))+1e-9)
def ff(y, af): return np.frombuffer(subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", "-af", af, "-f", "f32le", "-"], input=y.astype(np.float32).tobytes(), capture_output=True, check=True).stdout, np.float32).astype(float)
def shape(x, W, text, mood, who="BOT", src="edge", tempo=1.0, st=0.0, part=(0, 1), hz=1.0):
    """raw line -> acted line. W = [(start, end)] of every spoken word in x, tempo and st = planned contrast, part = which piece of the mood's curve this line takes (a flip can run over two lines)"""
    m = MOOD[mood]; said, loud, long = prepare(text); tk = tokens(said); n = len(tk); syl = np.array([max(1, tts.syllables(w)) for w in tk], float); S = syl.sum()
    W = trim(x, W) if src == "gemini" else W
    # 1. cut to the voice (a soft h at the start and a soft s at the end stay), shorten silences
    e = np.sqrt(np.convolve(x**2, np.ones(480)/480, "same")); q = np.where(e > e.max()*.018)[0]; a, b = max(0, q[0]-int(.03*SR)), min(len(x), q[-1]+int(.045*SR)); y, new = tts.tighten(x[a:b], m["gap"]); B = [(new(max(0, p-a/SR)), new(max(0, r-a/SR))) for p, r in W]
    # 2. mouth size: played faster = smaller mouth, the pitch comes back below
    if abs(m["size"]-1) > .003: y = ff(y, f"asetrate={int(SR*m['size'])},aresample={SR}"); B = [(p/m["size"], r/m["size"]) for p, r in B]
    T = len(y)/SR; kt = [0.0]; ks = [0.0]
    for i, (p, r) in enumerate(B):                       # place in the line counted in syllables
        for t_, s_ in ((p, syl[:i].sum()), (r, syl[:i+1].sum())):
            if t_ > kt[-1]+.004: kt.append(t_); ks.append(max(ks[-1], s_/S))
    kt.append(max(T, kt[-1]+.01)); ks.append(1.0); u = lambda t: np.interp(t, kt, ks); U = lambda t: part[0]+(part[1]-part[0])*u(t)
    # 3. tempo: the curve of the mood, longer accented words, exact total length
    v = np.linspace(part[0], part[1], 41); goal = S/(tempo/np.mean(1/curve(m["sps"], v))); gaps = [m["word"] if m["word"] and i < n-1 and tts.norm(tk[i]) not in SMALL and not re.search(r"[.,!?…:]\W*$", tk[i]) else 0 for i in range(n)]
    grow = [(1.22 if l else 1)*g for l, g in zip(loud, long)]; grow[0] *= 1.45 if who != "BOT" and tts.norm(tk[0]) in SMALL else 1      # "he" and "it" at the start carry the story and are easily lost
    goal += sum((g-1)*s*np.mean(1/curve(m["sps"], v))*.8 for g, s in zip(grow, syl) if g > 1.01); spoken = max(.45*goal, goal-sum(gaps)); grow[-1] *= 1.25 if mood == "panic" and n > 2 else 1      # the last word of a panic must arrive, the rest pays for it
    w_ = np.arange(0, T+.005, .005); d_ = np.maximum(np.gradient(u(w_), .005)*T, .35); h_ = np.hanning(81); d_ = np.convolve(np.pad(d_, 40, "edge"), h_/h_.sum(), "valid"); even = np.clip(d_/d_.mean(), .6, 1.6)**m["even"]
    def factor(t):
        f = np.interp(t, w_, even)/curve(m["sps"], U(t))
        for (p, r), g in zip(B, grow): f = f*(1+(g-1)*((t >= p) & (t <= r)))
        return f
    g = np.linspace(0, T, 400); c = spoken/(np.mean(factor(g))*T); far = float(c*np.mean(factor(g))); cap = {"panic": 10.5, "list": 9.2}.get(mood, 8.2); fac = lambda t: np.maximum(np.clip(c*factor(t), .42, 3.6), np.interp(t, w_, d_)*S/T/cap)          # nobody understands more than about 8 syllables a second
    # 4. pitch: median and melody of the mood, its curve, accents
    def accent(t):
        r_ = np.zeros(len(t))
        for (p, r), l, g_ in zip(B, loud, long):
            i = (t >= p-.02) & (t <= r+.02); r_ += 2.8*(l > 0)*i
            if g_ > 1.2: z = np.clip((t-p)/max(.05, r-p), 0, 1); r_ += i*(3.5*np.sin(np.pi*z**.7)+.45*np.sin(2*np.pi*5.6*t*far))      # a cheer goes up and down and trembles a little
        return r_
    top = 380 if who not in ("BOT", "LINDA") else 640; low = 60 if who not in ("BOT", "LINDA") else 95; wide = [None]
    def melody(d): have = np.percentile(d, 90)-np.percentile(d, 10); return d*float(np.clip(m["wide"]/max(have, 1.0), .55, 1.45))
    y, mp = bend(y, u, fac, lambda uu: hz*m["hz"]*2**((curve(m["st"], part[0]+(part[1]-part[0])*uu)+st)/12), melody, m["keep"], low, top, accent); B = [(mp(p), mp(r)) for p, r in B]
    # 5. small silences between words
    if any(gaps):
        o, C, add, last = [], [], 0.0, 0
        for i in range(n):
            C.append((B[i][0]+add, B[i][1]+add))
            if gaps[i]:
                a_, b_ = int(max(B[i][0]+.04, B[i][1]-.05)*SR), int((B[i+1][0]+.04)*SR); z = y[a_:b_]
                if len(z) < 400: continue
                k = a_+int(np.argmin(np.convolve(np.abs(z), np.ones(240)/240, "same"))); h = min(300, k-last-1)
                if h < 60: continue
                p = y[last:k].copy(); p[-h:] *= np.linspace(1, 0, h); o += [p, np.zeros(int(gaps[i]*SR))]; y = y.copy(); y[k:k+200] *= np.linspace(0, 1, len(y[k:k+200])); last = k; add += gaps[i]
        y = np.concatenate(o+[y[last:]]); B = C
    # 6. effort, breath, colour, loudness curve
    z = np.linspace(0, 1, 25); tt = z*len(y)/SR; s_ = np.interp(tt, [p for p, _ in B]+[len(y)/SR], [part[0]+(part[1]-part[0])*syl[:i].sum()/S for i in range(n)]+[part[1]]); y = throat(y, curve(m["eff"], s_), curve(m["air"], s_)); y = ff(y, EQ.get(who, EQ["edge" if src == "edge" else "gemini"]))
    if m["drive"]: y = y/(np.percentile(np.abs(y), 99.7)+1e-9); y = np.tanh(y*m["drive"])
    gain = curve(m["vol"], s_)+m["db"]-level(y)
    for (p, r), l in zip(B, loud): gain = gain+2.2*l*((tt >= p-.03) & (tt <= r))
    y = np.tanh(y*10**(np.interp(np.arange(len(y))/SR, tt, gain)/20)); k = int(.006*SR); y[:k] *= np.linspace(0, 1, k); k = int(.012*SR); y[-k:] *= np.linspace(1, 0, k)
    return {"x": y, "dur": len(y)/SR, "words": [max(0.0, p) for p, _ in B], "ends": [r for _, r in B], "mood": mood, "who": who, "text": text, "src": src, "rate": (round(S/T, 1), round(1/far, 2), round(S/(len(y)/SR), 1)), "far": far}

# ---------- a whole story ----------
def known(mood, who="BOT"): return mood if mood in MOOD else OLD.get(mood, "calm" if who == "BOT" else "bored")
def plan(lines):
    """the same mood never comes twice in the same way, and neighbours never have the same tempo -> [(mood, tempo x, semitones +, part of the curve)]"""
    out = []; run = 0; prev = None
    for i, (who, mood, text) in enumerate(lines):
        mood = known(mood, who); run = run+1 if (who, mood) == prev else 0; prev = (who, mood); n = tts.syllables(prepare(text)[0]); t, s, part = 1.0, 0.0, (0, 1)
        if mood in ROW: a, b = ROW[mood]; t, s = a[run % len(a)], b[run % len(b)]
        if who != "BOT" and mood in ("bored", "proud", "detail"): t *= float(np.clip((len(tokens(text))/7)**.33, .8, 1.22))      # he pours a long message out in one breath and drops a short one slowly
        if mood in ("hello", "calm", "worry") and n <= 4: t *= .86          # two or three words need time to be understood
        if mood == "scream": t *= float(np.clip((n/7)**.3, .68, 1))          # a short shout is a long shout
        if mood == "party" and run == 0 and n <= 5: mood, t, s = "party0", 1.0, 0.0
        if mood == "flip":                               # one curve over all flip lines in a row
            g = [j for j in range(len(lines)) if known(lines[j][1], lines[j][0]) == "flip" and lines[j][0] == who and all(known(l[1], l[0]) == "flip" for l in lines[min(i, j):max(i, j)+1])]; k = [max(1, tts.syllables(prepare(lines[j][2])[0])) for j in g]; p = np.cumsum([0]+k)/sum(k); part = (float(p[g.index(i)]), float(p[g.index(i)+1]))
        out.append([mood, t, s, part])
    speed = lambda q: q[1]/float(np.mean(1/curve(MOOD[q[0]]["sps"], np.linspace(*q[3], 41))))
    for a, b in zip(out, out[1:]):
        r = speed(b)/speed(a)
        if abs(np.log(r)) < .115 and b[0] != "flip": k = 1.21 if a[0] == b[0] else 1.13; b[1] *= (k if r >= 1 else 1/k)/r
    return [tuple(q) for q in out]
def job(who, mood, tempo, st, part, text, fix=1.0):
    """which edge-tts request comes closest to the wanted line, so that Praat has little left to bend"""
    voice, own, speed = EDGE.get(who, EDGE["GUY"]); m = MOOD[mood]; v = np.linspace(*part, 41); said = prepare(text)[0]; W = tokens(said); n = sum(max(1, tts.syllables(w)) for w in W); goal = n*float(np.mean(1/curve(m["sps"], v)))/tempo; goal = max(.45*goal, goal-m["word"]*.6*(len(W)-1))
    have = (.14+1.13*n/speed+.115*len(re.findall(r"[.,!?:;\u2026]+(?=\s)", said)))          # how long the voice needs by itself (fitted on 52 lines)
    rate = int(round(np.clip(((have/goal*fix)**1.06-1)*100, -45, 90)/5)*5); hz = m["hz"]*2**((float(np.mean(curve(m["st"], v)))+st)/12)/m["size"]; hz = min(hz, own*1.62); return voice, rate, int(round(np.clip(hz-own, -.28*own, .62*own)/4)*4), excited(said, mood if who == "BOT" else "")
def side(f, *lists):
    """f over the lines, 3 at once"""
    def one(q):
        with WORK: return f(*q)
    with ThreadPoolExecutor(3) as ex: return list(ex.map(one, zip(*lists)))
def act(lines, P):
    """lines + their plan -> spoken by edge-tts; lines that came out at the wrong speed are asked for once more, all together"""
    J = [job(l[0], *p, l[2]) for l, p in zip(lines, P)]; fetch(J); go = lambda j, l, p: shape(*base(j), l[2], p[0], l[0], "edge", *p[1:]); V = side(go, J, lines, P)
    K = {i: job(lines[i][0], *P[i], lines[i][2], 1/v["far"]) for i, v in enumerate(V) if not .72 < v["far"] < 1.38}; K = {i: j for i, j in K.items() if j != J[i]}; fetch(list(K.values()))
    for i, v in zip(K, side(go, K.values(), [lines[i] for i in K], [P[i] for i in K])): V[i] = v
    return V
def say(who, mood, text, tempo=1.0, st=0.0, part=(0, 1)):
    """one line alone"""
    return act([(who, mood, text)], [(known(mood, who), tempo, st, part)])[0]
def perform(lines, voice="tempo", human="store"):
    """lines [(who, mood, text)] in order -> (list like tts.speak, share of words with a known time, where the voices come from). voice "flat" = the old low calm AI; human "edge" = never use the Gemini store"""
    P = plan(lines); V = [None]*len(lines); src = {}; G = {} if human == "edge" else stored(lines); todo = []
    for i, v in zip(G, side(lambda i: shape(*G[i], lines[i][2], P[i][0], lines[i][0], "gemini", *P[i][1:], GEMINI_HZ.get(lines[i][0], 1.0)), G)): V[i] = v; src[lines[i][0]] = "gemini"
    for i, (l, p) in enumerate(zip(lines, P)):
        if i in G: continue
        elif not (voice == "flat" and l[0] == "BOT" and p[0] not in ("party", "party0")): todo.append(i); src.setdefault(l[0], "edge")
    for i, v in zip(todo, act([lines[i] for i in todo], [P[i] for i in todo])): V[i] = v
    if voice == "flat":
        g = [i for i, v in enumerate(V) if v is None]; F = [("BOT", FLAT.get(lines[i][1], lines[i][1]), lines[i][2]) for i in g]; p = tts.calm_ai(F)
        for i, v in zip(g, tts.cut_lines(F, p)[0]): V[i] = {**v, "src": "flat"}
    return V, 1.0, voice+" "+" ".join(f"{a}={b}" for a, b in src.items())

# ---------- the store of Gemini lines (one file per line, filled by voice_batch.py) ----------
GEMINI_HZ = {"GUY": 1.2, "GARY": 1.2, "BOT": 1.0, "LINDA": 1.06}      # the Gemini man carries a higher pitch than the edge one (reference: 148 Hz)
def style(who, mood): return "party" if who == "BOT" else who.lower() if who in ("GARY", "LINDA") else known(mood, who)
def slot(who, mood, text): return D/f"line_{sha(tts.VOICES.get(who, 'algenib'), style(who, mood), text)}.wav"
def wanted(l): return l[0] != "BOT" or known(l[1]) in ("party", "party0")
def stored(lines):
    """{index: (samples, words)}; a speaker counts only when ALL his lines are there, so that nobody changes his voice in the middle"""
    out = {}
    for w in dict.fromkeys(l[0] for l in lines if wanted(l)):
        ix = [i for i, l in enumerate(lines) if l[0] == w and wanted(l)]
        if all(slot(*lines[i]).exists() for i in ix): out.update({i: (tts.load(slot(*lines[i])), [tuple(q) for q in json.loads(slot(*lines[i]).with_suffix(".json").read_text())]) for i in ix})
    return out
def whose(y):
    """pitch of a raw line weighted by loudness (creaky and whispered lines fool a plain median), 0 = too little voice to tell"""
    import parselmouth; f = parselmouth.Sound(y, SR).to_pitch_ac(time_step=.01, pitch_floor=60, pitch_ceiling=640) if len(y) > SR*.15 else None
    if f is None: return 0.0
    q = f.selected_array["frequency"]; h = int(.02*SR); e = np.array([np.mean(y[max(0, int(t*SR)-h):int(t*SR)+h]**2) for t in f.xs()]); v = e*(q > 0); i = np.argsort(q)
    return 0.0 if v.sum() < .12*e.sum() else float(np.interp(.5, np.cumsum(v[i])/v.sum(), q[i]))
def put(p, y): 
    with wave.open(str(p), "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR//2); w.writeframes((y[::2]*32767).clip(-32767, 32767).astype("<i2").tobytes())
SHORT = {"'s": "is", "'re": "are", "'m": "am", "'ll": "will", "'ve": "have", "n't": "not"}
def opened(W, lines):
    """the actor says "he's" where the text says "he is" -> two words again, so that every written word has its time"""
    pairs = {(tts.norm(a), tts.norm(b)) for l in lines for a, b in zip(l[2].split(), l[2].split()[1:])}; out = []
    for a, b, w in W:
        m = re.match(r"\W*(\w+?)(n't|'\w+)\W*$", w.strip().replace("\u2019", "'").lower()); p = m and (m[1], SHORT.get(m[2]))
        out += [(a, (a+b)/2, p[0]), ((a+b)/2, b, p[1])] if p in pairs else [(a, b, w)]
    return out
def spread(y, text):
    """word times without speech recognition: the longest silences are the ends of sentences, inside a sentence the words lie by syllables"""
    tk = tokens(prepare(text)[0]); s = np.array([max(1, tts.syllables(w)) for w in tk], float); e = np.sqrt(np.convolve(y**2, np.ones(960)/960, "same")); k = np.where(e > e.max()*.05)[0]; gap = np.diff(k); ends = [i+1 for i, w in enumerate(tk[:-1]) if re.search(r"[.,!?…:]\W*$", w)]
    cut = sorted(np.argsort(gap)[::-1][:len(ends)]) if ends else []; cut = cut if all(gap[c] > .18*SR for c in cut) else []; out = []
    for run, a, b in zip(np.split(k, [c+1 for c in cut]), [0]+(ends if cut else []), (ends if cut else [])+[len(tk)]): c = np.concatenate([[0], np.cumsum(s[a:b])])/s[a:b].sum(); t = (run[0]+c*(run[-1]-run[0]))/SR; out += [(float(p), float(q)) for p, q in zip(t, t[1:])]
    return out
def alone(y, l):
    """word times of one line heard by itself; when they are impossible too, spread()"""
    q = D/f"alone_{sha(*l)}.wav"; put(q, y); W = opened(tts.hear(q), [l]); A, hit, _, _ = tts.align([l], W, y); t = trim(y, fill({k: W[hit[k]][:2] for k in range(len(A)) if k in hit}, len(A), len(y)/SR)); q.unlink(missing_ok=True); Path(str(q)+".words.json").unlink(missing_ok=True)
    return spread(y, l[2]) if len(hit) < .7*len(A) or odd(t, l[2]) else [(float(a), float(b)) for a, b in t]
def store(lines, wav, only=None):
    """cut one spoken take into lines and keep every line that is complete and spoken by the right voice -> list of the lines that are not good"""
    W = opened(tts.hear(wav), lines); x = tts.load(wav); A, hit, _, _ = tts.align(lines, W, x); cuts, lost = tts.borders(lines, W, x); f = [whose(x[int(a*SR):int(b*SR)]) for a, b in zip(cuts, cuts[1:])]; man = [v for v, l in zip(f, lines) if l[0] in ("GUY", "GARY") and v]; mid = float(np.median(man)) if man else 0; bad = []
    for i, l in enumerate(lines):
        if only is not None and i not in only: continue
        ks = [k for k, a in enumerate(A) if a[0] == i]; heard = sum(k in hit for k in ks)/max(1, len(ks)); a, b = cuts[i], cuts[i+1]; y = x[int(a*SR):int(b*SR)]; p = slot(*l); q = p.with_suffix(".part.wav")
        swapped = l[0] in ("GUY", "GARY") and l[1] != "whisper" and f[i] > max(210, 1.6*mid) or l[0] == "BOT" and mid and f[i] and f[i] < 1.35*mid
        if heard < .6 and len(ks) > 2 and not swapped and i not in lost: put(q, y); near = {tts.norm(w[2]) for w in opened(tts.hear(q), [l])}; heard = max(heard, sum(A[k][-1] in near for k in ks)/len(ks)); q.unlink(missing_ok=True); Path(str(q)+".words.json").unlink(missing_ok=True)      # listen to that line alone
        if i in lost or heard < .5 and len(ks) > 2 and not re.search(r"(\w)\1\1", l[2]) or swapped: bad.append(l); continue
        put(p, y); at = {n: (max(0, W[hit[k]][0]-a), W[hit[k]][1]-a) for n, k in enumerate(ks) if k in hit}; t = fill(at, len(ks), b-a)
        if odd(t, l[2]): t = alone(y, l)
        p.with_suffix(".json").write_text(json.dumps(t))
    return bad
def ask(stories, tries=1, words=420):
    """several stories in as few free Gemini requests as possible: all missing human lines + the party lines, at most 2 speakers and about `words` words in one request, a story is never cut in two -> lines that are still missing"""
    home = {tuple(l[:3]): i for i, s in reversed(list(enumerate(stories))) for l in s}
    todo = list(dict.fromkeys((l[0], l[1], l[2]) for s in stories for l in s if wanted(l) and not slot(*l).exists()))
    for take in range(tries):
        if not todo: break
        who = list(dict.fromkeys(l[0] for l in todo)); men = [w for w in who if w != "BOT"]; left = []; pairs = [[men[0], "BOT"]]+[[w] for w in men[1:]] if men else [["BOT"]]
        for p in pairs:
            g = [l for l in todo if l[0] in p]; size = lambda q: sum(len(l[2].split()) for l in q); k = max(1, -(-size(g)//words)); packs = [[] for _ in range(k)]; c = 0
            for h in sorted({home[l] for l in g}): q = [l for l in g if home[l] == h]; packs[min(k-1, int((c+size(q)/2)*k/max(1, size(g))))] += q; c += size(q)
            for q in packs:
                if q: L = [(w, style(w, m), t) for w, m, t in q]; bad = store(q, tts.request(L, take)); left += bad
        todo = left
    return todo

# ---------- measuring ----------
def measure(v):
    """what is really in the sound: syllables a second (whole line, first and last third), median pitch, melody, loudness"""
    import parselmouth
    x = v["x"][:int(v["dur"]*SR)]; e = np.sqrt(np.convolve(x**2, np.ones(480)/480, "same")); q = np.where(e > e.max()*.03)[0]; a, b = q[0]/SR, q[-1]/SR; w = v["words"]; tk = tokens(prepare(v["text"])[0]); s = np.array([max(1, tts.syllables(t)) for t in tk], float); male = v["who"] not in ("BOT", "LINDA")
    f = parselmouth.Sound(x, SR).to_pitch_ac(time_step=.01, pitch_floor=60 if male else 90, pitch_ceiling=420 if male else 640); f0 = f.selected_array["frequency"]; t = f.xs(); ok = f0 > 0; m = float(np.median(f0[ok])) if ok.sum() > 5 else 0; r = {"sps": round(float(s.sum()/(b-a)), 1), "hz": round(m), "wide": round(float(12*np.log2(np.percentile(f0[ok], 90)/np.percentile(f0[ok], 10))), 1) if ok.sum() > 5 else 0, "db": round(float(level(x)), 1), "dur": round(v["dur"], 2)}
    if len(tk) > 3:
        k = max(1, round(len(tk)/3)); r["start"] = round(float(s[:k].sum()/max(.05, w[k]-w[0])), 1); r["end"] = round(float(s[-k:].sum()/max(.05, b-w[-k])), 1); h = lambda p, q_: float(np.median(f0[ok & (t >= p) & (t <= q_)])) if (ok & (t >= p) & (t <= q_)).sum() > 3 else 0; r["hz0"], r["hz1"] = round(h(a, a+(b-a)/3)), round(h(b-(b-a)/3, b))
    return r
def table(V):
    R = [measure(v) for v in V]; o = [f"{'who':5} {'mood':8} {'syl/s':>5} {'start>end':>9} {'Hz':>4} {'start>end':>9} {'mel':>4} {'dB':>5}  step to the previous line"]; old = None
    for v, r in zip(V, R):
        d = "" if old is None else f"tempo {100*(r['sps']/old['sps']-1):+4.0f} %  pitch {12*np.log2(r['hz']/old['hz']) if r['hz'] and old['hz'] else 0:+5.1f} st  {r['db']-old['db']:+5.1f} dB"; old = r
        o.append(f"{v['who']:5} {v['mood']:8} {r['sps']:5} {str(r.get('start', ''))+'>'+str(r.get('end', '')):>9} {r['hz']:4} {str(r.get('hz0', ''))+'>'+str(r.get('hz1', '')):>9} {r['wide']:4} {r['db']:5}  {d:44} {v['text'][:44]}")
    return "\n".join(o), R
def check(V, R=None):
    """problems a listener would notice -> [text]; empty = good"""
    R = R or [measure(v) for v in V]; bad = []; ai = [r for v, r in zip(V, R) if v["who"] == "BOT"]
    for a, b, p, q in zip(V, V[1:], R, R[1:]):
        near = (.05, 1.0) if (a["who"], a["mood"]) == (b["who"], b["mood"]) else (.08, 1.5)          # two commands in a row may be closer to each other than two different moods
        if abs(q["sps"]/p["sps"]-1) < near[0] and (not p["hz"] or not q["hz"] or abs(12*np.log2(q["hz"]/p["hz"])) < near[1]) and abs(q["db"]-p["db"]) < 2: bad.append(f"too similar: '{a['text'][:30]}' / '{b['text'][:30]}'")
    for v, r in zip(V, R):
        if r["sps"] > 9.6: bad.append(f"too fast ({r['sps']}): '{v['text'][:40]}'")
    if len(ai) > 5 and max(r["sps"] for r in ai)/min(r["sps"] for r in ai) < 1.8: bad.append("the AI hardly changes its tempo")
    if len(ai) > 5 and max(r["hz"] for r in ai if r["hz"])/min(r["hz"] for r in ai if r["hz"]) < 1.4: bad.append("the AI hardly changes its pitch")
    return bad
