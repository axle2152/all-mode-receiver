"""
radio/fm/static.py - static cut for FM (numpy, no GNU Radio)
============================================================
Works on the composite, straight from the FM demodulator, in two steps:

  rebuild   Static is made where the carrier is weak: in a fade or a multipath notch the noise turns
            the phase over and the demodulator clicks. The envelope says when, sample by sample.
            Those samples are trusted less, and the composite there is worked out again from its
            neighbours and from what a composite can hold: main channel, pilot, stereo, RDS, and
            nothing between them.
  suppress  A fade longer than that leaves nothing to rebuild from. The noise of each few
            milliseconds is measured in the empty stretches either side of the pilot, and every
            band of L+R and of L-R is turned down by what it holds of noise against the program
            that was there a moment ago. The highs and the stereo, where static lives, go first;
            a band well above the noise stays.

The noise is measured outright, never against its own average: constant static is static too.
Where a stretch is clean it passes untouched, sample for sample.
"""
import math

import numpy as np

FULL = 1.8                                        # composite units: 75 kHz deviation


class StaticRemover:
    N, HOP    = 4096, 2048                        # rebuild: 17 ms frames at 240 kHz
    N2, HOP2  = 2048, 1024                        # suppress: 8.5 ms frames
    BANDS     = ((0, 15300), (18900, 19100), (22700, 53300), (54600, 59400))   # a composite's (Hz)
    ROUNDS    = 6
    DOUBT     = 0.5                               # an envelope this far down (power) is half trusted
    DOUBT_DB  = -36.0                             # ...when the noise is usually this; in proportion
    DOUBT_LO, DOUBT_HI = 0.003, 1.0               # to it, for a strong station's dips are still good
    WILD      = 1.35                              # deviation past this x 75 kHz is a click
    WILD_W    = 0.02                              # ...trusted this much
    CLEAN_DB  = -47.0                             # noise in 15 kHz under this (re 75 kHz): untouched
    EDGES     = (0, 350, 800, 1300, 1900, 2700, 3700, 5000, 6600, 8500, 10500, 13000, 16000)
    NOW       = 0.3                               # program estimate: this much this frame's, the
    SLOW      = 0.10                              # rest an average that learns this fast when clean
    FLOOR_M   = 0.18                              # never under -15 dB on L+R (a hole is worse)
    FLOOR_S   = 0.03
    LET_GO    = 0.02                              # a band's program share under about the root of
                                                  # this is turned down harder than its level asks
    OPEN      = 0.5                               # gains fall at once and come back this fast

    def __init__(self, rate=240000):
        self.rate, N, N2 = rate, self.N, self.N2
        self.enabled = True
        f = np.fft.rfftfreq(N, 1.0 / rate)
        B = np.zeros(len(f))
        for a, b in self.BANDS:
            lo = (f - (a - 700.0)) / 700.0 if a else np.ones(len(f))
            B = np.maximum(B, np.clip(np.minimum(lo, ((b + 700.0) - f) / 700.0), 0, 1))
        self._B = B
        self._h = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N) / N)
        self._h2 = np.sqrt(0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N2) / N2))
        self._ha = 0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N2) / N2)
        f = self._f2 = np.fft.rfftfreq(N2, 1.0 / rate)
        self._gap = ((f > 16300) & (f < 18200)) | ((f > 19800) & (f < 22300))
        ed = np.array(self.EDGES, float)
        self._nb = nb = len(ed) - 1
        self._ce = (ed[:-1] + ed[1:]) / 2
        band = lambda v: np.clip(np.searchsorted(ed, v, side='right') - 1, 0, nb - 1)
        off = np.abs(f - 38000.0)
        self._M, self._S = f < 16000, off < 15600
        self._bm, self._bs = band(f[self._M]), band(off[self._S])
        self._fm, self._fs = f[self._M], off[self._S]
        self._cm = np.maximum(np.bincount(self._bm, minlength=nb), 1)
        self._cs = np.maximum(np.bincount(self._bs, minlength=nb), 1)
        self._clean = 10 ** (self.CLEAN_DB / 10) * FULL ** 2 / 2
        # noise in 15 kHz from the mean |FFT|^2 over the gap (Hann)
        self._k15 = 2 * 15000.0 / rate * N2 / (np.sum(self._ha ** 2) * N2) * 1.0
        self.delay = self.N - self.HOP + self.N2 - self.HOP2    # samples, always
        self.reset()

    def reset(self):
        N, N2 = self.N, self.N2
        self._z = np.zeros(N, np.complex64)
        self._m = np.zeros(N, np.float32)
        self._o = np.zeros(N)
        self._x = np.zeros(N2)
        self._raw = np.zeros(N2)
        self._o2 = np.zeros(N2)
        self._in_z, self._in_m = np.zeros(0, np.complex64), np.zeros(0, np.float32)
        self.forget()

    def forget(self):
        """A new station: what was learnt of the last one goes, the samples in flight stay."""
        self._Pm = self._Ps = None
        self._gm, self._gs = np.ones(self._nb), np.ones(self._nb)
        self.activity = 0.0                      # how much it takes off the top end now (0..1)
        self.stereo = 0.0                        # ...and off the stereo
        self.noise_db = -99.0                    # noise in 15 kHz of composite, re 75 kHz (dB)
        self._usual = self.DOUBT_DB              # ...the usual level: a fade's burst hardly moves it

    def report(self):
        """What the receiver shows of it."""
        return dict(activity=round(self.activity, 4), stereo=round(self.stereo, 4),
                    noise_db=round(self.noise_db, 1))

    def _noise(self, raw):
        """Mean |FFT|^2 a bin over the empty stretches of a raw frame."""
        P = np.abs(np.fft.rfft(raw * self._ha)[self._gap]) ** 2
        return float(np.mean(P))

    def _trust(self, z, m):
        e = np.abs(z)
        e[1:-1] = np.minimum(np.minimum(e[:-2], e[2:]), e[1:-1])
        r = (e * e) / (float(np.mean(e * e)) + 1e-20)
        d = self.DOUBT * 10 ** ((self._usual - self.DOUBT_DB) / 10)
        d = min(max(d, self.DOUBT_LO), self.DOUBT_HI)
        w = np.minimum(r / (r + d) * (1 + d), 1.0)
        bad = np.abs(m) > FULL * self.WILD
        if bad.any():
            b = bad.copy()
            b[1:] |= bad[:-1]
            b[:-1] |= bad[1:]
            w[b] *= self.WILD_W
        return w

    def _rebuild(self, z, m):
        """A frame of the composite, its doubtful samples worked out again."""
        N, B = self.N, self._B
        w = self._trust(z, m)
        y = np.clip(m, -1.6 * FULL, 1.6 * FULL).astype(float)
        x = np.fft.irfft(np.fft.rfft(y * w) * B, N) / max(float(np.mean(w)), 0.05)
        px, t = x, 1.0
        for _ in range(self.ROUNDS):
            t2 = (1 + math.sqrt(1 + 4 * t * t)) / 2
            v = x + ((t - 1) / t2) * (x - px)
            t, px = t2, x
            x = np.fft.irfft(np.fft.rfft(v + w * (y - v)) * B, N)
        return x

    def _gain(self, r):
        """A band's gain from the share of its power that is program. The least error would be r
        itself, but that turns the program down with the noise (the owner heard it: the level
        sagged); its root leaves the band as loud as its program was. Where there's hardly any
        program, in the pauses, it falls away faster, so the static still goes."""
        return np.sqrt(r) * (1 + self.LET_GO) * r * r / (r * r + self.LET_GO)

    def _suppress(self, x, raw):
        nb = self._nb
        n = self._noise(raw)
        k = self._k15
        self.noise_db = 10 * math.log10(max(n * k, 1e-12) / (FULL ** 2 / 2))
        if self.noise_db > -90:                  # (samples there at all)
            self._usual += min(max(0.03 * (self.noise_db - self._usual), -0.1), 0.1)
        X = np.fft.rfft(x * self._h2)
        P = np.abs(X) ** 2
        n *= float(np.sum(self._h2 ** 2) / np.sum(self._ha ** 2))      # to this window's scale
        pm = np.bincount(self._bm, weights=P[self._M], minlength=nb) / self._cm
        ps = np.bincount(self._bs, weights=P[self._S], minlength=nb) / self._cs
        em, es = np.maximum(pm - n, 0), np.maximum(ps - n, 0)
        if self._Pm is None:
            self._Pm, self._Ps = em, es
        self._Pm = self._Pm + self.SLOW * pm / (pm + 3 * n + 1e-20) * (em - self._Pm)
        self._Ps = self._Ps + self.SLOW * ps / (ps + 3 * n + 1e-20) * (es - self._Ps)
        g = []
        for e, p, slow, old, floor in ((em, pm, self._Pm, self._gm, self.FLOOR_M),
                                       (es, ps, self._Ps, self._gs, self.FLOOR_S)):
            s = self.NOW * np.minimum(e, 8 * slow + 1e-12) + (1 - self.NOW) * np.minimum(slow, 4 * p)
            v = np.maximum(self._gain(s / (s + n + 1e-20)), floor)
            if n * k < self._clean:
                v = np.ones(nb)
            g.append(np.where(v < old, v, old + self.OPEN * (v - old)))
        self._gm, self._gs = g
        top = self._ce > 2700
        self.activity += 0.1 * (1 - float(np.mean(self._gm[top])) - self.activity)
        self.stereo += 0.1 * (1 - float(np.mean(self._gs)) - self.stereo)
        if min(self._gm.min(), self._gs.min()) > 0.98:
            return x * self._ha
        G = np.ones(len(P))
        G[self._M] = np.interp(self._fm, self._ce, self._gm)
        G[self._S] = np.interp(self._fs, self._ce, self._gs)
        return np.fft.irfft(X * G, self.N2) * self._h2

    def _frame2(self, x, raw):
        """HOP2 samples through the suppressor."""
        H = self.HOP2
        self._x = np.concatenate([self._x[H:], x])
        self._raw = np.concatenate([self._raw[H:], raw])
        self._o2 += self._suppress(self._x, self._raw) if self.enabled else self._x * self._ha
        out = self._o2[:H].copy()
        self._o2 = np.concatenate([self._o2[H:], np.zeros(H)])
        return out

    def _frame(self, z, m):
        """HOP samples in, HOP out, delay later."""
        H = self.HOP
        self._z = np.concatenate([self._z[H:], z])
        self._m = np.concatenate([self._m[H:], m])
        x = self._m
        if self.enabled and self._noise(x[self.N // 4:self.N // 4 + self.N2]) * self._k15 > self._clean:
            x = self._rebuild(self._z, x)
        elif not self.enabled:
            self.activity *= 0.8
            self.stereo *= 0.8
        self._o += x * self._h
        a = self._o[:H].copy()
        self._o = np.concatenate([self._o[H:], np.zeros(H)])
        raw, h = self._m[:H], self.HOP2
        return np.concatenate([self._frame2(a[i:i + h], raw[i:i + h]) for i in range(0, H, h)])

    def process(self, z, m):
        """Channel IQ and the composite demodulated from it (as many of each) in; the composite
        without its static out, in whole hops, delay samples later."""
        self._in_z = np.concatenate([self._in_z, np.asarray(z, np.complex64)])
        self._in_m = np.concatenate([self._in_m, np.asarray(m, np.float32)])
        H, n, out = self.HOP, min(len(self._in_z), len(self._in_m)) // self.HOP, []
        for i in range(n):
            out.append(self._frame(self._in_z[i * H:(i + 1) * H], self._in_m[i * H:(i + 1) * H]))
        self._in_z, self._in_m = self._in_z[n * H:], self._in_m[n * H:]
        return np.concatenate(out).astype(np.float32) if out else np.zeros(0, np.float32)
