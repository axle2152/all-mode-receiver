"""
radio/fm/blocks.py - the FM receiver's own GNU Radio blocks
===========================================================
_EchoBlock (the echo canceller, echo.py), _StaticBlock (static cut, static.py), _ScaBlock (the
subcarriers' programs, sca.py) and _NoiseReducer (spectral noise reduction).
"""
import math

import numpy as np
from gnuradio import gr

from ..nr import NoiseReducerCore
from .echo import EchoCanceller
from .helper import Helper
from .sca import FULL, ScaDecoder
from .static import StaticRemover

# How much each Python block takes a call, about 20 ms: every block after it is woken that often,
# and GNU Radio waking a hundred blocks (each a thread) costs more than their work. At 5 to 10 ms
# a call the FM receiver took 80% of a core; at 20, 54%. At 40 ms, 43%, but the sound card's
# samples in hand fell from 175 ms to under 100 (at 20: about 150).
ECHO_HOPS, STATIC_HOPS, NR_HOPS = 10, 2, 4


class _EchoBlock(gr.sync_block):
    """The echo canceller (echo.py, in a helper process) in the flowgraph: channel IQ in, what is
    demodulated out. Its settings and readings are plain attributes."""

    def __init__(self, rate):
        gr.sync_block.__init__(self, "fm_echo", [np.complex64], [np.complex64])
        self.latency = EchoCanceller.MAIN + 3 * EchoCanceller.HOP // 2
        self.set_output_multiple(ECHO_HOPS * EchoCanceller.HOP)     # whole hops: 20 ms a call
        self.helper = Helper('echo', 5 * EchoCanceller.HOP)
        self.mode, self.wide = 'auto', False
        self._past = np.zeros(self.latency, np.complex64)

    @property
    def mix(self):
        """0 raw .. 1 echo-cancelled."""
        return self.helper.state.get('mix', 0.0) if not self.helper.failed else 0.0

    @property
    def wanted(self):
        return bool(self.helper.state.get('want')) and not self.helper.failed

    @property
    def gain_db(self):
        """What it takes off the noise in the composite's empty stretches (dB)."""
        return self.helper.state.get('gain_db', 0.0)

    @property
    def taps(self):
        t = self.helper.state.get('taps')
        if not t:
            return np.array([1 + 0j, 0j, 0j, 0j], np.complex64)
        return np.array(t[0], np.float32) + 1j * np.array(t[1], np.float32)

    def restart(self):
        self.helper.restart = True

    def work(self, input_items, output_items):
        n = len(output_items[0])
        z = input_items[0][:n]
        raw = np.concatenate([self._past, z])
        self._past = raw[n:].copy()
        self.helper.settings = dict(mode=self.mode, wide=self.wide)
        y = self.helper.process(z)
        output_items[0][:] = raw[:n] if y is None else np.frombuffer(y, np.complex64)
        return n


class _StaticBlock(gr.sync_block):
    """Static cut (static.py, in a helper process) in the flowgraph. In: what is demodulated, and
    the composite from it. Out: the composite without its static, and as it was, lined up."""

    def __init__(self, rate):
        gr.sync_block.__init__(self, "fm_static", [np.complex64, np.float32], [np.float32] * 2)
        c = StaticRemover
        self.latency = c.N - c.HOP + c.N2 - c.HOP2
        self.set_output_multiple(STATIC_HOPS * c.HOP)               # 17 ms
        self.helper = Helper('static', 4 * c.HOP)
        self.enabled = True
        self._past = np.zeros(self.latency, np.float32)

    def _says(self, key, idle):
        return self.helper.state.get(key, idle) if self.enabled and not self.helper.failed else idle

    @property
    def activity(self):
        """How much it takes off the top end (0..1)."""
        return self._says('activity', 0.0)

    @property
    def stereo(self):
        """...and off the stereo."""
        return self._says('stereo', 0.0)

    @property
    def noise_db(self):
        """Noise in 15 kHz of the composite as demodulated, re 75 kHz deviation (dB)."""
        return self._says('noise_db', -99.0)

    def restart(self):
        self.helper.restart = True

    def work(self, input_items, output_items):
        n = len(output_items[0])
        z, m = input_items[0][:n], input_items[1][:n]
        raw = np.concatenate([self._past, m])
        self._past = raw[n:].copy()
        self.helper.settings = dict(enabled=self.enabled)
        y = self.helper.process(z, m)
        output_items[0][:] = raw[:n] if y is None else np.frombuffer(y, np.float32)
        output_items[1][:] = raw[:n]
        return n


class _ScaBlock(gr.decim_block):
    """SCA (sca.py) in the flowgraph: in, the composite at 240 ksps, as the echo canceller made it, and
    as received, in kHz of deviation; out, the selected subcarrier's program at 48 (silence with
    none). It always listens for both."""

    def __init__(self, rate, raw_rate):
        gr.decim_block.__init__(self, "fm_sca", [np.float32] * 2, [np.float32], ScaDecoder.DEC)
        self.set_output_multiple(960)                               # 20 ms
        self.core = ScaDecoder(rate, NoiseReducerCore(rate // ScaDecoder.DEC, 1), raw_rate)
        self.eq_in = False                          # the canceller is at work
        self.want, self.deemph_us, self.fresh = None, self.core.deemph_us, False

    def work(self, input_items, output_items):
        c = self.core                               # (asked from other threads, done in this one)
        if self.fresh:
            self.fresh = False
            c.reset()
        if self.want != c.selected:
            c.select(self.want)
        if self.deemph_us != c.deemph_us:
            c.set_deemphasis(self.deemph_us)
        out = output_items[0]
        n = len(out) * c.DEC
        out[:] = c.process(input_items[0][:n], input_items[1][:n] * (FULL / 75.0), self.eq_in)
        return len(out)


class _NoiseReducer(gr.sync_block):
    """Spectral noise reduction for L+R and L-R (inputs: MPX reference, L-R
    reference, L+R audio, L-R audio; outputs: cleaned L+R, L-R). Per-bin SNR comes
    from the references, where the MPX gap gives the exact noise level; the gains
    are dimensionless, so volume, de-emphasis and blend don't matter. Fixed delay
    of one frame; with depth 0 it is an exact pass-through."""

    # critical bands (Zwicker), up to the top of the L+R audio
    EDGES = [0, 100, 200, 300, 400, 510, 630, 770, 920, 1080, 1270, 1480, 1720, 2000, 2320,
             2700, 3150, 3700, 4400, 5300, 6400, 7700, 9500, 12000, 15500]

    def __init__(self, n, rate, alpha=0.98, close_ms=100.0):
        gr.sync_block.__init__(self, "fm_nr", [np.float32] * 4, [np.float32] * 2)
        self.n, self.hop, self.alpha = n, n // 4, alpha
        self.set_output_multiple(NR_HOPS * self.hop)                # 21 ms
        self.a_close = 1 - math.exp(-(n // 4) / rate * 1000.0 / close_ms)
        k = np.arange(n)
        self.w = np.sqrt(0.5 - 0.5 * np.cos(2 * np.pi * k / n))     # sqrt periodic Hann
        self.f = np.fft.rfftfreq(n, 1.0 / rate)
        self.gap = (self.f >= 16000) & (self.f < 18500)
        self.gap2 = (self.f >= 19600) & (self.f < 22000)       # between the pilot and L-R
        self.f1 = float(np.mean(self.f[self.gap] ** 2))
        self.f2 = float(np.mean(self.f[self.gap2] ** 2))
        self.n1 = self.n2 = None
        self.band = self.f < 15500
        self.inbuf = np.zeros((4, 0), np.float32)
        self.ola = np.zeros((2, n))
        self.fifo = np.zeros((2, n), np.float32)                       # one frame of latency
        e = np.array(self.EDGES, dtype=float)
        self.bidx = np.clip(np.searchsorted(e, self.f, side='right') - 1, 0, len(e) - 2)
        self.nb = len(e) - 1
        self.centers = (e[:-1] + e[1:]) / 2
        self.G = np.ones((2, self.nb))           # per band, smoothed in time
        self.xi = np.ones((2, self.nb))
        self.flicker_db = 0.0                    # average frame-to-frame gain jump (warble)
        self.depth_db = 0.0
        self.reduction_db = 0.0                                        # what it's taking off, on average

    def _gains(self, ch, P, Nf, floor):
        """Wiener gains per critical band (steadier than per bin, like the ear),
        opening fast and closing slowly, then interpolated back to the bins."""
        sel = self.band
        Pb = np.bincount(self.bidx[sel], weights=P[sel], minlength=self.nb)
        Nb = np.bincount(self.bidx[sel], weights=Nf[sel], minlength=self.nb)
        gam = Pb / np.maximum(Nb, 1e-24)
        xi = self.alpha * self.G[ch] ** 2 * self.xi[ch] + (1 - self.alpha) * np.maximum(gam - 1, 0)
        g = np.maximum(xi / (1 + xi), floor)
        prev = self.G[ch]
        k = np.where(g > prev, 0.6, self.a_close)
        gs = prev + k * (g - prev)
        if ch == 0:
            jump = np.abs(20 * np.log10(np.maximum(gs, 1e-6)) - 20 * np.log10(np.maximum(prev, 1e-6)))
            self.flicker_db = 0.95 * self.flicker_db + 0.05 * float(np.mean(jump))
        self.G[ch], self.xi[ch] = gs, gam
        return np.interp(self.f, self.centers, gs)

    def work(self, input_items, output_items):
        n_out = len(output_items[0])
        self.inbuf = np.concatenate([self.inbuf, np.vstack([x[:n_out] for x in input_items])], axis=1)
        N, H, w = self.n, self.hop, self.w
        floor = 10 ** (-self.depth_db / 20)
        produced = []
        while self.inbuf.shape[1] >= N:
            fr = self.inbuf[:, :N]
            if floor >= 0.999:
                gm = gs = None
            else:
                Pm = np.abs(np.fft.rfft(fr[0] * w)) ** 2
                Ps = np.abs(np.fft.rfft(fr[1] * w)) ** 2
                # noise = b + a f^2, from two empty stretches of the MPX: flat (threshold
                # clicks) shows the same level in both, the f^2 rise above threshold doesn't
                n1, n2 = float(np.mean(Pm[self.gap])), float(np.mean(Pm[self.gap2]))
                self.n1 = n1 if self.n1 is None else 0.9 * self.n1 + 0.1 * n1
                self.n2 = n2 if self.n2 is None else 0.9 * self.n2 + 0.1 * n2
                a = max((self.n2 - self.n1) / (self.f2 - self.f1), 0.0)
                b = max(self.n1 - a * self.f1, 0.0)
                Nm = b + a * self.f ** 2                                               # L+R noise
                Ns = 2 * b + a * ((38e3 + self.f) ** 2 + (38e3 - self.f) ** 2)         # L-R noise
                gm, gs = self._gains(0, Pm, Nm, floor), self._gains(1, Ps, Ns, floor)
                self.reduction_db = 0.9 * self.reduction_db + 0.1 * float(-20 * np.log10(np.mean(gm[self.band])))
            for ch, g in ((0, gm), (1, gs)):
                X = np.fft.rfft(fr[2 + ch] * w)
                y = np.fft.irfft(X * g if g is not None else X, N) * w
                self.ola[ch] += y
            produced.append(self.ola[:, :H] / 2.0)                    # Hann^2 at 75% overlap sums to 2
            self.ola = np.concatenate([self.ola[:, H:], np.zeros((2, H))], axis=1)
            self.inbuf = self.inbuf[:, H:]
        if floor >= 0.999:
            self.reduction_db *= 0.9
        if produced:
            self.fifo = np.concatenate([self.fifo] + produced, axis=1)
        output_items[0][:] = self.fifo[0, :n_out]
        output_items[1][:] = self.fifo[1, :n_out]
        self.fifo = self.fifo[:, n_out:]
        return n_out
