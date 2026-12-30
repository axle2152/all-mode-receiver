"""
radio/fm/sca.py - SCA: the programs under an FM station's program (numpy, no GNU Radio)
======================================================================================
Some FM stations send another program on a subcarrier above their stereo: a radio reading service
for blind listeners, a second language, background music. It is a small FM signal of its own
inside the composite, at 67 or 92 kHz: about +/-6 kHz deviation, audio to about 5 kHz, a tenth of the
station's modulation.

ScaDecoder takes the composite as the FM demodulator made it (240 ksps) and

  listens   five times a second, at both places: a subcarrier is there if it stands clear of the
            noise, holds a steady envelope (FM does, noise doesn't) and is centred where it should
            be. The noise is measured in the stretches of the composite where nobody sends.
  plays     the one selected: shifted to zero, down to 48 ksps, filtered to its own width (RDS ends
            7.6 kHz under the 67 kHz one), demodulated, de-emphasized, cut at 5 kHz, its hiss
            reduced (radio/nr.py, told the noise), and muted while there's no subcarrier.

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


class ScaDecoder:
    CHANNELS = {67: 67000.0, 92: 92000.0}         # name -> Hz
    HALF_HZ  = {67: 7600.0, 92: 9500.0}           # each one's filter, -6 dB: RDS under the first
    EDGE_HZ  = {67: 1800.0, 92: 3000.0}           # ...and how fast it falls
    DEC      = 5                                  # 240 -> 48 ksps
    DEV_HZ   = 6000.0                             # this deviation plays at full level
    TOP_HZ   = 5000.0                             # audio
    LEVEL    = 0.9                                # the main program at 75 kHz deviation: this
    # listening
    LOOK_S   = 0.2
    LOOK_N   = 9600                               # 40 ms a look
    LOOKS    = 5                                  # the median of this many counts: a burst can't linger
    EMPTY    = ((76000.0, 82000.0), (101000.0, 106000.0))    # nobody sends here (Hz)
    CN_DB    = 7.0                                # this far over the noise in its own width...
    CIRCLE_DB = 2.0                               # ...with an envelope this steady (noise: -20)
    MIN_PCT  = 3.0                                # ...and this much injection (percent of 75 kHz)
    OFF_HZ   = 2500.0                             # ...centred within this
    FIND_N, LOSE_N = 3, 6                         # looks that must agree: found, gone
    # playing
    NR_DB    = 10.0                               # hiss reduction, at most
    FADE     = 0.02                               # the mute opens and shuts over this (s)

    def __init__(self, rate=240000, nr=None):
        """nr: a noise reducer for 48 ksps mono (radio/nr.py's core), or None."""
        self.rate, self.out_rate = rate, rate // self.DEC
        self.nr, self.nr_on = nr, True
        self._first = lowpass(24000.0, 28000.0, rate)         # nothing past 38 kHz folds in
        self._own = {c: lowpass(self.HALF_HZ[c], self.EDGE_HZ[c], self.out_rate) for c in self.CHANNELS}
        self._win = np.hanning(self.LOOK_N)
        self._f = np.fft.rfftfreq(self.LOOK_N, 1.0 / rate)
        self._wp = float(np.sum(self._win ** 2)) * rate / 2   # |FFT|^2 to power per Hz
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
        self.there = {c: False for c in self.CHANNELS}
        self.level = {c: 0.0 for c in self.CHANNELS}          # injection, percent of 75 kHz
        self.cn_db = {c: -20.0 for c in self.CHANNELS}        # over the noise in its own width
        self.circle_db = {c: -20.0 for c in self.CHANNELS}
        self.offset_hz = {c: 0.0 for c in self.CHANNELS}
        self._looks = {c: [] for c in self.CHANNELS}
        self._run = {c: 0 for c in self.CHANNELS}
        self._look = np.zeros(0, np.float32)
        self._skip = 0
        self._chain = None
        self._k = 0.0

    def select(self, channel):
        """67, 92, or None: silence, and hardly any work."""
        if channel != self.selected:
            self.selected = channel if channel in self.CHANNELS else None
            self._chain, self._k = None, 0.0

    # ---- is there one?
    def _listen(self, x):
        """A look at the composite every LOOK_S."""
        if self._skip > 0:
            self._skip -= len(x)
            return
        self._look = np.concatenate([self._look, x])
        if len(self._look) < self.LOOK_N:
            return
        v, self._look = self._look[:self.LOOK_N], np.zeros(0, np.float32)
        self._skip = int(self.LOOK_S * self.rate) - self.LOOK_N
        P = np.abs(np.fft.rfft(v * self._win)) ** 2 / self._wp
        # the noise at 79 kHz, from the quieter empty stretch, following f squared
        n0 = min(float(np.mean(P[(self._f >= a) & (self._f < b)])) * (79e3 / ((a + b) / 2)) ** 2
                 for a, b in self.EMPTY)
        t = np.arange(len(v)) / self.rate
        for c, fc in self.CHANNELS.items():
            z = np.convolve(v * np.exp(-2j * np.pi * fc * t), self._first, 'valid')[::self.DEC]
            z = np.convolve(z, self._own[c], 'valid')
            p = np.abs(z) ** 2
            width = float(np.sum(self._own[c] ** 2)) * self.out_rate
            m = np.array([p.mean(), (p * p).mean() / max(p.mean(), 1e-20) ** 2, n0 / 2 * (fc / 79e3) ** 2 * width,
                          np.mean(np.angle(z[1:] * np.conj(z[:-1])) * p[1:]) / max(p.mean(), 1e-20)])
            self._looks[c] = (self._looks[c] + [m])[-self.LOOKS:]
            a = np.median(self._looks[c], axis=0)
            s = math.sqrt(max(2 - a[1], 0.0))                # the steady part of its power
            self.circle_db[c] = max(10 * math.log10(max(s, 1e-20) / max(1 - s, 1e-20)), -20.0)
            own = max(a[0] - a[2], 0.0)
            self.cn_db[c] = max(10 * math.log10(max(own, 1e-20) / max(a[2], 1e-20)), -20.0)
            self.level[c] = 100 * 2 * math.sqrt(own) / FULL / float(np.sinc(fc / self.rate))   # (the
            # demodulator reads the change across a sample: less of it, the higher the frequency)
            self.offset_hz[c] = a[3] * self.out_rate / (2 * math.pi)
            ok = (self.cn_db[c] >= self.CN_DB and self.circle_db[c] >= self.CIRCLE_DB
                  and self.level[c] >= self.MIN_PCT and abs(self.offset_hz[c]) <= self.OFF_HZ)
            r = self._run[c]
            self._run[c] = max(r, 0) + 1 if ok else min(r, 0) - 1
            if self._run[c] >= self.FIND_N:
                self.there[c] = True
            elif self._run[c] <= -self.LOSE_N:
                self.there[c] = False
            if c == self.selected and self.nr is not None:
                self._tell_noise(a[2] / width, own)

    def _tell_noise(self, n0, own):
        """The hiss to expect in the audio: a carrier of power own in noise of density n0 (per Hz,
        two-sided) demodulates to frequency noise of f^2 n0 / own Hz^2 per Hz."""
        f = self.nr.f
        H = np.abs(np.fft.rfft(self._h_audio, 2 * (len(f) - 1))) ** 2
        inside = f < self.HALF_HZ[self.selected]
        self.nr.set_noise(np.where(inside, f * f * n0 / max(own, 1e-12), 0.0) * H * (self.LEVEL / self.DEV_HZ) ** 2)
        self.nr.depth_db = self.NR_DB if self.nr_on else 0.0

    # ---- play it
    def process(self, x):
        """The composite in, a multiple of DEC samples; the selected program out at 48 ksps (silence
        with none selected, or none there)."""
        x = np.asarray(x, np.float32)
        self._listen(x)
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
        want = 1.0 if self.there[c] else 0.0
        if self._k != want or want < 1.0:
            step = 1.0 / (self.FADE * self.out_rate)
            k = self._k + np.sign(want - self._k) * step * np.arange(1, n + 1)
            k = np.clip(k, min(self._k, want), max(self._k, want))
            self._k = float(k[-1])
            y = y * k
        return np.clip(y, -0.95, 0.95).astype(np.float32)
