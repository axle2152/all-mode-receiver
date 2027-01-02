"""
FM Stereo Receiver - GNU Radio 3.10
===================================
RTL-SDR FM stereo receiver with car-radio style weak signal handling.

Signal quality ("circle" CNR)
    FM is constant envelope, so clean IQ sits on a circle. Noise, multipath
    and front-end intermod all make the circle fuzzy. The M2M4 estimator turns
    the 2nd and 4th moments of |IQ| over 20 ms into a CNR in dB that does not
    depend on audio level, RDS or SCA. On an RTL-SDR it tops out around
    27-28 dB on strong stations (the dongle's own filtering), so all
    thresholds sit below that.

Blend / high-cut / soft-mute
    Driven by the CNR in dB through smooth S-curves. Attack is effectively
    instant (two consecutive 20 ms windows must agree), then a short hold so
    picket-fencing cannot pump it, then a release at a fixed dB-per-second rate.

Software AGC (tuner AGC is never used)
    Wideband guard: samples at the ADC rails and composite level, measured on
    the raw IQ. Clipping drops gain at once. Narrowband judge: after a step up,
    the circle CNR must improve or the step is undone and locked out for a while,
    so the gain settles at the most gain that is still useful.

RDS
    57 kHz BPSK is mixed down, carrier-tracked with a Costas loop and
    resampled to exactly 8 samples per bit; a small Python block finds bit
    timing, block sync (CRC + offset words) and decodes PS (0A/0B) and
    RadioText (2A/2B). Read tb.rds_ps / tb.rds_rt / tb.rds_pi.

Echo canceller (radio/fm/echo.py)
    Undoes multipath: every 2 ms it solves for the filter that makes the FM circle round again,
    fast enough for a moving car. It's judged by the noise in the composite's empty stretches
    with and without it, not by the circle, which any filter flatters: used only when that
    falls (auto), on demand (on), or never (off); switching is a short crossfade, so no clicks.

SCA (radio/fm/sca.py)
    The programs some stations send on subcarriers at 67 and 92 kHz: listened for all the time,
    played in place of the main program when chosen (set_sca).

Static cut (radio/fm/static.py)
    Rebuilds the composite where a fade or a notch made the demodulator click, and turns down
    each band of L+R and L-R by the noise measured there in the same few milliseconds.

Tone controls
    Bass/treble first-order shelves at 48 kHz, +/-12 dB, with a fixed 12 dB
    of digital headroom so a full boost can never clip.

Add-ons
    Installed add-ons (radio/addons.py, docs/ADDONS.md) listen to the composite.
    One that brings a stereo system of its own (Crosby FM-FM, for one) joins the
    matrix: its L-R plays only while there is no 19 kHz pilot and it says its
    stereo is on, and the main channel is raised by what its system needs.

Channels
    Channel 87.7 is received on 87.75 MHz (channel 6 TV audio). The mapping
    lives only here, so callers, presets and displays always use 87.7.

Usage (from the folder that holds quartz_tuner_ui.py):
    python3 -m radio.fm --freq 90.5e6
    python3 -m radio.fm --freq 90.5e6 --no-agc --gain 7.7
    python3 -m radio.fm --freq 90.5e6 --log drive.csv
    python3 -m radio.fm --freq 90.5e6 --record-iq drive.cs8   (1.9 MB/s)
"""
import argparse
import math
import threading
import time
from collections import deque

import numpy as np
from gnuradio import gr, blocks, filter, analog, digital
from gnuradio.filter import firdes

from .. import meters as rx_meters
from .. import devices
from ..receiver import Receiver, _gain_table
from .blocks import _EchoBlock, _NoiseReducer, _ScaBlock, _StaticBlock
from .rds import RdsDecoder

W = filter.window.WIN_HAMMING          # the MPX, RDS and audio filters' window



def smoothstep(x, lo, hi):
    """0 at or below lo, 1 at or above hi, smooth S-curve between."""
    t = min(max((x - lo) / (hi - lo), 0.0), 1.0)
    return t * t * (3.0 - 2.0 * t)



class FMStereoReceiver(Receiver):
    BAND = 'FM'
    FEATURES = frozenset({'mono', 'fm_helpers', 'echo', 'fm_bandwidth', 'rds', 'fm_deemphasis',
                          'sca'})
    SEEK_MIN_DB = 6.0                # seek stops, and TUNED lights, this far over the noise (dB)

    # ------------------------------------------------------------------
    # Tuning constants. Circle CNR is in dB; see module docstring.
    # ------------------------------------------------------------------
    STEREO_FULL_DB    = 20.0   # full stereo at or above
    STEREO_MONO_DB    = 4.0   # full mono at or below
    TREBLE_START_DB   = 9.0   # high-cut begins below this
    TREBLE_FULL_DB    = 1.0    # full high-cut at or below
    SOFT_MUTE         = False  # volume cut on weak signals (off: the drive showed it
                               # active half the time with no antenna)
    MUTE_START_DB     = 6.0    # soft mute begins below this (if enabled)
    MUTE_FLOOR        = 1.0    # volume at 0 dB CNR and below (if enabled)

    ATTACK_CONFIRM    = 1      # consecutive 20 ms windows that must agree on a drop
    HOLD_S            = 0.01   # hold after any drop
    RELEASE_DB_PER_S  = 30.0   # recovery rate after the hold
    # Release follows a percentile of the last few hundred ms instead of the
    # worst 20 ms window, so short dips while moving don't keep blend/hi-cut clamped
    QUAL_WINDOW_S     = 0.4
    QUAL_PCT          = 65.0
    RELEASE_FAST_DB_S = 80.0
    DIP_HICUT         = True    # static cut (radio/fm/static.py)
    # Noise reduction: Wiener-style spectral NR on L+R and L-R separately. The noise
    # is measured in the MPX itself (the empty 16-18.5 kHz gap: flat below threshold,
    # rising with f^2 above it), so music can't be mistaken for hiss. Engages as CNR drops.
    NOISE_REDUCTION   = True
    NR_FFT            = 1024    # 21 ms frames: best on talk, no worse on music than longer
    NR_MAX_DB         = 8.0     # never cut more than this: the hiss left over masks the
                                # warble ("musical noise") that deeper cuts expose
    NR_FULL_CNR_DB    = 5.0     # full depth at or below this CNR...
    NR_OFF_CNR_DB     = 16.0    # ...none at or above this
    NR_CLOSE_MS       = 100.0   # gains fall this slowly (rise within ~5 ms), so they can't flutter
    # Deviation-aware IF: measured on a separate demodulator ahead of the IF filter
    DEV_CREST         = 2.5    # peak deviation ~ this x the loud-window RMS deviation
    DEV_MIN_SNAPS     = 15     # about 3 s of measurements before it may narrow
    BLEND_SLEW_DOWN   = 20.0   # max blend change per second going down (~70 ms full swing)
    BLEND_SLEW_UP     = 20.0    # and going up

    CHANNEL_HZ        = 100e3  # the channel filter's half-width (-6 dB)...
    SCA_RATE          = 480_000
    CHANNEL_SCA_HZ    = 110e3  # ...while a subcarrier plays: the 92 kHz one's outer sidebands
    MPX_FULL          = 1.8    # composite units: this much is 75 kHz deviation
    PILOT_ON          = 0.035  # coherent pilot amplitude, MPX units (about 3.9% injection)
    PILOT_OFF         = 0.025
    PILOT_MIN_CNR_DB  = 6.0    # below this (1 s average) the PLL can lock onto noise
    INDICATOR_ON      = 0.01   # STEREO lights as soon as any stereo is blended in
    INDICATOR_OFF     = 0.001  # and goes out at full mono (0.0 / 0.0 = pilot only)
    INDICATOR_DWELL_S = 0.05   # minimum time between indicator changes
    STEREO_GAIN_DB_S  = 30.0   # a stereo add-on's main-channel make-up eases in this fast
    _stereo           = None   # stereo add-ons joined to the matrix (_wire_stereo)

    AGC_CLIP_FRAC     = 1e-4   # fraction of samples at the rails that counts as overload
    AGC_TARGET_HI     = -8.0   # composite dBFS: above this, back off
    AGC_TARGET_LO     = -14.0  # composite dBFS: below this, consider more gain
    AGC_UP_WAIT_S     = 2.0    # clean time required before trying more gain
    AGC_SETTLE_S      = 0.25   # USB latency plus one window after any gain change
    TUNE_SETTLE_S     = 0.15   # samples from the old channel still in flight after a retune
    AGC_EVAL_S        = 0.60   # time spent judging a step up
    AGC_MIN_IMPROVE   = 1.0    # dB of CNR a step up must earn to be kept
    AGC_GOOD_DB       = 16.0   # CNR already this good: no need for more gain
    AGC_LOCKOUT_S     = 15.0   # after a useless step up, stay put this long
    AGC_MIN_STEP_DB   = 2.0    # smallest gain move (low R82xx steps are under 1 dB)
    AGC_MAX_DB        = 20.0   # the AGC never goes above this (19.7 dB on an R82xx):
                               # past ~20 dB the RTL gains little and its front end
                               # overloads on strong neighbours. Manual gain can still go higher.
    AGC_STEADY_DB     = 1.5    # CNR spread (std, last 2 s) above which we're "moving":
                               # fading then swamps the 1 dB test, so the AGC only
                               # keeps the composite level in range
    AGC_MOVING_LO     = -20.0  # while moving, step up only below this composite level

    # Echo canceller: radio/fm/echo.py
    EQ_AGC_RATE       = 1e-4   # level normalisation ahead of it (~40 ms)
    EQ_CREDIT_MARGIN_DB = 2.0  # blend, hi-cut and NR go by the circle it leaves, but no better
                               # than the raw one plus the noise it's measured to take off and this
    # Adaptive IF bandwidth: on a weak station, pass only the part of the
    # spectrum where the station stands above the noise (what DSP car tuners do).
    # Strong stations stay wide, so stereo and RDS are never touched.
    IF_TAPS           = 131    # fixed length, so the delay never changes as it slides
    IF_WIDE_KHZ       = 95.0   # at or above this: no IF filter at all
    IF_MIN_KHZ        = 30.0   # narrowest it will go (25 trims loud syllables on real talk)
    IF_NARROW_KHZ     = 35.0   # the manual "narrow" setting
    IF_MARGIN_KHZ     = 5.0    # added to where the station meets the noise
    IF_EDGE_DECAY     = 3.0    # kHz/s: the edge follows loud moments at once, lets go slowly
    IF_ADAPT_SNR_DB   = 8.0    # station SNR (200 kHz) at or below this: pass only where the
                               # station beats the noise (below FM threshold, noise = crunch)
    IF_FULL_SNR_DB    = 20.0   # at or above this: always wide. In between it eases open:
                               # above threshold, extra noise is just hiss the de-emphasis
                               # takes care of, while trimming sidebands distorts loud syllables
    IF_SLEW_IN        = 15.0   # kHz per second, narrowing
    IF_SLEW_OUT       = 40.0   # kHz per second, widening (get stereo back quickly)
    IF_STEP_KHZ       = 1.0    # redesign the filter when it has moved this far
    EQ_MP_ON_DB       = 4.0    # the circle this much worse than the noise alone explains: multipath
    CIRCLE_CEILING_DB = 27.0   # the best circle an RTL ever shows (its own IF filter turns a
                               # little FM into AM), so a strong station isn't "missing" CNR

    # Tone controls, headroom and the lost-dongle watchdog: see radio/receiver.py

    LO_NUDGE          = 2000.0 # tune the RTL 2 kHz above the station so the DC canceller
                               # can never mistake the station's own carrier for DC
    SAMP_RATE         = 960_000  # from the dongle: the MPX rate x 4, as AM, narrow FM and HF
                               # take. At 2.4 Msps the RTL can drop samples without a word,
                               # and 960 ksps holds the station whole: +/-100 kHz with
                               # stereo, RDS and the subcarriers, of +/-480 kHz

    # Channels received on a different RF frequency (kHz -> kHz).
    # 87.7 is channel 6 TV audio, which sits on 87.75 MHz.
    CHANNEL_RF_KHZ    = {87700: 87750}

    def __init__(self, freq=90.5e6, rf_gain=8.7, audio_rate=48000, agc=True,
                 lmr_only=False, lmr_gain=1.0, phase_trim_deg=0.0,
                 tuner_bw=200e3, audio_device="", device_args="numchan=1 rtl=0",
                 log_path=None, record_iq=None, **legacy):
        # legacy kwargs (stereo_exp, treble_exp, phase_offset, phase_flip) are
        # accepted so older front ends keep working; they are no longer used.
        Receiver.__init__(self, "FM Stereo Receiver")

        self.freq        = freq
        self.samp_rate   = self.SAMP_RATE
        self.mpx_rate    = 240_000
        self.audio_rate  = audio_rate
        self.lmr_only    = lmr_only
        self.target_lmr  = lmr_gain
        self._lmr_gain   = lmr_gain               # what mono off goes back to
        self.phase_trim  = phase_trim_deg
        self._lock       = threading.RLock()

        # Integration windows (samples) for the probes
        self._wb_n    = self.samp_rate // 50     # 20 ms
        self._dc_n    = self.samp_rate // 100    # 10 ms
        self._circ_n  = self.mpx_rate // 50      # 20 ms at 240 k
        self._pilot_n = self.mpx_rate // 100     # 10 ms = 380 whole cycles of 38 kHz

        self._build_source(freq, tuner_bw, device_args)
        self._build_wideband()
        self._build_channel()
        self._build_demod()
        self._build_mpx()
        self._build_rds()
        self._build_snapshots()
        audio_decim, audio_taps = self._build_audio(audio_device)
        self._build_meters(audio_decim, audio_taps)

        ##################################################
        # Optional raw IQ recording (interleaved int8, lossless for an RTL)
        ##################################################
        self.record_iq = record_iq
        if record_iq:
            self.rec_conv = blocks.complex_to_interleaved_char(False, 128.0)
            self.rec_sink = blocks.file_sink(gr.sizeof_char, record_iq, False)
            self.rec_sink.set_unbuffered(False)

        self._attach_addons()            # before the matrix is wired: a stereo add-on joins it
        self._connect_flowgraph()
        self._init_control(rf_gain, agc, log_path)

    def _build_source(self, freq, tuner_bw, device_args):
        """The RTL-SDR source (tuner AGC always off), and the gains it offers."""
        self.src = self._make_source(device_args)
        self.src.set_sample_rate(self.samp_rate)
        self.src.set_center_freq(self.rf_freq(freq) + self.LO_NUDGE)
        self.src.set_freq_corr(0)
        self.src.set_dc_offset_mode(0)
        self.src.set_iq_balance_mode(0)
        self.src.set_gain_mode(False)
        self.src.set_antenna("")
        self.src.set_bandwidth(tuner_bw)   # 200 kHz request = R82xx's narrowest IF filter (~350 kHz)
        self.rtlsdr_source = self.src      # legacy name

        self.gains = _gain_table(self.src, self.device)
        if self.device != 'rtl':                        # another device's table runs higher
            self.AGC_MAX_DB = devices.agc_max(self.device, self.BAND, self.AGC_MAX_DB)

    def _build_wideband(self):
        """The wideband front end: DC canceller, overload stats."""
        self.dc_sub   = blocks.add_const_cc(0j)
        self.dc_int   = blocks.integrate_cc(self._dc_n)
        self.dc_probe = blocks.probe_signal_c()

        self.wb_c2f   = blocks.complex_to_float(1)
        self.wb_abs_i = blocks.abs_ff(1)
        self.wb_abs_q = blocks.abs_ff(1)
        self.wb_max   = blocks.max_ff(1)
        self.wb_rail  = blocks.threshold_ff(0.992, 0.992, 0)   # 1 when I or Q sits on a rail
        self.wb_clips = blocks.integrate_ff(self._wb_n)
        self.wb_mag2  = blocks.complex_to_mag_squared(1)
        self.wb_pow   = blocks.integrate_ff(self._wb_n)
        self.wb_pack  = blocks.float_to_complex(1)            # (power sum, clip count), aligned
        self.wb_probe = blocks.probe_signal_c()

    def _build_channel(self):
        """The channel filter 960 kHz -> 240 kHz (the station sits LO_NUDGE below the LO), the
        equalizer, and the circle C/N of each."""
        self.rf_filter = filter.freq_xlating_fir_filter_ccf(self.samp_rate // self.mpx_rate,
                                                             self._ch_taps(self.CHANNEL_HZ),
                                                             -self.LO_NUDGE, self.samp_rate)
        # (time-domain FIR: its taps can change without dropping samples;
        # GNU Radio's FFT filter loses its overlap buffer on every set_taps)
        self.if_filter = filter.fir_filter_ccf(1, self._if_taps(None))

        self.eq_agc = analog.agc_cc(self.EQ_AGC_RATE, 1.0, 1.0)
        self.echo   = _EchoBlock(self.mpx_rate)      # raw or echo-cancelled: what is demodulated

        # Circle CNR of what is demodulated (same 20 ms windows)
        self.eq_mag2    = blocks.complex_to_mag_squared(1)
        self.eq_mag4    = blocks.multiply_ff(1)
        self.eq_int2    = blocks.integrate_ff(self._circ_n)
        self.eq_int4    = blocks.integrate_ff(self._circ_n)
        self.eq_pack    = blocks.float_to_complex(1)
        self.eq_probe   = blocks.probe_signal_c()

        # Circle CNR: integrate |z|^2 and |z|^4 over the same 20 ms windows
        self.ch_mag2  = blocks.complex_to_mag_squared(1)
        self.ch_mag4  = blocks.multiply_ff(1)
        self.ch_int2  = blocks.integrate_ff(self._circ_n)
        self.ch_int4  = blocks.integrate_ff(self._circ_n)
        self.ch_pack  = blocks.float_to_complex(1)
        self.circ_probe = blocks.probe_signal_c()

    def _ch_taps(self, hz):
        """The channel filter, +/- hz."""
        return firdes.low_pass(1.0, self.samp_rate, hz, 20e3, filter.window.WIN_HAMMING)

    def _sca_taps(self, channel):
        """The channel a subcarrier is taken from: wider while the 92 kHz one plays, not so wide as
        HD Radio's sidebands (from 129 kHz; on some stations from 101)."""
        return firdes.low_pass(1.0, self.SCA_RATE, 125e3 if channel == 92 else 110e3, 30e3, W)

    def _build_demod(self):
        """FM demodulation (scale kept from the original so listening level matches), static
        cut, noise reduction, and the measuring demodulator."""
        fm_gain = self.mpx_rate / (2 * np.pi * 75000) * 1.8
        self.fm_demod = analog.quadrature_demod_cf(fm_gain)
        self.static = _StaticBlock(self.mpx_rate)    # out: the composite without its static; as it was
        self.static.enabled = self.DIP_HICUT
        self.static_raw = blocks.null_sink(gr.sizeof_float)
        # a subcarrier's program, at the audio rate. It gets a composite of its own, demodulated at 480
        # ksps: at 240, and through the main channel filter, the 92 kHz one's outer sidebands are lost
        r = self.SCA_RATE
        self.sca_xlate = filter.freq_xlating_fir_filter_ccf(
            self.samp_rate // r, firdes.low_pass(1.0, self.samp_rate, 200e3, 160e3, W), -self.LO_NUDGE, self.samp_rate)
        self.sca_chan = filter.fir_filter_ccf(1, self._sca_taps(None))
        self.sca_demod = analog.quadrature_demod_cf(r / (2 * math.pi * 1000.0))     # kHz
        self.sca_lp = filter.fir_filter_fff(r // self.mpx_rate, firdes.low_pass(1.0, r, 112e3, 20e3, W))
        self.sca_dec = _ScaBlock(self.mpx_rate, r)
        self.sca_l, self.sca_r = blocks.multiply_const_ff(0.0), blocks.multiply_const_ff(0.0)   # ...its volume
        nr_taps = firdes.low_pass(1.0, self.mpx_rate, 22800, 1200, filter.window.WIN_HAMMING)   # to 22 kHz
        self.nr_ref_m = filter.fir_filter_fff(self.mpx_rate // self.audio_rate, nr_taps)
        self.nr_ref_s = filter.fir_filter_fff(self.mpx_rate // self.audio_rate, nr_taps)
        dec = self.mpx_rate // self.audio_rate
        d_audio = 3 * 144                                                     # lpr/bp + matching delay + audio decimator
        d_nr = (len(nr_taps) - 1) // 2
        self.nr_dly_m = blocks.delay(gr.sizeof_float, max(0, (d_audio - d_nr) // dec))
        self.nr_dly_s = blocks.delay(gr.sizeof_float, max(0, (d_audio - 144 - d_nr) // dec))
        self.nr = _NoiseReducer(self.NR_FFT, self.audio_rate, close_ms=self.NR_CLOSE_MS)
        # mid / side at the audio rate, through the noise reduction, back to L / R
        self.nr_m_sum, self.nr_s_dif = blocks.add_ff(1), blocks.sub_ff(1)
        self.nr_m, self.nr_s = blocks.multiply_const_ff(0.5), blocks.multiply_const_ff(0.5)
        self.nr_l, self.nr_r = blocks.add_ff(1), blocks.sub_ff(1)
        # measuring demodulator ahead of the IF filter (kHz of deviation)
        self.wb_demod = analog.quadrature_demod_cf(self.mpx_rate / (2 * math.pi * 1000.0))
        self.dev_vec  = blocks.stream_to_vector(gr.sizeof_float, 4096)
        self.dev_keep = blocks.keep_one_in_n(gr.sizeof_float * 4096, max(1, int(self.mpx_rate / 4096 / 5)))
        self.dev_probe = blocks.probe_signal_vf(4096)

    def _build_mpx(self):
        """The MPX paths. Every MPX filter is 289 taps, so the pilot path and the L-R path arrive
        at the multiplier with identical delay; the 38 kHz reference then needs only a fixed 90
        degree rotation."""
        lpr_taps   = self.stereo_lowpass()
        pilot_taps = firdes.band_pass(1.0, self.mpx_rate, 18500, 19500, 2000, W)
        lmr_taps   = firdes.band_pass(1.0, self.mpx_rate, 23000, 53000, 2000, W)
        lmrlp_taps = self.stereo_lowpass()
        assert len(lpr_taps) == len(pilot_taps) == len(lmr_taps) == len(lmrlp_taps)
        ntap = len(lpr_taps)

        self.lpr_filter    = filter.fft_filter_fff(1, lpr_taps)
        self.lpr_delay     = blocks.delay(gr.sizeof_float, (ntap - 1) // 2)
        self.pilot_filter  = filter.fft_filter_fff(1, pilot_taps)
        self.lmr_bp_filter = filter.fft_filter_fff(1, lmr_taps)
        self.lmr_lp_filter = filter.fft_filter_fff(1, lmrlp_taps)

        # Pilot PLL -> doubled -> rotated, amplitude 2 (coherent DSB/SSB demod needs 2x)
        self.f2c       = blocks.float_to_complex(1)
        self.pilot_pll = analog.pll_refout_cc(2 * np.pi * 50 / self.mpx_rate,
                                              2 * np.pi * 19500 / self.mpx_rate,
                                              2 * np.pi * 18500 / self.mpx_rate)
        self.freq_doubler = blocks.multiply_cc(1)
        self.ref_rotate   = blocks.multiply_const_cc(self._ref_phasor())
        self.ref_to_real  = blocks.complex_to_real(1)
        self.lmr_demod    = blocks.multiply_ff(1)

        # Coherent pilot detector: pilot x conj(PLL), averaged over 10 ms
        self.pilot_mix   = blocks.multiply_conjugate_cc(1)
        self.pilot_int   = blocks.integrate_cc(self._pilot_n)
        self.pilot_probe = blocks.probe_signal_c()

    def _build_rds(self):
        """RDS: 57 kHz -> 12 kHz complex, AGC + Costas (BPSK), -> 9500 Hz (exactly 8 samples per
        1187.5 bit/s RDS bit), then the decoder."""
        rds_taps = firdes.low_pass(1.0, self.mpx_rate, 2600, 1200, W)
        self.rds_xlate  = filter.freq_xlating_fir_filter_fcf(20, rds_taps, 57000, self.mpx_rate)
        self.rds_agc    = analog.agc_cc(1e-3, 1.0, 1.0)
        self.rds_costas = digital.costas_loop_cc(0.005, 2)
        self.rds_resamp = filter.rational_resampler_ccc(19, 24)
        self.rds_vec    = blocks.stream_to_vector(gr.sizeof_gr_complex, RdsDecoder.VLEN)
        self.rds        = RdsDecoder()

    def _build_snapshots(self):
        """Spectrum snapshots for a GUI: one block of FFT_N contiguous samples of the channel IQ
        and of the MPX, about ten times a second. The FFT itself is done by whoever reads them,
        only when it wants them."""
        self.FFT_N = 2048
        keep = max(1, int(self.mpx_rate / self.FFT_N / 10))
        self.snap_iq_vec   = blocks.stream_to_vector(gr.sizeof_gr_complex, self.FFT_N)
        self.snap_iq_keep  = blocks.keep_one_in_n(gr.sizeof_gr_complex * self.FFT_N, keep)
        self.snap_iq       = blocks.probe_signal_vc(self.FFT_N)
        # all the dongle hands over (960 kHz), a few times a second: the spectrum around the
        # station, much of it empty, so a low percentile of it is the noise floor
        self.WB_N = 4096
        self.snap_wb_vec   = blocks.stream_to_vector(gr.sizeof_gr_complex, self.WB_N)
        self.snap_wb_keep  = blocks.keep_one_in_n(gr.sizeof_gr_complex * self.WB_N,
                                                  max(1, int(self.samp_rate / self.WB_N / 4)))
        self.snap_wb       = blocks.probe_signal_vc(self.WB_N)
        self.snap_pre_vec  = blocks.stream_to_vector(gr.sizeof_gr_complex, self.FFT_N)
        self.snap_pre_keep = blocks.keep_one_in_n(gr.sizeof_gr_complex * self.FFT_N, keep)
        self.snap_pre      = blocks.probe_signal_vc(self.FFT_N)
        self.snap_post_vec  = blocks.stream_to_vector(gr.sizeof_gr_complex, self.FFT_N)
        self.snap_post_keep = blocks.keep_one_in_n(gr.sizeof_gr_complex * self.FFT_N, keep)
        self.snap_post      = blocks.probe_signal_vc(self.FFT_N)
        self.snap_mpx_vec  = blocks.stream_to_vector(gr.sizeof_float, self.FFT_N)
        self.snap_mpx_keep = blocks.keep_one_in_n(gr.sizeof_float * self.FFT_N, keep)
        self.snap_mpx      = blocks.probe_signal_vf(self.FFT_N)

    def _build_audio(self, audio_device):
        """Stereo matrix, de-emphasis, high-cut, limiter, soft mute, audio. Returns the audio
        decimator's factor and taps (the meters' match)."""
        self.lmr_blend_l = blocks.multiply_const_ff(0.0)
        self.lmr_blend_r = blocks.multiply_const_ff(0.0)
        self.matrix_l = blocks.add_ff(1)
        self.matrix_r = blocks.sub_ff(1)
        self.scale_l  = blocks.multiply_const_ff(0.5)
        self.scale_r  = blocks.multiply_const_ff(0.5)

        self.deemph_us = 75                     # the Americas'; set_deemphasis(50) elsewhere
        ff, fb = self._deemph_taps(self.deemph_us)
        self.deemph_l = filter.iir_filter_ffd(ff, fb, False)
        self.deemph_r = filter.iir_filter_ffd(ff, fb, False)

        # High-cut: crossfade between a delay-matched dry path and a 6 kHz low-pass.
        # Matching the delay removes the comb notch the old crossfade produced.
        tr_taps = firdes.low_pass(1.0, self.mpx_rate, 6000, 5000, filter.window.WIN_HANN)
        tr_delay = (len(tr_taps) - 1) // 2
        self._tr_delay = tr_delay
        self.treble_dry_l = blocks.delay(gr.sizeof_float, tr_delay)
        self.treble_dry_r = blocks.delay(gr.sizeof_float, tr_delay)
        self.treble_full_l = blocks.multiply_const_ff(1.0)
        self.treble_full_r = blocks.multiply_const_ff(1.0)
        self.treble_lp_l = filter.fft_filter_fff(1, tr_taps)
        self.treble_lp_r = filter.fft_filter_fff(1, tr_taps)
        self.treble_lp_scale_l = blocks.multiply_const_ff(0.0)
        self.treble_lp_scale_r = blocks.multiply_const_ff(0.0)
        self.treble_sum_l = blocks.add_ff(1)
        self.treble_sum_r = blocks.add_ff(1)

        self.limiter_l  = analog.rail_ff(-0.95, 0.95)
        self.limiter_r  = analog.rail_ff(-0.95, 0.95)
        self.vol_gain_l = blocks.multiply_const_ff(1.0)
        self.vol_gain_r = blocks.multiply_const_ff(1.0)

        audio_decim = self.mpx_rate // self.audio_rate
        audio_taps = firdes.low_pass(1.0, self.mpx_rate, 16000, 2000, W)
        self.audio_decim_l = filter.fir_filter_fff(audio_decim, audio_taps)
        self.audio_decim_r = filter.fir_filter_fff(audio_decim, audio_taps)
        # Tone controls at the audio rate (radio/receiver.py)
        hr = 10 ** (-self._tone_atten_db(0, 0) / 20)
        for ch in ("l", "r"):
            self._make_tone(ch, hr)
        self.audio_sink = self._make_audio_sink(self.audio_rate, audio_device)
        return audio_decim, audio_taps

    def _build_meters(self, audio_decim, audio_taps):
        """Monitoring taps (read only, see radio/meters.py): station audio after de-emphasis, ahead
        of treble cut / limiter / volume, and the composite. 0 dBFS on the audio meter = 75 kHz of
        L+R deviation (1.8 x 0.5). Nothing here feeds the audio path."""
        self.audio_meter = self.mod_meter = None
        if rx_meters is not None:
            kb1, ka1, kb2, ka2 = rx_meters.k_weighting(self.audio_rate)
            for ch in ("l", "r"):
                setattr(self, f"meter_decim_{ch}", filter.fir_filter_fff(audio_decim, audio_taps))
                setattr(self, f"kw1_{ch}", filter.iir_filter_ffd(kb1, ka1, False))
                setattr(self, f"kw2_{ch}", filter.iir_filter_ffd(kb2, ka2, False))
            self.audio_meter = rx_meters.AudioMeterBlock(self.audio_rate, ref=0.9)
            # Deviation gets its own path. The main channel filter trims FM sidebands
            # (74 kHz read as 90+), and a wide path lets first-adjacent stations in
            # (one at -6 dB read 120 kHz). This one is +/-110 kHz at 480 ksps, then the
            # composite is cut at 60 kHz: main channel, pilot and RDS (no SCAs), where
            # the beats and noise from outside the channel mostly fall above 60 kHz.
            # Tested on a clipped 100% station: 74.7 clean, 75.2 with a -6 dB first
            # adjacent, 74.0 on lightly processed program (true peak 75.0 in each).
            mod_dec = self.samp_rate // 480_000
            mod_rate = self.samp_rate / mod_dec
            self.mod_xlate = filter.freq_xlating_fir_filter_ccf(
                mod_dec, firdes.low_pass(1.0, self.samp_rate, 200e3, 160e3, W), -self.LO_NUDGE, self.samp_rate)
            self.mod_chan = filter.fir_filter_ccf(1, firdes.low_pass(1.0, mod_rate, 110e3, 20e3, W))
            self.mod_demod = analog.quadrature_demod_cf(mod_rate / (2 * math.pi * 1000.0))   # kHz
            self.mod_lp = filter.fir_filter_fff(2, firdes.low_pass(1.0, mod_rate, 61e3, 8e3, W))
            self.mod_meter = rx_meters.ModMeterBlock(scale=1.0, over_pos=75.0, over_neg=75.0)

    # ------------------------------------------------------------------
    def stereo_lowpass(self):
        """The 15 kHz low-pass (taps at mpx_rate) the stereo decoder puts on L+R and on L-R.
        L+R reaches the matrix len(taps) - 1 samples after addon_tap(); an add-on's L-R
        through these same taps, lined up to that, matches the main channel exactly."""
        return firdes.low_pass(1.0, self.mpx_rate, 15000, 2000, filter.window.WIN_HAMMING)

    def addon_tap(self):
        """Add-ons listen to the composite (MPX) as the FM demodulator made it: real, at mpx_rate,
        MPX_FULL = 75 kHz deviation, lined up with what the stereo decoder gets from static cut."""
        return (self.static, 1)

    def _attach_addons(self):
        """Start the installed add-ons. Each one that brings a stereo decoder joins the
        matrix; a decoder that can't be used costs one line and the add-on runs on."""
        Receiver._attach_addons(self)
        for a in self.addons:
            dec = a.stereo_decoder()
            if not dec:
                continue
            try:
                self._wire_stereo(a, dec)
            except Exception as e:
                print(f"Add-on '{a.name}' stereo not used: {type(e).__name__}: {e}")

    def _wire_stereo(self, addon, dec):
        """The blocks that let a stereo add-on's L-R stand in for the pilot decoder's and
        raise the main channel while its stereo is on (_connect_flowgraph wires them)."""
        out = dec['out']
        if not (isinstance(out, tuple) and len(out) == 2):
            raise ValueError(f"out should be (block, port), not {out!r}")
        gain = float(dec.get('main_gain', 1.0))
        if not 0.5 <= gain <= 4.0:
            raise ValueError(f"main_gain {gain} is out of range")
        if self._stereo is None:                 # what every stereo add-on shares
            self.lmr_k_own = blocks.multiply_const_ff(1.0)   # the pilot decoder's L-R...
            self.lmr_mix   = blocks.add_ff(1)                # ...or one add-on's
            self.lpr_k     = blocks.multiply_const_ff(1.0)   # main channel make-up
            self._stereo = dict(entries=[], route=None, gain_db=0.0)
        self._stereo['entries'].append(dict(
            addon=addon, out=out, main_gain=gain, wide=bool(dec.get('wide', False)),
            nr=bool(dec.get('noise_reduction', False)),
            k=blocks.multiply_const_ff(0.0)))                # this add-on's L-R into the mix

    def _ref_phasor(self):
        """2 x e^(j(90 deg + trim)), times a small droop correction.

        Amplitude 2 is what coherent DSB/SSB demodulation needs. 90 degrees
        because the PLL locks to the pilot's cosine phase while the stereo
        subcarrier is a sine. The quadrature demodulator measures phase change
        across one sample, which rolls off as sinc(f/fs): about 4% low at
        38 kHz, enough to cost several dB of separation, so it is undone here."""
        droop = float(np.sinc(38000.0 / self.mpx_rate))
        ph = math.radians(90.0 + self.phase_trim)
        a = 2.0 / droop
        return complex(a * math.cos(ph), a * math.sin(ph))

    def _connect_flowgraph(self):
        c = self.connect

        # Front end
        c(self.src, self.dc_sub, self.rf_filter, self.if_filter, self.eq_agc)
        c(self.dc_sub, self.snap_wb_vec, self.snap_wb_keep, self.snap_wb)
        c(self.eq_agc, self.echo, self.fm_demod)
        c(self.echo, self.eq_mag2)
        c(self.eq_mag2, (self.eq_mag4, 0))
        c(self.eq_mag2, (self.eq_mag4, 1))
        c(self.eq_mag2, self.eq_int2, (self.eq_pack, 0))
        c(self.eq_mag4, self.eq_int4, (self.eq_pack, 1))
        c(self.eq_pack, self.eq_probe)
        c(self.src, self.dc_int, self.dc_probe)
        c(self.src, self.wb_c2f)
        c((self.wb_c2f, 0), self.wb_abs_i, (self.wb_max, 0))
        c((self.wb_c2f, 1), self.wb_abs_q, (self.wb_max, 1))
        c(self.wb_max, self.wb_rail, self.wb_clips, (self.wb_pack, 1))
        c(self.src, self.wb_mag2, self.wb_pow, (self.wb_pack, 0))
        c(self.wb_pack, self.wb_probe)
        if self.record_iq:
            c(self.src, self.rec_conv, self.rec_sink)

        # Circle CNR on the channel IQ
        c(self.if_filter, self.ch_mag2)          # the raw channel circle, ahead of the equalizer
        c(self.ch_mag2, (self.ch_mag4, 0))
        c(self.ch_mag2, (self.ch_mag4, 1))
        c(self.ch_mag2, self.ch_int2, (self.ch_pack, 0))
        c(self.ch_mag4, self.ch_int4, (self.ch_pack, 1))
        c(self.ch_pack, self.circ_probe)

        # MPX
        c(self.echo, (self.static, 0))
        c(self.fm_demod, (self.static, 1))
        c((self.static, 1), self.static_raw)     # addon_tap(), when nobody listens
        mpx = (self.static, 0)
        c(mpx, self.nr_ref_m, self.nr_dly_m, (self.nr, 0))
        c(self.lmr_demod, self.nr_ref_s, self.nr_dly_s, (self.nr, 1))
        c(self.rf_filter, self.wb_demod, self.dev_vec, self.dev_keep, self.dev_probe)
        c(mpx, self.lpr_filter, self.lpr_delay)
        c(mpx, self.pilot_filter, self.f2c, self.pilot_pll)
        c(self.pilot_pll, (self.freq_doubler, 0))
        c(self.pilot_pll, (self.freq_doubler, 1))
        c(self.freq_doubler, self.ref_rotate, self.ref_to_real)
        c(self.f2c, (self.pilot_mix, 0))
        c(self.pilot_pll, (self.pilot_mix, 1))
        c(self.pilot_mix, self.pilot_int, self.pilot_probe)
        c(mpx, self.lmr_bp_filter, (self.lmr_demod, 0))
        c(self.ref_to_real, (self.lmr_demod, 1))
        c(self.lmr_demod, self.lmr_lp_filter)
        lpr, lmr = self.lpr_delay, self.lmr_lp_filter      # what the matrix takes
        if self._stereo is not None:                       # stereo add-ons join in
            c(self.lmr_lp_filter, self.lmr_k_own, (self.lmr_mix, 0))
            for i, e in enumerate(self._stereo['entries'], 1):
                c(e['out'], e['k'], (self.lmr_mix, i))
            c(self.lpr_delay, self.lpr_k)
            lpr, lmr = self.lpr_k, self.lmr_mix

        # Spectrum snapshots
        c(self.rf_filter, self.snap_iq_vec, self.snap_iq_keep, self.snap_iq)
        c(self.eq_agc, self.snap_pre_vec, self.snap_pre_keep, self.snap_pre)
        c(self.echo,                                         # the constellation shows what you hear
          self.snap_post_vec, self.snap_post_keep, self.snap_post)
        c(self.fm_demod, self.snap_mpx_vec, self.snap_mpx_keep, self.snap_mpx)

        # RDS
        c(self.fm_demod, self.rds_xlate, self.rds_agc, self.rds_costas,
          self.rds_resamp, self.rds_vec, self.rds)

        if self.lmr_only:
            print("*** DIAGNOSTIC MODE: L-R path only (centered content silent) ***")
            c(lpr, blocks.null_sink(gr.sizeof_float))
            c(lmr, self.lmr_blend_l, self.deemph_l)
            c(lmr, self.lmr_blend_r, self.deemph_r)
        else:
            c(lmr, self.lmr_blend_l)
            c(lmr, self.lmr_blend_r)
            c(lpr, (self.matrix_l, 0))
            c(self.lmr_blend_l, (self.matrix_l, 1))
            c(lpr, (self.matrix_r, 0))
            c(self.lmr_blend_r, (self.matrix_r, 1))
            c(self.matrix_l, self.scale_l, self.deemph_l)
            c(self.matrix_r, self.scale_r, self.deemph_r)

        for ch in ("l", "r"):
            g = lambda n: getattr(self, f"{n}_{ch}")
            c(g("deemph"), g("treble_dry"), g("treble_full"), (g("treble_sum"), 0))
            c(g("deemph"), g("treble_lp"), g("treble_lp_scale"), (g("treble_sum"), 1))
            c(g("treble_sum"), g("limiter"), g("vol_gain"), g("audio_decim"))
        c(self.audio_decim_l, (self.nr_m_sum, 0))
        c(self.audio_decim_r, (self.nr_m_sum, 1))
        c(self.audio_decim_l, (self.nr_s_dif, 0))
        c(self.audio_decim_r, (self.nr_s_dif, 1))
        c(self.nr_m_sum, self.nr_m, (self.nr, 2))
        c(self.nr_s_dif, self.nr_s, (self.nr, 3))
        for i, out in enumerate((self.nr_l, self.nr_r)):
            c((self.nr, 0), (out, 0))
            c((self.nr, 1), (out, 1))
        c((self.static, 1), (self.sca_dec, 0))   # the composite with its static: SCA sits above the main
        c(self.dc_sub, self.sca_xlate, self.sca_chan, self.sca_demod, self.sca_lp,
          (self.sca_dec, 1))                     # (and as received: no echo canceller, no IF filter)
        c(self.sca_dec, self.sca_l, (self.nr_l, 2))     # program, and stands in for it here
        c(self.sca_dec, self.sca_r, (self.nr_r, 2))
        for idx, ch in enumerate(("l", "r")):
            self._connect_tone(getattr(self, f"nr_{ch}"), ch, idx)

        # Monitoring taps (listen only)
        if self.audio_meter is not None:
            for idx, ch in enumerate(("l", "r")):
                g = lambda n: getattr(self, f"{n}_{ch}")
                c(g("deemph"), g("meter_decim"), (self.audio_meter, idx))
                c(g("meter_decim"), g("kw1"), g("kw2"), (self.audio_meter, idx + 2))
            c(self.dc_sub, self.mod_xlate, self.mod_chan, self.mod_demod, self.mod_lp, self.mod_meter)

    # ------------------------------------------------------------------
    # Control state
    # ------------------------------------------------------------------
    def _init_control(self, rf_gain, agc, log_path):
        now = time.monotonic()
        self.agc_enabled   = bool(agc) and not self.own_gain
        self._gain_idx     = self._nearest_gain_idx(rf_gain)
        self.gain_db       = self.gains[self._gain_idx]
        self.src.set_gain(self.gain_db)

        self._t_last       = now
        self._blank_until  = now + self.AGC_SETTLE_S
        self._snap_next    = True
        self._last_circ    = None
        self._last_wb      = None
        self._q_hist       = deque(maxlen=self.ATTACK_CONFIRM)
        self._q_log        = deque()          # (t, q_raw) for AGC judging
        self._q_ctrl       = 0.0
        self._q_slow       = 0.0
        self._q_slow_snap  = True
        self._hold_until   = now
        self._dc           = 0j
        self._dc_fresh     = True

        self._last_clip_t  = now
        self._agc_probe    = None             # (start_t, prev_idx, baseline_db)
        self._agc_lockout  = now
        self._agc_next_ok  = now

        self.blend_enabled = True
        self.hicut_enabled = True
        self.eq_mode       = 'auto'           # 'off' | 'on' | 'auto'
        self.if_mode       = 'auto'           # 'auto' | 'wide' | 'narrow'
        self.if_khz        = self.IF_WIDE_KHZ # applied half-bandwidth (IF_WIDE_KHZ = wide)
        self.if_target_khz = self.IF_WIDE_KHZ
        self._if_cur       = self.IF_WIDE_KHZ
        self._if_psd       = None             # channel spectrum, averaged
        self._if_last_iq   = None
        self._if_last_wb   = None
        self._n0_hz        = None             # noise floor, power per Hz
        self._if_t         = 0.0
        self._if_win       = np.hanning(self.FFT_N)
        self._if_wp        = float(np.sum(self._if_win ** 2))
        self._wb_win       = np.hanning(self.WB_N)
        self._wb_wp        = float(np.sum(self._wb_win ** 2))
        fr = np.abs(np.fft.fftshift(np.fft.fftfreq(self.FFT_N, 1 / self.mpx_rate)))
        self._if_af        = fr
        self._if_nb95      = int(np.sum(fr < 95e3))
        self._if_nb200     = int(np.sum(fr < 100e3))
        self._if_rings     = [(fr >= k - 2e3) & (fr < k + 2e3) for k in np.arange(0, 96e3, 1e3)]
        self.spec_snr_db   = None             # station SNR in 200 kHz, from the spectrum
        self.occupied_khz  = None             # where the station meets the noise
        self._edge_hold    = 0.0              # ...held from the loud moments
        self._snr_inst     = deque(maxlen=20)   # per-snapshot SNR, last ~2 s
        self._q_win        = deque()          # (t, q) for the smart release
        self.dip_hicut     = self.DIP_HICUT
        self.sca           = None             # the subcarrier playing (67, 92), or None: the main program
        self.noise_reduction = self.NOISE_REDUCTION
        self._dev_snaps    = deque(maxlen=25) # (program RMS deviation kHz, L-R share), ~5 s
        self._dev_last     = None
        self.dev_khz       = None             # estimated peak deviation of this station
        self.lr_program    = None             # carries real L-R (stereo program)?
        self.audio_top_khz = 15.0             # highest audio frequency with real energy
        self.if_snr_db     = None             # what the IF eases open by: the dips, not the average
        self.mp_excess_db  = 0.0              # circle CNR shortfall vs the noise: multipath
        self.eq_gate       = False            # the echo canceller has something to fix
        self._q_pre_slow   = None
        self.q_exp_db      = None             # IF-spectrum CNR (None when not available)
        self.eq_ctrl_cap_db = None            # credit cap in force (None when not capping)
        self.eq_cnr_db     = 0.0
        self.pre_cnr_db    = 0.0
        self.eq_gain_db    = 0.0
        self.eq_active     = False
        self._muted        = False
        self._out_gain     = (1.0, 1.0)       # user volume x balance, left / right
        self._tune_cnr     = []               # raw CNR windows since the last tune (for seek)
        self._rds_reset_pending = False

        self._pilot_on     = False
        self._ind_on       = False
        self._ind_changed  = now

        # Public read-outs
        self.cnr_db = self.raw_cnr_db = 0.0
        self.channel_dbfs = self.composite_dbfs = -120.0
        self.clip_pct = 0.0
        self.pilot_level = 0.0
        self.pilot_present = False
        self.current_blend = 0.0
        self.current_treble = 1.0
        self.current_vol = 1.0
        self.stereo_indicator = False

        self._log = None
        if log_path:
            # append, so a dongle reconnect in the GUI does not wipe the drive log
            self._log = open(log_path, "a", buffering=1)
            if self._log.tell() == 0:
                self._log.write("t,freq_mhz,center_mhz,agc,gain_db,clip_pct,composite_dbfs,"
                                "channel_dbfs,cnr_raw_db,cnr_ctrl_db,pilot,stereo,blend,treble,vol,"
                                "cnr_pre_db,cnr_eq_db,eq_cap_db,q_exp_db,eq_gain_db,eq_active,"
                                "static_cut,static_stereo,static_noise_db\n")
        self._t0 = now

    def _nearest_gain_idx(self, g):
        return int(np.argmin([abs(x - g) for x in self.gains]))

    def _apply_gain_idx(self, idx, now):
        idx = int(min(max(idx, 0), len(self.gains) - 1))
        if idx == self._gain_idx:
            return False
        self._gain_idx = idx
        self.gain_db = self.gains[idx]
        self.src.set_gain(self.gain_db)
        self._blank_until = now + self.AGC_SETTLE_S
        self._dc_fresh = True                 # LO leakage changes with gain
        return True

    def _step_idx(self, direction, min_db):
        """Index at least min_db away from the current gain in the given direction
        (upward moves stop at the AGC ceiling)."""
        cur = self.gains[self._gain_idx]
        idx = self._gain_idx
        while 0 <= idx + direction < len(self.gains):
            if direction > 0 and self.gains[idx + 1] > self.AGC_MAX_DB:
                break
            idx += direction
            if abs(self.gains[idx] - cur) >= min_db:
                break
        return idx

    # ------------------------------------------------------------------
    # Public controls (safe to call from a GUI thread)
    # ------------------------------------------------------------------
    @property
    def addon_stereo(self):
        """The label of the stereo add-on whose system this station uses, or None."""
        st, src = self._stereo, self._stereo_source()
        if st is None or not isinstance(src, dict) or st['route'] is None \
                or st['entries'][st['route']] is not src:
            return None
        return src['addon'].label

    def source_freq(self):
        return self.rf_freq(self.freq) + self.LO_NUDGE

    def rf_freq(self, freq):
        """RF frequency actually received for a channel (87.7 -> 87.75 MHz)."""
        khz = int(round(freq / 1e3))
        return self.CHANNEL_RF_KHZ.get(khz, khz) * 1e3

    @property
    def rds_ps(self):
        return self.rds.ps

    @property
    def rds_rt(self):
        return self.rds.rt

    @property
    def rds_pi(self):
        return self.rds.pi

    @property
    def rds_call(self):
        """US call letters derived from the PI code (None if not a US call)."""
        return self.rds.call

    @property
    def rds_pty(self):
        return self.rds.pty

    def signal_level(self):
        """(channel dBFS, tuner gain dB). The gain is known (this receiver's own AGC sets it,
        the tuner's is never on), but for a device that sets its own (an Airspy HF+)."""
        return self.channel_dbfs, (None if self.own_gain else self.gain_db)

    def snapshot(self, kind):
        """Latest FFT_N samples: kind 'iq' = channel IQ (complex, 240 kHz),
        'mpx' = demodulated composite (float, 1.8 = 75 kHz deviation)."""
        if kind == 'iq':
            return np.asarray(self.snap_iq.level(), dtype=np.complex64)
        if kind == 'pre':                       # level-normalised, before the equalizer
            return np.asarray(self.snap_pre.level(), dtype=np.complex64)
        if kind == 'post':                      # after the equalizer
            return np.asarray(self.snap_post.level(), dtype=np.complex64)
        return np.asarray(self.snap_mpx.level(), dtype=np.float32)

    @property
    def rds_synced(self):
        return self.rds.synced

    # the rest of RDS: traffic flags, music/speech, AF list, clock, PTYN, link health
    @property
    def rds_tp(self):
        return self.rds.tp

    @property
    def rds_ta(self):
        return self.rds.ta

    @property
    def rds_ms(self):
        return self.rds.ms

    @property
    def rds_af(self):
        return sorted(self.rds.af)

    @property
    def rds_ct(self):
        return self.rds.ct

    @property
    def rds_ptyn(self):
        return self.rds.ptyn

    @property
    def rds_rate(self):
        """RDS groups per second (about 11.4 when every group gets through)."""
        t = list(self.rds._g_times)
        return (len(t) - 1) / (t[-1] - t[0]) if len(t) > 2 and t[-1] > t[0] else 0.0

    @property
    def rds_bler(self):
        """Share of RDS blocks that failed their check, percent."""
        r = self.rds
        return 100.0 * (1 - r.blocks_ok / r.blocks_all) if r.blocks_all else 0.0

    def set_output_gain(self, left, right):
        """User volume and balance as linear gains (applied after the soft mute)."""
        with self._lock:
            self._out_gain = (max(0.0, float(left)), max(0.0, float(right)))

    def set_mute(self, muted):
        """Hard mute (used while seeking); audio returns at the normal soft-mute level."""
        with self._lock:
            self._muted = bool(muted)
            if self._muted:
                self.vol_gain_l.set_k(0.0)
                self.vol_gain_r.set_k(0.0)
                self.sca_l.set_k(0.0)
                self.sca_r.set_k(0.0)

    def _deemph_taps(self, us):
        """A first-order de-emphasis (time constant `us` microseconds) at mpx_rate, by the bilinear
        transform: (feed-forward, feedback) taps."""
        w_c, k = 1.0 / (us * 1e-6), 2.0 * self.mpx_rate
        b0 = w_c / (k + w_c)
        a1 = (w_c - k) / (w_c + k)
        return [b0, b0], [1.0, a1]

    def set_deemphasis(self, us):
        """Broadcast FM's de-emphasis: 75 us in the Americas (and for NTSC TV sound), 50 us almost
        everywhere else (and for PAL TV sound)."""
        if us == self.deemph_us:
            return
        self.deemph_us = us
        ff, fb = self._deemph_taps(us)
        self.deemph_l.set_taps(ff, fb)
        self.deemph_r.set_taps(ff, fb)

    def set_enhancements(self, blend=None, hicut=None):
        """Turn stereo blend / high-cut on or off (off = always full stereo /
        full treble whenever there is a pilot / signal)."""
        with self._lock:
            if blend is not None:
                self.blend_enabled = bool(blend)
            if hicut is not None:
                self.hicut_enabled = bool(hicut)

    def set_eq_mode(self, mode):
        """'off', 'on' or 'auto' (use the equalizer only when it measurably helps;
        it drops out by itself when it stops helping, parked or moving)."""
        with self._lock:
            if mode in ('off', 'on', 'auto'):
                self.eq_mode = mode
                self.echo.mode = mode

    SCA_STAY_HZ = 50e3               # a retune further than this goes back to the main program

    def set_sca(self, channel):
        """Play the program on a subcarrier, 67 or 92 (kHz), in place of the main one; None: the main one.
        The channel filter opens a little and the IF filter stays wide meanwhile."""
        with self._lock:
            channel = channel if channel in self.sca_dec.core.CHANNELS else None
            if channel == self.sca:
                return
            self.sca = self.sca_dec.want = channel
            self.sca_chan.set_taps(self._sca_taps(channel))
            self.rf_filter.set_taps(self._ch_taps(self.CHANNEL_HZ if channel is None else self.CHANNEL_SCA_HZ))
            self._if_apply(self.IF_NARROW_KHZ if self.if_mode == 'narrow' else self.IF_WIDE_KHZ)

    def set_sca_deemphasis(self, us):
        """150 us (usual for an SCA) or 75."""
        self.sca_dec.deemph_us = float(us)

    def sca_heard(self):
        """The subcarriers there now, as (67, 92), (67,)... None on a station that uses the composite for
        a stereo add-on's system."""
        if isinstance(self._stereo_source(), dict):
            return ()
        return tuple(c for c, there in self.sca_dec.core.there.items() if there)

    def sca_level(self, channel):
        """(injection in percent of 75 kHz, dB over the noise in its own width)."""
        c = self.sca_dec.core
        return c.level[channel], c.cn_db[channel]

    def eq_reset(self):
        """The echo canceller starts clean."""
        self.echo.restart()

    def set_agc(self, enabled):
        with self._lock:
            self.agc_enabled = bool(enabled) and not self.own_gain
            self._agc_probe = None
            self._agc_lockout = time.monotonic()

    def set_manual_gain(self, gain_db):
        """Manual override: turns AGC off and sets the nearest tuner step."""
        with self._lock:
            self.agc_enabled = False
            self._agc_probe = None
            self._apply_gain_idx(self._nearest_gain_idx(gain_db), time.monotonic())

    def set_gain(self, gain_db):
        self.set_manual_gain(gain_db)

    def set_freq(self, freq):
        with self._lock:
            now = time.monotonic()
            if self.sca is not None and abs(freq - self.freq) > self.SCA_STAY_HZ:
                self.set_sca(None)
            self.freq = freq
            self.sca_dec.fresh = True
            self.src.set_center_freq(self.rf_freq(freq) + self.LO_NUDGE)
            self._tune_cnr = []
            self.rds.request_reset()
            self._rds_reset_pending = True        # and again once stale samples have passed
            self._blank_until = now + self.TUNE_SETTLE_S
            self._snap_next = True
            self._q_slow_snap = True
            self._q_hist.clear()
            self._q_log.clear()
            self._agc_probe = None
            self._agc_lockout = now
            self._last_clip_t = now - self.AGC_UP_WAIT_S + 0.5   # allow a quick first look
            self._pilot_on = False
            self.eq_reset()
            self.static.restart()
            self._if_psd, self._q_pre_slow, self._edge_hold = None, None, 0.0
            self._snr_inst.clear()
            self._dev_snaps.clear()
            self.dev_khz, self.lr_program = None, None
            self._q_win.clear()
            self._if_apply(self.IF_WIDE_KHZ if self.if_mode != 'narrow' else self.IF_NARROW_KHZ)
            self.eq_gate = False
            self._reset_addons()
            if self._stereo is not None:          # a new station: the pilot decoder, level as is
                self._stereo_set_route(None)
                self._stereo['gain_db'] = 0.0
                self.lpr_k.set_k(1.0)

    def _if_failed(self, e):
        """The IF measurement hit something unexpected: fall back to wide, say so once, and let the
        radio play on."""
        if not getattr(self, '_if_fail_said', False):
            self._if_fail_said = True
            print(f"IF bandwidth: {type(e).__name__}: {e} (staying wide)")
        try:
            if self.if_khz < self.IF_WIDE_KHZ and self.if_mode == 'auto':
                self._if_apply(self.IF_WIDE_KHZ)
        except Exception as e2:
            if not getattr(self, '_if_wide_said', False):
                self._if_wide_said = True
                print(f"IF bandwidth: could not go wide: {type(e2).__name__}: {e2}")

    def set_noise_reduction(self, on):
        self.noise_reduction = bool(on)
        self.sca_dec.core.nr_on = self.noise_reduction

    @property
    def nr_reduction_db(self):
        return self.nr.reduction_db

    def set_dip_hicut(self, on):
        """Static cut on or off."""
        self.dip_hicut = bool(on)

    @property
    def dip_activity(self):
        """How much static cut is taking off the top end right now (0..1)."""
        return self.static.activity

    def _dev_update(self):
        """Station deviation and stereo content, from the demodulator ahead of the
        IF (so a narrow IF can't make it read low). Noise is taken out using the
        empty 16-18.5 kHz gap (FM noise rises with frequency squared)."""
        v = self.dev_probe.level()
        if len(v) != 4096 or (self._dev_last is not None and v[0] == self._dev_last) or not np.any(np.asarray(v)):
            return
        self._dev_last = v[0]
        x = np.asarray(v)
        w = self._if_win if len(self._if_win) == 4096 else np.hanning(4096)
        P = np.abs(np.fft.rfft((x - np.mean(x)) * w)) ** 2
        P *= 2.0 / (np.sum(w ** 2) * len(x))                        # power per bin, kHz^2
        f = np.fft.rfftfreq(len(x), 1 / self.mpx_rate)
        band = lambda a, b: float(np.sum(P[(f >= a) & (f < b)]))
        gap = band(16000, 18500)
        k3 = lambda a, b: (b ** 3 - a ** 3)
        g3 = k3(16.0, 18.5)
        lpr = max(band(50, 15000) - 0.8 * gap * k3(0.05, 15.0) / g3, 1e-6)
        lmr = max(band(23000, 53000) - 0.8 * gap * k3(23.0, 53.0) / g3, 0.0)
        # Is there program above 5 kHz, or only the noise the 16-18.5 kHz gap predicts?
        # (speech has nothing up there; music does) -> highest modulating frequency
        # (noise scaled flat from the gap: on weak signals it's mostly threshold clicks,
        # which are flat, and flat is the cautious assumption for this test)
        hf_ratio = band(5000, 15000) / max(gap * (10.0 / 2.5), 1e-12)
        self._dev_snaps.append((math.sqrt(lpr + lmr), lmr / (lpr + lmr), 15.0 if hf_ratio > 1.6 else 5.0))
        if len(self._dev_snaps) >= self.DEV_MIN_SNAPS:
            rms = np.percentile([a for a, _, _ in self._dev_snaps], 90)
            self.dev_khz = float(min(75.0, self.DEV_CREST * rms))
            self.lr_program = float(np.median([b for _, b, _ in self._dev_snaps])) > 0.05
            self.audio_top_khz = float(np.median([c for _, _, c in self._dev_snaps]))

    def set_if_mode(self, mode):
        """'auto' (follows the station), 'wide' (never narrows) or 'narrow'."""
        if mode in ('auto', 'wide', 'narrow'):
            with self._lock:
                self.if_mode = mode
                if mode == 'wide':
                    self._if_apply(self.IF_WIDE_KHZ)
                elif mode == 'narrow':
                    self._if_apply(self.IF_NARROW_KHZ)

    def _if_taps(self, khz):
        """Windowed-sinc low-pass of fixed length (so a fixed delay); None or
        IF_WIDE_KHZ and up = a pure delay (no filtering at all)."""
        n, m = self.IF_TAPS, (self.IF_TAPS - 1) // 2
        if khz is None or khz >= self.IF_WIDE_KHZ:
            h = np.zeros(n)
            h[m] = 1.0
        else:
            fc = khz * 1e3 / self.mpx_rate
            h = 2 * fc * np.sinc(2 * fc * (np.arange(n) - m)) * np.kaiser(n, 6.0)
            h /= np.sum(h)
        return [float(v) for v in h]

    def _if_apply(self, khz):
        if self.sca is not None:              # a subcarrier needs the whole channel
            khz = self.IF_WIDE_KHZ
        self._if_cur = khz
        self.if_khz = khz
        self.if_filter.set_taps(self._if_taps(khz))

    def _if_update(self, now, dt):
        """Spectrum and noise floor -> how wide the station really is -> slide
        the IF filter toward that (rate-limited, so it morphs rather than jumps)."""
        iq = self.snap_iq.level()
        if len(iq) == self.FFT_N and (self._if_last_iq is None or iq[0] != self._if_last_iq) \
                and np.any(np.asarray(iq)):                       # all zeros = no samples yet
            self._if_last_iq = iq[0]
            X = np.abs(np.fft.fftshift(np.fft.fft(np.asarray(iq) * self._if_win))) ** 2 / self._if_wp
            self._if_psd = X if self._if_psd is None else 0.9 * self._if_psd + 0.1 * X
            if getattr(self, '_if_n0', 0.0) > 0:                 # this snapshot's SNR (fades show up)
                si = float(np.sum(X[self._if_af < 95e3])) - self._if_n0 * self._if_nb95
                self._snr_inst.append(10 * math.log10(max(si, 1e-20) / (self._if_n0 * self._if_nb200)))
        wb = self.snap_wb.level()
        if len(wb) == self.WB_N and (self._if_last_wb is None or wb[0] != self._if_last_wb) \
                and np.any(np.asarray(wb)):
            self._if_last_wb = wb[0]
            P = np.abs(np.fft.fftshift(np.fft.fft(np.asarray(wb) * self._wb_win))) ** 2 / self._wb_wp
            k = self.WB_N // 10                                   # ignore the tuner's band edges
            n0 = float(np.percentile(P[k:-k], 30)) / (self.samp_rate / self.WB_N)
            if n0 > 0 and math.isfinite(n0):
                self._n0_hz = n0 if self._n0_hz is None else 0.8 * self._n0_hz + 0.2 * n0
        if now - self._if_t < 0.25:
            return
        self._if_t = now
        if self._if_psd is None or self._n0_hz is None or now < self._blank_until:
            return
        af, psd = self._if_af, self._if_psd
        n0 = self._n0_hz * self.mpx_rate / self.FFT_N                 # per bin, from the whole band
        # The tuner's noise is a little higher near where it's tuned. If the outer
        # part of the channel is within 6 dB of the band's floor, that's noise
        # (a weak station): use it. Much higher is a strong station's sidebands.
        n0_local = float(np.median(psd[(af > 60e3) & (af < 88e3)]))
        if 0 < n0_local <= n0 * 4.0:
            n0 = n0_local
        if not (n0 > 0 and math.isfinite(n0)):                   # nothing to measure against yet
            return
        S = float(np.sum((psd - n0)[af < 95e3]))
        self._if_S, self._if_n0 = S, n0
        self.spec_snr_db = 10 * math.log10(max(S, 1e-20) / (n0 * np.sum(af < 100e3)))
        exc = np.maximum(psd - n0, 0.0)
        above = [np.mean(exc[r]) >= n0 for r in self._if_rings]   # 1 kHz steps outward
        edge, gap = 0, 0
        for i, a in enumerate(above):                           # contiguous from the centre:
            if a:                                               # stop at the first real gap
                edge, gap = i, 0
            else:
                gap += 1
                if gap >= 3:
                    break
        if edge >= self._edge_hold:
            self._edge_hold = float(edge)
        else:
            self._edge_hold = max(float(edge), self._edge_hold - 0.25 * self.IF_EDGE_DECAY)
        self.occupied_khz = self._edge_hold
        if self.if_mode == 'wide' or self.sca is not None:
            tgt = self.IF_WIDE_KHZ
        elif self.if_mode == 'narrow':
            tgt = self.IF_NARROW_KHZ
        elif self.spec_snr_db >= self.IF_FULL_SNR_DB and (
                len(self._snr_inst) < 5 or np.percentile(self._snr_inst, 20) >= self.IF_FULL_SNR_DB):
            tgt = self.IF_WIDE_KHZ
        else:
            edge_t = min(max(self.occupied_khz + self.IF_MARGIN_KHZ, self.IF_MIN_KHZ), self.IF_WIDE_KHZ)
            # never narrower than the station needs (Carson: deviation + top modulating
            # frequency); unknown deviation = stay wide. Music at 75 kHz never narrows.
            if self.dev_khz is None:
                edge_t = self.IF_WIDE_KHZ
            else:
                ftop = 53.0 if self.lr_program else max(getattr(self, 'audio_top_khz', 15.0), 3.0)
                edge_t = min(max(edge_t, self.dev_khz + ftop + self.IF_MARGIN_KHZ), self.IF_WIDE_KHZ)
            # ease open by the low points of the last 2 s, so fades still get the narrow filter
            snr_r = float(np.percentile(self._snr_inst, 20)) if len(self._snr_inst) >= 5 else self.spec_snr_db
            self.if_snr_db = min(snr_r, self.spec_snr_db)
            frac = (self.if_snr_db - self.IF_ADAPT_SNR_DB) / (self.IF_FULL_SNR_DB - self.IF_ADAPT_SNR_DB)
            tgt = edge_t + (self.IF_WIDE_KHZ - edge_t) * min(max(frac, 0.0), 1.0)
        self.if_target_khz = tgt
        cur = self._if_cur
        rate = self.IF_SLEW_IN if tgt < cur else self.IF_SLEW_OUT
        step = 0.25 * rate
        new = cur + max(-step, min(step, tgt - cur))
        if abs(new - self.if_khz) >= self.IF_STEP_KHZ or (new >= self.IF_WIDE_KHZ) != (self.if_khz >= self.IF_WIDE_KHZ):
            self._if_apply(new)
        else:
            self._if_cur = new

    def set_force_mono(self, on):
        """Mono: no L-R at all, so the STEREO light stays dark."""
        with self._lock:
            self.target_lmr = 0.0 if on else self._lmr_gain

    def audio_lag(self):
        """How far the sound card trails what this receiver measures, in seconds:
        (meters, front end). The samples GNU Radio has queued between the meter
        tap (de-emphasis) or the channel filter and the audio sink, plus the fixed
        delays after the tap (noise reducer, treble path), and the cushion of
        silence ahead of them (AUDIO_CUSHION_S). The sound card's own buffer
        otherwise, or Bluetooth, isn't included. None if the counters aren't there."""
        with self._lock:                   # not mid-rewire (receiver.py, _reconnect)
            if not self._counting():
                return None
            try:
                held = self._cushion_ahead()
                played = self.audio_sink.nitems_read(0) - held      # (of the program: not the silence)
                to_audio = self.audio_rate / self.mpx_rate
                tap = self.deemph_l.nitems_written(0) * to_audio
                front = self.rf_filter.nitems_written(0) * to_audio
            except Exception:
                return None
        fixed = self.NR_FFT + getattr(self, '_tr_delay', 0) * to_audio + held    # and behind the cushion
        r = float(self.audio_rate)
        ahead = (self.echo.latency + self.static.latency) * to_audio    # before the meter tap
        return max(0.0, tap - played + fixed) / r, max(0.0, front - played + fixed + ahead) / r

    def eq_taps(self):
        """The echo canceller as heard: (taps, the main path near tap 0, mix weight 0 = raw ..
        1 = in). Taps are spaced 1 / mpx_rate."""
        return self.echo.taps, float(self.echo.mix)

    def close(self):
        self.echo.helper.close()
        self.static.helper.close()
        if self._log:
            self._log.close()
            self._log = None

    # ------------------------------------------------------------------
    # Control step: call every ~20 ms (any rate works, timing is measured)
    # ------------------------------------------------------------------
    def _dongle_block(self):
        return self.dc_sub

    def update_blend(self):
        """The control step, every ~20 ms (any rate works: time is measured). Each stage reads its
        probes and steers its blocks, in this order: what a stage passes on is its result."""
        with self._lock:
            now = time.monotonic()
            dt = min(max(now - self._t_last, 0.0), 0.2)
            self._t_last = now
            new_wb, clip_frac = self._ctl_wideband(now)
            self._ctl_dc(now)

            # ---- IF bandwidth (an enhancement: if it ever fails, go wide and carry on) ----
            try:
                self._dev_update()
                self._if_update(now, dt)
            except Exception as e:
                self._if_failed(e)

            new_window, m2, m4, q_raw = self._ctl_circle()
            self._ctl_multipath(now, new_window, m2, m4)
            q_raw, q_pre = self._ctl_equalizer(q_raw)

            blanked = now < self._blank_until
            self._ctl_pilot(new_window, blanked, q_raw)
            self._ctl_keep(now, new_window, blanked, q_raw, q_pre)
            self._ctl_nr()

            # ---- AGC ----
            if self.agc_enabled and new_wb:
                self._agc_step(now, clip_frac)

            q = self._ctl_quality(now, dt, blanked)

            # ---- add-ons (with this window's pilot and quality to go on) ----
            self._update_addons(now)

            src = self._ctl_targets(now, dt, q)
            self._ctl_indicator(now, src)
            if self._log:
                self._ctl_log(now)

            return (self.pilot_level, self.clip_pct, self.composite_dbfs,
                    self.cnr_db, self.current_blend, self.current_treble)

    def _ctl_wideband(self, now):
        """Wideband: overload and composite level (the watchdog counts on it). Returns whether
        the probe has a new reading, and the share of samples clipped."""
        wb = self.wb_probe.level()
        new_wb = wb != self._last_wb
        fresh = new_wb and self._last_wb is not None
        self._last_wb = wb
        self._watchdog(now, fresh)
        pw = max(wb.real / self._wb_n, 1e-12)
        clip_frac = wb.imag / self._wb_n
        self.composite_dbfs = 10 * math.log10(pw)
        self.clip_pct = 100.0 * clip_frac
        return new_wb, clip_frac

    def _ctl_dc(self, now):
        """DC canceller: estimated on the raw stream, subtracted."""
        d = self.dc_probe.level() / self._dc_n
        a = 0.3 if self._dc_fresh else 0.02
        self._dc = (1 - a) * self._dc + a * d
        if self._dc_fresh and now > self._blank_until:
            self._dc_fresh = False
        self.dc_sub.set_k(-self._dc)

    def _ctl_circle(self):
        """The circle C/N: from the channel's second and fourth moments. Returns whether the
        window is new, the moments and the C/N (dB)."""
        cp = self.circ_probe.level()
        new_window = cp != self._last_circ
        self._last_circ = cp
        m2 = cp.real / self._circ_n
        m4 = cp.imag / self._circ_n
        self.channel_dbfs = 10 * math.log10(max(m2, 1e-12))
        s = math.sqrt(max(2 * m2 * m2 - m4, 0.0))
        n = max(m2 - s, 1e-15)
        q_raw = min(max(10 * math.log10(max(s, 1e-15) / n), -10.0), 40.0)
        return new_window, m2, m4, q_raw

    def _ctl_multipath(self, now, new_window, m2, m4):
        """Multipath, for the meter: the circle can only be as good as the noise allows; if it is
        clearly worse than that, the rest is echo distortion. (The slow circle comes from averaged
        moments, not averaged dB: at low C/N single readings clamp and would drag a dB average down.)"""
        q_exp_now = None
        try:
            if new_window and now >= self._blank_until and m2 > 0:
                kr = m4 / (m2 * m2)
                self._q_pre_slow = kr if self._q_pre_slow is None else \
                    self._q_pre_slow + 0.05 * (kr - self._q_pre_slow)
            if self._q_pre_slow is not None and getattr(self, '_if_S', None) is not None \
                    and getattr(self, '_if_n0', 0.0) > 0:
                r_ = math.sqrt(max(2.0 - self._q_pre_slow, 0.0))
                q_slow = min(max(10 * math.log10(max(r_, 1e-9) / max(1.0 - r_, 1e-9)), -20.0), 40.0)
                bw = self.if_khz if self.if_khz < self.IF_WIDE_KHZ else 100.0
                nb = 2 * bw * 1e3 / (self.mpx_rate / self.FFT_N)
                q_exp = 10 * math.log10(max(self._if_S, 1e-20) / (self._if_n0 * nb))
                q_exp_now = q_exp
                self.mp_excess_db = min(q_exp, self.CIRCLE_CEILING_DB) - q_slow
        except Exception as e:                # never a reason to stop the radio
            self._if_failed(e)
        self.q_exp_db = q_exp_now

    def _ctl_equalizer(self, q_raw):
        """The echo canceller, which looks after itself (radio/fm/echo.py): what it reads. Returns
        the C/N the rest of the control step judges, and the raw channel's (the AGC judges that)."""
        ec = self.echo
        # a stereo add-on's subcarrier spills past the channel, so the circle never closes: the
        # canceller takes some of the subcarrier for echoes, and is worth that only for a real one
        ec.wide = self._stereo is not None and self._stereo_wide()
        ep = self.eq_probe.level()
        e2, e4 = ep.real / self._circ_n, ep.imag / self._circ_n
        es = math.sqrt(max(2 * e2 * e2 - e4, 0.0))
        q_hear = min(max(10 * math.log10(max(es, 1e-15) / max(e2 - es, 1e-15)), -10.0), 40.0)
        self.eq_cnr_db = q_hear
        self.pre_cnr_db = q_pre = q_raw
        self.eq_active, self.eq_gate = ec.mix > 0.5, ec.wanted
        self.eq_gain_db = ec.gain_db
        self.sca_dec.eq_in = ec.mix > 0.0
        self.eq_ctrl_cap_db = None
        if self.eq_active:                    # any filter rounds the circle: credit it only what
            cap = q_pre + max(ec.gain_db, 0.0) + self.EQ_CREDIT_MARGIN_DB    # the noise shows
            self.eq_ctrl_cap_db = cap
            q_raw = min(q_hear, cap)
        # static cut stands aside for a stereo add-on's system: its signal fills the stretches the
        # noise is measured in
        self.static.enabled = self.dip_hicut and not isinstance(self._stereo_source(), dict)
        return q_raw, q_pre

    def _ctl_pilot(self, new_window, blanked, q_raw):
        """The slow C/N (about 1 s) that gates the pilot detector; the pilot; RDS started over once
        a retune's blank is over."""
        if new_window and not blanked:
            if self._q_slow_snap:
                self._q_slow, self._q_slow_snap = q_raw, False
            else:
                self._q_slow += 0.02 * (q_raw - self._q_slow)

        # ---- pilot ----
        # At very low CNR the PLL locks onto noise and the coherent detector
        # reads a fake pilot, so a usable signal is required as well.
        p = self.pilot_probe.level() / self._pilot_n
        self.pilot_level = 2 * abs(p)
        if self.pilot_level > self.PILOT_ON and self._q_slow >= self.PILOT_MIN_CNR_DB:
            self._pilot_on = True
        elif self.pilot_level < self.PILOT_OFF or self._q_slow < self.PILOT_MIN_CNR_DB - 3.0:
            self._pilot_on = False
        if self._pilot_vetoed():               # an add-on's own pilot: what passes for 19 kHz isn't
            self._pilot_on = False
        self.pilot_present = self._pilot_on

        if not blanked and self._rds_reset_pending:
            self._rds_reset_pending = False
            self.rds.request_reset()

    def _ctl_keep(self, now, new_window, blanked, q_raw, q_pre):
        """This window's C/N kept: the quality window, the C/N since tuning (seek), the
        histories."""
        if new_window and not blanked:
            self._q_win.append((now, q_raw))
        while self._q_win and now - self._q_win[0][0] > self.QUAL_WINDOW_S:
            self._q_win.popleft()
        if new_window and not blanked:
            self.raw_cnr_db = q_raw
            if len(self._tune_cnr) < 500:
                self._tune_cnr.append(q_raw)
            self._q_hist.append(q_raw)
            self._q_log.append((now, q_pre))
        while self._q_log and now - self._q_log[0][0] > 2.0:
            self._q_log.popleft()

    def _ctl_nr(self):
        """Noise reduction: its depth follows the C/N, like the blend."""
        depth = 0.0
        if self.noise_reduction and not self._nr_blind():
            k = (self.NR_OFF_CNR_DB - self.cnr_db) / (self.NR_OFF_CNR_DB - self.NR_FULL_CNR_DB)
            depth = self.NR_MAX_DB * min(max(k, 0.0), 1.0)
        self.nr.depth_db += max(-0.5, min(0.5, depth - self.nr.depth_db))   # eased

    def _ctl_quality(self, now, dt, blanked):
        """The quality tracker: confirmed attack, hold, dB/s release. Returns the quality (dB)."""
        if self._q_win and not blanked:
            stat = float(np.percentile([v for _, v in self._q_win], self.QUAL_PCT))
            if self._snap_next or stat < self._q_ctrl:
                self._q_ctrl = stat
                self._snap_next = False
            else:
                self._q_ctrl = min(stat, self._q_ctrl + self.RELEASE_FAST_DB_S * dt)
        elif self._q_hist and not blanked:
            q_att = max(self._q_hist)          # both recent windows must be bad
            if self._snap_next:
                self._q_ctrl = q_att
                self._snap_next = False
            elif q_att < self._q_ctrl:
                self._q_ctrl = q_att
                self._hold_until = now + self.HOLD_S
            elif now >= self._hold_until:
                self._q_ctrl = min(q_att, self._q_ctrl + self.RELEASE_DB_PER_S * dt)
        q = self._q_ctrl
        self.cnr_db = q
        return q

    def _ctl_targets(self, now, dt, q):
        """The targets for the blend, treble and volume from the quality, slewed, and set on the
        blocks. Returns the stereo source."""
        src = self._stereo_source()
        if src is None:
            blend_t = 0.0
        elif not self.blend_enabled:
            blend_t = 1.0
        elif src == 'pilot':
            blend_t = smoothstep(q, self.STEREO_MONO_DB, self.STEREO_FULL_DB)
        else:                                 # the add-on knows where its system gets noisy
            blend_t = self._addon_quality(src)
        if self._stereo is not None:
            blend_t = self._stereo_route(src, blend_t, dt)
        treble_t = (smoothstep(q, self.TREBLE_FULL_DB, self.TREBLE_START_DB)
                    if self.hicut_enabled else 1.0)
        vol_t    = (self.MUTE_FLOOR + (1 - self.MUTE_FLOOR) * smoothstep(q, 0.0, self.MUTE_START_DB)
                    if self.SOFT_MUTE else 1.0)

        def slew(cur, tgt):
            lim = (self.BLEND_SLEW_DOWN if tgt < cur else self.BLEND_SLEW_UP) * dt
            return cur + max(-lim, min(lim, tgt - cur))

        self.current_blend  = slew(self.current_blend, blend_t)
        self.current_treble = slew(self.current_treble, treble_t)
        self.current_vol    = slew(self.current_vol, vol_t)

        k = self.target_lmr * (1.0 if self.lmr_only else self.current_blend)
        self.lmr_blend_l.set_k(k)
        self.lmr_blend_r.set_k(k)
        self.treble_full_l.set_k(self.current_treble)
        self.treble_full_r.set_k(self.current_treble)
        self.treble_lp_scale_l.set_k(1.0 - self.current_treble)
        self.treble_lp_scale_r.set_k(1.0 - self.current_treble)
        vk = 0.0 if self._muted else self.current_vol
        main = vk if self.sca is None else 0.0
        self.vol_gain_l.set_k(main * self._out_gain[0])
        self.vol_gain_r.set_k(main * self._out_gain[1])
        self.sca_l.set_k((vk - main) * self._out_gain[0])
        self.sca_r.set_k((main - vk) * self._out_gain[1])     # (subtracted, in the right channel's sum)
        return src

    def _ctl_indicator(self, now, src):
        """The STEREO indicator with hysteresis and dwell: lit while any stereo is blended in;
        INDICATOR_ON/OFF at 0 = pilot only."""
        want = self._ind_on
        if src is None or self.sca is not None or self.current_blend < self.INDICATOR_OFF:
            want = False
        elif self.current_blend >= self.INDICATOR_ON:
            want = True
        if want != self._ind_on and now - self._ind_changed >= self.INDICATOR_DWELL_S:
            self._ind_on = want
            self._ind_changed = now
        self.stereo_indicator = self._ind_on

    def _ctl_log(self, now):
        """A line of the log (--log)."""
        self._log.write(
            f"{now - self._t0:.3f},{self.freq / 1e6:.3f},{(self.freq + self.LO_NUDGE) / 1e6:.4f},"
            f"{int(self.agc_enabled)},{self.gain_db:.1f},{self.clip_pct:.4f},"
            f"{self.composite_dbfs:.1f},{self.channel_dbfs:.1f},{self.raw_cnr_db:.1f},"
            f"{self.cnr_db:.1f},{self.pilot_level:.3f},{int(self.stereo_indicator)},"
            f"{self.current_blend:.3f},{self.current_treble:.3f},{self.current_vol:.3f},"
            f"{self.pre_cnr_db:.1f},{self.eq_cnr_db:.1f},"
            f"{'' if self.eq_ctrl_cap_db is None else format(self.eq_ctrl_cap_db, '.1f')},"
            f"{'' if self.q_exp_db is None else format(self.q_exp_db, '.1f')},"
            f"{self.eq_gain_db:.1f},{int(self.eq_active)},"
            f"{self.dip_activity:.3f},{self.static.stereo:.3f},{self.static.noise_db:.1f}\n")

    # ------------------------------------------------------------------
    # Stereo from an add-on
    # ------------------------------------------------------------------
    def _stereo_source(self):
        """The stereo this station carries: 'pilot' (FM stereo as everyone knows it), the
        entry of a stereo add-on whose system it uses (only ever without a pilot), or None."""
        if self._pilot_on:
            return 'pilot'
        st = self._stereo
        if st is not None:
            for e in st['entries']:
                if e['addon'].alive and e['addon'].data.get('stereo'):
                    return e
        return None

    def _pilot_vetoed(self):
        """An add-on says this station carries its own system's pilot (BTSC's, for one, whose
        L-R can put energy right on 19 kHz), so whatever looks like a 19 kHz pilot isn't one."""
        return any(a.alive and a.data.get('own_pilot') for a in self.addons)

    def _nr_blind(self):
        """The station uses a stereo add-on whose signal fills the 16-22 kHz stretches the noise
        reduction measures the noise in (unless its decoder says otherwise): it would take
        program for noise, so it stays out."""
        src = self._stereo_source() if self._stereo is not None else None
        return isinstance(src, dict) and not src['nr']

    def _stereo_wide(self):
        """The station uses a stereo add-on whose signal is wider than the channel."""
        src = self._stereo_source()
        return isinstance(src, dict) and src['wide']

    def _addon_quality(self, e):
        """How much of the add-on's L-R to blend in (it reports 0..1)."""
        try:
            return min(max(float(e['addon'].data.get('stereo_quality', 0.0)), 0.0), 1.0)
        except (TypeError, ValueError):
            return 0.0

    def _stereo_set_route(self, route):
        """The matrix's L-R from the pilot decoder (None) or from add-on number route."""
        st = self._stereo
        st['route'] = route
        self.lmr_k_own.set_k(1.0 if route is None else 0.0)
        for i, e in enumerate(st['entries']):
            e['k'].set_k(1.0 if i == route else 0.0)

    def _stereo_route(self, src, blend_t, dt):
        """Point the matrix at the pilot decoder's L-R or an add-on's, and ease the main
        channel to the level the add-on's system needs while the station uses it. The L-R
        source changes only at full mono, so it can't click: until then the blend comes down."""
        st = self._stereo
        e = src if isinstance(src, dict) else None
        tgt = 0.0
        if e is not None:
            gain = e['main_gain']
            try:                                  # the add-on may measure the gain it needs now
                g = float(e['addon'].data.get('main_gain', gain))
                gain = g if 0.5 <= g <= 8.0 else gain
            except (TypeError, ValueError):
                pass
            tgt = 20 * math.log10(gain)
        step = self.STEREO_GAIN_DB_S * dt
        g = st['gain_db'] + max(-step, min(step, tgt - st['gain_db']))
        if g != st['gain_db']:
            st['gain_db'] = g
            self.lpr_k.set_k(10 ** (g / 20))
        want = st['entries'].index(e) if e is not None else None
        if want != st['route']:
            if self.current_blend > 0.01:
                return 0.0
            self._stereo_set_route(want)
        return blend_t

    def _agc_step(self, now, clip_frac):
        if now < self._blank_until:
            return

        # 0) Above the ceiling (e.g. AGC switched on after a high manual gain): come down
        if self.gains[self._gain_idx] > self.AGC_MAX_DB:
            cap = max(i for i, g in enumerate(self.gains) if g <= self.AGC_MAX_DB)
            self._agc_probe = None
            self._apply_gain_idx(cap, now)
            return

        # 1) Overload guard: immediate, bigger jump for heavy clipping
        if clip_frac > self.AGC_CLIP_FRAC:
            drop = 6.0 if clip_frac > 0.05 else 3.0 if clip_frac > 0.005 else self.AGC_MIN_STEP_DB
            if self._agc_probe:                   # the step up caused it: undo and lock out
                self._agc_lockout = now + self.AGC_LOCKOUT_S
                self._agc_probe = None
            self._apply_gain_idx(self._step_idx(-1, drop), now)
            self._last_clip_t = now
            return

        # 2) Too hot even without clipping: back off one step
        if self.composite_dbfs > self.AGC_TARGET_HI:
            self._agc_probe = None
            self._apply_gain_idx(self._step_idx(-1, self.AGC_MIN_STEP_DB), now)
            self._last_clip_t = now
            return

        # 3) Judge a step up that is in progress
        if self._agc_probe:
            t0, prev_idx, baseline = self._agc_probe
            if now - t0 >= self.AGC_SETTLE_S + self.AGC_EVAL_S:
                after = [q for (t, q) in self._q_log if t >= t0 + self.AGC_SETTLE_S]
                self._agc_probe = None
                if not after or np.median(after) < baseline + self.AGC_MIN_IMPROVE:
                    self._apply_gain_idx(prev_idx, now)
                    self._agc_lockout = now + self.AGC_LOCKOUT_S
            return

        # 4) Consider a step up
        if (self.composite_dbfs < self.AGC_TARGET_LO
                and now - self._last_clip_t >= self.AGC_UP_WAIT_S
                and now >= self._agc_lockout
                and self._gain_idx < len(self.gains) - 1
                and self.gains[self._gain_idx + 1] <= self.AGC_MAX_DB):
            recent = [q for (t, q) in self._q_log if now - t <= 0.5]
            if len(recent) < 5:
                return
            spread = [q for (_, q) in self._q_log]      # last 2 s
            if len(spread) >= 20 and float(np.std(spread)) > self.AGC_STEADY_DB:
                # Moving: fading swamps any before/after CNR comparison, so just
                # keep the level in range. Step up only when well below target.
                if self.composite_dbfs < self.AGC_MOVING_LO:
                    step = 6.0 if self.composite_dbfs < self.AGC_TARGET_LO - 10.0 else self.AGC_MIN_STEP_DB
                    if self._apply_gain_idx(self._step_idx(+1, step), now):
                        self._last_clip_t = now                 # pace: one move per UP_WAIT
                return
            baseline = float(np.median(recent))
            if baseline >= self.AGC_GOOD_DB:
                return
            prev = self._gain_idx
            # far below target (weak station, quiet band): climb in bigger steps
            step = 6.0 if self.composite_dbfs < self.AGC_TARGET_LO - 10.0 else self.AGC_MIN_STEP_DB
            if self._apply_gain_idx(self._step_idx(+1, step), now):
                self._agc_probe = (now, prev, baseline)


def control_thread(tb, stop_event, verbose=True, period=0.02):
    last_print = 0.0
    while not stop_event.is_set():
        try:
            tb.update_blend()
            now = time.monotonic()
            if verbose and now - last_print > 0.1:
                last_print = now
                print(f"\r{'AGC' if tb.agc_enabled else 'MAN'} {tb.gain_db:4.1f}dB  "
                      f"clip {tb.clip_pct:6.3f}%  comp {tb.composite_dbfs:6.1f}dBFS  "
                      f"CNR {tb.raw_cnr_db:5.1f}/{tb.cnr_db:5.1f}dB  "
                      f"pilot {tb.pilot_level:.3f}  blend {tb.current_blend:.2f}  "
                      f"treble {tb.current_treble:.2f}  vol {tb.current_vol:.2f}  "
                      f"[{'STEREO' if tb.stereo_indicator else 'MONO  '}] "
                      f"{tb.rds_ps:8s} {tb.rds_rt[:40]}",
                      end='', flush=True)
        except Exception as e:
            if verbose:
                print(f"\ncontrol error: {e}")
        time.sleep(period)


def main():
    p = argparse.ArgumentParser(description='FM Stereo Receiver')
    p.add_argument('--freq', type=float, default=90.5e6)
    p.add_argument('--gain', type=float, default=8.7,
                   help='manual gain, or AGC starting point (dB, snapped to tuner steps)')
    p.add_argument('--no-agc', action='store_true', help='fixed manual gain')
    p.add_argument('--tuner-bw', type=float, default=200e3,
                   help='tuner IF bandwidth request; 200e3 = narrowest R82xx filter, 0 = auto')
    p.add_argument('--audio-rate', type=int, default=48000)
    p.add_argument('--audio-device', default='')
    p.add_argument('--lmr-only', action='store_true')
    p.add_argument('--lmr-gain', type=float, default=1.0, help='L-R trim (1.0 = correct)')
    p.add_argument('--phase-trim', type=float, default=0.0,
                   help='38 kHz reference trim in degrees (should not be needed)')
    p.add_argument('--log', default=None, help='write a CSV of metrics every control step')
    p.add_argument('--record-iq', default=None,
                   help='record raw IQ as interleaved int8 at 960 ksps (about 1.9 MB/s)')
    p.add_argument('--quiet', action='store_true')
    a = p.parse_args()

    tb = FMStereoReceiver(freq=a.freq, rf_gain=a.gain, agc=not a.no_agc,
                          audio_rate=a.audio_rate, audio_device=a.audio_device,
                          lmr_only=a.lmr_only, lmr_gain=a.lmr_gain,
                          phase_trim_deg=a.phase_trim, tuner_bw=a.tuner_bw,
                          log_path=a.log, record_iq=a.record_iq)
    print(f"FM Stereo Receiver  {a.freq / 1e6:.1f} MHz  "
          f"{'AGC' if not a.no_agc else 'manual'} start {tb.gain_db:.1f} dB")
    tb.start()
    stop = threading.Event()
    threading.Thread(target=control_thread, args=(tb, stop, not a.quiet), daemon=True).start()
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    stop.set()
    tb.stop()
    tb.wait()
    tb.close()
    print("\nStopped.")


if __name__ == "__main__":
    main()
