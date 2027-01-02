"""
radio/squelch.py - squelch for AM: the air band, CB (numpy; a Python block in the AM receiver)
==============================================================================================
Quiet until somebody transmits. An AM transmission is a carrier: a line in the channel's spectrum,
there from the moment the key is pressed, talking or not. Every 10 ms the strongest line within
REACH_HZ of the dial is held against the noise at the channel's own edges, in the same samples, so
the tuner's gain can move as it likes and nothing has to be learnt first.

The gate works on the samples, not on the window's clock: the dongle hands samples over in lumps of a
seventh of a second, and a gate moved between lumps would cut first words and let the noise
after the last one through. The audio reaches it some 40 ms behind the channel (the filters' and noise
reduction's delay), so it sees ahead: it opens once the carrier's level has settled (SETTLE), and
it has shut by the time the noise after a transmission arrives.
"""
import numpy as np

try:
    from gnuradio import gr
except ImportError:                      # the arithmetic still works for testing
    gr = None


class CarrierSquelchCore:
    LEVEL_DB  = (None, 4.0, 6.0, 8.0, 10.0, 13.0, 16.0, 19.0, 22.0, 25.0)   # level -> carrier over the
                                         # noise in 10 kHz; narrow FM's squelch has the same steps
    HYST_DB   = 3.0                      # shuts this far under where it opened
    HOP_S     = 0.01
    REACH_HZ  = 4000.0                   # a carrier this far off the dial still counts
    EDGE_HZ   = (6500.0, 11500.0)        # the noise is read here, either side: the quieter
    SETTLE    = 6                        # hops from the carrier's start to the gate's
    HANG      = 5                        # hops under the level before it's gone (a fade's dip isn't)
    RAMP_S    = 0.004

    def __init__(self, rate, lag):
        """lag: how many samples later than the channel the audio gets here."""
        self.rate, self.lag = rate, int(lag)
        self.hop = int(round(self.HOP_S * rate))
        self.n = 2 * self.hop            # 20 ms looks, a hop apart
        self._win = np.hanning(self.n)
        f = np.fft.fftfreq(self.n, 1.0 / rate)
        self._in = np.nonzero(np.abs(f) <= self.REACH_HZ)[0]
        self._in = self._in[np.argsort(f[self._in])]
        a, b = self.EDGE_HZ
        self._lo, self._hi = (f <= -a) & (f >= -b), (f >= a) & (f <= b)
        self._wp = float(np.sum(self._win ** 2)) * rate       # |FFT|^2 to power per Hz
        self._wl = float(np.sum(self._win ** 2)) * self.n     # ...and a line's three bins to its power
        self.level = 0
        self.reset()

    def reset(self):
        """A new channel: shut until a carrier is heard on it."""
        self.open = False                # a carrier there, as of the latest samples
        self.cn_db = -20.0               # its strength over the noise in 10 kHz, the latest look
        self._ch = np.zeros(self.n, np.complex64)
        self._in_ch = np.zeros(0, np.complex64)
        self._under = 0                  # hops in a row under the level
        self._age = 0                    # hops since it opened
        r = self.lag % self.hop          # the gate for each hop, by channel time: shut for lag samples
        self._gate = [0.0] * (self.lag // self.hop + (r > 0))
        self._k = 0.0
        self._past = (self.hop - r) % self.hop                # samples of the first one gone by

    def _look(self):
        """The strongest line against the noise beside it, dB in 10 kHz."""
        P = np.abs(np.fft.fft(self._ch * self._win)) ** 2
        n0 = min(float(np.median(P[self._lo])), float(np.median(P[self._hi]))) / np.log(2) / self._wp
        L = P[self._in]
        i = min(max(int(np.argmax(L)), 1), len(L) - 2)
        line = float(L[i - 1] + L[i] + L[i + 1]) / self._wl
        line -= 3 * n0 * self.rate / self.n                   # (the noise under it)
        return 10 * np.log10(max(line, 1e-20) / max(n0 * 1e4, 1e-20)) if n0 > 0 else -20.0

    def _step(self, x):
        """One hop of the channel: is somebody there?"""
        self._ch = np.concatenate([self._ch[self.hop:], x])
        q = self.cn_db = float(np.clip(self._look(), -20.0, 80.0))
        thr = self.LEVEL_DB[self.level]
        if not self.open:
            if q >= thr:
                self.open, self._under, self._age = True, 0, 0
        elif q >= thr - self.HYST_DB:
            self._under = 0
        else:
            self._under += 1
            if self._under >= self.HANG:
                self.open = False
                for i in range(1, min(self._under, len(self._gate)) + 1):   # shut from where it went,
                    self._gate[-i] = 0.0                                    # as far as not yet played
        self._age += self.open
        self._gate.append(1.0 if self.open and self._age > self.SETTLE else 0.0)

    def process(self, ch, audio):
        """ch: the channel (complex); audio: (chans, n), the same number of samples, lag behind it.
        The audio through the gate. Level 0: as it came."""
        n = audio.shape[1]
        if self.level == 0:
            if self.open or self._k != 1.0 or len(self._in_ch):
                self.reset()
                self._k = 1.0
            return audio
        self._in_ch = np.concatenate([self._in_ch, ch])
        k = self.hop
        while len(self._in_ch) >= k:
            self._step(self._in_ch[:k])
            self._in_ch = self._in_ch[k:]
        want = np.empty(n)                                    # the gate each audio sample falls under
        i = 0
        while i < n:
            m = min(n - i, k - self._past)
            want[i:i + m] = self._gate[0]
            self._past += m
            i += m
            if self._past == k:
                self._past = 0
                if len(self._gate) > 1:
                    self._gate.pop(0)
        g = self._ramp(want)
        return audio * g

    def _ramp(self, want):
        """Toward want by no more than a RAMP_S ramp a sample."""
        if np.all(want == self._k):
            return want
        step, out, k, i = 1.0 / (self.RAMP_S * self.rate), np.empty(len(want)), self._k, 0
        edges = np.concatenate([np.nonzero(np.diff(want))[0] + 1, [len(want)]])
        for e in edges:                                       # a stretch of one aim at a time
            w = want[i]
            r = k + np.sign(w - k) * step * np.arange(1, e - i + 1)
            r = np.clip(r, min(k, w), max(k, w))
            out[i:e], k, i = r, float(r[-1]), e
        self._k = k
        return out


if gr is not None:
    class CarrierSquelchBlock(gr.sync_block):
        """In: left, right, the channel. Out: left and right through the gate."""

        def __init__(self, rate, lag):
            gr.sync_block.__init__(self, 'am_squelch', [np.float32, np.float32, np.complex64], [np.float32] * 2)
            self.core = CarrierSquelchCore(rate, lag)
            self.level, self.fresh = 0, False

        def work(self, ins, outs):
            c = self.core                # (told from other threads, done in this one)
            if self.fresh:
                self.fresh = False
                c.reset()
            c.level = self.level
            y = c.process(ins[2], np.array([ins[0], ins[1]])) if c.level or c._k != 1.0 else ins[:2]
            outs[0][:], outs[1][:] = y[0], y[1]
            return len(outs[0])
