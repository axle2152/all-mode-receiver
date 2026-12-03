"""
radio/nr.py - noise reduction for AM: the hiss inside the station's width
=========================================================================
White noise (the band's own, the dongle's) comes through the IF filter with the station, and an
AM detector turns it into hiss across the whole audio band. Its spectrum is known: the noise
density beside the station over the carrier's power (the C/N reading), shaped by the IF filter,
half of it in the detected (in-phase) part. So, unlike FM's noise reducer, which measures its
noise in the gaps of the multiplex, this one is told it (set_noise).

Each 21 ms frame (1024 samples at 48 kHz, a quarter frame apart, square-root Hann windows) gets
the plain Wiener rule, bin by bin: gain = xi / (1 + xi), xi the program-to-noise ratio, taken by
the decision-directed rule (Ephraim and Malah) so it doesn't flicker on noise; smoothed over three
bins where the program is under 15 dB over the noise (against musical noise: a lone bin popping
open), opening within about 5 ms and closing over 100 ms; never below the depth's floor (10 dB:
the hiss left over masks any warble); starting closed (a program opens it within 10 ms, an empty
channel's noise never comes through at full). One frame of delay.

Chosen by ear on the owner's own C-QUAM station at 33 dB C/N (December 2026): FM's rule per
critical band was very good but light, the Wiener rule with twice the noise too much ("can kind
of tell it's there"), the plain rule bin by bin in between. In simulation on the owner's Stereo
Tool program at 30 dB C/N it takes 2.0 dB off the audible hiss (2.3 dB in the quietest moments)
for 0.3 dB off the treble; processed music leaves little to take, since it covers the hiss in
nearly every bin; speech pauses and quiet passages get more.

NoiseReducerCore is the arithmetic, numpy only (tests/test_nr.py runs it without GNU Radio);
NoiseReducerBlock puts it in a flowgraph: in and out 0 L+R, 1 L-R. L-R is worked on only while
stereo plays (set_stereo); otherwise it just passes, one frame late like L+R.
"""
import math
import threading

import numpy as np

try:
    from gnuradio import gr
except ImportError:                      # the arithmetic still works for testing
    gr = None


class NoiseReducerCore:
    N = 1024                             # 21 ms frames at 48 kHz
    ALPHA = 0.98                         # the decision-directed rule's memory
    OPEN_K = 0.6                         # a gain rises this share of the way each quarter frame
    CLOSE_MS = 100.0                     # ...and falls over this
    SMOOTH = 1                           # bins either side the gains are averaged over...
    KEEP_XI = 30.0                       # ...where the program-to-noise is under this (15 dB);
                                         # over it a bin keeps its own gain: a tone between two
                                         # bins has its neighbours on the window's nulls, read as
                                         # noise, and averaged with them it lost 2.3 dB. In
                                         # simulation the hiss taken is the same (to 0.1 dB)

    def __init__(self, rate, chans=2):
        self.rate, self.chans = rate, chans
        n = self.N
        self.hop = n // 4
        self.a_close = 1 - math.exp(-self.hop / rate * 1000.0 / self.CLOSE_MS)
        k = np.arange(n)
        self.w = np.sqrt(0.5 - 0.5 * np.cos(2 * np.pi * k / n))       # sqrt periodic Hann
        self.w2 = self.w * self.w
        self.f = np.fft.rfftfreq(n, 1.0 / rate)
        self._lock = threading.Lock()
        self.depth_db = 0.0              # 0: an exact pass-through (one frame late)
        self.active = [True] + [False] * (chans - 1)    # which channels get the gains
        self.noise = np.zeros(len(self.f))              # per bin, in frame units (set_noise)
        self.top = 0                                    # the bins the noise reaches (the reading's)
        self.G = np.ones((chans, len(self.f)))          # the gains in use
        self.xi = np.ones((chans, len(self.f)))         # last frame's program-to-noise, per bin
        self.inbuf = np.zeros((chans, 0))
        self.ola = np.zeros((chans, n))
        self.fifo = np.zeros((chans, n))                # inbuf and fifo hold N between them: the delay
        self.reduction_db = 0.0          # what it takes off the L+R in use, on average (dB)
        self._run = [False] * chans      # worked on last frame (else its gains start closed)
        self._fresh = False

    def reset(self):
        """A new station: the gains start afresh (closed), from the next frame; the audio in
        flight stays, so the delay does too. Safe to call from another thread."""
        self._fresh = True

    def set_noise(self, psd):
        """The noise at the input: its two-sided spectral density per Hz at each bin (self.f),
        in the input's units (full scale 1); zeros: nothing to take off."""
        noise = np.asarray(psd, np.float64) * self.rate * float(np.sum(self.w2))
        big = np.nonzero(noise > 1e-3 * float(np.max(noise)))[0] if np.any(noise > 0) else []
        with self._lock:
            self.noise, self.top = noise, (int(big[-1]) + 1 if len(big) else 0)

    def set_stereo(self, on):
        """L-R (channel 1) worked on too, while stereo plays."""
        self.active[1:] = [bool(on)] * (self.chans - 1)

    def _gains(self, ch, X, noise, floor):
        P = (X.real * X.real + X.imag * X.imag)
        gam = P / np.maximum(noise, 1e-30)
        xi = self.ALPHA * self.G[ch] ** 2 * self.xi[ch] + (1 - self.ALPHA) * np.maximum(gam - 1.0, 0.0)
        g = xi / (1.0 + xi)
        if self.SMOOTH:
            m = self.SMOOTH
            gs = np.convolve(np.pad(g, m, mode='edge'), np.ones(2 * m + 1) / (2 * m + 1), mode='valid')
            g = np.where(xi >= self.KEEP_XI, g, gs) if self.KEEP_XI else gs
        g = np.maximum(g, floor)
        prev = self.G[ch]
        gs = prev + np.where(g > prev, self.OPEN_K, self.a_close) * (g - prev)
        self.G[ch], self.xi[ch] = gs, gam
        return gs

    def process(self, x):
        """x: (chans, n) samples; out: the same shape, one frame (N) later."""
        x = np.atleast_2d(np.asarray(x, np.float64))
        n_out = x.shape[1]
        N, H, w = self.N, self.hop, self.w
        with self._lock:
            noise, top = self.noise, self.top
        if self._fresh:
            self._fresh = False
            self._run = [False] * self.chans
            self.reduction_db = 0.0
        floor = 10 ** (-self.depth_db / 20)
        on = floor < 0.999 and np.any(noise > 0)
        self.inbuf = np.concatenate([self.inbuf, x], axis=1)
        produced = []
        while self.inbuf.shape[1] >= N:
            fr = self.inbuf[:, :N]
            for ch in range(self.chans):
                if on and self.active[ch]:
                    if not self._run[ch]:               # starting: closed, so noise never
                        self.G[ch].fill(floor)          # comes through at full on the way down
                        self.xi[ch].fill(1.0)
                        self._run[ch] = True
                    X = np.fft.rfft(fr[ch] * w)
                    g = self._gains(ch, X, noise, floor)
                    self.ola[ch] += np.fft.irfft(X * g, N) * w
                    if ch == 0:
                        cut = float(np.mean(g[:top])) if top else 1.0
                        self.reduction_db = 0.98 * self.reduction_db + 0.02 * -20 * math.log10(max(cut, 1e-6))
                else:                                   # untouched: the same as gains of 1
                    self.ola[ch] += fr[ch] * self.w2
                    self._run[ch] = False
            produced.append(self.ola[:, :H] / 2.0)      # Hann at 75% overlap sums to 2
            self.ola = np.concatenate([self.ola[:, H:], np.zeros((self.chans, H))], axis=1)
            self.inbuf = self.inbuf[:, H:]
        if not on:
            self.reduction_db *= 0.9
        if produced:
            self.fifo = np.concatenate([self.fifo] + produced, axis=1)
        out = self.fifo[:, :n_out]
        self.fifo = self.fifo[:, n_out:]
        return out


if gr is not None:
    class NoiseReducerBlock(gr.sync_block):
        """in/out 0: L+R, 1: L-R; one frame (1024 samples) late."""

        def __init__(self, rate):
            gr.sync_block.__init__(self, name='am_nr', in_sig=[np.float32, np.float32],
                                   out_sig=[np.float32, np.float32])
            self.core = NoiseReducerCore(rate, 2)

        def work(self, input_items, output_items):
            n = len(output_items[0])
            y = self.core.process(np.vstack([input_items[0][:n], input_items[1][:n]]))
            output_items[0][:] = y[0]
            output_items[1][:] = y[1]
            return n
else:
    NoiseReducerBlock = None
