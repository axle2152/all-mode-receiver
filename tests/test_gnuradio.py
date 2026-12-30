#!/usr/bin/env python3
"""
test_gnuradio.py - do the receivers really run in GNU Radio? Needs GNU Radio, not a dongle.

    python3 tests/test_gnuradio.py

Runs the real AM and FM receivers in your GNU Radio for 6 seconds each (narrow FM and HF have
their own, tests/test_nfm.py and tests/test_hf.py), with a pretend
dongle (a test station: carrier, a 1 kHz tone and noise, at the frequency tuned) and a
silent sound card, then checks samples flow at the right rates, the receivers' updates run
without errors, and what they measure fits the test station (its level for the S-meter too). If GNU Radio isn't installed,
it says so and stops. Also starts each receiver while another thread asks it for the audio lag,
as the window's timer can (that crashed GNU Radio outright), and checks FM's echo canceller: OFF,
nothing reaches its learner; back on, it learns a station's echo away.
"""
import math
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import numpy as np

try:
    from gnuradio import gr, blocks, analog
except ImportError:
    print('GNU Radio is not installed here, so there is nothing to test.')
    sys.exit(0)

RUN_S = 6.0
failed = 0


class FakeDongle(gr.hier_block2):
    """Stands in for osmosdr.source: a station on `station_hz`, AM or FM, plus noise, at the
    receiver's sample rate and in real time. Retuning moves the station in the band."""

    def __init__(self, rate, mode, station_hz, cnr_db, phase_tone=None, am_tones=((1000.0, 0.5),), am_noise=None,
                 neighbours=(), on_air=True, fm_tone=1000.0, echo=None):
        gr.hier_block2.__init__(self, 'fake_dongle', gr.io_signature(0, 0, 0),
                                gr.io_signature(1, 1, gr.sizeof_gr_complex))
        self.station_hz = self.centre = station_hz
        if mode == 'AM' and am_noise:          # program: noise up to am_noise Hz, 20% rms, looping
            n = 2 * rate                       # without a seam (made around the circle, by FFT)
            rng = np.random.default_rng(5)
            X = np.fft.rfft(rng.normal(size=n))
            X[np.fft.rfftfreq(n, 1 / rate) > am_noise] = 0
            m = np.fft.irfft(X, n)
            self._prog = blocks.vector_source_f((1 + 0.2 * m / np.std(m)).astype(np.float32), True)
            base = blocks.float_to_complex()
            self.connect(self._prog, base)
            amp = 0.1
        elif mode == 'AM':                     # 1 + 0.5 sin(1 kHz), or the tones asked for
            tones = [analog.sig_source_f(rate, analog.GR_SIN_WAVE, hz, a) for hz, a in am_tones]
            one = analog.sig_source_f(rate, analog.GR_CONST_WAVE, 0, 0, 1.0)
            env, base = blocks.add_ff(), blocks.float_to_complex()
            for i, t in enumerate(tones):
                self.connect(t, (env, i))
            self.connect(one, (env, len(tones)))
            self.connect(env, base)
            amp = 0.1
            if phase_tone:                     # [(Hz, radians)]: steady tones on the carrier's
                tones = [analog.sig_source_f(rate, analog.GR_SIN_WAVE, hz, rad)   # phase, which is
                         for hz, rad in phase_tone]                              # where AM stereo
                pm, turned = analog.phase_modulator_fc(1.0), blocks.multiply_cc()  # puts its pilot
                if len(tones) > 1:
                    total = blocks.add_ff()
                    for i, t in enumerate(tones):
                        self.connect(t, (total, i))
                else:
                    total = tones[0]
                self.connect(base, (turned, 0))
                self.connect(total, pm, (turned, 1))
                self._keep, base = (tones, total, pm), turned
        else:                                  # 1 kHz tone (or fm_tone) at 50 kHz deviation, mono
            tone = analog.sig_source_f(rate, analog.GR_SIN_WAVE, fm_tone, 1.0)
            base = analog.frequency_modulator_fc(2 * math.pi * 50e3 / rate)
            self.connect(tone, base)
            amp = 0.3
        if echo:                               # (seconds, gain): a reflection, as off a hill
            dl = blocks.delay(gr.sizeof_gr_complex, int(round(echo[0] * rate)))
            eg, both = blocks.multiply_const_cc(echo[1]), blocks.add_cc()
            self.connect(base, (both, 0))
            self.connect(base, dl, eg, (both, 1))
            self._echo, base = (dl, eg), both
        if neighbours:                         # carriers of stations 10 kHz away: (Hz from ours, dB re it)
            self._nb = [analog.sig_source_c(rate, analog.GR_COS_WAVE, hz, 10 ** (db / 20)) for hz, db in neighbours]
            total = blocks.add_cc()
            self.connect(base, (total, 0))
            for i, src in enumerate(self._nb):
                self.connect(src, (total, i + 1))
            base = total
        self.lo = analog.sig_source_c(rate, analog.GR_COS_WAVE, 0.0, 1.0)
        mix, scale, add = blocks.multiply_cc(), blocks.multiply_const_cc(amp if on_air else 0.0), blocks.add_cc()
        n0 = amp ** 2 * 10 ** (-cnr_db / 10) / 1e4 * rate      # noise for this C/N in 10 kHz
        noise = analog.noise_source_c(analog.GR_GAUSSIAN, math.sqrt(n0), 7)
        thr = blocks.throttle(gr.sizeof_gr_complex, rate)
        self.connect(base, (mix, 0))
        self.connect(self.lo, (mix, 1))
        self.connect(mix, scale, (add, 0))
        self.connect(noise, (add, 1))
        self.connect(add, thr, self)

    def set_center_freq(self, f, *a):
        self.centre = f
        self.lo.set_frequency(self.station_hz - self.centre)
        return f

    def get_gain_range(self, *a):
        raise RuntimeError('no gain table: the receiver uses its own')

    def __getattr__(self, name):               # the other osmosdr settings: accepted
        if name.startswith('__'):
            raise AttributeError(name)
        try:                # GNU Radio 3.10.1 finds its own methods (connect...) this way
            return getattr(object.__getattribute__(self, '_impl'), name)
        except AttributeError:
            return lambda *a, **k: 0


class Speaker(gr.hier_block2):
    """A silent sound card that keeps what it was sent on the left channel."""

    def __init__(self):
        gr.hier_block2.__init__(self, 'speaker', gr.io_signature(2, 2, gr.sizeof_float),
                                gr.io_signature(0, 0, 0))
        self.left, self.right = blocks.vector_sink_f(), blocks.null_sink(gr.sizeof_float)
        self.connect((self, 0), self.left)
        self.connect((self, 1), self.right)

    def nitems_read(self, port):
        return self.left.nitems_read(0)


def receiver(band, station_hz, cnr_db=40.0, phase_tone=None, am_tones=((1000.0, 0.5),), am_noise=None,
             neighbours=(), on_air=True, fm_tone=1000.0, echo=None):
    """The real receiver class, with the pretend dongle and a silent sound card."""
    from radio.am import AMReceiver
    from radio.fm.receiver import FMStereoReceiver
    from radio.nfm import NFMReceiver
    from radio.hf import HFReceiver

    class Rx({'AM': AMReceiver, 'NFM': NFMReceiver, 'HF': HFReceiver}.get(band, FMStereoReceiver)):
        def _make_source(self, args):
            return FakeDongle(self.samp_rate, band, station_hz, cnr_db, phase_tone, am_tones, am_noise, neighbours,
                              on_air, fm_tone, echo)

        def _make_audio_sink(self, rate, device):
            return Speaker()
    return Rx


def check(name, ok, detail):
    global failed
    failed += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {name:40s} {detail}")


def run(band, freq):
    # AM: program out to 10.2 kHz, not a lone tone, which auto would take for a narrow signal
    tb = receiver(band, freq, am_noise=10200 if band == 'AM' else None)(freq=freq, agc=False)
    tb.set_output_gain(0.5, 0.5)
    tb.set_tone(0, 0)
    tb.set_mute(False)
    if tb.has('am_width'):
        tb.set_auto_ceiling(8000)
        tb.set_if_mode('auto')
        tb.set_wide(False)
    tb.start()
    t0, errors, widths = time.monotonic(), [], []
    while time.monotonic() - t0 < RUN_S:
        try:
            tb.update_blend()
        except Exception as e:
            errors.append(f"{type(e).__name__}: {e}")
        if band == 'AM':
            widths.append(tb.bw)
        time.sleep(0.02)
    secs = time.monotonic() - t0
    rate_in, rate_out = tb._samples_in() / secs, tb.audio_sink.nitems_read(0) / secs
    mon = tb.monitor()
    print(f"{band} receiver, {freq / 1e6:g} MHz")
    check('samples from the dongle', abs(rate_in / tb.samp_rate - 1) < 0.1,
          f"{rate_in / 1e3:.0f}k a second (expected {tb.samp_rate / 1e3:.0f}k)")
    check('samples to the sound card', abs(rate_out / tb.audio_rate - 1) < 0.1,
          f"{rate_out / 1e3:.1f}k a second (expected {tb.audio_rate / 1e3:.0f}k)")
    check('updates run without errors', not errors, errors[0] if errors else f"{int(secs / 0.02)} updates")
    ahead, lag = tb._cushion_ahead(), tb.audio_lag()
    check('the sound card a cushion ahead from the start', ahead == round(tb.AUDIO_CUSHION_S * tb.audio_rate)
          and lag is not None and lag[0] >= tb.AUDIO_CUSHION_S,
          f"{ahead} samples of silence ahead; the meters wait {lag[0] if lag else float('nan'):.2f} s for the sound")
    check('meters see the audio', bool(mon and mon['audio']['blocks']),
          f"{len(mon['audio']['blocks']) if mon else 0} loudness blocks")
    dbfs, gain = tb.signal_level()                 # the S-meter's input
    want = 20 * math.log10(0.1 if band == 'AM' else 0.3)     # FakeDongle's carrier amplitude
    check(f'level reads what was sent ({want:.1f} dBFS)', abs(dbfs - want) < 1.0,
          f"{dbfs:.1f} dBFS, tuner gain {gain}")
    if band == 'AM':
        check('carrier found and locked', tb.locked and abs(tb.carrier_hz) < 5,
              f"offset {tb.carrier_hz:+.1f} Hz, locked {tb.locked}")
        check('C/N reads what was sent (40 dB)', 38 <= tb.cnr_db <= 42, f"{tb.cnr_db:.1f} dB")
        check('filter opens to the chosen 8 kHz', abs(tb.bw - 8000) < 300, f"{tb.bw / 1e3:.1f} kHz")
        check('and starts at its narrowest', widths and widths[0] <= 2600, f"{widths[0] / 1e3:.1f} kHz first")
        x = np.asarray(tb.audio_sink.left.data())
        w = tb.audio_rate // 10
        rms = [20 * math.log10(max(float(np.sqrt(np.mean(x[i:i + w] ** 2))), 1e-9))
               for i in range(0, len(x) - w, w)]
        steady = float(np.median(rms[-20:])) if len(rms) > 30 else 0.0
        check('starts quietly, fading in', len(rms) > 30 and max(rms[:20]) <= steady + 1.0 and rms[0] < steady - 20,
              f"first {rms[0] - steady:+.0f} dB, loudest {max(rms[:20]) - steady:+.1f} dB re steady" if rms else 'no sound')
        check('no stereo pilot on a mono station', not tb.pilot_on, f"pilot {tb.pilot_on}")
    else:
        check('signal quality reads clean', tb.cnr_db > 15, f"{tb.cnr_db:.1f} dB")
        check('no stereo pilot on a mono station', not tb.stereo_indicator, f"pilot {tb.pilot_level:.3f}")
    tb.stop()
    tb.wait()


def deemphasis():
    """Broadcast FM's de-emphasis, 75 us (the Americas) or 50 us (most of the world): a 9.1 kHz tone
    (its lines well clear of the DC canceller) plays 3.25 dB louder at 50, its 1 kHz neighbour
    the same."""
    def level(us, hz):
        tb = receiver('FM', 90.5e6, fm_tone=hz)(freq=90.5e6, agc=False)
        tb.set_output_gain(0.5, 0.5)
        tb.set_tone(0, 0)
        tb.set_mute(False)
        tb.set_deemphasis(us)
        tb.start()
        time.sleep(4.0)
        x = np.asarray(tb.audio_sink.left.data())[-2 * tb.audio_rate:]
        tb.stop()
        tb.wait()
        X = np.abs(np.fft.rfft(x * np.hanning(len(x))))
        f = np.fft.rfftfreq(len(x), 1 / tb.audio_rate)
        return 20 * math.log10(float(np.sqrt(np.sum(X[np.abs(f - hz) < 30] ** 2))) + 1e-12)
    w = 2 * math.pi * 9100.0
    want = 10 * math.log10((1 + (w * 75e-6) ** 2) / (1 + (w * 50e-6) ** 2))
    hi = level(50, 9100.0) - level(75, 9100.0)
    lo = level(50, 1100.0) - level(75, 1100.0)
    w1 = 2 * math.pi * 1100.0
    want_lo = 10 * math.log10((1 + (w1 * 75e-6) ** 2) / (1 + (w1 * 50e-6) ** 2))
    check(f'50 us plays 9.1 kHz {want:.2f} dB louder than 75 us', abs(hi - want) < 0.4, f'{hi:+.2f} dB')
    check(f'and 1.1 kHz {want_lo:.2f} dB', abs(lo - want_lo) < 0.3, f'{lo:+.2f} dB')


def echo_canceller():
    """Settings > Echo canceller on a station with an echo (20 us, 6 dB down): OFF, you hear the raw
    signal; AUTO, it finds the echo, takes it out and you hear that. It and static cut run in helper
    processes, which must be there, keep up, and be gone once the receiver closes."""
    tb = receiver('FM', 90.5e6, echo=(20e-6, 0.5 * np.exp(1j)))(freq=90.5e6, agc=False)
    tb.set_output_gain(0.5, 0.5)
    tb.set_tone(0, 0)
    tb.set_mute(False)
    tb.set_eq_mode('off')
    tb.start()

    def play(secs):
        t0 = time.monotonic()
        while time.monotonic() - t0 < secs:
            tb.update_blend()
            time.sleep(0.02)
    play(2.0)
    check('OFF: you hear the raw signal', not tb.eq_active and tb.cnr_db < 12,
          f'quality {tb.cnr_db:.1f} dB, echo canceller in {tb.eq_active}')
    tb.set_eq_mode('auto')
    play(3.0)
    check('AUTO: takes the echo away: you hear it', tb.eq_active and tb.eq_cnr_db > tb.pre_cnr_db + 10,
          f'raw {tb.pre_cnr_db:.1f} dB, heard {tb.eq_cnr_db:.1f} dB, in {tb.eq_active}')
    tb.set_eq_mode('off')
    play(1.5)
    h, k = tb.eq_taps()
    check('OFF again: out of it, back to the raw signal', not tb.eq_active and k == 0.0 and tb.cnr_db < 12,
          f'quality {tb.cnr_db:.1f} dB, mix {k:.1f}')
    check('...and the response it shows is flat', np.count_nonzero(h) == 1, f'{np.count_nonzero(h)} tap of {len(h)}')
    tb.stop()
    tb.wait()
    helpers = [h for h in (tb.echo.helper, tb.static.helper)]
    check('the helper processes ran', all(h.state and not h.failed for h in helpers),
          f"the canceller busy {100 * helpers[0].state.get('load', 0):.0f}% of the time")
    procs = [h._proc for h in helpers]
    tb.close()
    check('and are gone with the receiver', all(q.poll() is not None for q in procs), '')


def peak_mod():
    """PEAK MOD measures the whole channel, 10.2 kHz, whatever filter you listen through. The
    station sends 0.5 sin(1 kHz) + 0.3 sin(9 kHz), whose troughs reach -80%; through an 8 kHz
    filter they look like about -52%, and the meter used to read them there (AUTO takes two
    tones for a narrow station and narrows further, which the meter must ignore too). The 48 kHz
    samples can miss the sharp 9 kHz trough by half a sample: 75 to 80%."""
    tb = receiver('AM', 1080e3, cnr_db=60.0, am_tones=((1000.0, 0.5), (9000.0, 0.3)))(freq=1080e3, agc=False)
    tb.set_auto_ceiling(8000)
    tb.set_if_mode('auto')
    tb.set_wide(False)
    tb.start()
    t0, cleared = time.monotonic(), False
    while time.monotonic() - t0 < 6.0:
        tb.update_blend()
        if not cleared and time.monotonic() - t0 > 4.0:
            tb.monitor()                           # start the count once it has settled
            cleared = True
        time.sleep(0.02)
    md = tb.monitor()['mod']
    tb.stop()
    tb.wait()
    neg, pos = -md['min'], md['max']
    check('PEAK MOD: the whole channel (-80% sent)', 74 <= neg <= 81 and 74 <= pos <= 81,
          f"-{neg:.1f}% / +{pos:.1f}%, listening filter {tb.bw / 1e3:.1f} kHz")


def station_width(width, want):
    """AUTO opens no wider than the station sends: a station whose program stops at `width`,
    the widest filter chosen; the width it's set to after settling, and where the filter goes."""
    tb = receiver('AM', 1080e3, cnr_db=40.0, am_noise=width)(freq=1080e3, agc=False)
    tb.set_auto_ceiling(10200)
    tb.set_if_mode('auto')
    tb.set_wide(False)
    tb.start()
    t0 = time.monotonic()
    while time.monotonic() - t0 < 7.0:
        tb.update_blend()
        time.sleep(0.02)
    occ, bw, done = tb.occupied_khz, tb.bw, tb.station_set
    tb.stop()
    tb.wait()
    check(f'a {width / 1e3:g} kHz station: set to {want / 1e3:g} kHz', done and occ == want / 1e3,
          f"{occ} kHz, {'set' if done else 'still settling'}")
    check('  and the filter goes there', abs(bw - want) <= tb.BW_STEP, f"{bw / 1e3:.2f} kHz")


def neighbour_runs():
    """A 10.2 kHz station alone: no neighbour taken from its own treble. Then a station with a
    carrier 10 kHz away (at +10012 Hz, 40 dB down: too weak to narrow the filter, loud enough to
    whistle), the filter fixed at 10.2 kHz (the program stops at 8 kHz here: flat noise right up
    to 10 kHz would hide a carrier 40 dB down, as real program, falling off up there, doesn't):
    found by its carrier, notched at its pitch; and without the notch, how loud the whistle is."""
    def run(neighbours, program_hz, mode, notch=True):
        tb = receiver('AM', 1080e3, cnr_db=45.0, am_noise=program_hz, neighbours=neighbours)(freq=1080e3, agc=False)
        tb.set_output_gain(0.5, 0.5)
        tb.set_tone(0, 0)
        tb.set_mute(False)
        tb.set_auto_ceiling(10200)
        tb.set_if_mode(mode)
        tb.set_wide(False)
        if not notch:
            tb._update_notch = lambda: None          # the notch left out, to hear the whistle
        tb.start()
        t0 = time.monotonic()
        while time.monotonic() - t0 < 8.0:
            tb.update_blend()
            time.sleep(0.02)
        x = np.asarray(tb.audio_sink.left.data())[-3 * tb.audio_rate:]
        out = (dict(tb.adj_sides), tb.adj_db, tb.notch_on, tuple(tb.notch_hz), tb.bw)
        tb.stop()
        tb.wait()
        X = np.abs(np.fft.rfft(x * np.hanning(len(x))))
        f = np.fft.rfftfreq(len(x), 1 / 48000)
        whistle = 20 * math.log10(max(float(np.max(X[np.abs(f - 10012) < 8])), 1e-12))
        return out, whistle
    (sides, adj, notch, nhz, bw), _ = run((), 10200, 'auto')
    check('a 10.2 kHz station alone: no neighbour, no notch', sides == {} and not notch and bw >= 10000,
          f"neighbours {sides or 'none'}, notch {notch}, filter {bw / 1e3:.1f} kHz")
    (sides, adj, notch, nhz, bw), w_on = run([(10012.0, -40.0)], 8000, 'fixed')
    up = sides.get(1)
    check('a carrier 10 kHz away: found, at its pitch and level', up is not None and abs(up[0] - 10012) < 5
          and abs(up[1] + 40) < 3, f"{up and round(up[0], 1)} Hz, {up and round(up[1], 1)} dB")
    check('  notched there', notch and len(nhz) == 1 and abs(nhz[0] - 10012) < 5, f"notch {nhz}")
    _, w_off = run([(10012.0, -40.0)], 8000, 'fixed', notch=False)
    check('  the whistle 25 dB or more down for it', w_on < w_off - 25, f"{w_on - w_off:+.1f} dB")


def nine_khz_runs():
    """Stations 9 kHz apart (medium wave outside the Americas, long wave): set_channel_spacing(9000).
    A 4.5 kHz station (Europe's classic width) is set to 4.5 kHz, not 5; a full 9 kHz one to 9; a
    carrier 9 kHz away (at +9012 Hz, 40 dB down) is found by its carrier and its whistle notched,
    the filter fixed at 9 kHz; and the Wide key opens to 11 kHz."""
    def run(program_hz, neighbours=(), mode='auto', ceiling=9000, secs=7.0, notch=True, wide=False):
        tb = receiver('AM', 1080e3, cnr_db=45.0, am_noise=program_hz, neighbours=neighbours)(freq=1080e3, agc=False)
        tb.set_output_gain(0.5, 0.5)
        tb.set_tone(0, 0)
        tb.set_mute(False)
        tb.set_channel_spacing(9000)
        tb.set_auto_ceiling(ceiling)
        tb.set_if_mode(mode)
        tb.set_wide(wide)
        if not notch:
            tb._update_notch = lambda: None
        tb.start()
        t0 = time.monotonic()
        while time.monotonic() - t0 < secs:
            tb.update_blend()
            time.sleep(0.02)
        x = np.asarray(tb.audio_sink.left.data())[-3 * tb.audio_rate:]
        out = dict(occ=tb.occupied_khz, set=tb.station_set, bw=tb.bw, sides=dict(tb.adj_sides),
                   notch=tb.notch_on, nhz=tuple(tb.notch_hz))
        tb.stop()
        tb.wait()
        X = np.abs(np.fft.rfft(x * np.hanning(len(x))))
        f = np.fft.rfftfreq(len(x), 1 / 48000)
        out['whistle'] = 20 * math.log10(max(float(np.max(X[np.abs(f - 9012) < 8])), 1e-12))
        return out
    for width, want in ((4500, 4500), (9000, 9000)):
        r = run(width)
        check(f'a {width / 1e3:g} kHz station: set to {want / 1e3:g} kHz', r['set'] and r['occ'] == want / 1e3,
              f"{r['occ']} kHz, {'set' if r['set'] else 'still settling'}")
        check('  and the filter goes there', abs(r['bw'] - want) <= 200, f"{r['bw'] / 1e3:.2f} kHz")
    r = run(7000, neighbours=[(9012.0, -40.0)], mode='fixed', secs=8.0)
    up = r['sides'].get(1)
    check('a carrier 9 kHz away: found, at its pitch and level', up is not None and abs(up[0] - 9012) < 5
          and abs(up[1] + 40) < 3, f"{up and round(up[0], 1)} Hz, {up and round(up[1], 1)} dB")
    check('  notched there', r['notch'] and len(r['nhz']) == 1 and abs(r['nhz'][0] - 9012) < 5, f"notch {r['nhz']}")
    off = run(7000, neighbours=[(9012.0, -40.0)], mode='fixed', secs=8.0, notch=False)
    check('  the whistle 25 dB or more down for it', r['whistle'] < off['whistle'] - 25,
          f"{r['whistle'] - off['whistle']:+.1f} dB")
    r = run(9000, secs=2.0, wide=True)
    check('the Wide key: 11 kHz', abs(r['bw'] - 11000) < 1, f"{r['bw'] / 1e3:.1f} kHz")


def quiet_runs():
    """An empty frequency (the same noise as a 40 dB C/N station, no station) plays its noise well
    down: the envelope over a "carrier" that is only the noise's average played it as loud as
    50% modulation. A station at 40 dB C/N plays at full level."""
    def run(on_air, quiet=True, detector='auto'):
        tb = receiver('AM', 1080e3, on_air=on_air)(freq=1080e3, agc=False)
        if not quiet:
            tb.QUIET_DB = 0.0                        # as it was, for comparison
        tb.set_output_gain(0.5, 0.5)
        tb.set_tone(0, 0)
        tb.set_mute(False)
        tb.set_detector(detector)
        tb.start()
        t0, ks = time.monotonic(), []
        while time.monotonic() - t0 < 6.0:
            tb.update_blend()
            ks.append(tb.sync_k)
            time.sleep(0.02)
        x = np.asarray(tb.audio_sink.left.data())[-2 * tb.audio_rate:]
        k, cn = tb._quiet_k, tb.cnr_db
        tb.stop()
        tb.wait()
        return 20 * math.log10(max(float(np.sqrt(np.mean(x ** 2))), 1e-12)), k, cn, max(ks)
    st, k_st, cn_st, _ = run(True)
    em, k_em, cn_em, sk_em = run(False)
    was, _, _, _ = run(False, quiet=False)
    forced, _, _, _ = run(False, detector='sync')
    check('a station (40 dB C/N): full level', k_st == 1.0, f"audio {st:.1f} dB, C/N {cn_st:.1f} dB")
    check('an empty frequency: its noise 15 dB down', abs(20 * math.log10(k_em) + 15) < 0.5,
          f"C/N reads {cn_em:.1f} dB, audio {20 * math.log10(k_em):+.1f} dB")
    check('  well under the station (it used to run away, far over it)', em < st - 9,
          f"noise {em - st:+.1f} dB re the station (without: {was - st:+.1f} dB)")
    check('  AUTO stays on the envelope there (no carrier to lock to)', sk_em == 0.0, f"crossfade {sk_em:.2f}")
    check('  SYNC chosen: the noise held too, not blown up', forced < em + 12,
          f"{forced - em:+.1f} dB re the envelope's")


def restore_runs():
    """The AM enhancer (once 'restore highs') on a 10.2 kHz station (45 dB C/N, AUTO width): 10.2 to 12.5 kHz, made up from
    5.1 to 7.4 kHz at -4 dB; the program below untouched; the audio flowing. On an 8 kHz station:
    nothing."""
    def run(on, width=10200):
        tb = receiver('AM', 1080e3, cnr_db=45.0, am_noise=width)(freq=1080e3, agc=False)
        tb.set_output_gain(0.5, 0.5)
        tb.set_tone(0, 0)
        tb.set_mute(False)
        tb.set_auto_ceiling(10200)
        tb.set_if_mode('auto')
        tb.set_restore_highs(on)
        tb.start()
        t0 = time.monotonic()
        while time.monotonic() - t0 < 8.0:
            tb.update_blend()
            time.sleep(0.02)
        took = time.monotonic() - t0
        a = np.asarray(tb.audio_sink.left.data())
        band, k = tb.restore_band, tb._restore_k
        tb.stop()
        tb.wait()
        x = a[-3 * 48000:]
        X = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
        f = np.fft.rfftfreq(len(x), 1 / 48000)
        db = lambda lo, hi: 10 * math.log10(float(np.sum(X[(f >= lo) & (f < hi)])) + 1e-30)
        return dict(band=band, k=k, hi=db(10800, 12000), src=db(5700, 6900), main=db(1000, 4000),
                    rate=len(a) / took)
    on, off = run(True), run(False)
    check('AM enhancer on: 10.2 to 12.5 kHz, all the way', on['band'] == (10200.0, 12500.0) and on['k'] == 1.0,
          f"{on['band']}, {100 * on['k']:.0f}%")
    check('  the band above at about -4 dB re the band it comes from', abs((on['hi'] - on['src']) + 4) < 2,
          f"{on['hi'] - on['src']:+.1f} dB")
    check('  where there was next to nothing', on['hi'] > off['hi'] + 15, f"{on['hi'] - off['hi']:+.1f} dB over off")
    check('  the program below untouched', abs(on['main'] - off['main']) < 0.3, f"{on['main'] - off['main']:+.2f} dB")
    check('  the audio flows', abs(on['rate'] / 48000 - 1) < 0.05, f"{on['rate'] / 1e3:.1f}k a second")
    narrow = run(True, width=8000)
    check('  on an 8 kHz station: nothing', narrow['k'] == 0.0, f"{100 * narrow['k']:.0f}%")


def low_end():
    """The bass stations send comes through as FM's does: tones at 40, 60 and 100 Hz on a mono
    station within 2 dB of one at 1 kHz (two high-passes at 60 Hz cut 40 Hz 10 dB and 60 Hz 6 dB
    before). On a C-QUAM station the 25 Hz pilot (4%) stays out of the sound: 40 dB or more
    under a 30% tone at 1 kHz, where it would be 17.5 dB under unfiltered (the old filters
    managed 34)."""
    def run(am_tones, phase_tone=None, secs=5.0):
        tb = receiver('AM', 1080e3, cnr_db=50.0, am_tones=am_tones, phase_tone=phase_tone)(freq=1080e3, agc=False)
        tb.set_output_gain(0.5, 0.5)
        tb.set_tone(0, 0)
        tb.set_mute(False)
        tb.set_auto_ceiling(8000)
        tb.set_if_mode('fixed')
        tb.set_stereo_system('auto')
        tb.start()
        t0 = time.monotonic()
        while time.monotonic() - t0 < secs:
            tb.update_blend()
            time.sleep(0.02)
        x = np.asarray(tb.audio_sink.left.data())[-2 * tb.audio_rate:]
        st = tb.stereo_indicator
        tb.stop()
        tb.wait()
        X = np.abs(np.fft.rfft(x * np.hanning(len(x))))
        f = np.fft.rfftfreq(len(x), 1 / 48000)
        return (lambda hz: 20 * math.log10(max(float(np.max(X[np.abs(f - hz) < 1.5])), 1e-12))), st
    lv, _ = run(((40.0, 0.1), (60.0, 0.1), (100.0, 0.1), (1000.0, 0.1)))
    ref = lv(1000.0)
    got = {hz: lv(hz) - ref for hz in (40.0, 60.0, 100.0)}
    check('the bass a station sends, as FM plays it', all(abs(v) < 2.0 for v in got.values()),
          ', '.join(f"{hz:.0f} Hz {v:+.1f} dB" for hz, v in got.items()) + ' re 1 kHz')
    lv, st = run(((1000.0, 0.3),), phase_tone=[(25.0, 0.04)], secs=6.0)
    check('C-QUAM: the 25 Hz pilot kept out of the sound', st and lv(25.0) - lv(1000.0) < -40,
          f"{lv(25.0) - lv(1000.0):+.1f} dB re the 1 kHz tone, stereo {st}")


def noise_runs():
    """Noise reduction (radio/nr.py) at 30 dB C/N, 8 kHz fixed, on against off: a 30% tone at 1 kHz
    kept to 0.3 dB with the hiss between its harmonics down 6 dB or more, and the meter reading
    it; a program (noise to 5 kHz, 20% rms) kept to 0.5 dB with the hiss above it down 6 dB;
    the audio flowing. On a cleaner signal it takes less (NR_EASE_CNR_DB), none on a clean local."""
    def run(on, cnr=30.0, **station):
        tb = receiver('AM', 1080e3, cnr_db=cnr, **station)(freq=1080e3, agc=False)
        tb.set_output_gain(0.5, 0.5)
        tb.set_tone(0, 0)
        tb.set_mute(False)
        tb.set_auto_ceiling(8000)
        tb.set_if_mode('fixed')
        tb.set_noise_reduction(on)
        tb.start()
        t0 = time.monotonic()
        while time.monotonic() - t0 < 6.0:
            tb.update_blend()
            time.sleep(0.02)
        took = time.monotonic() - t0
        a = np.asarray(tb.audio_sink.left.data())
        red, cnr = tb.nr_reduction_db, tb.cnr_db
        tb.stop()
        tb.wait()
        x = a[-3 * 48000:]
        X = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
        f = np.fft.rfftfreq(len(x), 1 / 48000)
        db = lambda m: 10 * math.log10(float(np.sum(X[m])) + 1e-30)
        clear = np.abs(f - 1000 * np.round(f / 1000)) > 50             # between the tone's harmonics
        return dict(tone=db(np.abs(f - 1000) < 5), hiss=db(clear & (f > 1500) & (f < 7500)),
                    prog=db((f > 1000) & (f < 4000)), above=db((f > 5600) & (f < 7500)),
                    red=red, cnr=cnr, rate=len(a) / took)
    on, off = run(True, am_tones=((1000.0, 0.3),)), run(False, am_tones=((1000.0, 0.3),))
    check('noise reduction on a tone: the tone kept', abs(on['tone'] - off['tone']) < 0.3,
          f"{on['tone'] - off['tone']:+.2f} dB")
    check('  the hiss between its harmonics down', on['hiss'] - off['hiss'] < -6, f"{on['hiss'] - off['hiss']:+.1f} dB")
    check('  the meter reads it (at most 10 dB)', 5 < on['red'] <= 10 and off['red'] == 0,
          f"{on['red']:.1f} dB, off {off['red']:.1f}")
    check('  the audio flows', abs(on['rate'] / 48000 - 1) < 0.05, f"{on['rate'] / 1e3:.1f}k a second")
    on, off = run(True, am_noise=5000), run(False, am_noise=5000)
    check('on a program: the program kept', abs(on['prog'] - off['prog']) < 0.5, f"{on['prog'] - off['prog']:+.2f} dB")
    check('  the hiss above it down', on['above'] - off['above'] < -6, f"{on['above'] - off['above']:+.1f} dB")
    eased, clean = (run(True, c, am_tones=((1000.0, 0.3),)) for c in (45.0, 56.0))
    check('a cleaner signal: it takes less', 0.5 < eased['red'] < 5.0,
          f"{eased['red']:.1f} dB at {eased['cnr']:.0f} dB C/N")
    check('  a clean local: nothing at all', clean['red'] < 0.3,
          f"{clean['red']:.1f} dB at {clean['cnr']:.0f} dB C/N")


def hum_runs():
    """The hum filter on a station carrying the owner's hum (120 Hz at 2.6% of full modulation,
    240 Hz 1.9%, 360 Hz 0.9%) under a 30% tone at 1 kHz, 50 dB C/N, on against off: 60 Hz mains
    found within 20 s, notches at 120, 240 and 360 Hz, the lines in the sound 20 dB or more down,
    the tone untouched, the audio flowing."""
    hum = ((120.0, 0.026), (240.0, 0.019), (360.0, 0.009))

    def run(on):
        tb = receiver('AM', 1080e3, cnr_db=50.0, am_tones=((1000.0, 0.3),) + hum)(freq=1080e3, agc=False)
        tb.set_output_gain(0.5, 0.5)
        tb.set_tone(0, 0)
        tb.set_mute(False)
        tb.set_auto_ceiling(8000)
        tb.set_if_mode('fixed')
        tb.set_hum_filter(on)
        tb.start()
        t0, found = time.monotonic(), None
        while time.monotonic() - t0 < 22.0:
            tb.update_blend()
            if found is None and any(tb.hum_notches):
                found = time.monotonic() - t0
            time.sleep(0.02)
        took = time.monotonic() - t0
        a = np.asarray(tb.audio_sink.left.data())
        notches, mains = sorted(f for f in tb.hum_notches if f), tb.hum_mains
        tb.stop()
        tb.wait()
        x = a[-3 * 48000:]
        X = np.abs(np.fft.rfft(x * np.hanning(len(x))))
        f = np.fft.rfftfreq(len(x), 1 / 48000)
        lv = lambda hz: 20 * math.log10(max(float(np.max(X[np.abs(f - hz) < 1.0])), 1e-12))
        return dict(found=found, notches=notches, mains=mains, lines=[lv(hz) for hz, _ in hum], tone=lv(1000.0),
                    rate=len(a) / took)
    on, off = run(True), run(False)
    check('hum filter: 60 Hz mains found within 20 s', on['found'] is not None and on['found'] < 20
          and on['mains'] is not None and abs(on['mains'] - 60.0) < 0.01,
          f"after {on['found']:.0f} s, {on['mains']:.3f} Hz" if on['found'] else 'not found')
    check('  notches at 120, 240 and 360 Hz', all(any(abs(n - hz) < 0.05 for n in on['notches']) for hz, _ in hum),
          ', '.join(f"{n:.2f}" for n in on['notches']))
    down = [a - b for a, b in zip(on['lines'], off['lines'])]
    check('  the hum in the sound 20 dB down or more', max(down) < -20, ', '.join(f"{d:+.0f}" for d in down) + ' dB')
    check('  the tone untouched', abs(on['tone'] - off['tone']) < 0.1, f"{on['tone'] - off['tone']:+.2f} dB")
    check('  off: no notches', not off['notches'], '')
    check('  the audio flows', abs(on['rate'] / 48000 - 1) < 0.05, f"{on['rate'] / 1e3:.1f}k a second")


class Band(gr.hier_block2):
    """A dongle with stations [(Hz, amplitude)] (1 kHz at 50%) and noise (30 dB C/N for an
    amplitude of 0.001), whose retunes come through `lag` seconds late, as an RTL's queued
    transfers do."""

    def __init__(self, rate, stations, lag):
        gr.hier_block2.__init__(self, 'band', gr.io_signature(0, 0, 0), gr.io_signature(1, 1, gr.sizeof_gr_complex))
        self.stations, self.los = stations, []
        tone = analog.sig_source_f(rate, analog.GR_SIN_WAVE, 1000.0, 0.5)
        one = analog.sig_source_f(rate, analog.GR_CONST_WAVE, 0, 0, 1.0)
        env, base, total = blocks.add_ff(), blocks.float_to_complex(), blocks.add_cc()
        self.connect(tone, (env, 0))
        self.connect(one, (env, 1))
        self.connect(env, base)
        for i, (hz, amp) in enumerate(stations):
            lo, mix = analog.sig_source_c(rate, analog.GR_COS_WAVE, 0.0, amp), blocks.multiply_cc()
            self.connect(base, (mix, 0))
            self.connect(lo, (mix, 1))
            self.connect(mix, (total, i))
            self.los.append(lo)
        noise = analog.noise_source_c(analog.GR_GAUSSIAN, math.sqrt(1e-6 * 1e-3 / 1e4 * rate), 3)
        self.connect(noise, (total, len(stations)))
        self.dly = blocks.delay(gr.sizeof_gr_complex, int(lag * rate))
        self.thr = blocks.throttle(gr.sizeof_gr_complex, rate)
        self.connect(total, self.dly, self.thr, self)
        self._keep = (tone, one, env, base, noise)

    def set_center_freq(self, f, *a):
        for (hz, _), lo in zip(self.stations, self.los):
            lo.set_frequency(hz - f)
        return f

    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        try:
            return getattr(object.__getattribute__(self, '_impl'), name)
        except AttributeError:
            return lambda *a, **k: 0


def tuning():
    """Stepping between stations through a dongle that answers 0.3 s late: the sound mutes at the
    retune and comes back on the new station at its own level. From a weak station to one 40 dB
    stronger it used to burst 23 dB over it; onto an empty channel the noise played at full level
    until its C/N was read."""
    from radio.am import AMReceiver

    def run(first, second, stations):
        class Rx(AMReceiver):
            def _make_source(self, args):
                return Band(self.samp_rate, stations, 0.3)

            def _make_audio_sink(self, rate, device):
                return Speaker()
        tb = Rx(freq=first, agc=False)
        tb.set_output_gain(0.5, 0.5)
        tb.set_tone(0, 0)
        tb.set_mute(False)
        tb.set_auto_ceiling(8000)
        tb.set_if_mode('fixed')
        tb.start()
        t0, n_at = time.monotonic(), None
        while time.monotonic() - t0 < 7.0:
            tb.update_blend()
            if n_at is None and time.monotonic() - t0 > 4.0:
                n_at = len(tb.audio_sink.left.data())
                tb.set_freq(second)
            time.sleep(0.02)
        x = np.asarray(tb.audio_sink.left.data())
        tb.stop()
        tb.wait()
        w = tb.audio_rate // 50                                    # 20 ms
        lv = [20 * math.log10(max(float(np.sqrt(np.mean(x[i:i + w] ** 2))), 1e-9)) for i in range(0, len(x) - w, w)]
        k = n_at // w
        before, after, steady = float(np.median(lv[k - 50:k])), lv[k:], float(np.median(lv[-25:]))
        silent = next((i for i, v in enumerate(after) if v > steady - 20), len(after)) * 0.02
        return max(after) - steady, steady - before, silent
    st = [(750e3, 0.001), (740e3, 0.1)]
    for a, b, name in ((750e3, 740e3, 'weak to 40 dB stronger'), (740e3, 750e3, 'strong to 40 dB weaker')):
        over, rel, silent = run(a, b, st)
        check(f'tuning {name}: no burst', over < 2.0, f"loudest 20 ms {over:+.1f} dB over the new station, "
              f"quiet for {silent:.2f} s")
    over, rel, silent = run(740e3, 760e3, st)
    check('tuning onto an empty channel: no burst of noise', over < 2.0 and rel < -9,
          f"loudest 20 ms {over:+.1f} dB over its settled level, which is {rel:+.1f} dB re the station")


def pilot(name, phase_tone, want, system=None, mono_hint=False):
    """An AM station with a steady tone on its carrier's phase: is it taken for a stereo pilot?"""
    tb = receiver('AM', 1080e3, phase_tone=phase_tone)(freq=1080e3, agc=False)
    tb.set_mute(False)
    tb.set_stereo_system('auto')
    if mono_hint:
        tb.station['mono'] = True                  # as an add-on would report it
    tb.start()
    t0 = time.monotonic()
    while time.monotonic() - t0 < 5.0:
        tb.update_blend()
        time.sleep(0.02)
    got = tb.pilot_on and (system is None or tb.stereo_system == system)
    check(name, got == want, f"pilot {'found' if tb.pilot_on else 'not found'} ({tb.stereo_system}, "
          f"{100 * tb.pilot_level:.1f}%, {tb.pilot_ratio_db:+.0f} dB)")
    tb.stop()
    tb.wait()


def start_race(band):
    """In a child process: the window's timer asking for the audio lag while the backend
    thread is still inside start(). GNU Radio builds the sample counters audio_lag() reads
    inside start(), and reading one too early crashed it (a segfault, on the bench too)."""
    freq = {'AM': 1080e3, 'NFM': 146.52e6, 'HF': 14.2e6}.get(band, 90.5e6)
    tb = receiver(band, freq)(freq=freq, agc=False)
    done = []

    def ask():
        while not done:
            tb.audio_lag()
    t = threading.Thread(target=ask, daemon=True)
    t.start()
    time.sleep(0.01)
    tb.start()
    time.sleep(0.2)
    done.append(True)
    t.join()
    tb.stop()
    tb.wait()


def race(band):
    r = subprocess.run([sys.executable, os.path.abspath(__file__), '--start-race', band],
                       capture_output=True, text=True, timeout=120)
    crashed = r.returncode in (-11, 139)
    err = (r.stderr.strip().splitlines() or [''])[-1]
    check(f'{band}: asked for the audio lag while starting', r.returncode == 0,
          'no crash' if r.returncode == 0 else 'crashed (segfault)' if crashed
          else f'exit {r.returncode}: {err}')


def main():
    print('GNU Radio', gr.version())
    run('AM', 1080e3)
    peak_mod()
    print('AM: the station\'s own width')
    station_width(4500, 5000)
    station_width(7500, 7500)
    station_width(10200, 10200)
    print('AM: a station 10 kHz away')
    neighbour_runs()
    print('AM: stations 9 kHz apart')
    nine_khz_runs()
    print('AM: an empty frequency')
    quiet_runs()
    print('AM: the AM enhancer')
    restore_runs()
    print('AM: the low end')
    low_end()
    print('AM: noise reduction')
    noise_runs()
    print('AM: hum filter')
    hum_runs()
    print('AM: tuning between stations')
    tuning()
    run('FM', 90.5e6)
    print('FM de-emphasis (Settings > Region)')
    deemphasis()
    print('FM echo canceller (Settings > Echo canceller)')
    echo_canceller()
    print('Starting while the window asks for the audio lag')
    race('AM')
    race('FM')
    race('NFM')                                    # narrow FM's own checks: tests/test_nfm.py
    race('HF')                                     # and the HF receiver's: tests/test_hf.py
    print('AM stereo pilots')
    pilot('C-QUAM pilot (25 Hz, 4%) found', [(25.0, 0.04)], True, 'cquam')
    pilot('Kahn pilot (15 Hz, 4%) found', [(15.0, 0.04)], True, 'kahn')
    pilot('found even when an add-on says mono', [(25.0, 0.04)], True, 'cquam', mono_hint=True)
    pilot('a strong tone 1.5 Hz below 25 Hz is not one', [(23.5, 0.15)], False)
    pilot('nor broad energy around 25 Hz', [(21.3, 0.06), (22.6, 0.06), (24.8, 0.07), (26.2, 0.06),
                                             (27.7, 0.06), (28.9, 0.06)], False)
    print('\nAll passed.' if not failed else f'\n{failed} failed.')
    return 1 if failed else 0


if __name__ == '__main__':
    if len(sys.argv) > 2 and sys.argv[1] == '--start-race':
        start_race(sys.argv[2])
        sys.exit(0)
    sys.exit(main())
