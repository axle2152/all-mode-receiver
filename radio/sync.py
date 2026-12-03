"""
radio/sync.py - synchronous AM's level: held from the carrier's recent peak
===========================================================================
In the mush zone (a station's groundwave and skywave about as strong) and under selective
fading, the carrier fades on its own while the sidebands don't. Measured against the carrier
the station is then over-modulated: an envelope detector folds the troughs back (the harsh
distortion), and a level that divides by the carrier as it is rises as the carrier sinks.

The synchronous detector (the AM receiver's carrier-locked signal, its in-phase part) has no
troughs to fold. Its level here is the carrier's recent peak: up at once when the carrier
rises, down over RELEASE_S when it falls, so a fade lowers the audio rather than raising it.
In simulation, on real processed program through a mush-zone channel (the skywave as strong
as the groundwave, 1 ms later, fading), the distortion and noise left on the program came to
-26.8 dB this way, against -9.7 dB for the envelope (a perfect receiver: -29.9 dB).

The phase comes from the carrier alone: the channel through a narrow filter (two poles at a few
Hz), which the sidebands average out of, so a fade that leaves the sidebands on top can't jostle
it as it does a phase-locked loop that sees the whole channel. The detector is the channel
turned by that phase, its real part, over the carrier's held peak.

SyncLevelCore is that arithmetic, numpy only (tests/test_am_sync.py runs it without GNU Radio
first); SyncLevelBlock puts it in a flowgraph: in 0 the channel (complex), in 1 the carrier (the
channel narrowly low-passed), out 1 + modulation like the envelope path's.
"""
import math
import threading

import numpy as np

try:
    from gnuradio import gr
except ImportError:                      # the arithmetic still works for testing
    gr = None


class SyncLevelCore:
    FLOOR = 1e-9                         # never 0/0
    ENV_FLOOR = 0.5                      # the level never under this share of the envelope's average:
                                         # with no carrier (an empty frequency) the narrow-filtered
                                         # "carrier" is a sliver of the noise, and dividing by it blew
                                         # the noise up some 30 dB; a real carrier is the envelope's
                                         # average, so this only bites when there's next to none
    ENV_S = 0.25                         # that average's time constant

    def __init__(self, rate, release_s=2.0):
        self.r = math.exp(-1.0 / (release_s * rate))
        self.env_a = 1.0 - math.exp(-1.0 / (self.ENV_S * rate))
        self._lock = threading.Lock()
        self.level, self.env = 0.0, 0.0
        self.carrier = 0.0               # the carrier's amplitude over the last call (AUTO watches it:
                                         # through the narrow filter, noise pulses barely move it)

    def reset(self):
        """A new station: take its level afresh."""
        with self._lock:
            self.level, self.env = 0.0, 0.0
            self.carrier = 0.0

    def held(self, c):
        """The held level for each sample of the carrier estimate c: L[n] = max(c[n], L[n-1] r).
        That's r^(n+1) times the running maximum of c[k] r^-(k+1) (and of the level carried in),
        so it needs no loop; the powers of r stay small over any one call."""
        c = np.asarray(c, np.float64)
        n = len(c)
        if n == 0:
            return c
        with self._lock:
            k = np.arange(1, n + 1, dtype=np.float64)
            up = self.r ** -k
            L = np.maximum.accumulate(np.maximum(c * up, self.level)) / up
            self.level = float(L[-1])
        return L

    def process(self, x, c):
        """The channel x turned to the carrier c (both complex), its real part, over the held
        peak of the carrier's amplitude."""
        x = np.asarray(x, np.complex128)
        c = np.asarray(c, np.complex128)
        a = np.abs(c)
        if len(a):
            self.carrier = float(np.mean(a))
        i_sig = np.real(x * np.conj(c)) / np.maximum(a, self.FLOOR)
        if len(x):                                   # the envelope's average, a call at a time
            self.env += (1 - (1 - self.env_a) ** len(x)) * (float(np.mean(np.abs(x))) - self.env)
        return i_sig / np.maximum(self.held(a), max(self.ENV_FLOOR * self.env, self.FLOOR))


if gr is not None:
    class SyncLevelBlock(gr.sync_block):
        """in 0: the channel; in 1: the carrier (the channel narrowly low-passed); out: the channel
        turned to the carrier, its real part, over the carrier's held peak."""

        def __init__(self, rate, release_s=2.0):
            gr.sync_block.__init__(self, name='sync_level', in_sig=[np.complex64, np.complex64],
                                   out_sig=[np.float32])
            self.core = SyncLevelCore(rate, release_s)

        def work(self, input_items, output_items):
            out = output_items[0]
            out[:] = self.core.process(input_items[0], input_items[1]).astype(np.float32)
            return len(out)
else:
    SyncLevelBlock = None
