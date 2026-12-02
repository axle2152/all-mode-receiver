#!/usr/bin/env python3
"""
test_am_width.py - does the AM filter go where the settings say?

    python3 tests/test_am_width.py

Settings > AM width offers 2.5, 5, 8 and 10.2 kHz with an AUTO switch; the Wide key is
12 kHz. With AUTO on, the filter narrows by itself as the carrier-to-noise (C/N) drops, never
wider than the chosen width; with AUTO off it stays at the chosen width. The 10 kHz notch is
in whenever the filter is open past 9.5 kHz. AUTO also opens no wider than the station itself
sends, measured from its sidebands after tuning and snapped to the widths stations use. Runs the AM receiver against the GNU Radio stand-in on a
pretend clock, with the C/N set by the test (and, for the station's width, the spectrum).
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, 'standin'), os.path.dirname(HERE)]

from gnuradio._sim import SIM, FakeTime          # noqa: E402  (the stand-in, not GNU Radio)
import radio.am                                  # noqa: E402
import radio.receiver                            # noqa: E402

radio.am.time = radio.receiver.time = FakeTime()
R = radio.am.AMReceiver
failed = 0


def receiver(width, auto=True, wide=False):
    """An AM receiver set up the way the tuner does it."""
    SIM.reset()
    SIM.fake_clock = True
    SIM.vary = True
    tb = R(freq=1080e3)
    tb.set_auto_ceiling(width)
    tb.set_if_mode('auto' if auto else 'fixed')
    tb.set_wide(wide)
    tb.start()
    return tb


def settle(tb, cnr, secs=10.0):
    """Run the receiver's control loop with the C/N held at cnr (dB in 10 kHz)."""
    t_end = SIM.t + secs
    while SIM.t < t_end:
        tb._cnr_slow = cnr
        tb.update_blend()
        SIM.t += 0.02
    return tb


def check(name, tb, want_hz, want_notch, tol=R.BW_STEP):
    global failed
    ok = abs(tb.bw - want_hz) <= tol and tb.notch_on == want_notch
    failed += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {name:52s} {tb.bw / 1e3:5.2f} kHz, notch {'in ' if tb.notch_on else 'out'}"
          + ('' if ok else f"   (wanted {want_hz / 1e3:.2f} kHz, notch {'in' if want_notch else 'out'})"))


def table(cnr):
    return float(np.interp(cnr, [a for a, b in R.BW_TABLE], [b for a, b in R.BW_TABLE]))


def main():
    print("AUTO on: the chosen width is the ceiling")
    check("8 kHz, strong station (C/N 40 dB)", settle(receiver(8000), 40), 8000, False)
    check("8 kHz, weak station (C/N 15.5 dB)", settle(receiver(8000), 15.5), table(15.5), False)
    check("10.2 kHz, strong station", settle(receiver(10200), 40), 10200, True)
    check("10.2 kHz, C/N 23.5 dB", settle(receiver(10200), 23.5), table(23.5), False)
    check("5 kHz, strong station", settle(receiver(5000), 40), 5000, False)
    check("2.5 kHz, strong station", settle(receiver(2500), 40), 2500, False)

    print("\nAUTO off: the filter stays at the chosen width")
    check("10.2 kHz, weak station (C/N 10.5 dB)", settle(receiver(10200, auto=False), 10.5), 10200, True)
    check("5 kHz, weak station", settle(receiver(5000, auto=False), 10.5), 5000, False)
    check("2.5 kHz, strong station", settle(receiver(2500, auto=False), 40), 2500, False)

    print("\nThe Wide key: 12 kHz with the notch, whatever else is set")
    tb = settle(receiver(5000, auto=False, wide=True), 10.5)
    check("Wide over 5 kHz fixed, weak station", tb, 12000, True, tol=0)
    tb.set_auto_ceiling(8000)
    tb.set_if_mode('auto')
    check("...width and AUTO changed while Wide is on", settle(tb, 10.5), 12000, True, tol=0)
    tb.set_if_mode('fixed')
    tb.set_wide(False)
    check("...Wide off: back to 8 kHz fixed", settle(tb, 10.5), 8000, False, tol=0)
    tb = settle(receiver(10200, wide=True), 40)
    tb.set_wide(False)
    check("Wide off with AUTO on, strong station: 10.2 kHz", settle(tb, 40), 10200, True)

    print("\nOlder settings files")
    tb = receiver(8000)
    tb.set_if_mode('wide')
    check("BANDWIDTH WIDE from an old settings file", settle(tb, 10.5), R.AM_WIDE_HZ, True, tol=0)
    tb.set_if_mode('narrow')
    check("BANDWIDTH NARROW from an old settings file", settle(tb, 40), R.AM_NARROW_HZ, False, tol=0)

    station_width()

    print('\nAll passed.' if not failed else f'\n{failed} failed.')
    return 1 if failed else 0


def is_(name, got, want):
    global failed
    ok = got == want
    failed += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {name:52s} {got}" + ('' if ok else f"   (wanted {want})"))


def station_width():
    """How wide the station sends, from the channel spectrum: where its sidebands meet the noise,
    the weaker side at each frequency, the median of each 125 Hz step, contiguous from the
    carrier; the widest in the first 3 s, snapped to the widths stations use, then held (it only
    widens); and AUTO no wider than it."""
    print("\nThe station's own width")
    tb = receiver(10200)
    fr = tb._fr

    def psd(top, dips=(), extra=()):                 # noise 1 per bin, sidebands 100 out to top
        P = np.ones(tb.CH_N)
        P[(np.abs(fr) >= 50) & (np.abs(fr) < top)] = 100.0
        for lo, hi in dips:
            P[(np.abs(fr) >= lo) & (np.abs(fr) < hi)] = 1.0
        for lo, hi in extra:
            P[(fr >= lo) & (fr < hi)] = 100.0
        return P
    P = psd(6000, extra=[(6000, 10000)])
    for f in (-10e3, 10e3):
        P[np.argmin(np.abs(fr - f))] = 1e6
    is_("6 kHz station, splatter above it, carriers both sides", tb._station_edge(P, 1.0), 6000.0)
    is_("4.5 kHz station", tb._station_edge(psd(4500), 1.0), 4500.0)
    is_("10.2 kHz station", tb._station_edge(psd(10200), 1.0), 10250.0)
    is_("8 kHz, a 500 Hz gap at 3 kHz doesn't end it", tb._station_edge(psd(8000, dips=[(3000, 3500)]), 1.0), 8000.0)
    is_("8 kHz, a 750 Hz gap at 3 kHz does", tb._station_edge(psd(8000, dips=[(3000, 3750)]), 1.0), 3000.0)
    is_("noise only", tb._station_edge(np.ones(tb.CH_N), 1.0), 0.0)
    is_("a static crash: no reading", tb._station_edge(np.full(tb.CH_N, 1000.0), 1.0), None)
    is_("noise near the station 6 dB over the band's: still read", tb._station_edge(psd(7500) * 4.0, 1.0), 7500.0)
    is_("...and 8 dB over (it used to give no reading)", tb._station_edge(psd(7500) * 6.3, 1.0), 7500.0)
    P = psd(6000, extra=[(6000, 14000), (-14000, -6000)])
    is_("neighbours' splatter both sides: no reading", tb._station_edge(P, 1.0), None)
    snaps = {e: tb._snap(e) for e in (4500, 4625, 5125, 5875, 6125, 7375, 7625, 8125, 9875, 10250, 3000, 2600)}
    is_("snapped (Hz)", snaps, {4500: 5000, 4625: 5000, 5125: 5000, 5875: 6000, 6125: 6000, 7375: 7500,
                                7625: 7500, 8125: 8000, 9875: 10200, 10250: 10200, 3000: 3000, 2600: 2500})

    tb._n0_hz = 1.0 / tb.ch_rate                     # noise 1 per bin
    t, seen = 0.0, []
    for top in [3000] * 5 + [7500] * 10 + [5000] * 30:   # settling: the widest in the first 3 s
        tb._measure_edge(t, psd(top))
        seen.append((round(t, 1), tb.occupied_khz, tb.station_set))
        t += 0.1
    is_("while settling it follows the widest (kHz)", (seen[0][1], seen[6][1]), (3.0, 7.5))
    is_("set after 3 s, at 7.5 kHz", (seen[29][1:], seen[31][1:]), ((7.5, False), (7.5, True)))
    is_("then narrower program doesn't narrow it", seen[-1][1], 7.5)
    for _ in range(5):                               # wider program, five readings: no
        tb._measure_edge(t, psd(9000))
        t += 0.1
    is_("5 readings wider: still 7.5 kHz", tb.occupied_khz, 7.5)
    tb._measure_edge(t, np.full(tb.CH_N, 1000.0))     # a crash, even then: not a reading
    is_("a crash: still 7.5 kHz", tb.occupied_khz, 7.5)
    tb._measure_edge(t + 0.1, psd(9000))
    is_("the 6th within 3 s: 9 kHz", tb.occupied_khz, 9.0)
    t += 10.0
    for _ in range(5):                               # five wider readings, then
        tb._measure_edge(t, psd(10200))
        t += 1.0                                     # spread past 3 s: no
    is_("wider readings spread over 5 s: still 9 kHz", tb.occupied_khz, 9.0)
    tb.set_freq(1090e3)
    is_("a new station: measured afresh", (tb.occupied_khz, tb.station_set), (None, False))

    for ceiling, cnr, want in ((10200, 40, 6000), (5000, 40, 5000), (10200, 15.5, table(15.5))):
        tb = receiver(ceiling)
        tb._measure_edge = lambda now, P: None       # a 6 kHz station, as if measured
        tb.station_hz, tb.station_set = 6000.0, True
        check(f"6 kHz station, {ceiling / 1e3:g} kHz chosen, C/N {cnr:g} dB", settle(tb, cnr), want, False)

if __name__ == '__main__':
    sys.exit(main())
