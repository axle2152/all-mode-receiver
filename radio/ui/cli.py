"""
radio/ui/cli.py - the launcher's options and its --help, with nothing heavy imported, so
--help answers at once (and without GNU Radio).
"""
import argparse


HELP_EPILOG = """\
examples:
  ./quartz_tuner_ui.py                          start where you left off
  ./quartz_tuner_ui.py --freq 90.5e6            FM, 90.5 MHz
  ./quartz_tuner_ui.py --freq 1650e3            AM, 1650 kHz
  ./quartz_tuner_ui.py --no-agc --gain 7.7 --log drive.csv
  (on Windows: python quartz_tuner_ui.py ...)

The keys and what they do are in the header of quartz_tuner_ui.py; most settings
are in the window's Settings (they're saved beside quartz_tuner_ui.py).

bench tools (each has its own --help):
  rx_check.py        runs a receiver without the window and reports, stage by stage,
                     whether samples flow, with a verdict; the first thing to try when
                     a receiver won't play (--band am|fm, --freq, --am-source)
  blanker_check.py   records a few seconds of AM or shortwave from the dongle
                     (--freq, --secs; a .cs8 IQ file at 960 ksps and its .json) and
                     reports the stations, the noise pulses and what each blanker
                     setting leaves; --replay FILE plays a recording back here.
                     (The window's Rec key records IQ on any band, Play plays it.)
  addons/crosby/crosby_check.py, addons/btsc/btsc_check.py
                     whether an FM add-on hears its stereo; --record SECS saves raw
                     IQ, --replay plays it back through the real receiver

tests (in tests/; the list to run before a commit is in CLAUDE.md):
  python3 tests/test_watchdog.py   and the other tests that need neither GNU Radio
                                   nor a dongle (loudness, am_width, addons, display,
                                   bandplan, agc, blanker)
  python3 tests/test_window.py     the window (needs a screen)
  python3 tests/test_gnuradio.py   real GNU Radio receivers on a pretend dongle; also
                                   test_nfm.py, test_hf.py, test_blanker_rx.py,
                                   test_am_sync.py, test_recorder.py
"""


def build_parser():
    ap = argparse.ArgumentParser(
        prog='quartz_tuner_ui.py',
        description='The all-mode receiver: a hi-fi tuner face and a monitor unit for an RTL-SDR '
                    'dongle (AM, FM, shortwave, SSB, CW, sync AM, narrowband FM).',
        epilog=HELP_EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--freq', type=float, default=None,
                    help='frequency in Hz, e.g. 90.5e6 or 1650e3 (default: the last station played)')
    ap.add_argument('--scale', type=float, default=None,
                    help='panel size, 1.0 = 1480 px wide (default: Settings > Panel > Size, which fits the screen)')
    ap.add_argument('--gain', type=float, default=None, help='tuner gain in dB: fixed, or where the AGC starts')
    ap.add_argument('--no-agc', action='store_true', help='start with the tuner gain fixed (see --gain)')
    ap.add_argument('--lmr-gain', type=float, default=1.0,
                    help='FM stereo: gain on the L-R (difference) signal, 1.0 = as received')
    ap.add_argument('--log', default=None, metavar='FILE', help='append receiver measurements to a CSV file')
    ap.add_argument('--record-iq', default=None, metavar='FILE',
                    help='FM: record the raw IQ from the start, int8 at 960 ksps (the Rec key records on any band)')
    ap.add_argument('--device', default=None, choices=('rtl', 'hackrf', 'airspyhf'),
                    help='the radio the samples come from: an RTL-SDR, a HackRF One or an Airspy HF+ '
                         '(default: Settings > Device)')
    ap.add_argument('--am-source', default='direct_q', choices=('direct_q', 'native', 'upconverter'),
                    help='how the dongle reaches AM and shortwave: direct_q = Q-branch direct sampling '
                         '(most RTL-SDRs), native = a V4 tuning HF itself, upconverter (default: direct_q)')
    ap.add_argument('--upconverter-hz', type=float, default=125e6,
                    help="the upconverter's offset in Hz (default: 125e6, a Ham It Up)")
    ap.add_argument('--audio-device', default='',
                    help='sound output for GNU Radio, e.g. pulse or plughw:0,0 on Linux (default: system default)')
    return ap
