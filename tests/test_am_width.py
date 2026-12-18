#!/usr/bin/env python3
"""
test_am_width.py - does the AM filter go where the settings say?

    python3 tests/test_am_width.py

Settings > AM width offers 2.5, 5, 8 and 10.2 kHz with an AUTO switch; the Wide key is
12 kHz. With AUTO on, the filter narrows by itself as the carrier-to-noise (C/N) drops, never
wider than the chosen width; with AUTO off it stays at the chosen width. A notch takes out
the whistle of a station 10 kHz away, at its measured pitch, only when there is one (found by
its carrier, not by the station's own treble) and the filter is open past 9.5 kHz. AUTO also opens no wider than the station itself
sends, measured from its sidebands after tuning and snapped to the widths stations use. Where stations are 9 kHz
apart (set_channel_spacing) all of that moves with them: 9 kHz widest, the Wide key 11, the notch past 8.5 kHz. Runs the AM receiver against the GNU Radio stand-in on a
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
    check("10.2 kHz, strong station", settle(receiver(10200), 40), 10200, False)
    check("10.2 kHz, C/N 23.5 dB", settle(receiver(10200), 23.5), table(23.5), False)
    check("5 kHz, strong station", settle(receiver(5000), 40), 5000, False)
    check("2.5 kHz, strong station", settle(receiver(2500), 40), 2500, False)

    print("\nAUTO off: the filter stays at the chosen width")
    check("10.2 kHz, weak station (C/N 10.5 dB)", settle(receiver(10200, auto=False), 10.5), 10200, False)
    check("5 kHz, weak station", settle(receiver(5000, auto=False), 10.5), 5000, False)
    check("2.5 kHz, strong station", settle(receiver(2500, auto=False), 40), 2500, False)

    print("\nThe Wide key: 12 kHz, whatever else is set (no neighbour here: no notch)")
    tb = settle(receiver(5000, auto=False, wide=True), 10.5)
    check("Wide over 5 kHz fixed, weak station", tb, 12000, False, tol=0)
    tb.set_auto_ceiling(8000)
    tb.set_if_mode('auto')
    check("...width and AUTO changed while Wide is on", settle(tb, 10.5), 12000, False, tol=0)
    tb.set_if_mode('fixed')
    tb.set_wide(False)
    check("...Wide off: back to 8 kHz fixed", settle(tb, 10.5), 8000, False, tol=0)
    tb = settle(receiver(10200, wide=True), 40)
    tb.set_wide(False)
    check("Wide off with AUTO on, strong station: 10.2 kHz", settle(tb, 40), 10200, False)

    print("\nOlder settings files")
    tb = receiver(8000)
    tb.set_if_mode('wide')
    check("BANDWIDTH WIDE from an old settings file", settle(tb, 10.5), R.AM_WIDE_HZ, False, tol=0)
    tb.set_if_mode('narrow')
    check("BANDWIDTH NARROW from an old settings file", settle(tb, 40), R.AM_NARROW_HZ, False, tol=0)

    station_width()
    neighbours()
    quiet()
    restore()
    nine_khz()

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

def neighbours():
    """A station 10 kHz away, found by its carrier: a steady line standing 10 dB over the
    spectrum around it, seen at one pitch in 60% of the snapshots of 6 s (its whistle notched
    once seen in half of 2 s). The station's own treble
    there (broad, coming and going) is no neighbour, nor a note it plays near 10 kHz (its two
    sidebands rising and falling together), nor notes one after another; two real neighbours
    that are each other's mirror image still are. Its whistle notched at its own pitch, narrowly."""
    print("\nNeighbours 10 kHz away, and the notch")
    tb = receiver(10200)
    fr = tb._fr

    def psd(lines=(), treble=False):                 # noise 1 per bin, a carrier 1e6 at 0 Hz
        P = np.ones(tb.CH_N)
        P[np.argmin(np.abs(fr))] = 1e6
        if treble:                                   # the station's own program out to 10.2 kHz
            P[np.abs(fr) < 10200] += 30.0 * (1 + np.random.default_rng(1).random(int(np.sum(np.abs(fr) < 10200))))
        for f, lvl in lines:
            P[np.argmin(np.abs(fr - f))] += lvl
        return P
    t = [0.0]

    def feed(P, secs):
        for _ in range(int(secs / 0.085)):
            tb._neighbours(t[0], P, 1e6)
            t[0] += 0.085
    tb.bw = 10200.0
    feed(psd(treble=True), 3.0)
    is_("bright program out to 10.2 kHz: no neighbour, no notch",
        (tb.adj_sides, tb.notch_on, tb.adj_db), ({}, False, -60.0))
    feed(psd([(10012.0, 1e3)], treble=True), 0.4)
    is_("a carrier at +10012 Hz, for 0.4 s: not yet", tb.adj_sides, {})
    feed(psd([(10012.0, 1e3)], treble=True), 1.7)
    is_("...for 2 s: its whistle notched (the filter not narrowed yet)",
        (tb.adj_sides, tb.notch_on, len(tb.notch_hz), tb.notch_hz and abs(tb.notch_hz[0] - 10012) < 6),
        ({}, True, 1, True))
    feed(psd([(10012.0, 1e3)], treble=True), 2.0)
    side = tb.adj_sides.get(1)
    is_("...for 4 s: a neighbour, its whistle's pitch and level",
        (side is not None and abs(side[0] - 10012) < 6, side and round(side[1])), (True, -30))
    is_("...and still notched there", (tb.notch_on, len(tb.notch_hz), tb.notch_hz and abs(tb.notch_hz[0] - 10012) < 6),
        (True, 1, True))
    b, a = tb._notch_taps(tb.notch_hz)
    H = lambda f: abs(np.polyval(b[::-1], np.exp(-2j * np.pi * f / tb.audio_rate))
                      / np.polyval(a[::-1], np.exp(-2j * np.pi * f / tb.audio_rate)))
    w = tb.notch_hz[0]
    is_("the notch: deep at the whistle, -3 dB by 30 Hz either side, flat by 1 kHz",
        (bool(20 * np.log10(H(w)) < -40), bool(20 * np.log10(H(w + 30)) > -4.5),
         bool(abs(20 * np.log10(H(w - 1000))) < 0.2), bool(abs(20 * np.log10(H(1000))) < 0.01)),
        (True, True, True, True))
    feed(psd([(10012.0, 1e3), (-9985.0, 1e4)]), 4.0)
    is_("neighbours both sides: two notches", (sorted(tb.adj_sides), len(tb.notch_hz)), ([-1, 1], 2))
    tb.bw = 8000.0
    tb._update_notch()
    is_("the filter narrowed to 8 kHz: no notch needed", tb.notch_on, False)
    tb.bw = 10200.0
    feed(psd(treble=True), 6.0)
    is_("the neighbours gone: no notch", (tb.adj_sides, tb.notch_on), ({}, False))

    # the owner's C-QUAM station on 1650 kHz (December 2026): notes near 10 kHz in its own program
    # read as neighbours both sides and held the filter at 7 kHz
    rng = np.random.default_rng(5)

    def feed_fn(make, secs):
        for _ in range(int(secs / 0.085)):
            tb._neighbours(t[0], make(), 1e6)
            t[0] += 0.085
    swell = lambda: 10 ** (rng.uniform(-0.4, 0.4))                    # the note's level, coming and going
    note = lambda f, g: [(f, 2e3 * g), (-f, 2e3 * g * 0.2)]          # both sidebands, 7 dB apart (C-QUAM)
    feed_fn(lambda: psd(note(9949.0, swell()), treble=True), 6.0)
    is_("a note the station holds at 9.95 kHz (both sidebands, moving together): no neighbour",
        tb.adj_sides, {})
    feed(psd(treble=True), 6.0)
    seq = [9949.0, 9984.0, 9925.0, 10031.0, 9961.0, 9949.0, 9984.0, 9925.0, 10031.0, 9961.0, 9949.0, 9984.0]
    for f in seq:                                     # one side only, a new pitch every 0.5 s
        feed_fn(lambda f=f: psd([(-f, 2e3 * swell())], treble=True), 0.5)
    is_("notes one after another near 10 kHz, at different pitches: no neighbour", tb.adj_sides, {})
    feed(psd(treble=True), 6.0)
    feed(psd([(10000.0, 1e3), (-10000.0, 5e2)], treble=True), 4.0)
    is_("two stations on their exact frequencies, each the other's mirror image: both found",
        sorted(tb.adj_sides), [-1, 1])
    feed(psd(treble=True), 6.0)
    feed_fn(lambda: psd([(10000.0, 2e3 * swell()), (-10000.0, 3e3 * swell())], treble=True), 6.0)
    is_("...and fading each on its own, as at night: both found", sorted(tb.adj_sides), [-1, 1])

def quiet():
    """The audio comes down as the C/N falls toward nothing there: 15 dB down at 3 dB C/N or
    under (an empty frequency reads about -10), nothing from 12 dB up, halfway between."""
    print("\nQuiet on noise")
    got = []
    for cnr in (-9.0, 3.0, 7.5, 12.0, 40.0):
        tb = settle(receiver(10200), cnr)
        got.append(round(float(20 * np.log10(tb._quiet_k)), 1))
    is_("audio level (dB) at C/N -9, 3, 7.5, 12, 40 dB", got, [-15.0, -15.0, -7.5, 0.0, 0.0])

def restore():
    """The AM enhancer (once 'restore highs'): off unless chosen; only on a station that sends the
    full 10.2 kHz, measured, through the full filter: 10.2 to 12.5 kHz; faded in between 25 and 35
    dB C/N. With the Wide key on, on a station sending all of its 12 kHz: 12 to 15 kHz. And whether
    a station sends all 12 kHz, read from the spectrum (Wide key on, no neighbour)."""
    print("\nThe AM enhancer")
    got = []
    for chosen, width, cnr, settled, wide, mode, reach in (
            (False, 10200, 40, True, False, 'auto', False), (True, 10200, 40, True, False, 'auto', False),
            (True, 10200, 30, True, False, 'auto', False), (True, 10200, 20, True, False, 'auto', False),
            (True, 8000, 40, True, False, 'auto', False), (True, 5000, 40, True, False, 'auto', False),
            (True, 10200, 40, False, False, 'auto', False), (True, 10200, 40, True, True, 'auto', False),
            (True, 10200, 40, True, False, 'wide', False), (True, 8000, 40, True, False, 'wide', False),
            (True, 10200, 40, True, False, 'narrow', False), (True, 10200, 40, True, True, 'auto', True),
            (True, 10200, 30, True, True, 'auto', True), (True, 10200, 40, True, False, 'auto', True)):
        tb = receiver(10200)
        tb._measure_edge = lambda now, P: None
        tb._measure_reach = lambda now, P: None
        tb.station_hz, tb.station_set, tb.station_reach = float(width), settled, reach
        tb.set_restore_highs(chosen)
        tb.set_if_mode(mode)
        if wide:
            tb.set_wide(True)
        settle(tb, cnr)
        got.append((tb.restore_band if tb._restore_k > 0 else None, round(tb._restore_k, 2)))
    is_("off unless chosen", got[0], (None, 0.0))
    is_("10.2 kHz station, 40 dB C/N: 10.2-12.5 kHz, all the way", got[1], ((10200.0, 12500.0), 1.0))
    is_("...30 dB: half; 20 dB: off", (got[2][1], got[3][1]), (0.5, 0.0))
    is_("8 kHz and 5 kHz stations: off", (got[4][1], got[5][1]), (0.0, 0.0))
    is_("width not measured yet: off; Wide key, the station 10.2 kHz: off", (got[6][1], got[7][1]), (0.0, 0.0))
    is_("IF Wide: on a 10.2 kHz station only; IF Narrow: off", (got[8], got[9][1], got[10][1]),
        (((10200.0, 12500.0), 1.0), 0.0, 0.0))
    is_("Wide key, a station sending all 12 kHz: 12-15 kHz", got[11], ((12000.0, 15000.0), 1.0))
    is_("...30 dB: half; Wide key off: 10.2-12.5 kHz as ever", (got[12][1], got[13]), (0.5, ((10200.0, 12500.0), 1.0)))

    # whether a station sends all 12 kHz: its sidebands (both sides) out to 10.2 or to 12 kHz, in
    # noise, through the channel filter as the receiver sees it
    tb = receiver(10200)
    fr = tb._fr
    h2 = tb._dec2_h2(fr)

    def station(top, neighbour=False):
        P = np.ones(tb.CH_N) * 1.0
        P[np.abs(fr) < top] += 40.0
        if neighbour:
            P[np.abs(fr - 10000.0) < 6000] += 40.0
        return P * h2
    t = [0.0]

    def feed(make, secs, wide=True):
        tb.wide = wide
        for _ in range(int(secs / 0.085)):
            tb._measure_reach(t[0], make())
            t[0] += 0.085
    tb.station_hz, tb.station_set = 10200.0, True
    feed(lambda: station(10200.0), 4.0)
    is_("a 10.2 kHz station, Wide key on: not 12 kHz", tb.station_reach, False)
    feed(lambda: station(12000.0), 4.0)
    is_("a station out to 12 kHz, Wide key on: 12 kHz", tb.station_reach, True)
    tb._edge_reset()
    tb.station_hz, tb.station_set = 10200.0, True
    feed(lambda: station(12000.0), 4.0, wide=False)
    is_("...with the Wide key off: not read", tb.station_reach, False)
    tb.adj_sides = {1: (10000.0, -30.0)}
    feed(lambda: station(10200.0, neighbour=True), 4.0)
    is_("a neighbour 10 kHz away (its sidebands there): not read", tb.station_reach, False)

def nine_khz():
    """Stations 9 kHz apart (set_channel_spacing(9000): medium wave outside the Americas, long wave):
    the widest regular width is 9 kHz, the Wide key 11; neighbours are found 9 kHz away and their
    whistles notched once the filter opens past 8.5 kHz; a strong one narrows the filter a kHz
    further than at 10 kHz; the width reading allows 4.5 kHz and stops at 9; no restore highs.
    Back to 10 kHz, everything as it was."""
    print("\nStations 9 kHz apart")

    def rx9(width, auto=True, wide=False):
        tb = receiver(10200, auto=auto)
        tb.set_channel_spacing(9000)
        tb.set_auto_ceiling(width)
        tb.set_wide(wide)
        return tb
    t9 = lambda tb, cnr: float(np.interp(cnr, [a for a, b in tb.bw_table], [b for a, b in tb.bw_table]))
    check("9 kHz chosen, strong station", settle(rx9(9000), 40), 9000, False)
    check("10.2 kHz asked for: no wider than 9", settle(rx9(10200), 40), 9000, False)
    tb = rx9(9000)
    check("9 kHz, C/N 23.5 dB: the table, 9 kHz on top", settle(tb, 23.5), t9(tb, 23.5), False)
    check("7 kHz chosen, strong station", settle(rx9(7000), 40), 7000, False)
    check("4.5 kHz fixed, weak station", settle(rx9(4500, auto=False), 10.5), 4500, False)
    check("the Wide key: 11 kHz", settle(rx9(4500, auto=False, wide=True), 10.5), 11000, False, tol=0)
    tb = rx9(9000)
    tb.adj_db, tb.adj_sides = -25.0, {1: (9000.0, -25.0)}
    tb._neighbours = lambda now, P, own: None          # a neighbour at -25 dB, held there
    check("a neighbour 9 kHz away at -25 dB: 4 kHz (5 at 10 kHz)", settle(tb, 40), 4000, False)

    tb = rx9(9000)
    fr = tb._fr
    t = [0.0]

    def line_psd(lines):
        P = np.ones(tb.CH_N)
        P[np.argmin(np.abs(fr))] = 1e6
        for f, lvl in lines:
            P[np.argmin(np.abs(fr - f))] += lvl
        return P

    def feed(P, secs):
        for _ in range(int(secs / 0.085)):
            tb._neighbours(t[0], P, 1e6)
            t[0] += 0.085
    tb.bw = 9000.0
    feed(line_psd([(9012.0, 1e3)]), 4.0)
    side = tb.adj_sides.get(1)
    is_("a carrier at +9012 Hz: found, and notched there",
        (side is not None and abs(side[0] - 9012) < 6, tb.notch_on, tb.notch_hz and abs(tb.notch_hz[0] - 9012) < 6),
        (True, True, True))
    tb.bw = 8000.0
    tb._update_notch()
    is_("the filter at 8 kHz: under 8.5, no notch", tb.notch_on, False)
    tb.bw = 9000.0
    feed(line_psd([(10012.0, 1e3)]), 6.0)
    is_("a carrier 10 kHz away isn't a 9 kHz neighbour", tb.adj_sides, {})

    def psd(top, extra=()):
        P = np.ones(tb.CH_N)
        P[(np.abs(fr) >= 50) & (np.abs(fr) < top)] = 100.0
        for lo, hi in extra:
            P[(fr >= lo) & (fr < hi)] = 100.0
        return P
    P = psd(6000)
    for f in (-9e3, 9e3):
        P[np.argmin(np.abs(fr - f))] = 1e6
    is_("6 kHz station, carriers 9 kHz either side", tb._station_edge(P, 1.0), 6000.0)
    is_("a 9 kHz station", tb._station_edge(psd(9000), 1.0), 9000.0)
    is_("noise beside the station read at 10-11 kHz", tb.edge_beyond_hz, (10000.0, 11000.0))
    snaps = {e: tb._snap(e) for e in (4500, 4625, 5125, 7375, 8625, 8875, 9500, 3000)}
    is_("snapped: 4.5 kHz allowed, 9 on top", snaps, {4500: 4500, 4625: 4500, 5125: 5000, 7375: 7500,
                                                     8625: 8500, 8875: 9000, 9500: 9000, 3000: 3000})
    tb = rx9(9000)
    tb._measure_edge = lambda now, P: None
    tb.station_hz, tb.station_set = 9000.0, True
    tb.set_restore_highs(True)
    settle(tb, 40)
    is_("restore highs: not at 9 kHz spacing", round(tb._restore_k, 2), 0.0)
    tb.set_channel_spacing(10000)
    is_("back to 10 kHz: as it was", (tb.wide_hz, tb.xwide_hz, tb.notch_from_hz, tb.edge_beyond_hz, tb.adj_table,
                                      tb.bw_table == R.BW_TABLE),
        (R.AM_WIDE_HZ, R.AM_XWIDE_HZ, R.NOTCH_FROM_HZ, R.EDGE_BEYOND_HZ, R.ADJ_TABLE, True))


if __name__ == '__main__':
    sys.exit(main())
