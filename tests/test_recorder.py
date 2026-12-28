#!/usr/bin/env python3
"""
test_recorder.py - recordings in real GNU Radio: the dongle's IQ, played back in place of the
dongle, and the audio you hear as WAV or MP3. Needs GNU Radio, not a dongle.

    python3 tests/test_recorder.py

The narrow FM receiver hears test_nfm.py's pretend repeater (1100 Hz at 3 kHz deviation, CTCSS
100.0, 30 dB C/N). Checks:

  - IQ and audio recorders join a running receiver and leave it, the flowgraph paused a moment
    (the sound stops for a fraction of a second, then flows steadily again), no errors
  - the IQ file: two bytes a sample at the dongle's rate, for as long as it recorded
  - the WAV: stereo at 48 kHz, as long as it recorded, the tone at the level the sound card got
  - played back in place of the dongle, the recording sounds as the air did: the squelch opens,
    CTCSS named, the tone's level and the C/N reading as they were live; handed over in the
    dongle's 136 ms lumps (a steady trickle had the Python blocks called far more often: playback
    on FM took twice the CPU), and the sound card still fed steadily
  - tuned 200 kHz away in the recording, nothing; tuned back, the station
  - a recording made elsewhere: rtl_sdr's 2.048 Msps, as signed (.cs8) and unsigned (.cu8)
    bytes, a station 300 kHz off its centre, resampled to the receiver's 960 ksps and heard;
    and one 800 kHz off, farther than 960 ksps holds, heard too (shifted before resampling: FM's
    recordings from before December 2026 are 2.4 Msps)
  - a long WAV carries on in a new file (name_2.wav) before 4 GB, every part readable
  - MP3 (with the lameenc package): a file at the bit rate's size

If GNU Radio isn't installed, it says so and stops.
"""
import math
import os
import sys
import tempfile
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import numpy as np

try:
    from gnuradio import gr
except ImportError:
    print('GNU Radio is not installed here, so there is nothing to test.')
    sys.exit(0)

import test_nfm as N                     # the pretend repeater, the silent sound card, tone levels
from radio import recorder as REC

failed = 0
TMP = tempfile.mkdtemp(prefix='recorder_test_')


def check(name, ok, detail):
    global failed
    failed += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {name:50s} {detail}")


def receiver(base):
    """The narrow FM receiver class base with the silent sound card, add-ons left out."""
    import radio.addons
    radio.addons._entry_points = lambda: []

    class Rx(base):
        def _make_audio_sink(self, rate, device):
            return N.Speaker()
    return Rx


def run(rx, secs, during=None):
    """Run rx for secs; during(t) is called each 20 ms. Returns errors and the sound card's flow."""
    rx.set_output_gain(0.5, 0.5)
    rx.set_tone(0, 0)
    rx.set_mute(False)
    if rx.has('squelch'):
        rx.set_squelch(3)
    errors, flow = [], []
    rx.start()
    t0 = time.monotonic()
    while time.monotonic() - t0 < secs:
        t = time.monotonic() - t0
        flow.append((t, rx.audio_sink.left.nitems_read(0)))
        try:
            rx.update_blend()
            if during:
                during(t)
        except Exception as e:
            errors.append(f'{type(e).__name__}: {e}')
        time.sleep(0.02)
    rx.stop()
    rx.wait()
    return errors, flow


def pauses(flow, rate=48000):
    """(seconds the sound stopped at each restart of the counters, steadiness in ms after the last).
    GNU Radio counts afresh from zero when the flowgraph is paused to connect a recorder; the pause
    is from the last count before to where the new count started."""
    cuts = [i for i in range(1, len(flow)) if flow[i][1] < flow[i - 1][1]]
    out = []
    for i in cuts:
        t1, n1 = next(((t, n) for t, n in flow[i:] if n > 0), flow[i])
        out.append(t1 - n1 / rate - flow[i - 1][0])
    last = flow[cuts[-1]:] if cuts else flow
    t0 = last[0][0]
    return out, N.steadiness_ms([(t - t0, n) for t, n in last], after=0.3)


def tone_med(a, hz=1100.0):
    """The tone's level, the median of quarter-second pieces: a recording played over and over
    jumps where it starts again, and the squelch may shut a moment there."""
    n = N.FS // 4
    return float(np.median([N.tone_db(a[i:i + n], hz) for i in range(0, len(a) - n + 1, n)]))


def heard(rx):
    a = np.asarray(rx.audio_sink.left.data())
    return a[-2 * N.FS:]


def make_rtl_file(path, unsigned, rate=2_048_000, secs=3.0, off_hz=300e3):
    """An rtl_sdr-style recording: the repeater off_hz above the centre, 30 dB C/N, 8 bits."""
    rng = np.random.default_rng(7)
    t = np.arange(int(secs * rate)) / rate
    f = off_hz + 3e3 * np.sin(2 * np.pi * 1100 * t) + 0.6e3 * np.sin(2 * np.pi * 100.0 * t)
    x = N.AMP * np.exp(2j * np.pi * np.cumsum(f) / rate)
    n0 = N.AMP ** 2 / (10 ** 3.0 * 12.5e3)
    x = x + math.sqrt(n0 * rate / 2) * (rng.standard_normal(len(t)) + 1j * rng.standard_normal(len(t)))
    iq = np.empty(2 * len(t))
    iq[0::2], iq[1::2] = x.real, x.imag
    if unsigned:
        np.clip(np.round(iq * 128 + 127.5), 0, 255).astype(np.uint8).tofile(path)
    else:
        np.clip(np.round(iq * 128), -128, 127).astype(np.int8).tofile(path)


def main():
    from radio.nfm import NFMReceiver
    print('GNU Radio', gr.version())

    print('Live: the repeater, IQ and audio recorded from 1.0 s to 3.5 s of a running receiver')
    iq_path, wav_path = os.path.join(TMP, 'rep.cs8'), os.path.join(TMP, 'rep.wav')

    class Live(receiver(NFMReceiver)):
        def _make_source(self, args):
            return N.Dongle(N.station(8.0), self.samp_rate, 30.0)
    rx = Live(freq=N.F0, agc=False)
    state = {}

    def during(t):
        if t >= 1.0 and 'on' not in state:
            state['on'] = t
            state['writer'] = REC.AudioWriter(wav_path, rx.audio_rate, 'wav')
            rx.start_iq_recording(iq_path)
            rx.start_audio_recording(state['writer'])
        if t >= 3.5 and 'off' not in state:
            state['off'] = t
            rx.stop_iq_recording()
            rx.stop_audio_recording()
    errors, flow = run(rx, 5.5, during)
    state['writer'].close()
    secs = state['off'] - state['on']
    check('the receiver ran without errors', not errors, errors[0] if errors else 'none')
    gaps, steady = pauses(flow)
    check('the sound paused a moment as they joined and left', len(gaps) == 2 and max(gaps) < 0.25,
          ', '.join(f'{g * 1e3:.0f} ms' for g in gaps))
    check('and then flowed steadily', steady < 120, f'{steady:.0f} ms of buffering')
    meta = {'format': 'cs8', 'rate': float(rx.samp_rate), 'rf_center_hz': rx.rf_center_hz()}
    REC.write_meta(iq_path, meta)
    size = os.path.getsize(iq_path)
    want = 2 * rx.samp_rate * secs
    check('IQ: two bytes a sample for as long as it ran', abs(size / want - 1) < 0.15,
          f'{size / 1e6:.2f} MB for {secs:.2f} s (expected {want / 1e6:.2f})')
    raw = np.fromfile(iq_path, np.int8).astype(np.float32) / 128
    lvl = 10 * math.log10(np.mean(raw[0::2] ** 2 + raw[1::2] ** 2))
    check('IQ: the level the dongle sent (-20 dBFS)', abs(lvl + 20) < 1.0, f'{lvl:.1f} dBFS')
    check('IQ: notes say where it was tuned', REC.read_meta(iq_path) == meta,
          f"centre {meta['rf_center_hz'] / 1e6:.4f} MHz at {meta['rate'] / 1e3:.0f} ksps")
    live_tone, live_cnr = tone_med(heard(rx)), rx.cnr_db
    with wave.open(wav_path) as w:
        n, ch, fs = w.getnframes(), w.getnchannels(), w.getframerate()
        pcm = np.frombuffer(w.readframes(n), np.int16).reshape(-1, 2) / 32767.0
    check('WAV: stereo at 48 kHz', (ch, fs) == (2, 48000), f'{ch} channels, {fs} Hz')
    check('WAV: as long as it recorded', abs(n / fs - secs) < 0.25, f'{n / fs:.2f} s of {secs:.2f}')
    got = tone_med(pcm[-N.FS:, 0])
    check('WAV: the tone the sound card got', abs(got - live_tone) < 0.5,
          f'{got:.1f} dB (sound card {live_tone:.1f})')

    print('Played back in place of the dongle (the 2.5 s recording, over and over)')
    rx = REC.played(receiver(NFMReceiver), iq_path, meta)(freq=N.F0 - 200e3, agc=False)
    seen = {}

    def tune(t):
        if t > 1.5 and 'away' not in seen:
            seen['away'] = rx.squelch_open
            rx.set_freq(N.F0)
    errors, flow = run(rx, 6.0, tune)
    check('the receiver ran without errors', not errors, errors[0] if errors else 'none')
    check('the source is the recording', type(rx.src).__name__ == 'PlaybackSource', type(rx.src).__name__)
    lump = rx.src.thr.output_multiple()
    check("in the dongle's lumps (a trickle cost a third more CPU)", lump == REC.RTL_LUMP, f'{lump} samples')
    steady = N.steadiness_ms(flow)
    check('the sound card fed steadily', steady < 300, f'{steady:.0f} ms of buffering (the lumps are 136 ms)')
    check('200 kHz away in the recording: nothing', seen.get('away') is False, f"squelch open {seen.get('away')}")
    check('tuned back: the station, squelch open', rx.squelch_open, f'open {rx.squelch_open}')
    check('CTCSS named', rx.ctcss_hz == 100.0, f'{rx.ctcss_hz}')
    got = tone_med(heard(rx))
    check('the tone as it was live', abs(got - live_tone) < 1.0, f'{got:.1f} dB (live {live_tone:.1f})')
    check('C/N as it was live', abs(rx.cnr_db - live_cnr) < 3, f'{rx.cnr_db:.1f} dB (live {live_cnr:.1f})')

    for unsigned in (False, True):
        ext = 'cu8' if unsigned else 'cs8'
        print(f'An rtl_sdr recording (.{ext}, 2.048 Msps, the station 300 kHz above its centre)')
        path = os.path.join(TMP, f'rtl.{ext}')
        make_rtl_file(path, unsigned)
        meta = {'rate': 2.048e6, 'rf_center_hz': N.F0 - 300e3}
        rx = REC.played(receiver(NFMReceiver), path, meta)(freq=N.F0, agc=False)
        errors, flow = run(rx, 4.0)
        check('the receiver ran without errors', not errors, errors[0] if errors else 'none')
        rate = rx._samples_in() / 4.0
        check("resampled to the receiver's 960 ksps", abs(rate / rx.samp_rate - 1) < 0.1, f'{rate / 1e3:.0f}k a second')
        check('the station heard, CTCSS named', rx.squelch_open and rx.ctcss_hz == 100.0,
              f'open {rx.squelch_open}, CTCSS {rx.ctcss_hz}')
        got, want = N.tone_db(heard(rx), 1100.0), N.expected_db(rx, 3.0, 1100.0)
        check('the tone at the right level', abs(got - want) < 1.0, f'{got:.1f} dB (expected {want:.1f})')

    print('A wide recording (.cs8, 2.048 Msps) with the station 800 kHz above its centre: farther out '
          'than the 960 ksps the receiver takes holds')
    path = os.path.join(TMP, 'rtl_edge.cs8')
    make_rtl_file(path, False, off_hz=800e3)
    meta = {'rate': 2.048e6, 'rf_center_hz': N.F0 - 800e3}
    rx = REC.played(receiver(NFMReceiver), path, meta)(freq=N.F0, agc=False)
    errors, flow = run(rx, 4.0)
    check('the receiver ran without errors', not errors, errors[0] if errors else 'none')
    check('the station heard, CTCSS named (shifted before resampling, not after)',
          rx.squelch_open and rx.ctcss_hz == 100.0, f'open {rx.squelch_open}, CTCSS {rx.ctcss_hz}')
    got, want = N.tone_db(heard(rx), 1100.0), N.expected_db(rx, 3.0, 1100.0)
    check('the tone at the right level', abs(got - want) < 1.0, f'{got:.1f} dB (expected {want:.1f})')

    print('Audio files')
    tone = 0.5 * np.sin(2 * np.pi * 1100 * np.arange(48000) / 48000).astype(np.float32)
    keep, REC.ROLL_BYTES = REC.ROLL_BYTES, 100_000          # parts of 100 kB, for the test
    try:
        w = REC.AudioWriter(os.path.join(TMP, 'long.wav'), 48000, 'wav')
        for i in range(0, 48000, 480):
            w.feed(tone[i:i + 480], tone[i:i + 480])
        w.close()
    finally:
        REC.ROLL_BYTES = keep
    frames = []
    for p in w.paths:
        with wave.open(p) as f:
            frames.append(f.getnframes())
    check('a long WAV carries on in new files', len(w.paths) == 2 and w.paths[1].endswith('long_2.wav')
          and sum(frames) == 48000, f'{[os.path.basename(p) for p in w.paths]}, {sum(frames)} frames')
    if REC.mp3_available():
        path = os.path.join(TMP, 'tone.mp3')
        w = REC.AudioWriter(path, 48000, 'mp3')
        for _ in range(2):
            for i in range(0, 48000, 480):
                w.feed(tone[i:i + 480], tone[i:i + 480])
        w.close()
        size = os.path.getsize(path)
        check('MP3: two seconds at 160 kbps', not w.error and 30_000 < size < 50_000,
              f'{size / 1e3:.1f} kB{", " + w.error if w.error else ""}')
    else:
        print('  (MP3 not tested: pip install lameenc)')

    print('Every receiver: recorders join and leave it, and it plays a recording')
    from radio.am import AMReceiver
    from radio.fm import FMStereoReceiver
    from radio.hf import HFReceiver
    nfm_rec = os.path.join(TMP, 'rep.cs8')
    for name, cls, kw in (('AM', AMReceiver, dict(freq=1080e3)), ('HF', HFReceiver, dict(freq=7.2e6)),
                          ('FM', FMStereoReceiver, dict(freq=98.1e6))):
        class Air(receiver(cls)):
            def _make_source(self, args):
                return N.Dongle(N.station(4.0), self.samp_rate, 30.0)
        rx = Air(agc=False, **kw)
        path, wav = os.path.join(TMP, f'{name}.cs8'), os.path.join(TMP, f'{name}.wav')
        st = {}

        def during(t):
            if t >= 0.8 and 'w' not in st:
                st['w'] = REC.AudioWriter(wav, rx.audio_rate, 'wav')
                rx.start_iq_recording(path)
                rx.start_audio_recording(st['w'])
                st['t'] = t
            if t >= 2.3 and 'off' not in st:
                st['off'] = t - st['t']
                rx.stop_audio_recording()
                rx.stop_iq_recording()
        errors, _ = run(rx, 3.0, during)
        st['w'].close()
        size, want = os.path.getsize(path), 2 * rx.samp_rate * st['off']
        check(f'{name}: IQ and audio recorded, no errors', not errors and abs(size / want - 1) < 0.15
              and abs(st['w'].seconds - st['off']) < 0.3,
              f"{errors[0] if errors else 'none'}; {size / 1e6:.1f} MB, {st['w'].seconds:.1f} s of {st['off']:.1f}")
        rx = REC.played(receiver(cls), nfm_rec, REC.read_meta(nfm_rec))(agc=False, freq=N.F0)
        errors, _ = run(rx, 2.0)
        rate = (rx._samples_in() or 0) / 2.0
        check(f"{name}: plays a 960 ksps recording at its {rx.samp_rate / 1e3:.0f} ksps", not errors and
              abs(rate / rx.samp_rate - 1) < 0.15, f"{errors[0] if errors else 'none'}; {rate / 1e3:.0f}k a second")

    print('All passed.' if not failed else f'{failed} failed.')
    return 1 if failed else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    finally:
        import shutil
        shutil.rmtree(TMP, ignore_errors=True)
