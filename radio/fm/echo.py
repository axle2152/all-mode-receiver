"""
radio/fm/echo.py - the FM echo canceller (numpy, no GNU Radio)
==============================================================
Undoes multipath: a filter that makes the station's circle round again, as the constant-modulus
equalizer before it did, but solved outright for every 2 ms of signal instead of crept toward a
sample at a time. In a moving car the echoes change within a few milliseconds, faster than a
sample-by-sample equalizer can follow without its own noise costing more than the echoes did.

For each window (three hops, the middle one counting double) it finds the taps w that bring
y = w * x nearest to its own circle, y / |y| (least squares, a few rounds), held toward the last
window's taps so the filter can't leap about, and slides from one window's taps to the next.

A rounder circle is no proof of better sound: on plain noise a filter rounds the circle and the
audio gains nothing. So it's judged by what the circle can't flatter: the noise in the composite's
empty stretches either side of the pilot, demodulated with and without the filter (gain_db).
"""
import math
import time

import numpy as np

GAP = ((16300.0, 18200.0), (19800.0, 22300.0))     # empty in an ordinary station's composite (Hz)


def gap_noise(iq, rate, n=4096):
    """Noise in the composite's empty stretches from channel IQ, n samples: what it comes to over
    15 kHz of composite, re 75 kHz deviation (a power ratio). The quieter stretch speaks: noise
    fills both, but a Crosby subcarrier reaches down into the upper one, and that's program."""
    d = np.angle(iq[1:n] * np.conj(iq[:n - 1]))
    P = np.abs(np.fft.rfft(d * np.hanning(n - 1), n)) ** 2
    f = np.fft.rfftfreq(n, 1.0 / rate)
    p = min(float(np.mean(P[(f >= a) & (f < b)])) for a, b in GAP)
    khz2 = p * (rate / (2 * math.pi * 1000.0)) ** 2 * 2 / (rate * 0.375 * n)
    return khz2 * 15000.0 / (75.0 ** 2 / 2)


class EchoCanceller:
    TAPS     = 48        # reach at 240 kHz: 200 us, 6 of its taps ahead of the main one
    MAIN     = 8
    HOP      = 480       # 2 ms
    ROUNDS   = 3         # at most...
    CLOSE    = 1e-3      # ...fewer once a round changes the taps' energy by less than this
    KEEP_SMALL = 3e-3    # tap energy costs this much (against noise in an echo's notches)...
    KEEP_LAST  = 0.03    # ...and leaving the last window's taps this much
    JUDGE_N  = 4096      # samples of each compared for the noise either side of the pilot
    JUDGE_EVERY = 16     # hops between comparisons (32 ms)
    JUDGE_AVG = 0.04     # ...averaged over about 0.8 s
    LOOK_AVG = 0.3       # ...quicker while it only looks in now and then
    ON_DB, OFF_DB = 0.7, -0.5  # auto: in when the noise falls by this much, out when it makes it worse
    WIDE_ON_DB, WIDE_OFF_DB = 3.0, 2.0   # ...the same for a stereo add-on's signal wider than the
                         # channel (Crosby): it costs the subcarrier something, so only for a real echo
    FADE     = 10        # hops to fade between the raw signal and the filtered (20 ms)
    QUIET_DB = -50.0     # noise under this is nothing to fix: clean, the filter could only trim
    LOOK_ON, LOOK_OFF = 20, 60  # auto, with nothing to fix: hops working, hops resting
    LOAD_MAX = 0.65      # past this share of the time, do less: two rounds, then every other hop's
    LOAD_OK  = 0.25      # taps only (a slow computer falling behind is worse than a poorer fit)

    def __init__(self, rate=240000):
        self.rate, L, H = rate, self.TAPS, self.HOP
        self.mode = 'auto'
        self.wide = False                        # a wide stereo add-on: auto needs more proof
        self.delay = self.MAIN + 3 * H // 2      # raw and filtered alike (samples)
        i, k = np.meshgrid(np.arange(L), np.arange(L), indexing='ij')
        ok = i + k < L
        self._di, self._dk = i[ok], k[ok]        # row i, lag k: the upper triangle by diagonals
        self._ramp = (np.arange(H, dtype=np.float32) + 1) / H
        self._eye = np.eye(L, dtype=np.complex64)
        self._buf = np.zeros(L - 1 + 2 * H, np.complex64)
        self.effort = 2                          # 2: all of it, 1: two rounds, 0: every other hop
        self.load = 0.0                          # share of the time, the last second
        self._t_work = self._t_hops = 0
        self.reset()

    def reset(self):
        """Start clean (a new station)."""
        self.w = self._flat()
        self._pow = None
        self._hops = []                          # the last two hops' samples and correlations
        self.mix = 0.0                           # 0 raw .. 1 filtered, what is heard
        self.gain_db = 0.0                       # what it takes off the noise (dB, averaged)
        self.raw_db = self.QUIET_DB              # ...and the noise without it (dB re 75 kHz)
        self._hop = 0
        self._tail = [np.zeros(0, np.complex64)] * 2
        self._want = False

    def _flat(self):
        """The taps that change nothing."""
        w = np.zeros(self.TAPS, np.complex64)
        w[self.MAIN] = 1
        return w

    def forget(self):
        """A new station: what was learnt of the last one goes, the samples in flight stay."""
        self.reset()

    def report(self):
        """What the receiver shows of it: the taps as heard, so flat while it's out."""
        w = self.w if self.mix > 0 else self._flat()
        return dict(mix=self.mix, want=bool(self._want), gain_db=round(self.gain_db, 2),
                    load=round(self.load, 3), effort=self.effort,
                    taps=[w.real.tolist(), w.imag.tolist()])

    def _corr(self, x):
        """Sum over a hop of conj(X[n-i]) X[n-j]: the first row outright, the rest from it by the
        samples that enter and leave (a matrix product of the hop costs ten times that)."""
        L, H = self.TAPS, self.HOP
        e = x[L - 1:]                            # the hop itself; x starts L-1 samples earlier
        r0 = np.correlate(x, e, 'valid')[::-1]   # lag 0 .. L-1
        a = x[L - 2::-1]                         # x[s-1], x[s-2] ... (L-1 of them)
        b = x[-1:-L:-1]                          # x[e-1] ...
        E = np.zeros((L, L), np.complex64)
        E[:-1, :-1] = np.outer(a.conj(), a) - np.outer(b.conj(), b)
        D = np.zeros((L, L), np.complex64)
        D[self._di, self._dk] = E[self._di, self._di + self._dk]
        C = np.zeros((L, L), np.complex64)
        C[1:] = np.cumsum(D[:-1], axis=0)
        R = np.zeros((L, L), np.complex64)
        i, k = self._di, self._dk
        v = r0[k] + C[i, k]
        R[i + k, i] = v.conj()
        R[i, i + k] = v
        return R

    def _solve(self, x):
        """This window's taps. x: the window's three hops with L-1 samples before them."""
        L, H = self.TAPS, self.HOP
        for j in range(len(self._hops), 3):      # each hop's samples and correlations, kept for
            h = x[j * H:j * H + H + L - 1]       # the three windows it's in
            self._hops.append((np.ascontiguousarray(np.lib.stride_tricks.sliding_window_view(h, L)[:, ::-1]),
                               self._corr(h)))
        (X0, R0), (X1, R1), (X2, R2) = self._hops
        self._hops.pop(0)
        R = R0 + 2 * R1 + R2
        p = float(np.trace(R).real) / L
        if not p > 1e-12:                        # nothing there
            return self.w
        prior = self.w if self._pow is None else self.w * math.sqrt(min(max(self._pow / p, 0.01), 100.0))
        self._pow = p
        A = np.linalg.inv(R + ((self.KEEP_SMALL + self.KEEP_LAST) * p) * self._eye)
        w, pull = prior, (self.KEEP_LAST * p) * prior
        for _ in range(self.ROUNDS if self.effort == 2 else min(self.ROUNDS, 2)):
            r = 0                                # X^H d, d = y on its circle
            for k, X in ((1, X0), (2, X1), (1, X2)):
                y = X @ w
                r = r + (y.conj() * (k / np.maximum(np.abs(y), 1e-9))) @ X
            last, w = w, A @ (r.conj() + pull)
            dw = w - last
            if np.vdot(dw, dw).real < self.CLOSE * np.vdot(w, w).real:
                break                            # settled: a steady channel takes one round
        t = np.vdot(w, R @ prior)                # its phase carried on from the last window's
        if abs(t) > 0:
            w = w * (t / abs(t))
        return w.astype(np.complex64) if np.all(np.isfinite(w)) else prior

    def _judge(self, raw, eq):
        """Every JUDGE_EVERY hops: the noise either side of the pilot, raw and filtered."""
        n = self.JUDGE_N
        self._tail = [np.concatenate([t, s])[-n:] for t, s in zip(self._tail, (raw, eq))]
        if self._hop % self.JUDGE_EVERY or len(self._tail[1]) < n:
            return
        a, b = (gap_noise(t, self.rate, n) for t in self._tail)
        k = self.JUDGE_AVG if self._want or self.mode == 'on' else self.LOOK_AVG
        q = 10 ** (self.QUIET_DB / 10)
        g = 10 * math.log10((a + q) / (b + q))                  # each moment's own, in dB: one
        self.gain_db += k * (min(max(g, -10.0), 20.0) - self.gain_db)      # burst can't outvote the rest
        self.raw_db += k * (10 * math.log10(max(a, 1e-9)) - self.raw_db)

    def _resting(self):
        """Is this hop's solving skipped? Off: always. Auto: most of the time, while it's no help."""
        if self.mode == 'off':
            return True
        if self.mode == 'on' or self._want or self.mix > 0:
            return False
        return self._hop % (self.LOOK_ON + self.LOOK_OFF) >= self.LOOK_ON

    def _step(self, x):
        """One hop out. x: L-1 samples and three hops; what comes out is the first half of the
        window's middle... the hop that ends at the window's centre."""
        L, H, m = self.TAPS, self.HOP, self.MAIN
        s = L - 1 + H // 2                       # the hop out, in x
        raw = x[s - m:s - m + H]
        self._hop += 1
        rest = self._resting()
        if rest:
            self._hops, self._pow, self._want = [], None, False
            self._tail = [np.zeros(0, np.complex64)] * 2
            if self.mix == 0:
                if self.mode == 'off':           # out altogether: nothing kept
                    self.gain_db, self.w = 0.0, self._flat()
                return raw
        old = self.w
        if rest:
            pass                                 # fading out on the taps it had
        elif self.effort or self._hop % 2:
            self.w = self._solve(x)
        else:
            self._hops = self._hops[1:]          # (keeps the windows in step)
        X = x[s - L + 1:s + H]
        a, b = np.convolve(X, old, 'valid'), np.convolve(X, self.w, 'valid')
        eq = a + self._ramp * (b - a)
        if rest:
            pass                                 # switched off: not for the judge to undo
        elif self.mode == 'on':
            self._judge(raw, eq)
            self._want = True
        else:                                    # (a clean signal reads no gain either way: out)
            self._judge(raw, eq)
            on, off = (self.WIDE_ON_DB, self.WIDE_OFF_DB) if self.wide else (self.ON_DB, self.OFF_DB)
            self._want = self.gain_db > (off if self._want else on) \
                and self.raw_db > self.QUIET_DB
        m0, m1 = self.mix, min(max((1.0 if self._want else 0.0), self.mix - 1.0 / self.FADE), self.mix + 1.0 / self.FADE)
        self.mix = m1
        if m0 == m1 == 0.0:
            return raw
        # the raw signal turned to the filtered one's phase, so a crossfade can't cancel
        t = np.vdot(raw, eq)
        if m0 == m1 == 1.0:
            return eq
        g = m0 + (m1 - m0) * self._ramp
        return (1 - g) * raw * (t / abs(t) if abs(t) > 0 else 1) + g * eq

    def _govern(self, spent, samples):
        """Once a second: how much of the time this takes, and how much to do from here."""
        self._t_work += spent
        self._t_hops += samples
        if self._t_hops >= self.rate:
            self.load = self._t_work * self.rate / self._t_hops
            self._t_work = self._t_hops = 0
            if self.load > self.LOAD_MAX:
                self.effort = max(0, self.effort - 1)
            elif self.load < self.LOAD_OK:
                self.effort = min(2, self.effort + 1)

    def process(self, z):
        """Channel IQ in, any length; whole hops out (as many samples as came in, on average)."""
        L, H = self.TAPS, self.HOP
        self._buf = np.concatenate([self._buf, np.asarray(z, np.complex64)])
        need, out, i = L - 1 + 3 * H, [], 0
        t = time.perf_counter()
        while len(self._buf) - i >= need:
            out.append(self._step(self._buf[i:i + need]))
            i += H
        self._buf = self._buf[i:]
        self._govern(time.perf_counter() - t, i)
        return np.concatenate(out).astype(np.complex64) if out else np.zeros(0, np.complex64)
