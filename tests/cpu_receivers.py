#!/usr/bin/env python3
"""
cpu_receivers.py - where each receiver's CPU goes (needs GNU Radio, not a dongle)

    python3 tests/cpu_receivers.py              # all four receivers, 10 s each
    python3 tests/cpu_receivers.py FM --secs 20
    python3 tests/cpu_receivers.py FM --eq off      # Settings > Echo canceller OFF
    python3 tests/cpu_receivers.py --device hackrf  # through the HackRF's front end (radio/devices.py)

Runs a receiver fed the way the RTL-SDR feeds it (131,072 samples at a time, in real time) with a
station on frequency, and reports, in percent of one core:
  - the whole process
  - each Python block (its calls' own CPU time: time.thread_time, since the wall clock also counts
    the time a block waits for Python's lock), with its calls a second and the cost of a call
  - each GNU Radio block's work, from GNU Radio's performance counters (turned on here)
  - the update the window calls 50 times a second (update_blend)
What none of those counts is mostly GNU Radio running many blocks, each in a thread of its own:
handing buffers along, waking threads.

For the code review's CPU steps (docs/CODE_REVIEW.md): measure before and after a change. The
figures depend on the machine; compare runs on the same one.
"""
import argparse
import collections
import os
import sys
import time

os.environ.setdefault('GR_CONF_PERFCOUNTERS_ON', 'True')     # before GNU Radio loads

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import numpy as np  # noqa: E402

try:
    from gnuradio import gr  # noqa: E402
except ImportError:
    print('GNU Radio is not installed here, so there is nothing to measure.')
    sys.exit(0)

LUMP = 131072                           # samples an RTL-SDR hands over at a time

stats = collections.defaultdict(lambda: [0.0, 0])            # seconds, calls


def time_python_blocks():
    """Wrap every Python block's work() to count its calls and their own CPU time."""
    import radio.agc
    import radio.blanker
    import radio.fm.blocks
    import radio.fm.rds
    import radio.hum
    import radio.meters
    import radio.nr
    import radio.sync
    for mod in (radio.agc, radio.blanker, radio.fm.blocks, radio.fm.rds, radio.hum, radio.meters,
                radio.nr, radio.sync):
        for cls in vars(mod).values():
            if isinstance(cls, type) and issubclass(cls, (gr.sync_block, gr.decim_block)) and 'work' in vars(cls):
                def work(self, i, o, _w=cls.work, _n=cls.__name__):
                    t = time.thread_time()
                    r = _w(self, i, o)
                    s = stats[_n]
                    s[0] += time.thread_time() - t
                    s[1] += 1
                    return r
                cls.work = work


class Lumps(gr.sync_block):
    """The RTL's way: LUMP samples at a time, on time."""

    def __init__(self, x, rate):
        gr.sync_block.__init__(self, 'lumps', in_sig=None, out_sig=[np.complex64])
        self.x, self.i, self.t0, self.n, self.rate = x, 0, None, 0, rate
        self.set_output_multiple(LUMP)

    def work(self, inp, out):
        if self.t0 is None:
            self.t0 = time.monotonic()
        d = self.t0 + (self.n + LUMP) / self.rate - time.monotonic()
        if d > 0:
            time.sleep(d)
        j = self.i + LUMP
        x = self.x
        out[0][:LUMP] = x[self.i:j] if j <= len(x) else np.concatenate([x[self.i:], x[:j - len(x)]])
        self.i, self.n = j % len(x), self.n + LUMP
        return LUMP


class Dongle(gr.hier_block2):
    """Stands in for osmosdr.source: Lumps of a recorded-in-memory station."""

    def __init__(self, x, rate):
        gr.hier_block2.__init__(self, 'dongle', gr.io_signature(0, 0, 0),
                                gr.io_signature(1, 1, gr.sizeof_gr_complex))
        self.blk = Lumps(x, rate)
        self.connect(self.blk, self)

    def set_center_freq(self, f, *a):
        return f

    def get_gain_range(self, *a):
        raise RuntimeError('none')

    def __getattr__(self, name):                # the other osmosdr settings: accepted
        if name.startswith('__'):
            raise AttributeError(name)
        try:
            return getattr(object.__getattribute__(self, '_impl'), name)
        except AttributeError:
            return lambda *a, **k: 0


def station(kind, rate, off_hz, secs=2.0):
    """A station off_hz from the dongle's centre (where the receiver listens: it tunes the dongle
    a little off the station), a 1100 Hz tone (AM 50%, FM 75 kHz, narrow FM 3 kHz), a little
    noise."""
    rng = np.random.default_rng(1)
    t = np.arange(int(secs * rate)) / rate
    if kind == 'am':
        x = 0.2 * (1 + 0.5 * np.sin(2 * np.pi * 1100 * t)) * np.exp(2j * np.pi * off_hz * t)
    else:
        dev = 75e3 if kind == 'fm' else 3e3
        x = 0.2 * np.exp(1j * (2 * np.pi * off_hz * t + dev / 1100 * np.sin(2 * np.pi * 1100 * t)))
    n = 0.005 * np.sqrt(rate / 960e3)              # the same noise in the channel at any rate
    x = x + n * (rng.standard_normal(len(t)) + 1j * rng.standard_normal(len(t)))
    return x.astype(np.complex64)


class Speaker(gr.hier_block2):
    """A silent sound card."""

    def __init__(self):
        from gnuradio import blocks
        gr.hier_block2.__init__(self, 'speaker', gr.io_signature(2, 2, gr.sizeof_float),
                                gr.io_signature(0, 0, 0))
        self.l, self.r = blocks.null_sink(gr.sizeof_float), blocks.null_sink(gr.sizeof_float)
        self.connect((self, 0), self.l)
        self.connect((self, 1), self.r)

    def nitems_read(self, port):
        return self.l.nitems_read(0)


def gr_blocks(obj, seen=None, path=''):
    """(path, block) of every GNU Radio block a receiver keeps, inside hier blocks too."""
    seen = set() if seen is None else seen
    for name, v in list(vars(obj).items()):
        for i, x in enumerate(v if isinstance(v, (list, tuple)) else (v,)):
            if id(x) in seen or not (hasattr(x, 'pc_work_time_total') or isinstance(x, gr.hier_block2)):
                continue
            seen.add(id(x))
            p = path + name + (f'[{i}]' if isinstance(v, (list, tuple)) else '')
            if isinstance(x, gr.hier_block2):
                yield from gr_blocks(x, seen, p + '.')
            else:
                yield p, x


def measure(which, secs, eq=None, device='rtl', hackrf_rate=2e6):
    import radio.addons
    from radio import devices
    from radio.am import AMReceiver
    from radio.fm import FMStereoReceiver
    from radio.hf import HFReceiver
    from radio.nfm import NFMReceiver
    radio.addons._entry_points = lambda: []                  # the radio alone
    cls, kind, freq = {'AM': (AMReceiver, 'am', 1000e3), 'HF': (HFReceiver, 'am', 7.2e6),
                       'NFM': (NFMReceiver, 'nfm', 146.94e6), 'FM': (FMStereoReceiver, 'fm', 98.1e6)}[which]

    off = -(cls.LO_NUDGE if which == 'FM' else cls.LO_OFFSET)   # the receivers tune above the station
    args = devices.args_for(device, hackrf_rate)
    rate = {'rtl': cls.SAMP_RATE, 'hackrf': hackrf_rate, 'airspyhf': devices.DeviceSource.HF_RATE}[device]
    if device == 'hackrf':                                       # (tuned that much further up)
        off -= devices.DeviceSource.OFFSET_HZ

    class Rx(cls):
        def _make_source(self, a):
            return self._open_device(args, lambda _: Dongle(station(kind, rate, off), rate))

        def _make_audio_sink(self, rate, device):
            return Speaker()

    stats.clear()
    rx = Rx(freq=freq, agc=False, device_args=args)
    rx.set_output_gain(0.5, 0.5)
    rx.set_tone(0, 0)
    rx.set_mute(False)
    if eq and rx.has('echo'):
        rx.set_eq_mode(eq)
    rx.start()
    upd, n = 0.0, 0
    c0, w0 = time.process_time(), time.monotonic()
    while time.monotonic() - w0 < secs:
        t = time.thread_time()
        rx.update_blend()
        upd, n = upd + time.thread_time() - t, n + 1
        time.sleep(0.02)
    wall, cpu = time.monotonic() - w0, time.process_time() - c0
    tps = gr.high_res_timer_tps()
    work = sorted(((b.pc_work_time_total() / tps, p, b.name()) for p, b in gr_blocks(rx)), reverse=True)
    rx.stop()
    rx.wait()
    pct = lambda s: 100 * s / wall
    py = sum(s for s, _ in stats.values())
    print(f'\n{which} ({rx.samp_rate / 1e3:.0f} ksps{", echo canceller " + eq if eq and rx.has("echo") else ""}'
          f'{"" if device == "rtl" else f", from a {devices.NAMES[device]} at {rate / 1e6:g} Msps"}): '
          f'{pct(cpu):.0f}% of a core over {wall:.0f} s; the station heard at {rx.cnr_db:.1f} dB C/N')
    print(f'  Python blocks, {pct(py):.0f}% in all:')
    for name, (s, c) in sorted(stats.items(), key=lambda kv: -kv[1][0]):
        print(f'    {name:20s} {pct(s):5.1f}%   {c / wall:6.1f} calls/s   {1e3 * s / max(c, 1):5.2f} ms a call')
    print(f'  every block at work (GNU Radio\'s counters, the Python blocks included), '
          f'{pct(sum(w[0] for w in work)):.0f}% in all; the most:')
    for s, p, name in work[:12]:
        print(f'    {p[:24]:24s} {name[:28]:28s} {pct(s):5.1f}%')
    print(f'  the window\'s update (update_blend): {pct(upd):.1f}%, {1e3 * upd / max(n, 1):.2f} ms a call')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('receivers', nargs='*', default=['AM', 'HF', 'NFM', 'FM'],
                    help='AM, HF, NFM, FM (default: all four)')
    ap.add_argument('--secs', type=float, default=10.0)
    ap.add_argument('--device', choices=('rtl', 'hackrf', 'airspyhf'), default='rtl',
                    help='the samples through that device\'s front end, at its rate (default: an RTL-SDR)')
    ap.add_argument('--hackrf-rate', type=float, default=2e6, choices=(2e6, 4e6, 8e6))
    ap.add_argument('--eq', choices=('off', 'on', 'auto'), default=None,
                    help='FM: Settings > Echo canceller (default: as the receiver starts, AUTO)')
    a = ap.parse_args()
    time_python_blocks()
    print('GNU Radio', gr.version())
    for which in a.receivers:
        measure(which.upper(), a.secs, a.eq, a.device, a.hackrf_rate)
    return 0


if __name__ == '__main__':
    sys.exit(main())
