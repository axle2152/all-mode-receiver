"""
radio/fm/sca.py - SCA: the programs under an FM station's program (numpy, no GNU Radio)
======================================================================================
Some FM stations send another program on a subcarrier above their stereo: a radio reading service
for blind listeners, a second language, background music. It is a small FM signal of its own
inside the composite, at 67 or 92 kHz: about +/-6 kHz deviation, audio to about 5 kHz, a tenth of the
station's modulation.

ScaDecoder takes the composite (240 ksps) twice, as received and as the echo canceller made it, and

  listens   all the time, at both places, in both: a subcarrier is there if it holds a steady envelope
            (FM does; noise and the main program's splatter don't) and stands clear of the noise
            in the stretches of the composite where nobody sends. The steadiness tells the two
            apart by far: on a station with one (90.1, January 2027, in noise) it reads 1.5 to
            1.8, on noise 1.96 and up, on stations without one 2.06 and up; a pure carrier is 1.
  plays     the one selected, from whichever composite has it better: against an echo that's the
            canceller's; on a merely noisy station the canceller quiets the main program by
            trimming the channel's edges, and the subcarrier goes with them (6.5% to under 1% on
            90.1). Shifted to zero, down to 48 ksps, filtered to its own width (RDS ends 7.6 kHz
            under the 67 kHz one), demodulated, de-emphasized, cut at 5 kHz, its hiss reduced
            (radio/nr.py, told the noise), and muted while there's no subcarrier.

FM's noise rises with frequency in the composite, so up here there's far more of it than under the
main program, on a signal a tenth the size: an SCA needs a much stronger station than stereo does.
"""
import math

import numpy as np

FULL = 1.8                                        # composite units: 75 kHz deviation


def lowpass(cut, width, rate, gain=1.0):
    """Windowed-sinc taps: -6 dB at cut, down in width (Hamming), an odd number of them."""
    n = int(round(3.3 * rate / width)) | 1
    k = np.arange(n) - (n - 1) / 2
    h = np.sinc(2 * cut / rate * k) * np.hamming(n)
    return gain * h / h.sum()


class Fir:
    """An FIR filter that carries on from call to call, taking one sample in dec."""

    def __init__(self, h, dec=1, dtype=np.complex64):
        self.h, self.dec = np.asarray(h, np.float32), dec
        self.tail = np.zeros(len(h) - 1, dtype)

    def __call__(self, x):
        """x: a multiple of dec samples; len(x) / dec out."""
        v = np.concatenate([self.tail, x])
        self.tail = v[len(v) - len(self.tail):]
        if self.dec == 1:
            return np.convolve(v, self.h, 'valid')
        w = np.lib.stride_tricks.sliding_window_view(v, len(self.h))[self.dec - 1::self.dec]
        return w @ self.h[::-1]


CHANNELS = {67: 67000.0, 92: 92000.0}             # name -> Hz


class Ear:
    """Listens to one composite for the subcarriers, LOOK_S at a time, without a break."""
    LOOK_S   = 0.2
    LOOKS    = 5                                  # the median of this many counts: a burst can't linger
    HALF_HZ, EDGE_HZ = 6000.0, 1800.0             # what's listened to either side of a subcarrier's middle
    BLOCK_S  = 0.01                               # steadiness is taken over this long at a time
    EMPTY    = ((76000.0, 82000.0), (101000.0, 106000.0))    # nobody sends here (Hz)
    STEADY, UNSTEADY = 1.85, 1.92                 # mean fourth power over squared mean power: found, lost
    CN_DB, CN_LOST_DB = 3.0, 1.0                  # over the noise in its own width: found, lost
    MIN_PCT  = 1.5                                # injection (percent of 75 kHz)
    OFF_HZ   = 2500.0                             # centred within this
    FIND_N, LOSE_N = 2, 8                         # medians that must agree: found, gone

    def __init__(self, rate, demod_rate=None):
        """rate: the composite's; demod_rate: the rate it was demodulated at, if another."""
        self.demod_rate = demod_rate or rate
        self.rate, self.n = rate, int(round(self.LOOK_S * rate))
        self.m = self.n // 10                     # samples a look after its channel is cut out (24 ksps)
        self.bin = rate / self.n                  # Hz
        f = np.arange(self.n // 2 + 1) * self.bin
        self._empty = [((f >= a) & (f < b), (79e3 / ((a + b) / 2)) ** 2) for a, b in self.EMPTY]
        k = np.arange(-self.m // 2, self.m // 2)
        w = np.clip((self.HALF_HZ + self.EDGE_HZ / 2 - np.abs(k * self.bin)) / self.EDGE_HZ, 0, 1)
        self._w, self._k = np.sin(np.pi / 2 * w), k % self.m
        self.width = float(np.sum(self._w ** 2)) * self.bin       # of noise it takes in (Hz)
        self._mid = {c: int(round(fc / self.bin)) for c, fc in CHANNELS.items()}
        self.reset()

    def reset(self):
        self.there = {c: False for c in CHANNELS}
        self.level = {c: 0.0 for c in CHANNELS}           # injection, percent of 75 kHz
        self.cn_db = {c: -20.0 for c in CHANNELS}         # over the noise in its own width
        self.steady = {c: 3.0 for c in CHANNELS}          # 1 a pure carrier, 2 noise
        self.offset_hz = {c: 0.0 for c in CHANNELS}
        self._looks = {c: [] for c in CHANNELS}
        self._run = {c: 0 for c in CHANNELS}
        self._parts, self._have = [], 0

    def hear(self, x):
        """x: the next of the composite. True when that completed a look."""
        self._parts.append(np.array(x, np.float32))
        self._have += len(x)
        if self._have < self.n:
            return False
        v = np.concatenate(self._parts)
        self._parts, self._have = [v[self.n:]], len(v) - self.n
        X = np.fft.rfft(v[:self.n]) / self.n
        P = X.real ** 2 + X.imag ** 2
        # the noise at 79 kHz, a bin, from the quieter empty stretch, following f squared
        n0 = min(float(np.mean(P[sel])) * k for sel, k in self._empty)
        for c, fc in CHANNELS.items():
            self._look(c, X[self._mid[c] - self.m // 2:self._mid[c] + self.m // 2] * self._w, n0 * (fc / 79e3) ** 2)
        return True

    def _look(self, c, Y, n0):
        Z = np.zeros(self.m, np.complex128)
        Z[self._k] = Y
        z = np.fft.ifft(Z) * self.m
        p = z.real ** 2 + z.imag ** 2
        total, noise = float(p.mean()), n0 * float(np.sum(self._w ** 2))
        b = p[:len(p) // self._blk() * self._blk()].reshape(-1, self._blk())
        kurt = float(np.mean((b * b).mean(axis=1) / np.maximum(b.mean(axis=1), 1e-20) ** 2))
        d = np.angle(z[1:] * np.conj(z[:-1]))
        off = float(np.sum(d * p[1:]) / max(np.sum(p[1:]), 1e-20)) * self.m * self.bin / (2 * np.pi)
        self._looks[c] = (self._looks[c] + [(total, noise, kurt, off)])[-self.LOOKS:]
        if len(self._looks[c]) < 3:
            return
        total, noise, kurt, off = np.median(self._looks[c], axis=0)
        own = max(total - noise, 0.0)
        self.cn_db[c] = max(10 * math.log10(max(own, 1e-20) / max(noise, 1e-20)), -20.0)
        # (the demodulator reads the change across a sample: less of it, the higher the frequency)
        self.level[c] = 100 * 2 * math.sqrt(own) / FULL / float(np.sinc(CHANNELS[c] / self.demod_rate))
        self.steady[c], self.offset_hz[c] = float(kurt), float(off)
        there = self.there[c]
        ok = (kurt < (self.UNSTEADY if there else self.STEADY)
              and self.cn_db[c] >= (self.CN_LOST_DB if there else self.CN_DB)
              and self.level[c] >= self.MIN_PCT and abs(off) <= self.OFF_HZ)
        r = self._run[c]
        self._run[c] = max(r, 0) + 1 if ok else min(r, 0) - 1
        if self._run[c] >= self.FIND_N:
            self.there[c] = True
        elif self._run[c] <= -self.LOSE_N:
            self.there[c] = False

    def _blk(self):
        return int(round(self.BLOCK_S * self.m * self.bin))


class ScaDecoder:
    CHANNELS = CHANNELS
    HALF_HZ  = {67: 7600.0, 92: 7200.0}           # each one's filter, -6 dB: RDS under the first; tight for
                                                  # the second, whose noise is the most (9.5 kHz: twice the clicks)
    EDGE_HZ  = {67: 1800.0, 92: 3000.0}           # ...and how fast it falls
    DEC      = 5                                  # 240 -> 48 ksps
    DEV_HZ   = 6000.0                             # this deviation plays at full level
    TOP_HZ   = 5000.0                             # audio
    LEVEL    = 0.9                                # the main program at 75 kHz deviation: this
    # playing
    NR_DB    = 10.0                               # noise reduction, at most
    HISS     = 0.55                               # the hiss against the textbook's (measured)
    CLICKS   = 0.8                                # ...and the clicks
    BY_STEADY = 0.5                               # rho: this much from the steadiness, the rest from the noise
                                                  # in the empty stretches (either alone over- or undershoots)
    SWING_HZ = 1200.0                             # a program's average deviation: it brings on more clicks
    BETTER   = 0.06                               # steadier by this in the other composite: play that one
    FADE     = 0.02                               # the mute opens and shuts over this (s)

    def __init__(self, rate=240000, nr=None, raw_rate=None):
        """raw_rate: the rate the composite as received was demodulated at, if not rate; nr: a noise reducer for 48 ksps mono (radio/nr.py's core), or None."""
        self.rate, self.out_rate = rate, rate // self.DEC
        self.nr, self.nr_on = nr, True
        self._first = lowpass(24000.0, 28000.0, rate)         # nothing past 38 kHz folds in
        self._own = {c: lowpass(self.HALF_HZ[c], self.EDGE_HZ[c], self.out_rate) for c in self.CHANNELS}
        self.ears = (Ear(rate), Ear(rate, raw_rate))    # the composite as the canceller made it, and as received
        self.set_deemphasis(150.0)
        self.selected = None
        self.reset()

    def set_deemphasis(self, us):
        """150 us is the usual for an SCA; some use the main program's 75."""
        self.deemph_us = float(us)
        k = np.arange(int(8e-6 * us * self.out_rate) + 1)
        de = np.exp(-k / (us * 1e-6 * self.out_rate))
        de /= de.sum()
        self._h_audio = np.convolve(lowpass(self.TOP_HZ + 300, 1200.0, self.out_rate), de)
        self._chain = None

    def reset(self):
        """A new station."""
        for e in self.ears:
            e.reset()
        self._next = None
        self.src = 1                          # which composite the one playing is taken from
        self._chain = None
        self._k = 0.0

    def select(self, channel):
        """67, 92, or None: silence, and hardly any work."""
        if channel != self.selected:
            self.selected = channel if channel in self.CHANNELS else None
            self._chain, self._k, self._next = None, 0.0, None
            if self.selected is not None:
                self.src = self.best(self.selected)

    # ---- is there one?
    def best(self, c):
        """The ear that hears channel c better: as received, unless the other is clearly steadier."""
        eq, raw = self.ears
        if eq.there[c] != raw.there[c]:
            return 0 if eq.there[c] else 1
        now = self.src if c == self.selected else 1
        return 1 - now if self.ears[1 - now].steady[c] < self.ears[now].steady[c] - self.BETTER else now

    @property
    def there(self):
        return {c: any(e.there[c] for e in self.ears) for c in CHANNELS}

    @property
    def level(self):
        return {c: self.ears[self.best(c)].level[c] for c in CHANNELS}

    @property
    def cn_db(self):
        return {c: self.ears[self.best(c)].cn_db[c] for c in CHANNELS}

    def _listen(self, x, raw, eq_in):
        new = self.ears[1].hear(raw)
        if eq_in:
            new = self.ears[0].hear(x) or new
        elif self.ears[0]._looks[67] or self.ears[0]._have:
            self.ears[0].reset()              # the canceller is out: nothing of its own to hear
        c = self.selected
        if not new or c is None:
            return
        src = self.best(c)
        if src != self.src and self._k > 0:   # change over in silence: the mute shuts, then opens on it
            self._next = src
        elif src != self.src:
            self.src, self._chain = src, None
        if self.nr is not None:
            self._tell_noise(c, self.ears[self.src])

    def _tell_noise(self, c, ear):
        """The noise to expect in the audio, from how well the subcarrier stands (rho, its power over
        what disturbs it, in its own width: BY_STEADY). Two kinds: hiss, which rises as f squared, and the clicks
        of an FM signal near its noise (S. O. Rice, 1963: each a whole turn of phase, so as strong at
        low frequencies as high). On a poor subcarrier the clicks are nearly all there is below 1 kHz:
        told of the hiss alone, the noise reduction let them through."""
        r = math.sqrt(max(2.0 - ear.steady[c], 1e-3))
        heard, mine = ear.width, float(np.sum(self._own[c] ** 2)) * self.out_rate         # Hz
        rho = min(r / max(1.0 - r, 1e-3), 1e3)
        rho = (rho ** self.BY_STEADY * 10 ** (ear.cn_db[c] / 10 * (1 - self.BY_STEADY))) * heard / mine
        f = self.nr.f
        hiss = self.HISS * f * f / (rho * mine)                                   # Hz^2 per Hz, two-sided
        clicks = self.CLICKS * (mine / math.sqrt(12) * math.erfc(math.sqrt(rho)) + self.SWING_HZ * math.exp(-rho))
        H = np.abs(np.fft.rfft(self._h_audio, 2 * (len(f) - 1))) ** 2
        inside = f < self.HALF_HZ[c]
        self.nr.set_noise(np.where(inside, hiss + clicks, 0.0) * H * (self.LEVEL / self.DEV_HZ) ** 2)
        self.nr.depth_db = self.NR_DB if self.nr_on and rho < 1e3 else 0.0

    # ---- play it
    def process(self, x, raw=None, eq_in=True):
        """The composite in, a multiple of DEC samples, as the echo canceller made it (eq_in: it's at
        work) and as received; the selected program out at 48 ksps (silence with none selected, or
        none there)."""
        x = np.asarray(x, np.float32)
        raw = x if raw is None else np.asarray(raw, np.float32)
        self._listen(x, raw, eq_in and raw is not x)
        x = (x, raw)[self.src]
        n = len(x) // self.DEC
        c = self.selected
        if c is None:
            return np.zeros(n, np.float32)
        if self._chain is None:
            self._chain = (Fir(self._first, self.DEC), Fir(self._own[c]), Fir(self._h_audio, dtype=np.float32))
            self._ph, self._last = 0.0, 0j
        step = 2 * math.pi * self.CHANNELS[c] / self.rate
        lo = np.exp(-1j * (self._ph + step * np.arange(len(x)))).astype(np.complex64)
        self._ph = (self._ph + step * len(x)) % (2 * math.pi)
        first, own, audio = self._chain
        z = own(first(x * lo))
        d = np.angle(z * np.conj(np.concatenate([[self._last], z[:-1]]))) * self.out_rate / (2 * math.pi)
        self._last = z[-1]
        y = audio((d * self.LEVEL / self.DEV_HZ).astype(np.float32))
        if self.nr is not None:
            y = self.nr.process(y)[0]
        want = 1.0 if self._next is None and self.there[c] else 0.0
        if self._k != want or want < 1.0:
            step = 1.0 / (self.FADE * self.out_rate)
            k = self._k + np.sign(want - self._k) * step * np.arange(1, n + 1)
            k = np.clip(k, min(self._k, want), max(self._k, want))
            self._k = float(k[-1])
            y = y * k
        if self._next is not None and self._k == 0.0:
            self.src, self._next, self._chain = self._next, None, None
        return np.clip(y, -0.95, 0.95).astype(np.float32)
