"""
radio/hum.py - mains hum: found in the audio, then notched out
==============================================================
A dongle on a laptop's charger or a USB port shared with mains-powered gear hums: its supply
ripple modulates whatever it receives, so every station carries the same lines, at twice the
mains frequency and its multiples (120, 240, 360 Hz in North America; 100, 200, 300 Hz where the
mains is 50 Hz), on the envelope and the phase alike. The owner's recording (December 2026):
120 Hz at 2.6% of full modulation, 240 Hz 1.9%, 360 Hz 0.9%, 60 and 180 Hz weaker, on all four
stations heard.

HumFinderCore (numpy only; tests/test_hum.py runs it without GNU Radio) looks for those lines in
L+R, decimated to 4 kHz: 8 s windows (0.125 Hz bins) every 2 s, averaged over about 8 s, each
harmonic of 50 and 60 Hz up to 1 kHz measured against the spectrum 2 to 10 Hz either side. A line
LINE_DB over that in ON_N analyses running is hum; it stays hum until it falls under KEEP_DB in
OFF_N running. Each line must also sit where the mains puts it, within 0.1 Hz times its harmonic
number: music holds notes for seconds (a bass note at 49.7 Hz on the owner's station counted as
50 Hz hum before), but hardly ever that close to a mains harmonic (in concert pitch none of them
is a note), and a notch 2 Hz wide on a note that did would take next to nothing.

A family hums when its line at twice the mains (the rectifier's: 100 or 120 Hz) and another of
its own are lines, none louder than 15% modulation, so a test tone (1 kHz is 20 x 50 Hz) is never
taken for hum. The family with more lines of its own wins (300, 600 and 900 Hz belong to both, so
they don't decide it), and the mains frequency is measured from its lines, so the notches sit on
them; from then on its lines are looked for within 0.02 Hz times their harmonic number of where
that measure puts them. The first notches come about 12 s after the radio starts, and they stay
from station to station (the hum is the dongle's, not the station's) until the lines go.

The notches themselves are GNU Radio biquads in the receiver (radio/am.py), the same on L+R and
L-R, so the stereo separation holds.
"""
import math
import threading

import numpy as np

try:
    from gnuradio import gr
except ImportError:                      # the arithmetic still works for testing
    gr = None


class HumFinderCore:
    RATE = 4000                          # what it works at (the receiver decimates to it)
    WIN_S, HOP_S = 8.0, 2.0              # 0.125 Hz bins (4 s windows lost 120 Hz under the
                                         # program's bass half the time), an analysis every 2 s
    AVG = 0.25                           # each analysis' share of the running spectrum (about 8 s)
    LINE_DB = 6.0                        # a harmonic this far over its surroundings is a line...
    KEEP_DB = 4.0                        # ...and stays one down to this
    ON_N, OFF_N = 2, 3                   # analyses running, to start and to stop counting
    AROUND_HZ = (2.0, 10.0)              # a line's surroundings, either side
    MAINS = (50.0, 60.0)
    MAINS_TOL_HZ = 0.1                   # the grid holds its frequency closer than this (0.05 Hz
                                         # in North America and Europe day to day)...
    PEAK_TOL_HZ = 0.08                   # ...and a line's measured frequency is good to this: a
                                         # peak further than k x 0.1 + 0.08 Hz from harmonic k is
                                         # music (a bass note held at 49.7 Hz, on the owner's)
    TRACK_TOL_HZ = 0.02                  # once the mains is measured, k x this around k x mains
                                         # (k x 0.1 let the program's noise pass for lines up high)
    TOP_HZ = 1000.0                      # harmonics up to here
    MAX_AMP = 0.15                       # a line louder than 15% modulation is program (a test
                                         # tone), not hum (the owner's loudest: 4%)
    MAX = 6                              # at most this many lines (the strongest)

    def __init__(self, rate=RATE):
        self.rate = rate
        self.n, self.hop = int(self.WIN_S * rate), int(self.HOP_S * rate)
        self.w = np.hanning(self.n)
        self.wsum = float(np.sum(self.w))
        self.f = np.fft.rfftfreq(self.n, 1.0 / rate)
        self.df = self.f[1]
        self._lock = threading.Lock()
        self.cands = {m: [k * m for k in range(1, int(self.TOP_HZ // m) + 1)] for m in self.MAINS}
        other = {50.0: 60.0, 60.0: 50.0}
        self.shared = {m: [abs(h / other[m] - round(h / other[m])) * other[m] < 1.0 for h in self.cands[m]]
                       for m in self.MAINS}
        self.reset()

    def reset(self):
        """Forget everything heard (a new dongle, the filter turned on again)."""
        with self._lock:
            self.buf = np.zeros(0)
            self.P = None
            self.analyses = 0
            self.state = {m: [dict(on=False, run=0, over=-99.0, hz=h) for h in self.cands[m]] for m in self.MAINS}
            self.result = (None, None, ())   # (mains nominal, mains measured, ((Hz, dB over), ...))

    def process(self, x):
        """x: L+R at self.rate. Analyses as windows fill; the latest result in self.result."""
        x = np.asarray(x, np.float64)
        with self._lock:
            self.buf = np.concatenate([self.buf, x])
            while len(self.buf) >= self.n:
                self._analyse(self.buf[:self.n])
                self.buf = self.buf[self.hop:]

    def _peak(self, P, h, tol):
        """The line within tol of h: (dB over its surroundings, its frequency by parabola, its
        amplitude); -99 dB when the peak there lies further off than tol."""
        f, df = self.f, self.df
        near = np.nonzero(np.abs(f - h) <= tol + df)[0]
        i = int(near[np.argmax(P[near])])
        d = np.abs(f - h)
        around = P[(d >= self.AROUND_HZ[0]) & (d <= self.AROUND_HZ[1])]
        over = 10 * math.log10(max(P[i], 1e-30) / max(float(np.median(around)), 1e-30))
        hz = f[i]
        if 0 < i < len(P) - 1:
            a, b, c = (math.log(max(v, 1e-30)) for v in (P[i - 1], P[i], P[i + 1]))
            den = a - 2 * b + c
            if den < 0:
                hz += 0.5 * (a - c) / den * df
        amp = 2 * math.sqrt(P[i]) / self.wsum
        return (over if abs(hz - h) <= tol else -99.0), hz, amp

    def _analyse(self, x):
        X = np.fft.rfft((x - np.mean(x)) * self.w)
        Pn = X.real * X.real + X.imag * X.imag
        self.P = Pn if self.P is None else self.P + self.AVG * (Pn - self.P)
        self.analyses += 1
        if self.analyses < self.ON_N:              # the average needs a second window first
            return
        for m in self.MAINS:
            known = m == self.result[0]
            mains, tol = (self.result[1], self.TRACK_TOL_HZ) if known else (m, self.MAINS_TOL_HZ)
            for st, h in zip(self.state[m], self.cands[m]):
                k = h / m
                st['over'], st['hz'], amp = self._peak(self.P, k * mains, k * tol + self.PEAK_TOL_HZ)
                hit = amp <= self.MAX_AMP and st['over'] >= (self.KEEP_DB if st['on'] else self.LINE_DB)
                if hit == st['on']:
                    st['run'] = 0
                else:
                    st['run'] += 1
                    if st['run'] >= (self.OFF_N if st['on'] else self.ON_N):
                        st['on'], st['run'] = hit, 0
        own = {m: sum(st['on'] and not sh for st, sh in zip(self.state[m], self.shared[m])) for m in self.MAINS}
        hums = [m for m in self.MAINS if self.state[m][1]['on'] and own[m] >= 2]   # 2 x mains and one more
        if not hums:
            self.result = (None, None, ())
            return
        best = max(hums, key=lambda m: (own[m], sum(st['on'] for st in self.state[m])))
        lines = [(st, h) for st, h in zip(self.state[best], self.cands[best]) if st['on']]
        lines = sorted(lines, key=lambda sh: -sh[0]['over'])[:self.MAX]
        wts = [10 ** (st['over'] / 10) for st, _ in lines]
        mains = sum(w * st['hz'] / (h / best) for w, (st, h) in zip(wts, lines)) / sum(wts)
        mains = min(max(mains, best - self.MAINS_TOL_HZ), best + self.MAINS_TOL_HZ)
        self.result = (best, mains, tuple(sorted((h / best * mains, st['over']) for st, h in lines)))


if gr is not None:
    class HumFinderBlock(gr.sync_block):
        """A sink: L+R at 4 kHz in; the finder's result in core.result."""

        def __init__(self, rate=HumFinderCore.RATE):
            gr.sync_block.__init__(self, name='am_hum_finder', in_sig=[np.float32], out_sig=None)
            self.core = HumFinderCore(rate)

        def work(self, input_items, output_items):
            self.core.process(input_items[0])
            return len(input_items[0])
else:
    HumFinderBlock = None


def notch_taps(hz, width_hz, rate):
    """A notch (RBJ) width_hz wide at -3 dB, as (b, a) for an iir_filter_ffd; hz None or 0: a
    straight pass."""
    if not hz:
        return [1.0, 0.0, 0.0], [1.0, 0.0, 0.0]
    w = 2 * math.pi * hz / rate
    al = math.sin(w) * width_hz / (2 * hz)
    b = [1 / (1 + al), -2 * math.cos(w) / (1 + al), 1 / (1 + al)]
    return b, [1.0, b[1], (1 - al) / (1 + al)]
