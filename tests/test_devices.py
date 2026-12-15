#!/usr/bin/env python3
"""
test_devices.py - the receivers on another device than an RTL-SDR (radio/devices.py), in real
GNU Radio. Needs GNU Radio, not a device.

    python3 tests/test_devices.py

A pretend HackRF (at 2, 4 or 8 Msps, with the spike a real one puts at its centre) and a pretend
Airspy HF+ (912 ksps) stand behind the real front end that turns them into what the receivers
take, 960 ksps centred where they tune:

  - the front end alone: a station lands where it should, the band is flat to +/-350 kHz, the
    HackRF's centre spike is gone (it's tuned off to one side and shifted back)
  - the HackRF's gain goes to its LNA and VGA by name; its RF amp (osmosdr's plain set_gain)
    is never switched on unless allowed, and then only at the top of the gain table
  - the FM and AM receivers on each device: the sound flows, the station is heard as clean as
    the same station through an RTL-SDR (within 2 dB: FM's quality reading tops out near 27 dB
    on any strong station); AM and HF tune HF themselves (no direct sampling); the Airspy's gain
    is its own, so the S-meter is told it isn't known
  - which device the arguments name, and where each one tunes (the HF+'s gap)

If GNU Radio isn't installed, it says so and stops.
"""
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]

import numpy as np

try:
    from gnuradio import gr, blocks, analog
except ImportError:
    print('GNU Radio is not installed here, so there is nothing to test.')
    sys.exit(0)

import test_gnuradio as T                     # its pretend station and silent sound card
from radio import devices as D

failed = 0


def check(name, ok, detail=''):
    global failed
    failed += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {name:58s} {detail}")


class Pretend(gr.hier_block2):
    """A device: test_gnuradio's pretend station at the device's own rate, plus (for a HackRF) the
    spike its converter puts at its centre. Keeps every gain call."""

    def __init__(self, rate, mode, station_hz, cnr_db=40.0, spike=0.0, fm_tone=1100.0):
        gr.hier_block2.__init__(self, 'pretend', gr.io_signature(0, 0, 0),
                                gr.io_signature(1, 1, gr.sizeof_gr_complex))
        self.rate, self.gains, self.tuned = rate, [], []
        self.air = T.FakeDongle(rate, mode, station_hz, cnr_db, fm_tone=fm_tone)
        self.dc = analog.sig_source_c(rate, analog.GR_CONST_WAVE, 0, 0, spike)
        self.add = blocks.add_cc()
        self.connect(self.air, (self.add, 0))
        self.connect(self.dc, (self.add, 1))
        self.connect(self.add, self)

    def set_center_freq(self, f, *a):
        self.tuned.append(f)
        return self.air.set_center_freq(f)

    def set_gain(self, g, *a):
        self.gains.append((g,) + a)
        return g

    def set_sample_rate(self, r, *a):
        assert abs(r - self.rate) < 1, (r, self.rate)
        return r

    def set_bandwidth(self, *a):
        return 0

    def set_freq_corr(self, *a):
        return 0

    def get_sample_rates(self):
        raise RuntimeError('none listed: the front end picks its own')

    def get_gain_range(self, *a):
        raise RuntimeError('no gain table (as an RTL-SDR: the receiver uses the R82xx steps)')

    def __getattr__(self, name):               # as an RTL-SDR, the other osmosdr settings: accepted
        if name.startswith('__'):
            raise AttributeError(name)
        try:                # GNU Radio 3.10.1 finds its own methods (connect...) this way
            return getattr(object.__getattribute__(self, '_impl'), name)
        except AttributeError:
            return lambda *a, **k: 0


def front_end(args, dev_rate, station_hz, centre_hz, spike=0.0, n=240000):
    """What the front end hands on for a carrier at station_hz, tuned to centre_hz."""
    made = {}

    def opener(a):
        made['dev'] = Pretend(dev_rate, 'AM', station_hz, 60.0, spike)
        return made['dev']
    tb = gr.top_block()
    src = D.open_source(args, 960e3, opener)
    src.set_center_freq(centre_hz, 0)
    snk, head = blocks.vector_sink_c(), blocks.head(gr.sizeof_gr_complex, n)
    tb.connect(src, head, snk)
    tb.run()
    return np.asarray(snk.data())[n // 3:], src, made['dev']


def spectrum(x):
    w = np.hanning(len(x))
    X = np.abs(np.fft.fftshift(np.fft.fft(x * w))) ** 2 / np.sum(w) ** 2
    return np.fft.fftshift(np.fft.fftfreq(len(x), 1 / 960e3)), X


def front_ends():
    for args, rate in ((D.args_for('hackrf', 2e6), 2e6), (D.args_for('hackrf', 4e6), 4e6),
                       (D.args_for('hackrf', 8e6), 8e6), (D.args_for('airspyhf'), 912e3)):
        name = f"{D.NAMES[D.kind(args)]} at {rate / 1e6:g} Msps"
        spike = 1.0 if 'hackrf' in args else 0.0
        x, src, dev = front_end(args, rate, 98.2e6, 98.1e6, spike=spike)
        f, X = spectrum(x)
        k = int(np.argmax(X))
        check(f'{name}: a station 100 kHz up lands 100 kHz up', abs(f[k] - 100e3) < 1e3,
              f'{f[k] / 1e3:+.1f} kHz')
        if spike:
            rest = X.copy()
            rest[np.abs(f - 100e3) < 30e3] = 0
            check(f'{name}: tuned {D.DeviceSource.OFFSET_HZ / 1e3:.0f} kHz off, its spike 60 dB down or more',
                  abs(dev.tuned[-1] - 98.1e6 - D.DeviceSource.OFFSET_HZ) < 1 and 10 * np.log10(rest.max()) < -60,
                  f'tuned {(dev.tuned[-1] - 98.1e6) / 1e3:+.0f} kHz, strongest else {10 * np.log10(rest.max()):.0f} dB')
        levels = []
        for hz in (-350e3, -200e3, 0.0, 200e3, 350e3):
            y, _, _ = front_end(args, rate, 98.1e6 + hz, 98.1e6, n=120000)
            levels.append(20 * math.log10(float(np.sqrt(np.mean(np.abs(y) ** 2))) / 0.3))
        check(f'{name}: flat to +/-350 kHz (within 1 dB)', max(levels) - min(levels) < 1.0,
              ' '.join(f'{v:+.2f}' for v in levels) + ' dB')


def hackrf_gains():
    print('The HackRF\'s gain')
    _, src, dev = front_end(D.args_for('hackrf', 2e6), 2e6, 98.1e6, 98.1e6, n=1000)
    for g in (0, 20, 56, 90, 102, 120):
        src.set_gain(g, 0)
    unnamed = [c for c in dev.gains if len(c) < 2 or not isinstance(c[1], str)]
    amp = [c for c in dev.gains if len(c) > 1 and c[1] == 'RF' and c[0]]
    lna = [c[0] for c in dev.gains if len(c) > 1 and c[1] == 'IF']
    vga = [c[0] for c in dev.gains if len(c) > 1 and c[1] == 'BB']
    check('no gain set without a stage named (osmosdr\'s plain one is the amp)', not unnamed, f'{unnamed}')
    check('the amp never on, its setting off', not amp, f'{len(amp)} times on')
    check('the LNA in its 8 dB steps, the VGA in its 2s, within their ranges',
          all(v % 8 == 0 and 0 <= v <= 40 for v in lna) and all(v % 2 == 0 and 0 <= v <= 62 for v in vga),
          f'LNA {sorted(set(lna))}, VGA {sorted(set(vga))}')
    check('the totals add up (102 the most without the amp)', src.gain_db == 102.0, f'{src.gain_db:g} dB')
    _, src, dev = front_end(D.args_for('hackrf', 2e6, hackrf_amp=True), 2e6, 98.1e6, 98.1e6, n=1000)
    src.set_gain(90, 0)
    on_low = any(c[1] == 'RF' and c[0] for c in dev.gains if len(c) > 1)
    src.set_gain(116, 0)
    on_top = [c for c in dev.gains if len(c) > 1 and c[1] == 'RF'][-1][0]
    check('the amp allowed: off at 90 dB, on (14) only at the top', not on_low and on_top == 14.0,
          f'at 90 {"on" if on_low else "off"}, at 116 {on_top:g}')
    src.set_gain_mode(True, 0)
    check(f'asked for a tuner AGC it hasn\'t got, it holds {D.DeviceSource.AUTO_DB:g} dB',
          src.gain_db == D.DeviceSource.AUTO_DB, f'{src.gain_db:g} dB')


def receiver(cls, args, dev_rate, mode, station_hz, spike=0.0):
    class Rx(cls):
        def _make_source(self, a):
            return self._open_device(a, lambda _: Pretend(dev_rate, mode, station_hz, 40.0, spike))

        def _make_audio_sink(self, rate, device):
            return T.Speaker()
    return Rx


def play(tb, secs):
    tb.set_output_gain(0.5, 0.5)
    tb.set_tone(0, 0)
    tb.set_mute(False)
    tb.start()
    t0, errors = time.monotonic(), []
    while time.monotonic() - t0 < secs:
        try:
            tb.update_blend()
        except Exception as e:
            errors.append(f'{type(e).__name__}: {e}')
        time.sleep(0.02)
    secs = time.monotonic() - t0
    out = tb.audio_sink.nitems_read(0) / secs
    x = np.asarray(tb.audio_sink.left.data())[-tb.audio_rate:]
    tb.stop()
    tb.wait()
    return errors, out, x


def tone_db(x, hz, rate=48000):
    w = np.hanning(len(x))
    X = np.abs(np.fft.rfft(x * w)) / np.sum(w) * 2
    f = np.fft.rfftfreq(len(x), 1 / rate)
    return 20 * math.log10(float(X[np.abs(f - hz) < 20].max()) + 1e-12)


def receivers():
    from radio.am import AMReceiver
    from radio.fm.receiver import FMStereoReceiver
    from radio.hf import HFReceiver
    import radio.addons
    radio.addons._entry_points = lambda: []
    rtl = D.args_for('rtl')
    print('The same stations through an RTL-SDR')
    tb = receiver(FMStereoReceiver, rtl, 960e3, 'FM', 98.1e6)(freq=98.1e6, agc=True, device_args=rtl)
    play(tb, 6.0)
    fm_q = tb.cnr_db
    tb = receiver(AMReceiver, rtl, 960e3, 'AM', 6.07e6)(freq=6.07e6, agc=False, device_args=rtl, am_source='native')
    play(tb, 6.0)
    am_q = tb.cnr_db
    print(f'  FM reads {fm_q:.1f} dB, AM {am_q:.1f} dB')
    for dev, rate in (('hackrf', 2e6), ('airspyhf', 912e3)):
        args = D.args_for(dev, rate)
        spike = 1.0 if dev == 'hackrf' else 0.0
        name = D.NAMES[dev]
        print(f'FM on the {name}')
        tb = receiver(FMStereoReceiver, args, rate, 'FM', 98.1e6, spike)(freq=98.1e6, agc=True, device_args=args)
        errors, out, x = play(tb, 6.0)
        check(f'{name}: FM runs, the sound flows', not errors and abs(out / 48000 - 1) < 0.1,
              f"{errors[0] if errors else 'no errors'}; {out / 1e3:.1f}k a second")
        check(f'{name}: FM heard as clean as through an RTL-SDR', abs(tb.cnr_db - fm_q) < 2,
              f'{tb.cnr_db:.1f} dB (RTL {fm_q:.1f})')
        check(f'{name}: and its 1100 Hz tone plays', tone_db(x, 1100.0) > -30, f'{tone_db(x, 1100.0):.1f} dB')
        dbfs, gain = tb.signal_level()
        want_gain = dev not in D.OWN_GAIN
        check(f'{name}: the gain {"known" if want_gain else "not known (its own AGC)"} to the S-meter',
              (gain is not None) == want_gain, f'{gain}')
        print(f'AM on the {name}')
        tb = receiver(AMReceiver, args, rate, 'AM', 6.07e6, spike)(freq=6.07e6, agc=False, device_args=args)
        check(f'{name}: AM tunes HF itself (no direct sampling)', tb.am_source == 'native', tb.am_source)
        errors, out, x = play(tb, 6.0)
        check(f'{name}: AM runs, the sound flows', not errors and abs(out / 48000 - 1) < 0.1,
              f"{errors[0] if errors else 'no errors'}; {out / 1e3:.1f}k a second")
        check(f'{name}: the carrier found and locked, C/N as through an RTL-SDR',
              tb.locked and abs(tb.cnr_db - am_q) < 2, f'locked {tb.locked}, {tb.cnr_db:.1f} dB (RTL {am_q:.1f})')
        print(f'SSB on the {name}')
        tb = receiver(HFReceiver, args, rate, 'AM', 14.2e6, spike)(freq=14.2e6, agc=True, device_args=args,
                                                                 mode='USB')
        check(f'{name}: HF tunes itself too', tb.am_source == 'native', tb.am_source)
        errors, out, x = play(tb, 4.0)
        check(f'{name}: SSB runs, the sound flows', not errors and abs(out / 48000 - 1) < 0.1,
              f"{errors[0] if errors else 'no errors'}; {out / 1e3:.1f}k a second")


def helpers():
    print('Which device, and where it tunes')
    check('the arguments name the device', [D.kind(a) for a in ('numchan=1 rtl=0', 'numchan=1 rtl=0,direct_samp=2',
                                                                 D.args_for('hackrf'), D.args_for('airspyhf'))]
          == ['rtl', 'rtl', 'hackrf', 'airspyhf'])
    check("the HF+ hasn't 31 to 64 MHz; FM and 2 m it has",
          not D.covers('airspyhf', 50e6) and D.covers('airspyhf', 98.1e6) and D.covers('airspyhf', 146e6)
          and not D.covers('airspyhf', 446e6))
    check('the HackRF to 6 GHz', D.covers('hackrf', 5.8e9) and D.limits('hackrf') == (100e3, 6000e6))


def main():
    print('GNU Radio', gr.version())
    helpers()
    print('The front end')
    front_ends()
    hackrf_gains()
    receivers()
    print('\nAll passed.' if not failed else f'\n{failed} failed.')
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
