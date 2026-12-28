"""Loud meme sounds, all our own synthesis (uses ../hudba/synth.py) + screams spoken by the TTS voices."""
import sys
from pathlib import Path
import numpy as np
from scipy import signal
ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT.parent/"hudba"))
import synth as S
SR = 48000; R = lambda: np.random.default_rng(5)
def norm(x, db):
    k = np.abs(x).max(0) if x.ndim == 2 else np.abs(x); m = k > k.max()*.08; return x*10**(db/20)/np.sqrt(np.mean((x[:, m] if x.ndim == 2 else x[m])**2))
def verb(x, wet=.35, sec=2.0, tau=.5):
    x = np.stack([x, x]) if x.ndim == 1 else x; n = x.shape[1]+int(sec*SR); y = np.zeros((2, n)); y[:, :x.shape[1]] = x
    return y+wet*S.reverb(y.astype(np.float32), S.reverb_ir(R(), sec, tau))*3
def boom():
    t = np.arange(int(1.5*SR))/SR; f = 43+150*np.exp(-t/.035); x = np.tanh(4*np.sin(2*np.pi*np.cumsum(f)/SR)*np.exp(-t/.42))
    x += .35*np.tanh(3*np.sin(2*np.pi*np.cumsum(f*2.02)/SR)*np.exp(-t/.16)); x[:1500] += .5*R().standard_normal(1500)*np.exp(-np.arange(1500)/250)
    return norm(verb(x, .5, 1.6, .5), -10)[:, :int(2.3*SR)]
def chord(notes, sec, bright=3500):
    n = int(sec*SR); return sum(S.supersaw(S.hz(m), n, R(), cutoff=bright, voices=5, cents=14) for m in notes)*S.env(n, .012, .12, .5, .75)
def sting():                                       # dun, dun, DUUUN
    y = np.zeros((2, int(2.9*SR)))
    for at, ns, d, g in ((0, (36, 48, 55, 60, 63), .17, .8), (.22, (36, 48, 54, 60, 63), .17, .85), (.46, (30, 42, 54, 57, 60, 66), 1.5, 1.15)):
        c = chord(ns, d)*g; i = int(at*SR); y[:, i:i+c.shape[1]] += c; k = S.kick()*4; y[:, i:i+len(k)] += k
    return norm(verb(np.tanh(y*.35), .4, 1.4, .6), -12)[:, :int(2.9*SR)]
def scratch():
    n = int(.62*SR); t = np.arange(n)/SR; x = R().standard_normal(n); f = 700+1900*np.abs(np.sin(2*np.pi*3.1*t+.4)); out = np.zeros(n); z = 0; w = 0
    for i in range(n): w = 2*np.sin(np.pi*min(f[i], 8000)/SR); z1 = x[i]-z; z += w*(z1-.12*out[i-1] if i else z1); out[i] = z
    out = out*np.abs(np.sin(2*np.pi*3.1*t+.4))**.5*S.env(n, .004, .05); return norm(np.stack([out, out]), -13)
def cricket():
    n = int(2.4*SR); y = np.zeros(n)
    for at in (.55, 1.45):
        for k in range(4): t = np.arange(int(.035*SR))/SR; b = np.sin(2*np.pi*4300*t)*np.sin(np.pi*t/.035)**2; i = int((at+k*.055)*SR); y[i:i+len(b)] += b
    return norm(verb(y, .15, .6, .2), -24)[:, :n]
def beat(sec, bpm=132):
    """hard cowbell loop, own riff"""
    n = int(sec*SR); y = np.zeros((2, n+SR)); q = 60/bpm
    def add(x, at, g=1.0):
        i = int(at*SR); x = np.stack([x, x]) if x.ndim == 1 else x; m = min(x.shape[1], y.shape[1]-i)
        if m > 0: y[:, i:i+m] += g*x[:, :m]
    def bell(m):
        t = np.arange(int(.24*SR))/SR; f = S.hz(m); return np.tanh(2.2*(signal.square(2*np.pi*f*t)*.5+signal.square(2*np.pi*f*1.504*t)*.5))*np.exp(-t/.075)
    def bass(m, d):
        t = np.arange(int(d*SR))/SR; f = S.hz(m)*(1+.6*np.exp(-t/.02)); return np.tanh(3.5*np.sin(2*np.pi*np.cumsum(f)/SR))*S.env(len(t), .003, .05)
    def mid(m, d):                                       # the same bass an octave higher, so that a phone speaker plays it too
        t = np.arange(int(d*SR))/SR; f = S.hz(m); x = sum(np.sin(2*np.pi*f*h*t)/h**.8 for h in (1, 2, 3)); return np.tanh(2.2*x)*S.env(len(t), .003, .05)
    riff = [72, None, 72, 75, None, 72, 70, 67, 72, None, 72, 75, 77, 75, 72, 70]; k = 0; rng = R()
    while k*q/4 < sec:
        s = k*q/4; m = riff[k % 16]
        if m: add(bell(m), s, .2)
        if k % 16 in (0, 3, 6, 10): add(S.kick(), s, 1.5); add(bass(36 if k % 32 < 16 else 34, q*.8), s, 1.0); add(mid(48 if k % 32 < 16 else 46, q*.8), s, .55)
        if k % 8 == 4: add(S.clap(rng), s, .8)
        if k % 2 == 0: add(S.hat(rng, .05, .012), s, .25)
        k += 1
    y = y[:, :n]; y[:, -400:] *= np.linspace(1, 0, 400); return norm(np.tanh(y*1.3), -11.5)
def bed(sec, bpm=112):
    """quiet sneaking pizzicato in A minor under the whole dialogue (own tune): the joke never stands in dead silence"""
    q = 60/bpm/2; n = int(sec*SR); y = np.zeros((2, n+2*SR)); rng = np.random.default_rng(8)
    def add(m, at, g, pan, bright, dec):
        x = S.plucked(S.hz(m), .7, bright=bright, decay=dec)*g*rng.uniform(.88, 1.1); i = int((at+rng.uniform(0, .008))*SR); L = min(len(x), y.shape[1]-i)
        if L > 0: y[0, i:i+L] += x[:L]*(1-pan); y[1, i:i+L] += x[:L]*(1+pan)
    low = [45, 52, 45, 52, 44, 52, 44, 52, 43, 50, 43, 50, 41, 48, 40, 47]; ch = [(60, 64), (60, 64), (59, 64), (59, 64), (58, 62), (58, 62), (57, 60), (56, 59)]
    mel = [None, 76, 75, 76, None, 72, None, 69, None, 76, 75, 76, None, 71, None, None, None, 74, 73, 74, None, 70, None, 67, None, 72, 71, 72, 71, None, 68, None]; k = 0
    while k*q < sec:
        at = k*q
        if k % 2 == 0: add(low[(k//2) % 16], at, .9, -.15, .35, .22)
        else: [add(m, at, .34, .2, .5, .1) for m in ch[(k//4) % 8]]
        m = mel[k % 32]
        if m: add(m, at, .5, .1, .8, .16)
        k += 1
    y = y[:, :n]; y = y+S.reverb(y.astype(np.float32), S.reverb_ir(rng, 1.0, .25))*.7; y[:, -int(.12*SR):] *= np.linspace(1, 0, int(.12*SR)); return norm(y, -27)
def formant(x, F):
    """sum of resonances (hz, width, gain)"""
    y = np.zeros(len(x))
    for f, w, g in F: b, a = signal.iirpeak(f, f/w, fs=SR); y += g*signal.lfilter(b, a, x)
    return y
def pulses(n, f, jit, rng):
    """rough glottal pulses along the pitch curve f"""
    x = np.zeros(n); i = 0
    while i < n-1: x[i] = rng.uniform(.55, 1); i += max(20, int(SR/f[i]*(1+rng.normal(0, jit))))
    return signal.lfilter([1], [1, -.94], x)
def growl(k=1.0, sec=1.8):
    """a big cat, deep in the throat; harmonics up to 2 kHz so that a phone speaker plays it"""
    n = int(sec*SR); t = np.arange(n)/SR; rng = np.random.default_rng(int(k*100)); f = 38*k+16*np.sin(np.pi*t/sec)**2; x = pulses(n, f, .16, rng)
    br = S.bandnoise(n, 250, 1900, rng, 1)*(.35+.65*(.5+.5*signal.sawtooth(2*np.pi*np.cumsum(f*.5)/SR, .3)))*.05
    y = formant(x+br, [(170, 90, 1), (360, 140, 1.1), (720, 220, .7), (1350, 400, .4)]); y = np.tanh(y/np.abs(y).max()*5)*np.sin(np.pi*np.clip(t/sec, 0, 1))**.7
    return norm(verb(y, .22, 1.2, .4), -15)[:, :n+int(.5*SR)]
def crunch(bites=4):
    """something big chews in the dark: soft jaw, many small breaks, wet squeeze; no sharp start and little echo, otherwise it sounds like a gunshot"""
    rng = np.random.default_rng(11); y = np.zeros(int((.33*bites+.4)*SR))
    for b in range(bites):
        n = int(.33*SR); t = np.arange(n)/SR; x = .4*np.sin(2*np.pi*np.cumsum(58+30*np.exp(-t/.05))/SR)*np.clip(t/.035, 0, 1)*np.exp(-np.clip(t-.035, 0, None)/.06)
        k = np.zeros(n)
        for u in np.concatenate([rng.normal(.075, .03, 60), rng.normal(.165, .035, 45)]):          # the bone gives way twice, in many little pieces
            i = int(np.clip(u, .02, .26)*SR); L = int(rng.uniform(90, 520)); L = min(L, n-i); k[i:i+L] += min(rng.pareto(2.5)+.3, 2.2)*rng.standard_normal(L)*np.exp(-np.arange(L)/(L*.3))
        k = signal.sosfilt(signal.butter(2, [480, 4300], "band", fs=SR, output="sos"), k); w = S.bandnoise(n, 240, 1300, rng, 1); w = w/np.abs(w).max()*np.exp(-((t-.2)/.055)**2)*(.6+.4*np.sin(2*np.pi*27*t))
        x = np.tanh(1.5*(x+.75*k/np.abs(k).max()+.6*w)); x[-900:] *= np.linspace(1, 0, 900); i = int((.33*b+(.02 if b % 2 else 0))*SR); m = min(n, len(y)-i); y[i:i+m] += x[:m]*(.7, 1, .85, .95)[b % 4]
    return norm(verb(y, .07, .5, .2), -16)[:, :len(y)+int(.2*SR)]
def burp():
    """one satisfied animal burp in an empty cage"""
    n = int(.95*SR); t = np.arange(n)/SR; rng = np.random.default_rng(3); f = 74+34*np.exp(-t/.12)-26*(t/.95)**2; x = pulses(n, f, .22, rng)
    y = formant(x, [(330, 90, 1.2), (560, 120, 1), (1050, 260, .45), (2100, 500, .15)]); y = np.tanh(y/np.abs(y).max()*4)*S.env(n, .03, .22)
    return norm(verb(y, .3, 1.0, .35), -15)[:, :n+int(.6*SR)]
def horror(sec):
    """dread that a phone speaker can play: a slowly swelling dissonant string cluster (200-900 Hz), low drone, heartbeat that speeds up, a lonely detuned piano; own notes"""
    n = int(sec*SR); t = np.arange(n)/SR; rng = np.random.default_rng(11); y = np.zeros((2, n+3*SR)); up = np.clip(t/sec, 0, 1)
    dr = sum(np.sin(2*np.pi*f*t+p)*a for f, p, a in ((55, 0, 1), (55.4, 1, .8), (110.3, .5, .55), (116.5, 1.7, .4)))*(.7+.3*np.sin(2*np.pi*.07*t)); y[:, :n] += dr*.12
    for j, (m, a, w) in enumerate(((57, .9, .051), (58, .75, .037), (64, .6, .063), (69, .35, .029), (70, .45, .044))):          # A Bb E A Bb: a cluster that breathes
        x = S.supersaw(S.hz(m), n, rng, cutoff=900 if j < 3 else 1300, voices=4, cents=18)
        y[:, :n] += x*a*(.5+.5*np.sin(2*np.pi*w*t+j*1.3))*(.35+.65*up**.7)*.2
    mel = [69, 72, 71, 64, None, 69, 68, None, 65, 64, 60, 59, None, 64, 57, None]; at = 1.2; k = 0
    while at < sec-1:
        m = mel[k % len(mel)]
        if m:
            for q, g in ((m, 1), (m-12, .4)):
                x = S.plucked(S.hz(q+rng.uniform(-.12, .12)), 2.6, bright=.35, decay=.9)*g*.42; i = int(at*SR); L = min(len(x), y.shape[1]-i); y[0, i:i+L] += x[:L]*.9; y[1, i:i+L] += x[:L]*.7
        at += 1.5; k += 1
    at = min(14, sec*.2); q = np.arange(int(.16*SR))/SR; b = np.sin(2*np.pi*(62*q+60*.03*(1-np.exp(-q/.03))))*np.exp(-q/.05)+.35*np.sin(2*np.pi*180*q)*np.exp(-q/.02)
    while at < sec-.6:                                   # heartbeat
        u = at/sec
        for o, g in ((0, 1), (.21, .7)): i = int((at+o)*SR); y[:, i:i+len(b)] += b*g*(.25+.5*u)
        at += 1.25-.55*u
    y = y[:, :n]; y = y+S.reverb(y.astype(np.float32), S.reverb_ir(rng, 2.6, .8))*1.3; f = min(int(1.0*SR), n); y[:, :f] *= np.linspace(.2, 1, f); return norm(y, -20)
