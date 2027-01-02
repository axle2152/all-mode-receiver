"""
radio/squelch.py - squelch: quiet until somebody transmits (numpy; in the receivers' Python blocks)
===================================================================================================
Gate           what both share: a gate that works on the samples, not on the window's clock. The dongle
               hands samples over in lumps of a seventh of a second, and a gate moved between lumps
               cuts first words and lets the noise after the last one through (the "tail", 20 to 200
               ms of it on narrow FM). The audio comes `lag` samples behind what the squelch listens to
               (the filters' delay), so it sees ahead, and has shut by the time the noise arrives.

NoiseSquelch   narrow FM: the discriminator's noise just above the voice band, against what it reads
               with no station at all. It opens with the first word and shuts with the last.

CarrierSquelch AM: the air band, CB. A transmission there is a carrier: a line in the channel's
               spectrum, there from the moment the key is pressed, talking or not. Every 10 ms the
               strongest line within REACH_HZ of the dial is held against the noise at the
               channel's own edges, in the same samples, so the tuner's gain can move as it likes and
               nothing has to be learnt first. It opens once the carrier's level has settled (SETTLE).
"""
import numpy as np

try:
    from gnuradio import gr
except ImportError:                      # the arithmetic still works for testing
    gr = None


LEVEL_DB = (None, 4.0, 6.0, 8.0, 10.0, 13.0, 16.0, 19.0, 22.0, 25.0)     # level -> dB of C/N: opens there,
HYST_DB  = 3.0                                                            # shuts this far under


class Gate:
    """The gate for each hop of what the squelch listens to, held until the audio, lag samples later,
    gets there. A subclass decides hop by hop (_step, which appends to _gate)."""
    RAMP_S = 0.004

    def __init__(self, rate, lag, hop):
        self.rate, self.lag, self.hop = rate, int(lag), hop
        self.level = 0                   # 0: open, all passes
        self.reset()

    def reset(self):
        """A new channel: shut until somebody is heard on it."""
        self.open = False                # somebody there, as of the latest samples
        self._under = 0                  # hops in a row under the level
        self._in = None                  # what's listened to, short of a hop
        r = self.lag % self.hop          # the gate for each hop, by its time: shut for lag samples
        self._gate = [0.0] * (self.lag // self.hop + (r > 0))
        self._past = (self.hop - r) % self.hop                # samples of the first one gone by
        self._k = 0.0

    def _shut_from(self, hops):
        """Gone: shut from that many hops back, as far as not yet played."""
        self.open = False
        for i in range(1, min(hops, len(self._gate)) + 1):
            self._gate[-i] = 0.0

    def process(self, heard, audio):
        """heard: what the squelch listens to; audio: (chans, n), as many samples, lag behind it. The
        audio through the gate. Level 0: as it came."""
        n = audio.shape[1]
        if not self.on():
            if self.open or self._k != 1.0 or self._in is not None:
                self.reset()
                self._k = 1.0
            return audio
        x = heard if self._in is None else np.concatenate([self._in, heard])
        k = self.hop
        for i in range(0, len(x) - k + 1, k):
            self._step(x[i:i + k])
        self._in = x[len(x) // k * k:].copy()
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
        return audio * self._ramp(want)

    def on(self):
        return self.level > 0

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


class NoiseSquelchCore(Gate):
    HOP_S = 0.005
    OVER  = 2                            # hops over the level before it opens (from the first of them)
    VOTE  = (5, 7)                       # gone when this many of the last so many hops are under it (a
                                         # flutter's dip isn't; nor does noise's own wandering save it)
    LEAST_DB = 2.0                       # it never waits for the quieting to fall under this: noise
                                         # alone reads 0 to 1.5

    def __init__(self, rate, lag):
        self.ref = 1.0                   # the noise band's mean square with no station at all
        self.hold = False                # just tuned: nobody is heard yet
        self.tone_on = False             # tone squelch: only while tone_ok
        self.tone_ok = False
        Gate.__init__(self, rate, lag, int(round(self.HOP_S * rate)))

    def reset(self):
        Gate.reset(self)
        self.q_db = 0.0                  # quieting, dB: the C/N in 12.5 kHz, the latest look (10 ms)
        self._last = None                # the hop before's mean square
        self._over = 0
        self._hops = []                  # the last hops' own quieting (dB)

    def on(self):
        return self.level > 0 or self.tone_on

    def _step(self, sq):
        """One hop of the noise band, squared."""
        p = float(np.mean(sq))
        m = p if self._last is None else 0.5 * (p + self._last)
        self._last = p
        q = self.q_db = float(np.clip(10 * np.log10(self.ref / max(m, 1e-12)), 0.0, 60.0))
        now = float(np.clip(10 * np.log10(self.ref / max(p, 1e-12)), 0.0, 60.0))    # this hop alone
        thr = LEVEL_DB[self.level] or 0.0
        play = 1.0 if not self.tone_on or self.tone_ok else 0.0
        if self.hold:
            self.open, self._over = False, 0
        elif not self.open:
            self._over = self._over + 1 if q >= thr else 0
            if self._over >= self.OVER:
                self.open, self._over, self._hops = True, 0, []
                for i in range(1, min(self.OVER, len(self._gate) + 1)):
                    self._gate[-i] = play
        elif thr:
            shut = max(thr - HYST_DB, self.LEAST_DB)
            self._hops = (self._hops + [now])[-self.VOTE[1]:]
            if now < shut and sum(h < shut for h in self._hops) >= self.VOTE[0]:
                back = 0                                      # from where the noise began
                while back < len(self._hops) and self._hops[-1 - back] < thr + 1.0:
                    back += 1
                self._shut_from(back)
        self._gate.append(play if self.open else 0.0)


class CarrierSquelchCore(Gate):
    HOP_S     = 0.01
    REACH_HZ  = 4000.0                   # a carrier this far off the dial still counts
    EDGE_HZ   = (6500.0, 11500.0)        # the noise is read here, either side: the quieter
    SETTLE    = 6                        # hops from the carrier's start to the gate's
    HANG      = 5                        # hops under the level before it's gone (a fade's dip isn't)

    def __init__(self, rate, lag):
        """lag: how many samples later than the channel the audio gets here."""
        hop = int(round(self.HOP_S * rate))
        self.n = 2 * hop                 # 20 ms looks, a hop apart
        self._win = np.hanning(self.n)
        f = np.fft.fftfreq(self.n, 1.0 / rate)
        near = np.nonzero(np.abs(f) <= self.REACH_HZ)[0]
        self._near = near[np.argsort(f[near])]
        a, b = self.EDGE_HZ
        self._lo, self._hi = (f <= -a) & (f >= -b), (f >= a) & (f <= b)
        self._wp = float(np.sum(self._win ** 2)) * rate       # |FFT|^2 to power per Hz
        self._wl = float(np.sum(self._win ** 2)) * self.n     # ...and a line's three bins to its power
        Gate.__init__(self, rate, lag, hop)

    def reset(self):
        Gate.reset(self)
        self.cn_db = -20.0               # its strength over the noise in 10 kHz, the latest look
        self._ch = np.zeros(self.n, np.complex64)
        self._age = 0                    # hops since it opened

    def _look(self):
        """The strongest line against the noise beside it, dB in 10 kHz."""
        P = np.abs(np.fft.fft(self._ch * self._win)) ** 2
        n0 = min(float(np.median(P[self._lo])), float(np.median(P[self._hi]))) / np.log(2) / self._wp
        L = P[self._near]
        i = min(max(int(np.argmax(L)), 1), len(L) - 2)
        line = float(L[i - 1] + L[i] + L[i + 1]) / self._wl
        line -= 3 * n0 * self.rate / self.n                   # (the noise under it)
        return 10 * np.log10(max(line, 1e-20) / max(n0 * 1e4, 1e-20)) if n0 > 0 else -20.0

    def _step(self, x):
        """One hop of the channel: is somebody there?"""
        self._ch = np.concatenate([self._ch[self.hop:], x])
        q = self.cn_db = float(np.clip(self._look(), -20.0, 80.0))
        thr = LEVEL_DB[self.level]
        if not self.open:
            if q >= thr:
                self.open, self._under, self._age = True, 0, 0
        elif q >= thr - HYST_DB:
            self._under = 0
        else:
            self._under += 1
            if self._under >= self.HANG:
                self._shut_from(self._under)
        self._age += self.open
        self._gate.append(1.0 if self.open and self._age > self.SETTLE else 0.0)


if gr is not None:
    class SquelchBlock(gr.sync_block):
        """In: the audio (chans of it), then what the squelch listens to. Out: the audio through the
        gate. Settings are told to it from other threads and taken up in its own: level, and anything
        in `tell` (attributes of the core)."""

        def __init__(self, name, core, chans, heard):
            gr.sync_block.__init__(self, name, [np.float32] * chans + [heard], [np.float32] * chans)
            self.core, self.chans = core, chans
            self.level, self.fresh, self.tell = 0, False, {}
            self.set_output_multiple(int(core.rate) // 100)

        def work(self, ins, outs):
            c, k = self.core, self.chans
            if self.fresh:
                self.fresh = False
                c.reset()
            c.level = self.level
            for name, v in list(self.tell.items()):
                setattr(c, name, v)
            y = c.process(ins[k], np.array(ins[:k])) if c.on() or c._k != 1.0 else ins[:k]
            for i in range(k):
                outs[i][:] = y[i]
            return len(outs[0])
