"""Small numpy synthesizer: band-limited oscillators, drums, effects, metering."""
import numpy as np
from scipy import signal

SR = 48000
F = np.float32
BITS = 15
TABLE = 1 << BITS            # large enough to read without interpolation
_tables = {}


def hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def saw_table(freq, cutoff):
    """One cycle of a saw, no harmonics above 15 kHz, 12 dB/oct roll-off from `cutoff`."""
    key = (round(12 * np.log2(freq / 440) * 4), round(12 * np.log2(cutoff / 440)))
    if key not in _tables:
        n = np.arange(1, max(2, min(2000, int(15000 / freq))) + 1)
        amp = 1 / n / np.sqrt(1 + (n * freq / cutoff) ** 4)
        spec = np.zeros(TABLE // 2 + 1, complex)
        spec[n] = -1j * amp * TABLE / 2
        t = np.fft.irfft(spec)
        _tables[key] = t.astype(F)
    return _tables[key]


def env(n, attack, release, decay=None, sustain=1.0):
    """Gate envelope over n samples: the release ends at sample n."""
    t = np.arange(n, dtype=F) / SR
    e = np.ones(n, F) if decay is None else sustain + (1 - sustain) * np.exp(-t / decay)
    a, r = max(2, int(attack * SR)), max(2, int(release * SR))
    a, r = min(a, n // 2), min(r, n // 2)
    e[:a] *= 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, a, dtype=F))
    e[n - r:] *= 0.5 + 0.5 * np.cos(np.linspace(0, np.pi, r, dtype=F))
    return e.astype(F)


def supersaw(freq, n, rng, cutoff=5000, dark=None, sweep=0.12, voices=7, cents=11, width=0.8):
    """Detuned saws -> (2, n). With `dark`, the filter falls from cutoff to dark (time constant `sweep`)."""
    pos = np.linspace(-1, 1, voices) if voices > 1 else np.zeros(1)
    gains = 1.0 - 0.45 * np.abs(pos)
    gains /= np.sqrt((gains ** 2).sum())
    tb = saw_table(freq, cutoff)
    td = saw_table(freq, dark) if dark else None
    out = np.zeros((2, n), F)
    pans = [p * width * (1 if i % 2 else -1) for i, p in enumerate(pos)]
    incs = [np.uint32(round(freq * 2 ** (p * cents / 1200) / SR * 2 ** 32)) for p in pos]
    starts = rng.integers(0, 2 ** 32, voices, dtype=np.uint32)
    shift = np.uint32(32 - BITS)
    for a in range(0, n, 16384):                       # blocks that fit the CPU cache
        t = np.arange(a, min(n, a + 16384), dtype=np.uint32)
        mix = np.exp(-t.astype(F) / F(SR * sweep)) if dark else None
        o = out[:, a:a + 16384]
        for g, pan, inc, st in zip(gains, pans, incs, starts):
            k = ((t * inc + st) >> shift).astype(np.int32)
            x = tb.take(k)
            if dark:
                d = td.take(k)
                x -= d
                x *= mix
                x += d
            o[0] += x * F(g * np.sqrt((1 - pan) / 2))
            o[1] += x * F(g * np.sqrt((1 + pan) / 2))
    return out


def plucked(freq, dur, bright=1.0, decay=0.35):
    """Additive plucked string / mallet, harmonics die faster the higher they are."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for h in range(1, 25):
        fh = freq * h * np.sqrt(1 + 0.00025 * h * h)
        if fh > 9000:
            break
        a = abs(np.sin(np.pi * h * 0.21)) / h ** (1.9 - 0.6 * bright)
        out += a * np.exp(-t * (1 + 0.28 * (h - 1)) / decay) * np.sin(2 * np.pi * fh * t + h)
    return (out * env(n, 0.0025, 0.03)).astype(F)


# ---------- drums ----------
def bandnoise(n, lo, hi, rng, order=2):
    x = rng.standard_normal(n + 2000)
    return signal.sosfilt(signal.butter(order, [lo, hi], "band", fs=SR, output="sos"), x)[2000:].astype(F)


def kick():
    n = int(0.36 * SR)
    t = np.arange(n) / SR
    f = 47 + 125 * np.exp(-t / 0.028) + 60 * np.exp(-t / 0.006)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.17)
    return (np.tanh(1.5 * body) * env(n, 0.0008, 0.06)).astype(F)


def clap(rng):
    n = int(0.28 * SR)
    t = np.arange(n) / SR
    e = np.exp(-t / 0.075) * 0.8
    for d in (0, 0.011, 0.022):
        e += np.where(t >= d, np.exp(-(t - d) / 0.006), 0) * 0.6
    e = (e * env(n, 0.001, 0.05)).astype(F)
    return np.stack([bandnoise(n, 800, 4200, rng) * e for _ in "LR"])


def hat(rng, length, tau):
    n = int(length * SR)
    e = (np.exp(-np.arange(n) / SR / tau) * env(n, 0.001, length * 0.3)).astype(F)
    m = bandnoise(n, 6500, 13000, rng)
    return np.stack([(0.8 * m + 0.5 * bandnoise(n, 6500, 13000, rng)) * e for _ in "LR"])


def snare(rng):
    n = int(0.16 * SR)
    t = np.arange(n) / SR
    tone = np.sin(2 * np.pi * 190 * t) * np.exp(-t / 0.04) * 0.5
    e = (np.exp(-t / 0.05) * env(n, 0.001, 0.03)).astype(F)
    return np.stack([(bandnoise(n, 700, 6000, rng) + tone.astype(F)) * e for _ in "LR"])


def crash(rng, seconds=2.6):
    n = int(seconds * SR)
    e = (np.exp(-np.arange(n) / SR / 0.6) * env(n, 0.002, 0.8)).astype(F)
    return np.stack([bandnoise(n, 2500, 9500, rng) * e for _ in "LR"])


def boom():
    n = int(1.6 * SR)
    t = np.arange(n) / SR
    f = 36 + 40 * np.exp(-t / 0.09)
    return (np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.45) * env(n, 0.002, 0.5)).astype(F)


def riser(n, rng):
    """Noise whose band climbs from 400 Hz to 7 kHz while it gets louder."""
    x = np.linspace(0, 1, n, dtype=F)
    out = np.zeros((2, n), F)
    bands = [(300, 700), (700, 1500), (1500, 3000), (3000, 5500), (5500, 8000)]
    for i, (lo, hi) in enumerate(bands):
        c = i / (len(bands) - 1)
        w = np.exp(-((x - c) / 0.28) ** 2) * x ** 1.5
        for ch in range(2):
            out[ch] += bandnoise(n, lo, hi, rng) * w
    return out * env(n, 0.05, 0.01)


# ---------- effects ----------
def reverb_ir(rng, seconds=2.0, tau=0.42):
    n = int(seconds * SR)
    t = np.arange(n) / SR
    ir = np.stack([bandnoise(n, 350, 6500, rng, 1) for _ in "LR"])
    ir *= (np.exp(-t / tau) * np.minimum(1, t / 0.012) * env(n, 0.001, 0.4)).astype(F)
    ir = np.concatenate([np.zeros((2, int(0.018 * SR)), F), ir], axis=1)
    return (ir / np.sqrt((ir ** 2).sum(axis=1, keepdims=True))).astype(F)


def reverb(x, ir):
    n = x.shape[1]
    return np.stack([signal.oaconvolve(x[c], ir[c])[:n] for c in range(2)]).astype(F)


def pingpong(x, delay_s, feedback=0.42, taps=6):
    """Ping-pong delay, every repeat darker."""
    d, out = int(delay_s * SR), np.zeros_like(x)
    m = x.mean(axis=0)
    sos = signal.butter(1, [300, 3800], "band", fs=SR, output="sos")
    g = 1.0
    for i in range(1, taps + 1):
        m = signal.sosfilt(sos, m).astype(F)
        g *= feedback if i > 1 else 1
        k = d * i
        if k >= x.shape[1]:
            break
        out[(i + 1) % 2, k:] += m[:-k] * F(g)
        out[i % 2, k:] += m[:-k] * F(g * 0.25)
    return out


def hp(x, f, order=2):
    return signal.sosfilt(signal.butter(order, f, "high", fs=SR, output="sos"), x, axis=-1).astype(F)


def lp(x, f, order=2):
    return signal.sosfilt(signal.butter(order, f, "low", fs=SR, output="sos"), x, axis=-1).astype(F)


# ---------- metering ----------
def _biquad(kind, f0, gain_db, q):
    a = 10 ** (gain_db / 40)
    w = 2 * np.pi * f0 / SR
    c, al = np.cos(w), np.sin(w) / (2 * q)
    if kind == "shelf":
        s = 2 * np.sqrt(a) * al
        b = [a * (a + 1 + (a - 1) * c + s), -2 * a * (a - 1 + (a + 1) * c), a * (a + 1 + (a - 1) * c - s)]
        d = [a + 1 - (a - 1) * c + s, 2 * (a - 1 - (a + 1) * c), a + 1 - (a - 1) * c - s]
    else:
        b, d = [(1 + c) / 2, -(1 + c), (1 + c) / 2], [1 + al, -2 * c, 1 - al]
    b, d = np.array(b) / d[0], np.array(d) / d[0]
    return np.concatenate([b, d])


def tilt(x, f0, gain_db):
    """High shelf."""
    return signal.sosfilt(_biquad("shelf", f0, gain_db, 0.6)[None, :], x, axis=-1).astype(F)


def momentary(x, win=0.4, hop=0.1):
    """K-weighted block power (BS.1770), stereo."""
    sos = np.stack([_biquad("shelf", 1681.97, 4.0, 0.7072), _biquad("hp", 38.135, 0, 0.5003)])
    y = signal.sosfilt(sos, x, axis=1) ** 2
    c = np.concatenate([[0], np.cumsum(y.sum(axis=0))])
    w, h = int(win * SR), int(hop * SR)
    i = np.arange(0, x.shape[1] - w + 1, h)
    return (c[i + w] - c[i]) / w


def lufs(x):
    p = momentary(x)
    db = lambda v: -0.691 + 10 * np.log10(np.maximum(v, 1e-12))
    p = p[db(p) > -70]
    return float(db(p[db(p) > db(p.mean()) - 10].mean()))


def peak_envelope(x):
    """4x oversampled peak per sample, both channels together."""
    up = None
    for c in x:
        u = np.abs(signal.resample_poly(c, 4, 1))[: x.shape[1] * 4]
        up = u if up is None else np.maximum(up, u)
    return up.reshape(-1, 4).max(axis=1)


def true_peak(x):
    return float(peak_envelope(x).max())


def limiter(x, pk, ceiling):
    """Look-ahead limiter (2 ms); pk = peak_envelope(x)."""
    g = np.minimum(1, ceiling / np.maximum(pk, 1e-9))
    if g.min() >= 1:
        return x
    from scipy.ndimage import minimum_filter1d, uniform_filter1d
    w = int(0.002 * SR)
    g = minimum_filter1d(g, 2 * w + 1)
    rel = np.exp(-1 / (0.08 * SR))                      # smooth recovery in the log domain
    lg = -np.log(g)
    dec = 32
    m = lg[: len(lg) // dec * dec].reshape(-1, dec).max(axis=1)
    r, k = np.empty_like(m), 0.0
    for i, v in enumerate(m):
        k = max(v, k * rel ** dec)
        r[i] = k
    slow = np.interp(np.arange(len(lg)), np.arange(len(m)) * dec + dec / 2, r)
    g = np.exp(-np.maximum(slow, lg))
    return (x * uniform_filter1d(g, 2 * w // 2 + 1)).astype(F)
