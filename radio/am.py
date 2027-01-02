"""
radio/am.py - AM broadcast band (530-1710 kHz) with C-QUAM AM stereo
====================================================================
Stations 10 kHz apart (the Americas) or 9 kHz (elsewhere, and long wave everywhere):
set_channel_spacing moves everything that depends on it (the neighbours searched for, the
whistle notch, the widths, the width reading, PEAK MOD's path). Below, the 10 kHz figures.
The AM half of the head unit. It presents the same interface as
FMStereoReceiver, so the GUI can drive either one.

Signal chain (960 ksps from the RTL -> 48 kHz complex channel)
  source        Q-branch direct sampling (RTL-SDR Blog V3 and similar),
                native HF tuning (RTL-SDR Blog V4) or an external upconverter
  noise blanker on the full 960 ksps, ahead of every filter (radio/blanker.py): short
                pulses found against a prediction of the band and patched by carrying
                the prediction across them; off, LOW, MED or HIGH
  channel       two-stage decimating filter, station 20 kHz below the LO so
                nothing sits on DC
  impulse       spikes over +300% of the carrier patched before the IF filter can
  blanker       stretch them or the carrier lock see them (radio/blanker.py)
  carrier       coarse frequency correction from the channel spectrum, then a
                slow PLL (about 4 Hz, well below the 25 Hz stereo pilot)
  IF filter     the chosen width (2.5, 5, 8 or 10.2 kHz audio), narrowing by
                itself as the carrier-to-noise drops or when the stations 10 kHz
                either side get strong (auto), or held there (fixed); the Wide
                key opens it to 12 kHz. Open past 9.5 kHz, a notch takes out the
                10 kHz whistle of the neighbouring carriers.
  L+R           envelope detection (what every AM radio does, so it is
                exactly mono-compatible with C-QUAM)
  L-R           C-QUAM: the transmitter sends envelope 1+L+R and phase
                atan((L-R)/(1+L+R)), so L-R = envelope x tan(phase)
  stereo        only while the 25 Hz pilot in L-R is present, blended in
                with the carrier-to-noise; L-R muted for a moment around a carrier
                glitch (the impulse blanker's other half)
  low end       a 30 Hz high-pass and notches at the stereo pilots (25 and 15 Hz), the
                same on L+R and L-R so the stereo separation holds: flat to 40 Hz, as
                FM is (stations send bass to 40 Hz)
  hum filter    narrow notches at the mains hum's lines (120, 240 Hz ...), found in L+R
                (radio/hum.py), the same on L+R and L-R
  noise         the hiss inside the station's width, bin by bin (radio/nr.py), told the noise
  reduction     from the C/N reading and the filters; L+R, and L-R while stereo plays
  squelch       for the air band and CB: shut until a carrier is heard (radio/squelch.py),
                off on broadcast
  audio         low-pass at the IF bandwidth, then the same bass / treble,
                make-up gain, volume / balance and mute as the FM side

Quality figure: carrier-to-noise in 10 kHz (C/N), measured every 20 ms from the
coherent carrier against the noise floor of the whole 960 kHz. The floor is a low
percentile of the wideband spectrum's bins (so the band's stations don't lift it),
scaled to the mean that percentile implies for noise.
"""

import math
import threading
import time

import numpy as np
from gnuradio import gr, blocks, filter, analog
from gnuradio.filter import firdes

from . import meters as rx_meters
from .blanker import BlankerBlock, GlitchGateBlock, GlitchGateCore, describe
from .sync import SyncLevelBlock
from .nr import NoiseReducerBlock
from .hum import HumFinderBlock, HumFinderCore, notch_taps
from .squelch import CarrierSquelchBlock, CarrierSquelchCore
from . import devices
from .receiver import ChannelReceiver

W = filter.window.WIN_HAMMING


class AMReceiver(ChannelReceiver):
    BAND = 'AM'
    FEATURES = frozenset({'mono', 'am_width', 'am_stereo', 'nrsc', 'blankers', 'am_sync', 'am_restore',
                          'am_nr', 'am_hum', 'am_spacing', 'am_squelch'})
    LAG_TAP, SNAP_DETAIL = 'notch_l', 'snap_pll'   # ChannelReceiver: the meters' tap; 'pre'/'post': after the carrier lock

    # ---- source ----
    AM_SOURCE        = 'direct_q'   # 'direct_q' | 'native' | 'upconverter'
    UPCONVERTER_HZ   = 125e6        # Ham It Up and similar
    LO_OFFSET        = 20e3         # tune this far above the station (keeps it off DC)
    SAMP_RATE        = 960_000      # 48 kHz x 20. At 2.4 Msps the RTL can silently drop samples
                                    # (seen on the bench), which costs clicks and carrier lock
    DECIM1, DECIM2   = 10, 2        # 960 k -> 96 k -> 48 k
    CH_RATE          = 48_000

    # ---- bandwidth (one-sided audio bandwidth, Hz) ----
    AM_WIDE_HZ       = 10200.0      # NRSC-1: the full audio bandwidth a US station may send
    AM_WIDTHS        = (2500.0, 5000.0, 8000.0, 10200.0)   # the widths the tuner offers
    AM_NARROW_HZ     = 4000.0       # set_if_mode('narrow'), from older settings
    AM_XWIDE_HZ      = 12000.0      # the Wide key: generous; no US station should send more
    # Stations 9 kHz apart (set_channel_spacing): everything tied to the spacing moves with it. The
    # widest regular width is the spacing itself (past it, the neighbour's carrier and sidebands);
    # the Wide key, the notch, the width reading's noise reference and the neighbour table keep
    # their distances to the neighbour; the narrowest broadcast width, half the spacing (4.5 kHz:
    # Region 1's classic audio width). Restore highs is for full-width 10.2 kHz stations only
    SPACING_HZ       = 10000.0
    # neighbours: a station 10 kHz away shows as its carrier, a steady line within ADJ_SEARCH_HZ of
    # +/-10 kHz standing ADJ_LINE_DB over the spectrum ADJ_AROUND_HZ around it. Program energy there
    # (cymbals, brass, bells on a 10.2 kHz station) is broad and comes and goes, so it doesn't count:
    # the first reading (the loudest bin within 300 Hz) took bright music for a neighbour and narrowed
    # the filter. In simulation on processed program at 51 dB C/N: no neighbour, never seen; a
    # carrier 17 Hz off at -30 dB, always, its pitch to 0.2 Hz
    ADJ_SEARCH_HZ    = 60.0         # transmitters hold 20 Hz, and the coarse correction puts ours on 0
    ADJ_AROUND_HZ    = (60.0, 400.0)
    ADJ_LINE_DB      = 10.0
    ADJ_WIN_S        = 6.0          # a neighbour counts once seen in ADJ_ON of the snapshots of the
    ADJ_ON, ADJ_OFF  = 0.6, 0.2     # last ADJ_WIN_S, and stops counting when that falls under ADJ_OFF,
    ADJ_SAME_HZ      = 4.0          # always at one pitch: a carrier doesn't move (a real one 40 dB down
                                    # read within 1.6 to 1.9 Hz, std); notes a few Hz apart added up to a
                                    # neighbour, and so did a synth's glide sweeping through 10 kHz.
                                    # A carrier stays for hours; a note near 10 kHz, at one pitch, for a
                                    # second or three: over 6 s, the owner's three recordings of a C-QUAM
                                    # station (bells, brass, a synth) never read as a neighbour, where
                                    # 2 s, half the time, did up to half the time
    WHISTLE_WIN_S    = 2.0          # its whistle notched sooner: seen at one pitch in ADJ_WHISTLE_ON of
    ADJ_WHISTLE_ON   = 0.5          # the snapshots of the last 2 s (a 60 Hz notch on a note of the
                                    # station's own for a moment does no harm; a narrowed filter would)
    # ...and not the station's own sideband. A note the station plays near 10 kHz is a line at both
    # +f and -f: two sidebands of the one note, as uneven as C-QUAM makes them for where the note
    # sits between left and right, but rising and falling together, the gap between them steady to a
    # tenth of a dB as the note swells and dies. A carrier 10 kHz away has no such twin; two real
    # neighbours on their exact frequencies are each other's mirror image, but each comes and goes on
    # its own (or both hold steady, which proves nothing). So each run of sightings at one pitch (a
    # note, or a carrier) is evidence: ADJ_RUN_N or more, the line moving over ADJ_MOVE_DB and the
    # gap to its twin holding within ADJ_WITH_DB (spread), the station's own; the gap wandering, or
    # no twin, a carrier; holding steady, nothing. The hops between notes and each note's attack
    # say nothing either way. Owner's C-QUAM station on 1650 kHz, December 2026: notes near 10 kHz
    # read as neighbours at -30 to -37 dB, both sides, and held the filter at 7 kHz 65% of the time
    # (bells and brass); then a synth (Wonderful Christmastime), whose notes a few Hz apart, each
    # with its own gap to its twin, spoilt a correlation taken across them all, and whose glides
    # and attacks spoilt one judged step by step
    ADJ_TWIN_DB      = 12.0         # a twin: the mirror image about our carrier within this
    ADJ_RUN_N        = 4            # a run: this many sightings in a row at one pitch (ADJ_SAME_HZ)
    ADJ_MOVE_DB      = 2.0          # ...the line moving this far over it (top to bottom)
    ADJ_WITH_DB      = 0.5          # ...and the gap to its twin holding within this (spread)
    NOTCH_R          = 0.996        # each neighbour's whistle notched at its own measured pitch, about
                                    # 60 Hz wide (-3 dB) at 48 kHz (a fixed 10 kHz notch had to be 150 Hz
                                    # wide and still took a whistle 20 Hz off only 12 dB down); a
                                    # two-pole notch costs the same at any width
    NOTCH_FROM_HZ    = 9500.0       # ...only while the filter is open far enough to pass the whistle
    NOTCH_MOVE_HZ    = 2.0          # re-tuned when the whistle moves this far
    AM_MIN_HZ        = 2500.0
    # carrier-to-noise (dB in 10 kHz) -> bandwidth, interpolated. Every C/N threshold here was
    # 4.5 dB higher until the noise floor was corrected (NOISE_PCT below): same behaviour, the
    # reading is just true now
    BW_TABLE         = [(10.5, 2500), (13.5, 3500), (16.5, 4500), (19.5, 6000), (22.5, 8000),
                        (25.5, 10200)]
    # a carrier 10 kHz away this strong (dB re ours) limits the bandwidth to...
    ADJ_TABLE        = [(-35, 7000), (-25, 5000), (-15, 4000), (-8, 3000)]
    # the station's own width: where its sidebands meet the noise in the channel spectrum, both
    # sides folded (the weaker at each frequency), the median of each 125 Hz step, contiguous
    # from the carrier; taken as the widest seen in the first EDGE_SETTLE_S after tuning,
    # snapped to the widths stations use and then held: auto opens no wider (the C/N and
    # neighbour tables still narrow it). Exact from about 25 dB C/N on a station with a steep
    # audio filter, as today's processors have; a gentle one reads a step wider on a strong
    # signal, keeping its roll-off
    EDGE_STEP_HZ     = 125.0
    EDGE_GAP_STEPS   = 6            # this many steps (750 Hz) under the noise ends the station
    EDGE_OVER        = 2.0          # a step counts when its median is twice the noise (3 dB)
    EDGE_SETTLE_S    = 3.0          # after the first reading, then the width is set
    EDGE_WIDEN_N     = 6            # once set it only widens: this many readings a step wider
    EDGE_WIDEN_WIN_S = 3.0          # ...within this long (treble comes and goes)
    EDGE_BEYOND_HZ   = (11000.0, 12000.0)   # past any station: the noise beside it (the weaker
                                    # side), the reference the steps are read against
    EDGE_LOCAL_MAX   = 10.0         # ...as long as it's within 10 dB of the band's floor; above that
                                    # it's a static crash or neighbours on both sides: no reading
    SNAP_HZ          = 500.0        # station widths: 5, 5.5, 6 ... 10 kHz, then 10.2
    SNAP_FROM_HZ     = 5000.0       # a broadcast station (measuring BROADCAST_HZ or more) no
    SNAP_BROADCAST_HZ = 4000.0      # narrower; airband and CB go on down to AM_MIN_HZ
    # ---- synchronous detection (radio/sync.py): the mush zone, selective fading ----
    # the carrier-locked signal's in-phase part instead of the envelope, over the carrier's recent
    # peak, so a carrier that fades on its own can't fold the troughs back and a fade lowers the
    # audio rather than raising it. AUTO: the envelope while the carrier is steady (C-QUAM stereo
    # is built for it, and a synchronous detector hears data on the carrier's phase as a faint
    # tone), synchronous from a fade until SYNC_HOLD_S after the last one; the envelope whenever
    # there's an AM stereo pilot (its L+R is the envelope, not the in-phase part)
    SYNC_CAR_HZ      = 4.0          # the carrier alone (two poles): its phase and level
    SYNC_RELEASE_S   = 2.0          # the held level falls this slowly after the carrier
    SYNC_FADE_DB     = 3.0          # AUTO: the carrier (through that filter) swinging this much
    SYNC_WIN_S       = 2.0          # within SYNC_WIN_S is fading (a steady station's: a fraction
                                    # of a dB, noise pulses or not)
    SYNC_HOLD_S      = 10.0         # ...synchronous until this long after the last fade
    SYNC_MIN_CNR_DB  = 10.0         # ...and only with a carrier: the C/N held over its recent best,
    SYNC_CNR_FALL    = 2.0          # falling this many dB a second (an empty frequency's noise swings
                                    # too, and taking it for fading put it through the sync path)
    SYNC_SLEW        = 5.0          # the crossfade between the two, per second (200 ms)
    BW_SLEW_IN       = 2000.0       # Hz per second, narrowing
    BW_SLEW_OUT      = 4000.0       # Hz per second, widening
    BW_STEP          = 200.0        # redesign the filters when it has moved this far

    # ---- stereo ----
    PILOT_HZ         = 25.0
    KAHN_HILBERT_N   = 1025         # Kahn ISB: the Hilbert transformer for L-R (21 ms at 48 kHz)
    PILOT_MIN        = 0.015        # pilot amplitude (fraction of carrier) to count
    PILOT_RATIO_DB   = 10.0         # pilot above its neighbourhood to count
    PILOT_TOL_HZ     = 0.5          # a pilot is a steady tone at exactly 25 (or 15) Hz: the
                                    # strongest line within 2.5 Hz must sit this close to it,
    PILOT_LINE_DB    = 10.0         # and stand this far over the spectrum 3 to 4.5 Hz either side.
                                    # So neither a strong tone 1.5 Hz away nor broad energy around
                                    # 25 Hz (data, flutter) passes for one
    STEREO_MONO_DB   = 10.5         # C/N at or below: mono even with a pilot
    STEREO_FULL_DB   = 15.5         # C/N at or above: full stereo

    # ---- blankers (radio/blanker.py) ----
    # noise blanker, on the dongle's 960 ksps: a pulse is a few samples there. It predicts the
    # band (NB_ORDER samples back) and looks for pulses in what the prediction misses, so the
    # strong stations sharing the dongle's bandwidth don't hide them; LOW, MED and HIGH are how
    # far over the median miss a pulse must stand (18, 15, 12 dB)
    NB_K             = {'low': 8.0, 'med': 5.6, 'high': 4.0}
    NB_PRE, NB_POST, NB_MAX = 2, 4, 48      # samples: 2 and 4 us either side, pulses to 50 us
    NB_ORDER         = 24
    # impulse blanker, on the 48 kHz channel ahead of the carrier lock: the envelope over +300%
    # of the carrier (the median envelope); a spike rings there for a few hundred microseconds
    IB_K             = 4.0
    IB_PRE, IB_POST, IB_MAX = 4, 8, 96      # 83 and 167 us either side, crashes to 2 ms
    IB_ORDER         = 16                   # its patch carries the stations 10 kHz away through too

    # ---- level / UI ----
    AM_AUDIO_GAIN    = 1.4          # 100% modulation -> about the FM side's level
    SEEK_DB          = 17.5         # seek stops on a carrier this far above the noise
    # Noise floor: this percentile of the wideband spectrum's bins. For noise alone a bin's power
    # is exponentially distributed, so the percentile sits at -ln(1 - p) of the mean (0.357 for
    # 30%); dividing by that gives the floor itself. Without it C/N read 4.5 dB high.
    NOISE_PCT        = 30.0
    TUNE_SETTLE_S    = 0.25
    # A gentle start: the carrier estimate the audio is divided by (envelope / carrier) would
    # start from nothing and play the first half second far too loud, and after a retune it
    # would hold the last station's level. So it runs fast until it has the station's level,
    # then at its usual pace; and at start the sound fades in once it has settled.
    CAR_SLOW_S       = 0.25         # the carrier estimate's time constant
    SQ_CAR_S         = 0.015        # ...with the squelch on: a transmission starts from nothing and
                                    # must be at its level in 50 ms (voice has no bass to spoil)
    SQ_REACH_HZ      = 3500.0       # ...and its carrier may be this far off: aircraft, old dongles
    SQ_OFF_HZ        = 150.0        # ...put right from this far: nearer, the envelope doesn't care
    SQ_CLEAR         = 300.0        # ...on a line standing this far out of the look's median
    SQ_START_DB      = 15.0         # the C/N the hiss reduction, filter and so on assume till one is heard
    CAR_FAST_S       = 0.01         # ... for its first moments, after start and each retune,
    CAR_FAST_FOR_S   = 0.2          # that long once samples arrive (after a retune, once the
                                    # new station's samples are through: TUNE_SETTLE_S more)
    FADE_IN_S        = 1.0          # the sound fades in over this, once at start
    # Tuning mute: after a retune the dongle goes on sending the old frequency for a while (an RTL's
    # queued transfers), and the new station comes in as a step in level the carrier estimate takes
    # time to follow, even at its fast pace: from a weak station to one 40 dB stronger, a burst 23 dB
    # over the new station (whatever the delay, 0.2 to 1 s, in GNU Radio); and an empty channel's
    # noise played at full level until its C/N was read (the owner: "a loud crash in between
    # stations"). So the sound mutes at the retune and comes back once the new frequency is there:
    # the band in the wideband snapshot moved by the tuning step (a step too big to see that, or a
    # band too empty: the carrier's level jumping TUNE_JUMP_DB; else TUNE_MAX_S), then TUNE_HOLD_S
    # for the carrier estimate and a first C/N reading, then a fade in over TUNE_FADE_S. The
    # measurements (C/N, width, neighbours) start then too, never on the old station's last samples
    TUNE_JUMP_DB     = 6.0
    TUNE_HOLD_S      = 0.1
    TUNE_FADE_S      = 0.15
    TUNE_MAX_S       = 1.5
    TUNE_SNAP_N      = 2            # wideband snapshots meanwhile: one vector in this many (~100 a s)
    TUNE_BAND_DB     = 6.0          # the band's shape: bins this far over its median count
    # Quiet on noise: with no station, the envelope over a "carrier" that is only the noise's own
    # average plays the noise as loud as 50% modulation, louder than most programs. Under
    # QUIET_CNR_DB the audio comes down, QUIET_DB at or below the first value (an empty frequency
    # reads about -10 dB), nothing at or above the second, following the C/N over QUIET_S
    QUIET_CNR_DB     = (3.0, 12.0)  # C/N, dB in 10 kHz
    QUIET_DB         = 15.0         # well under a program (a sixth of the level)
    QUIET_S          = 0.3
    # Restore highs (off unless chosen): on a station that sends the full 10.2 kHz, heard through
    # the full filter, 10.2 to 12.5 kHz is made up from the band below (5.1 to 7.4 kHz), shifted up
    # into it: the program's own timing and loudness, the fine detail invented. Tried by ear on the
    # owner's Stereo Tool program, one step above narrower stations as well (5 to 7.5 kHz, 8 to
    # 10.5): grainy at times, kinder to some music than others, and in the end a gimmick, like fake
    # stereo, so it stays off unless chosen and works on full-width stations only (December 2026).
    # Two steps sounded rough or tinny; the level learned from real program, -3.6 to -3.7 dB. Only
    # once the station's width is measured, and on a clear signal (it would copy hiss up)
    RESTORE_TOP_HZ   = 12500.0      # from the station's 10.2 kHz up to here
    # ...and with the Wide key on (12 kHz), on a station that sends all of that (December 2026, the
    # owner: plenty in North America do), from 12 kHz up to 15, made from 6 to 9 kHz the same way.
    # A station counts as 12 kHz wide when the weaker side of it still stands EDGE_OVER over the
    # noise past it in the Wide filter's outer kilohertz (11 to 12 kHz against 12.5 to 13.5, the
    # channel filter's droop there taken out), in REACH_ON of the readings of REACH_WIN_S, with no
    # neighbour 10 kHz away (its sidebands would fill both)
    RESTORE_WIDE_TOP_HZ = 15000.0
    REACH_HZ         = (11000.0, 12000.0)
    REACH_FLOOR_HZ   = (12500.0, 13500.0)
    REACH_WIN_S, REACH_ON, REACH_OFF = 3.0, 0.6, 0.2
    RESTORE_DB       = -4.0
    RESTORE_CNR_DB   = (25.0, 35.0)  # off at or below, full at or above
    RESTORE_TAPS     = 513          # the complex band-pass: fixed length, so the direct path's delay
                                    # matches (5.3 ms); edges about 400 Hz wide
    IF_TAPS          = 97           # IF and audio filters: fixed length, fixed delay
    # the low end, the same on L+R and both L-R decoders (in phase, so the separation holds): a
    # Butterworth high-pass (the carrier's DC and fades out) and a notch at each stereo pilot. Two
    # first-order high-passes at 60 Hz did both before, and cut the bass stations send (to 40 Hz,
    # 14 dB over the mids on the owner's Stereo Tool program) 10 dB at 40 Hz and 6 dB at 60 Hz,
    # well under FM's; now -1.4 and -0.3 dB, and the pilot deeper down (17 dB before)
    AUDIO_HP_HZ      = 30.0
    PILOT_NOTCHES    = (25.0, 15.0)  # C-QUAM, Kahn
    PILOT_NOTCH_HZ   = 4.0          # wide (-3 dB): 12 dB down 0.5 Hz off, which the pilot test allows
    MPX_FULL         = 1.0          # ADV audio spectrum: 1.0 = 100% modulation
    # Noise reduction (radio/nr.py; on unless turned off): the hiss inside the station's width. It
    # is told the noise from the C/N reading (the band's floor), shaped by the channel and IF
    # filters. The floor right beside the station can sit over the band's (the owner's recording:
    # about 2 dB, December 2026): the weaker side's mean over EDGE_BEYOND_HZ counts, up to
    # NR_LOCAL_MAX times the band's floor (more is a neighbour's sidebands, not noise)
    NR_DEPTH_DB      = 10.0         # never more than this off any bin (the hiss left masks warble)
    NR_LOCAL_MAX     = 2.0          # 3 dB
    # ...and less on a clean signal, where the hiss is already out of hearing and what it would take
    # is the program's own quiet detail (the owner: "a tad strong on stronger signals", December
    # 2026): NR_DEPTH_DB at or below the first C/N (it was tuned at 33 dB), easing in dB to none at
    # the second
    NR_EASE_CNR_DB   = (35.0, 50.0)
    # Hum filter (radio/hum.py; on unless turned off): a dongle on a charger's supply hums on every
    # station (the owner's: 120 Hz at 2.6% of full modulation, 240 Hz 1.9%). Notches on the lines
    # the finder hears in L+R, the same on L+R and L-R
    HUM_MAX          = 6            # notches: the strongest lines
    HUM_NOTCH_HZ     = 2.0          # wide at -3 dB: 26 dB down 0.05 Hz off (the grid strays less)
    HUM_MOVE_HZ      = 0.05         # a notch re-tuned (which restarts it) when its line moves this far

    def __init__(self, freq=1080e3, rf_gain=0.0, agc=False, audio_device="",
                 device_args="numchan=1 rtl=0", am_source=None, upconverter_hz=None, **_):
        ChannelReceiver.__init__(self, "AM Receiver")
        self._lock = threading.RLock()
        self.am_source = am_source or self.AM_SOURCE
        if devices.kind(device_args) != 'rtl':           # another device tunes HF itself
            self.am_source = 'native'
        if upconverter_hz:
            self.UPCONVERTER_HZ = float(upconverter_hz)
        self.freq = freq
        self.samp_rate, self.ch_rate = self.SAMP_RATE, self.CH_RATE
        self.audio_rate = self.CH_RATE
        self.mpx_rate = self.CH_RATE
        self.gain_db, self.agc_enabled = float(rf_gain), bool(agc)   # kept for the GUI

        self._build_source(freq, agc, device_args)
        self._build_channel()
        self._build_detectors()
        self._build_stereo()
        self._build_cleanup()
        self._build_audio(audio_device)
        self._build_measurements()
        self._build_meters()
        self._init_state()
        self._update_notch()
        self._apply_gain()
        self.set_blankers(impulse=True, noise='off')     # as the window starts them
        self._attach_addons()                    # any installed add-ons (radio/addons.py)

    def _build_source(self, freq, agc, device_args):
        """The source: the dongle (direct sampling on its Q branch, or the tuner), at SAMP_RATE."""
        args = device_args
        if self.am_source == 'direct_q':
            args = f"{device_args},direct_samp=2"
        self.src = self._make_source(args)
        self.src.set_sample_rate(self.samp_rate)
        self.src.set_center_freq(self._lo(freq), 0)
        self.src.set_freq_corr(0, 0)
        self.src.set_dc_offset_mode(0, 0)
        self.src.set_iq_balance_mode(0, 0)
        if self.am_source == 'direct_q':
            self.src.set_gain_mode(False, 0)          # no tuner in the path
        elif agc:
            self.src.set_gain_mode(True, 0)
        else:
            self.src.set_gain_mode(False, 0)
            self.src.set_gain(self.gain_db, 0)

    def _build_channel(self):
        """The noise blanker (the full stream, ahead of every filter), then the channel: to
        CH_RATE, the coarse carrier correction, the impulse blanker, the IF filter and the carrier
        lock."""
        c = self.connect
        self.nb = BlankerBlock(self.samp_rate, pre=self.NB_PRE, post=self.NB_POST,
                               max_run=self.NB_MAX, order=self.NB_ORDER, backoff=True)
        self.nb.set_output_multiple(2 * self.nb.slice)  # 20 ms a call (its core still 10 ms at a
        # time): the pieces this first block hands on are the pieces every block after it gets, and
        # Python costs per call. At 10 ms they were called ~100 times a second; much over 20 ms and
        # the sound comes lumpier than the dongle's own lumps (tests/test_blanker_rx.py)

        # Blackman: about 74 dB of stopband, so nothing that folds back on decimating comes within
        # 75 dB of the audio band (the older 2.4 Msps chain managed 67 dB)
        WB = filter.window.WIN_BLACKMAN
        r1 = self.samp_rate / self.DECIM1
        t1 = firdes.low_pass(1.0, self.samp_rate, 40e3, 50e3, WB)
        self.xlate = filter.freq_xlating_fir_filter_ccf(self.DECIM1, t1, -self.LO_OFFSET, self.samp_rate)
        t2 = firdes.low_pass(1.0, r1, 14e3, 8e3, WB)
        self.dec2 = filter.fir_filter_ccf(self.DECIM2, t2)
        self._dec2_h2 = lambda f: np.abs(np.exp(-2j * np.pi * np.outer(f, np.arange(len(t2))) / r1)
                                         @ np.asarray(t2)) ** 2      # its power response (noise model)
        self.rot = blocks.rotator_cc(0.0)               # coarse carrier correction
        self.bw = self.AM_WIDE_HZ
        self.if_filter = filter.fir_filter_ccf(1, self._lp_taps(self.bw))
        self.pll = analog.pll_carriertracking_cc(2 * math.pi * 4.0 / self.ch_rate,
                                                  2 * math.pi * 60.0 / self.ch_rate,
                                                  -2 * math.pi * 60.0 / self.ch_rate)
        # impulse blanker: spikes patched before the IF filter stretches them and the carrier
        # lock sees them
        self.ib = BlankerBlock(self.ch_rate, pre=self.IB_PRE, post=self.IB_POST, max_run=self.IB_MAX,
                               detect='level', order=self.IB_ORDER)
        self.ib.set_output_multiple(self.ch_rate // 100)
        c(self.src, self.nb, self.xlate, self.dec2, self.rot, self.ib, self.if_filter, self.pll)

    def _build_detectors(self):
        """The detectors: the envelope over the carrier, and synchronous detection, crossfaded
        into L+R, which gets its low end."""
        c = self.connect
        self.mag = blocks.complex_to_mag(1)
        self.arg = blocks.complex_to_arg(1)
        self.car = filter.single_pole_iir_filter_ff(self._car_alpha(self.CAR_FAST_S))
        self._car_fast, self._car_fast_until = True, None       # until samples arrive
        self.norm = blocks.divide_ff(1)                 # envelope / carrier = 1 + L + R
        self.car_floor = blocks.add_const_ff(1e-9)      # never 0/0: one NaN would poison every filter after it
        self.sum0 = blocks.add_const_ff(-1.0)           # L + R
        c(self.pll, self.mag)
        c(self.pll, self.arg)
        c(self.mag, self.car)
        c(self.mag, (self.norm, 0))
        c(self.car, self.car_floor, (self.norm, 1))
        # synchronous detection (radio/sync.py): the channel turned to the carrier alone (the
        # channel through two poles at SYNC_CAR_HZ, which the sidebands average out of), its real
        # part, over the carrier's held peak: 1 + L + R as the envelope path is; the two are
        # crossfaded into L+R (det_env, det_sync)
        self.sync_c1 = filter.single_pole_iir_filter_cc(self._a(self.SYNC_CAR_HZ))
        self.sync_c2 = filter.single_pole_iir_filter_cc(self._a(self.SYNC_CAR_HZ))
        self.sync = SyncLevelBlock(self.ch_rate, self.SYNC_RELEASE_S)
        self.sync.set_output_multiple(self.ch_rate // 100)     # 10 ms a call: Python costs per call
        self.det_env = blocks.multiply_const_ff(1.0)
        self.det_sync = blocks.multiply_const_ff(0.0)
        self.det_sum = blocks.add_ff(1)
        c(self.if_filter, (self.sync, 0))                      # the PLL's input: not its jitter
        c(self.if_filter, self.sync_c1, self.sync_c2, (self.sync, 1))
        c(self.norm, self.det_env, (self.det_sum, 0))
        c(self.sync, self.det_sync, (self.det_sum, 1))
        c(self.det_sum, self.sum0)
        # L+R gets exactly the same low end as L-R (AUDIO_HP_HZ, the pilot notches), so the two
        # paths stay in phase and the stereo separation holds
        sum_in, self.sum_out = self._low_end('sum')
        c(self.sum0, sum_in)

    def _build_stereo(self):
        """AM stereo: C-QUAM's L-R and its pilot, Kahn's, the one that feeds the matrix, and the
        glitch gate on L-R."""
        c = self.connect
        # C-QUAM: L - R = envelope x tan(phase)
        self.rail = analog.rail_ff(-1.2, 1.2)
        self.tan = blocks.transcendental('tan', 'float')
        self.diff0 = blocks.multiply_ff(1)
        c(self.arg, self.rail, self.tan, (self.diff0, 0))
        c(self.norm, (self.diff0, 1))
        # pilot: L-R decimated to 1 kHz, a second at a time
        tp = firdes.low_pass(1.0, self.ch_rate, 60.0, 100.0, W)
        k = np.arange(len(tp))                          # its response at 25 Hz, divided out of the reading
        self._pil_gain = float(abs(np.sum(np.asarray(tp) * np.exp(-2j * np.pi * 25.0 * k / self.ch_rate))))
        self._pil_gain15 = float(abs(np.sum(np.asarray(tp) * np.exp(-2j * np.pi * 15.0 * k / self.ch_rate))))
        self.pil_dec = filter.fir_filter_fff(48, tp)
        self.pil_vec = blocks.stream_to_vector(gr.sizeof_float, 1024)
        self.pil_probe = blocks.probe_signal_vf(1024)
        c(self.diff0, self.pil_dec, self.pil_vec, self.pil_probe)
        # L-R audio: the low end (the pilot notches) takes the pilot out
        # Kahn/Hazeltine ISB (left on the lower sideband, right on the upper):
        # L+R is the envelope, as for C-QUAM; L-R is the quadrature component,
        # through Kahn's inverse modulator (the envelope half demodulated: x2 at
        # -100%, -3.5 dB at +100%), then a Hilbert transformer for the 90 degrees
        # his +-45 degree networks put between L+R and L-R.
        self.k_sin = blocks.transcendental('sin', 'float')
        self.k_q = blocks.multiply_ff(1)                # Q / carrier = envelope x sin(phase)
        self.k_half = blocks.multiply_const_ff(0.5)
        self.k_den = blocks.add_const_ff(0.5)           # 1 + (L+R)/2, never below 0.5
        self.k_inv = blocks.divide_ff(1)
        c(self.arg, self.k_sin, (self.k_q, 0))
        c(self.norm, (self.k_q, 1))
        c(self.norm, self.k_half, self.k_den, (self.k_inv, 1))
        c(self.k_q, (self.k_inv, 0))
        k_in, k_out = self._low_end('k')                 # the same low end as L+R
        c(self.k_inv, k_in)
        self.k_hilb = filter.fft_filter_fff(1, firdes.hilbert(self.KAHN_HILBERT_N, filter.window.WIN_BLACKMAN_HARRIS))
        c(k_out, self.k_hilb)
        dly = (self.KAHN_HILBERT_N - 1) // 2             # L+R and C-QUAM L-R wait for the Hilbert transformer
        # the impulse blanker's other half (below) hands L-R on its own hold later: L+R waits for it too
        self.sum_dly = blocks.delay(gr.sizeof_float, dly + GlitchGateCore.hold_for(self.ch_rate))
        self.cq_dly = blocks.delay(gr.sizeof_float, dly)
        self.cq_k = blocks.multiply_const_ff(1.0)       # which decoder feeds the matrix
        self.kahn_k = blocks.multiply_const_ff(0.0)
        self.dec_sum = blocks.add_ff(1)
        d_in, d_out = self._low_end('d')                 # the same low end as L+R
        c(self.diff0, d_in)
        self.blend_k = blocks.multiply_const_ff(0.0)
        c(d_out, self.cq_dly, self.cq_k, (self.dec_sum, 0))
        c(self.k_hilb, self.kahn_k, (self.dec_sum, 1))
        # the impulse blanker's other half: L-R patched across a blip where the carrier turns over,
        # muted for a moment around a longer glitch. L-R comes dly samples behind the envelope and
        # phase, so it sees each glitch coming
        self.glitch = GlitchGateBlock(self.ch_rate, dly)
        self.glitch.set_output_multiple(self.ch_rate // 100)
        c(self.dec_sum, (self.glitch, 0))
        c(self.norm, (self.glitch, 1))
        c(self.arg, (self.glitch, 2))

    def _build_cleanup(self):
        """The hiss reduction and the hum filter on L+R and L-R alike, then the matrix."""
        c = self.connect
        # noise reduction (radio/nr.py): L+R and L-R in one block, one frame late together, so
        # the matrix still lines them up
        self.nr = NoiseReducerBlock(self.ch_rate)
        self.nr.set_output_multiple(self.ch_rate // 100)       # 10 ms a call: Python costs per call
        # hum filter (radio/hum.py): HUM_MAX notches on L+R and on L-R alike, each a straight pass
        # until the finder (L+R at 4 kHz) names a mains harmonic for it
        self.hum_dec = filter.fir_filter_fff(self.ch_rate // HumFinderCore.RATE,
                                             firdes.low_pass(1.0, self.ch_rate, 1100.0, 400.0, W))
        self.hum_find = HumFinderBlock()
        self.hum_find.set_output_multiple(HumFinderCore.RATE // 10)   # 0.1 s a call
        c(self.sum_out, self.hum_dec, self.hum_find)
        b0, a0 = notch_taps(None, 0, self.ch_rate)
        self.hum_s = [filter.iir_filter_ffd(b0, a0, False) for _ in range(self.HUM_MAX)]
        self.hum_d = [filter.iir_filter_ffd(b0, a0, False) for _ in range(self.HUM_MAX)]
        c(self.sum_out, self.sum_dly, *self.hum_s)
        c(self.hum_s[-1], (self.nr, 0))
        c(self.glitch, *self.hum_d)
        c(self.hum_d[-1], (self.nr, 1))
        c((self.nr, 1), self.blend_k)
        # matrix, and the squelch on what comes out of it: this many samples behind the channel
        self.mat_l, self.mat_r = blocks.add_ff(1), blocks.sub_ff(1)
        lag = (self.ib.core.delay + (self.IF_TAPS - 1) // 2 + (self.KAHN_HILBERT_N - 1) // 2
               + GlitchGateCore.hold_for(self.ch_rate) + self.nr.core.N)
        self.squelch = CarrierSquelchBlock(self.ch_rate, lag)
        self.squelch.set_output_multiple(self.ch_rate // 100)
        c((self.nr, 0), (self.mat_l, 0))
        c(self.blend_k, (self.mat_l, 1))
        c((self.nr, 0), (self.mat_r, 0))
        c(self.blend_k, (self.mat_r, 1))
        c(self.mat_l, (self.squelch, 0))
        c(self.mat_r, (self.squelch, 1))
        c(self.rot, (self.squelch, 2))

    def _build_audio(self, audio_device):
        """The audio back end, each side: the audio filter, restoring the highs, de-emphasis, the
        whistle notch, the volume and the tone controls, to the sound card."""
        c = self.connect
        self._out_gain, self._muted = (1.0, 1.0), False
        self._fade_k, self._fade_t0 = 0.0, None                  # silent until it fades in
        self._quiet_k = 1.0                                       # quiet on noise (QUIET_DB)
        self.restore_on, self.restore_band, self._restore_k = False, None, 0.0   # restore highs
        hr = 10 ** (-self._tone_atten_db(0, 0) / 20)
        self.audio_sink = self._make_audio_sink(self.audio_rate, audio_device)
        for idx, (ch, src) in enumerate((("l", (self.squelch, 0)), ("r", (self.squelch, 1)))):
            lp = filter.fir_filter_fff(1, self._lp_taps(self.bw))
            vol = blocks.multiply_const_ff(0.5 * self.AM_AUDIO_GAIN)
            nrsc = filter.iir_filter_ffd([1.0, 0.0], [1.0, 0.0], False)   # NRSC de-emphasis, off until set
            notch = filter.iir_filter_ffd([1.0, 0.0, 0.0], [1.0, 0.0, 0.0], False)   # neighbours' whistles
            setattr(self, f"alp_{ch}", lp)
            setattr(self, f"nrsc_{ch}", nrsc)
            setattr(self, f"notch_{ch}", notch)
            setattr(self, f"vol_{ch}", vol)
            # restore highs: the band under the edge, made analytic and shifted up a step, added to
            # the program delayed to match (before de-emphasis: stations send it pre-emphasized)
            rbp = filter.fir_filter_fcc(1, [0j] * self.RESTORE_TAPS)
            rrot = blocks.rotator_cc(0.0)
            rre = blocks.complex_to_real(1)
            rk = blocks.multiply_const_ff(0.0)
            rdly = blocks.delay(gr.sizeof_float, (self.RESTORE_TAPS - 1) // 2)
            radd = blocks.add_ff(1)
            for name, blk in (('rbp', rbp), ('rrot', rrot), ('rre', rre), ('rk', rk), ('rdly', rdly), ('radd', radd)):
                setattr(self, f"{name}_{ch}", blk)
            self._make_tone(ch, hr)
            c(src, lp)
            c(lp, rdly, (radd, 0))
            c(lp, rbp, rrot, rre, rk, (radd, 1))
            c(radd, nrsc, notch, vol)
            self._connect_tone(vol, ch, idx)

    def _build_measurements(self):
        """The measurements: the coherent carrier, and the snapshots of the channel, the carrier
        lock, the audio and the whole stream."""
        c = self.connect
        self._win = self.ch_rate // 50                    # 20 ms
        self.car_int = blocks.integrate_cc(self._win)     # coherent carrier
        self.car_mag = blocks.complex_to_mag_squared(1)
        self.car_probe = blocks.probe_signal_f()
        c(self.rot, self.car_int, self.car_mag, self.car_probe)
        self.CH_N = 4096
        self.snap_ch_vec = blocks.stream_to_vector(gr.sizeof_gr_complex, self.CH_N)
        self.snap_ch = blocks.probe_signal_vc(self.CH_N)
        c(self.rot, self.snap_ch_vec, self.snap_ch)
        self.snap_pll_vec = blocks.stream_to_vector(gr.sizeof_gr_complex, 2048)
        self.snap_pll_keep = blocks.keep_one_in_n(gr.sizeof_gr_complex * 2048, 2)
        self.snap_pll = blocks.probe_signal_vc(2048)
        c(self.pll, self.snap_pll_vec, self.snap_pll_keep, self.snap_pll)
        self.snap_aud_vec = blocks.stream_to_vector(gr.sizeof_float, 4096)
        self.snap_aud = blocks.probe_signal_vf(4096)
        c(self.sum_out, self.snap_aud_vec, self.snap_aud)
        self.WB_N = 4096
        self.snap_wb_vec = blocks.stream_to_vector(gr.sizeof_gr_complex, self.WB_N)
        self.snap_wb_keep = blocks.keep_one_in_n(gr.sizeof_gr_complex * self.WB_N,
                                                 max(1, int(self.samp_rate / self.WB_N / 4)))   # 4 a second
        self.snap_wb = blocks.probe_signal_vc(self.WB_N)
        c(self.src, self.snap_wb_vec, self.snap_wb_keep, self.snap_wb)

    def _build_meters(self):
        """The monitoring taps (read only, see radio/meters.py): the audio ahead of volume and tone
        (0 dBFS = 100% modulation, mono), and the envelope over the carrier minus 1 (x100 = percent
        modulation)."""
        c = self.connect
        self.audio_meter = self.mod_meter = None
        if rx_meters is not None:
            kb1, ka1, kb2, ka2 = rx_meters.k_weighting(self.audio_rate)
            self.audio_meter = rx_meters.AudioMeterBlock(self.audio_rate, ref=1.0)
            for idx, ch in enumerate(("l", "r")):
                k1 = filter.iir_filter_ffd(kb1, ka1, False)
                k2 = filter.iir_filter_ffd(kb2, ka2, False)
                setattr(self, f"kw1_{ch}", k1)
                setattr(self, f"kw2_{ch}", k2)
                lp = getattr(self, f"notch_{ch}")             # after de-emphasis and notch: what you hear
                c(lp, (self.audio_meter, idx))
                c(lp, k1, k2, (self.audio_meter, idx + 2))
            # PEAK MOD measures the whole channel, 10.2 kHz, whatever filter you listen through:
            # a narrower one strips the top of a processed station's limited troughs and they
            # overshoot (a -64% station read 72 to 79% through 9 kHz down to 4 kHz). Same length
            # as the IF filter, so the same delay; divided by the same carrier estimate.
            self.mod_if = filter.fir_filter_ccf(1, self._lp_taps(self.AM_WIDE_HZ))
            self.mod_mag = blocks.complex_to_mag(1)
            self.mod_norm = blocks.divide_ff(1)
            self.mod_m1 = blocks.add_const_ff(-1.0)
            self.mod_meter = rx_meters.ModMeterBlock(scale=100.0, over_pos=125.0, over_neg=100.0)
            c(self.ib, self.mod_if, self.mod_mag, (self.mod_norm, 0))
            c(self.car_floor, (self.mod_norm, 1))
            c(self.mod_norm, self.mod_m1, self.mod_meter)

    def _init_state(self):
        """The receiver's state as it starts: what the window reads, and what the control step
        keeps."""
        self.if_mode = 'auto'
        self.IF_WIDE_KHZ = self.AM_WIDE_HZ / 1e3
        self.if_khz = self.bw / 1e3
        self.cnr_db = self.raw_cnr_db = self.pre_cnr_db = 0.0
        self.spec_snr_db, self.if_snr_db, self.occupied_khz = None, None, None
        self.adj_db, self.adj_sides = -60.0, {}         # neighbours: {-1 or +1: (whistle Hz, dB)}
        self.whistles = {}                              # their whistles, notched: {-1 or +1: Hz}
        self._adj_hist = {-1: [], 1: []}
        self.notch_hz = ()                              # the whistles notched out
        self.carrier_hz = 0.0
        self.channel_dbfs, self.composite_dbfs, self.clip_pct = -100.0, -100.0, 0.0
        self.pilot_level, self.pilot_ratio_db = 0.0, -99.0
        self.pilot_on, self.stereo_indicator = False, False
        self.wide, self.force_mono, self.stereo_blend = False, False, True
        self.stereo_mode, self.stereo_system, self.pilot_hz = 'auto', 'cquam', 25   # auto: by the pilot
        self._sq_steered = True
        self._sq_was = False                          # the squelch was open at the last look
        self.detector, self.sync_k, self.sync_want = 'auto', 0.0, False   # envelope / synchronous
        self._sync_amps, self._fade_until, self._sync_t = [], -1e9, None
        self._cnr_hold = -99.0
        self.auto_ceiling = self.AM_WIDE_HZ           # the chosen width: auto never opens wider
        self.notch_on = False
        self.current_blend, self.current_treble = 0.0, 1.0
        self.locked = False
        # FM-only things the GUI asks about
        self.rds_ps, self.rds_rt, self.rds_pi, self.rds_call, self.rds_pty = '', '', None, None, None
        self.rds_synced = False
        self.eq_mode, self.eq_active, self.eq_cnr_db, self.eq_gain_db = 'off', False, 0.0, 0.0
        self.eq_gate, self.mp_excess_db = False, 0.0
        self._rot_hz = 0.0
        self._n0_hz = None
        self._psd = None
        self._last_car = None
        self._last_wb = None
        self._last_ch = None
        self._last_pil = None
        self._pil_hits = 0
        self._cnr_slow = None
        self._tune_cnr = []
        self._tune, self._tune_k = None, 1.0             # the tuning mute (TUNE_*)
        self._wb_shape, self._car_pow = None, None       # the band's shape, the carrier's power, latest
        self._wb_keep_n = max(1, int(self.samp_rate / self.WB_N / 4))
        self._blank_until = time.monotonic() + self.TUNE_SETTLE_S
        self._t_last = time.monotonic()
        self._bw_cur = self.AM_MIN_HZ    # auto starts at its narrowest and opens as the C/N allows
        fr = np.fft.fftshift(np.fft.fftfreq(self.CH_N, 1 / self.ch_rate))
        self._fr = fr
        self._hann = np.hanning(self.CH_N)
        self._hann_wp = float(np.sum(self._hann ** 2))
        self._edge_pos = np.arange(self.CH_N // 2 + 1, self.CH_N)   # +f bins; -f is CH_N minus each
        # noise reduction (NR_*): the channel filter's power response at its bins, and its mean where
        # the floor beside the station is read (EDGE_BEYOND_HZ, 1 dB down there)
        self.nr_on, self._nr_local, self._nr_bw, self._nr_hif = True, 1.0, None, None
        self.hum_on, self.hum_notches, self.hum_mains = True, [None] * self.HUM_MAX, None   # HUM_*
        self.nr.core.depth_db = self.NR_DEPTH_DB
        self._nr_h2 = self._dec2_h2(self.nr.core.f)
        self._set_spacing(self.SPACING_HZ)              # the neighbours' distance, and all that follows
        self._edge_reset()
        self._wbw = np.hanning(self.WB_N)
        self._wbw_wp = float(np.sum(self._wbw ** 2))
        self._pct_mean = -math.log(1.0 - self.NOISE_PCT / 100.0)   # noise: percentile / mean

    # ------------------------------------------------------------------ helpers
    def _a(self, hz):
        return 1 - math.exp(-2 * math.pi * hz / self.ch_rate)

    def _low_end(self, name):
        """The audio's low end (AUDIO_HP_HZ, PILOT_NOTCHES): the same blocks for L+R and each L-R
        decoder, named {name}_hp, {name}_n25 ...; (first, last) to connect."""
        fs = float(self.ch_rate)
        k = math.tan(math.pi * self.AUDIO_HP_HZ / fs)            # Butterworth, bilinear
        q = 1 / math.sqrt(2)
        n = 1 / (1 + k / q + k * k)
        chain = [(f"{name}_hp", [n, -2 * n, n], [1.0, 2 * (k * k - 1) * n, (1 - k / q + k * k) * n])]
        for f0 in self.PILOT_NOTCHES:                           # RBJ notch, PILOT_NOTCH_HZ wide
            w = 2 * math.pi * f0 / fs
            al = math.sin(w) * self.PILOT_NOTCH_HZ / (2 * f0)
            b = [1 / (1 + al), -2 * math.cos(w) / (1 + al), 1 / (1 + al)]
            chain.append((f"{name}_n{f0:.0f}", b, [1.0, b[1], (1 - al) / (1 + al)]))
        blks = []
        for attr, b, a in chain:
            blk = filter.iir_filter_ffd(b, a, False)
            setattr(self, attr, blk)
            blks.append(blk)
        self.connect(*blks)
        return blks[0], blks[-1]

    def _lo(self, f):
        lo = f + self.LO_OFFSET
        return lo + self.UPCONVERTER_HZ if self.am_source == 'upconverter' else lo

    def source_freq(self):
        return self._lo(self.freq)

    def _lp_taps(self, hz):
        """Windowed-sinc low-pass, fixed length (fixed delay) so it can slide."""
        n, m = self.IF_TAPS, (self.IF_TAPS - 1) // 2
        fc = min(hz + 300.0, 0.45 * self.ch_rate) / self.ch_rate
        h = 2 * fc * np.sinc(2 * fc * (np.arange(n) - m)) * np.kaiser(n, 6.0)
        return [float(v) for v in h / np.sum(h)]

    def _car_alpha(self, tc):
        return 1 - math.exp(-1 / (tc * self.ch_rate))

    def _settle_audio(self, now):
        """The carrier estimate runs fast until it has the station's level, then slow; after
        start, the sound then fades in."""
        if not self._got_samples:
            return
        if self._car_fast_until is None and self._tune is None:     # (after a retune: _tuning sets it)
            self._car_fast_until = now + self.CAR_FAST_FOR_S
        if self._car_fast_until is None:
            return
        if self._car_fast and now >= self._car_fast_until:
            self._car_fast = False
            self.car.set_taps(self._car_alpha(self.SQ_CAR_S if self.squelch.level else self.CAR_SLOW_S))
        if self._fade_k < 1.0 and not self._car_fast:
            if self._fade_t0 is None:
                self._fade_t0 = now
            x = min(1.0, (now - self._fade_t0) / self.FADE_IN_S)
            self._fade_k = math.sin(0.5 * math.pi * x) ** 2
            self._apply_gain()

    def _apply_gain(self):
        gl, gr_ = (0.0, 0.0) if self._muted else self._out_gain
        k = 0.5 * self.AM_AUDIO_GAIN * self._fade_k * self._quiet_k * self._tune_k
        self.vol_l.set_k(k * gl)
        self.vol_r.set_k(k * gr_)

    def _apply_bw(self, hz):
        self.bw = hz
        self.if_khz = hz / 1e3
        self.current_treble = min(1.0, hz / self.wide_hz)
        taps = self._lp_taps(hz)
        self.if_filter.set_taps(taps)
        self.alp_l.set_taps(taps)
        self.alp_r.set_taps(taps)
        self._update_notch()

    def _notch_taps(self, freqs):
        """A narrow notch at each whistle (Hz), in cascade, unity at low frequencies."""
        b, a = np.array([1.0]), np.array([1.0])
        for f in freqs:
            w0 = 2 * math.pi * f / self.audio_rate
            r = self.NOTCH_R
            bi = np.array([1.0, -2 * math.cos(w0), 1.0])
            ai = np.array([1.0, -2 * r * math.cos(w0), r * r])
            b, a = np.convolve(b, bi * ai.sum() / bi.sum()), np.convolve(a, ai)
        if len(b) < 3:
            b, a = np.array([1.0, 0.0, 0.0]), np.array([1.0, 0.0, 0.0])
        return [float(v) for v in b], [float(v) for v in a]

    def _update_notch(self):
        """Notch each neighbour's whistle, at its measured pitch, while the filter is open far
        enough to pass it; nothing when there's no neighbour. (whistles: found sooner than the
        neighbours that narrow the filter: WHISTLE_WIN_S.)"""
        want = []
        if self.bw >= self.notch_from_hz:
            for f in sorted(abs(hz) for hz in self.whistles.values()):
                if want and f - want[-1] < 5.0:          # two whistles at one pitch: one notch
                    want[-1] = (want[-1] + f) / 2
                else:
                    want.append(f)
        same = len(want) == len(self.notch_hz) and all(
            abs(x - y) < self.NOTCH_MOVE_HZ for x, y in zip(want, self.notch_hz))
        if same:
            return
        self.notch_hz, self.notch_on = tuple(want), bool(want)
        b, a = self._notch_taps(want)
        for ch in ("l", "r"):
            getattr(self, f"notch_{ch}").set_taps(b, a)

    def _neighbours(self, now, P, own):
        """The stations either side (10 kHz or 9 kHz away), by their carriers (see ADJ_LINE_DB): adj_sides,
        {-1 or +1: (whistle Hz, dB re our carrier)}, and adj_db, the stronger (-60 with none)."""
        fr, found, whistles = self._fr, {}, {}
        for s in (-1, 1):
            m = self._adj_search[s]
            k = int(m[np.argmax(P[m])])
            floor = float(np.median(P[self._adj_around[s]]))
            seen = bool(P[k] >= floor * 10 ** (self.ADJ_LINE_DB / 10)) and 0 < k < len(P) - 1
            hz = db = lvl = twin = 0.0
            if seen:
                a, b, c = np.log(P[k - 1] + 1e-30), np.log(P[k] + 1e-30), np.log(P[k + 1] + 1e-30)
                d = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
                f = fr[k] + d * (fr[1] - fr[0])
                hz = f - self.carrier_hz                 # re our carrier: the whistle
                db = 10 * math.log10(max(P[k] - floor, 1e-30) / max(own, 1e-30))
                lvl = 10 * math.log10(max(P[k], 1e-30) / max(own, 1e-30))
                j = int(np.argmin(np.abs(fr - (self.carrier_hz - hz))))      # its mirror image
                twin = 10 * math.log10(max(float(P[max(0, j - 1):j + 2].max()), 1e-30) / max(own, 1e-30))
            hist = [h for h in self._adj_hist[s] if now - h[0] < self.ADJ_WIN_S] + [(now, seen, hz, db, lvl, twin)]
            self._adj_hist[s] = hist
            span = hist[-1][0] - hist[0][0]
            hits = self._one_pitch(hist)
            frac = len(hits) / len(hist)
            if ((frac >= self.ADJ_ON and span >= self.ADJ_ON * self.ADJ_WIN_S) or (s in self.adj_sides and frac >= self.ADJ_OFF)) \
                    and hits and not self._own_sideband(hist):
                found[s] = (float(np.median([h[2] for h in hits])), float(np.median([h[3] for h in hits])))
            recent = [h for h in hist if now - h[0] < self.WHISTLE_WIN_S]
            near = self._one_pitch(recent)
            if (len(near) >= self.ADJ_WHISTLE_ON * len(recent) and recent[-1][0] - recent[0][0] >= self.WHISTLE_WIN_S / 2) \
                    or s in found or (s in self.whistles and len(near) >= self.ADJ_OFF * len(recent)):
                whistles[s] = found[s][0] if s in found else float(np.median([h[2] for h in near]))
        self.adj_sides, self.whistles = found, whistles
        self.adj_db = max(db for _, db in found.values()) if found else -60.0
        self._update_notch()

    def _one_pitch(self, hist):
        """The sightings in hist at the pitch seen most (within ADJ_SAME_HZ)."""
        hits = [h for h in hist if h[1]]
        if not hits:
            return []
        p = np.array([h[2] for h in hits])
        best = int(np.argmax([np.sum(np.abs(p - x) <= self.ADJ_SAME_HZ) for x in p]))
        return [h for h in hits if abs(h[2] - p[best]) <= self.ADJ_SAME_HZ]

    def _own_sideband(self, hist):
        """Whether a line near 10 kHz is the station's own sideband (ADJ_TWIN_DB and on): over each
        run of sightings at one pitch (a line near the threshold shows in only some snapshots: the
        run goes on across those), does its mirror image about our carrier rise and fall with it?
        hist: the side's snapshots, oldest first."""
        runs, run = [], []
        for h in hist:
            if not h[1]:
                continue                                 # a snapshot it didn't show in: the run goes on
            if run and abs(h[2] - run[-1][2]) <= self.ADJ_SAME_HZ:
                run.append(h)
                continue
            if len(run) >= self.ADJ_RUN_N:
                runs.append(run)
            run = [h]
        if len(run) >= self.ADJ_RUN_N:
            runs.append(run)
        own = carrier = 0
        for run in runs:
            lvl = np.array([h[4] for h in run])
            gap = np.array([h[5] for h in run]) - lvl
            if np.median(gap) < -self.ADJ_TWIN_DB:
                carrier += 1                             # no twin
            elif np.ptp(lvl) < self.ADJ_MOVE_DB:
                continue                                 # steady: says nothing
            elif np.std(gap) <= self.ADJ_WITH_DB:
                own += 1
            else:
                carrier += 1
        return own > carrier

    def _normal_bw(self):
        """Where the filter sits with the Wide key off."""
        if self.if_mode == 'fixed':
            return self.auto_ceiling
        if self.if_mode in ('wide', 'narrow'):
            return {'wide': self.wide_hz, 'narrow': self.AM_NARROW_HZ}[self.if_mode]
        return min(self._bw_cur, self.auto_ceiling)

    def _set_spacing(self, hz):
        """The figures that follow the channel spacing (SPACING_HZ): at 10 kHz the class's own."""
        d = hz - self.SPACING_HZ                       # 0, or -1000 for 9 kHz
        self.spacing = float(hz)
        self.wide_hz = self.AM_WIDE_HZ if d == 0 else float(hz)
        self.xwide_hz = self.AM_XWIDE_HZ + d
        self.notch_from_hz = self.NOTCH_FROM_HZ + d
        self.snap_from_hz = self.SNAP_FROM_HZ if d == 0 else hz / 2
        self.edge_beyond_hz = (self.EDGE_BEYOND_HZ[0] + d, self.EDGE_BEYOND_HZ[1] + d)
        self.adj_table = [(lvl, lim + d) for lvl, lim in self.ADJ_TABLE] if d else list(self.ADJ_TABLE)
        self.bw_table = [(c, min(w, self.wide_hz) if w == self.AM_WIDE_HZ else w) for c, w in self.BW_TABLE]
        self.IF_WIDE_KHZ = self.wide_hz / 1e3
        fr, fpos = self._fr, self._fr[self._edge_pos]
        self._edge_rings = [(lo + self.EDGE_STEP_HZ, np.where((fpos >= lo) & (fpos < lo + self.EDGE_STEP_HZ))[0])
                            for lo in np.arange(500.0, self.wide_hz + 500.0, self.EDGE_STEP_HZ)]
        self._edge_beyond = np.where((fpos >= self.edge_beyond_hz[0]) & (fpos < self.edge_beyond_hz[1]))[0]
        self._nr_beyond = self._edge_pos[self._edge_beyond]
        band = lambda lo, hi: np.where((fpos >= lo + d) & (fpos < hi + d))[0]     # noqa: E731
        self._reach, self._reach_floor = band(*self.REACH_HZ), band(*self.REACH_FLOOR_HZ)
        self._reach_h2 = (float(np.mean(self._dec2_h2(fpos[self._reach]))),
                          float(np.mean(self._dec2_h2(fpos[self._reach_floor]))))
        self._nr_h2_beyond = float(np.mean(self._dec2_h2(self._fr[self._nr_beyond])))
        self._adj_search = {s: np.where(np.abs(fr - s * hz) < self.ADJ_SEARCH_HZ)[0] for s in (-1, 1)}
        self._adj_around = {s: np.where((np.abs(fr - s * hz) >= self.ADJ_AROUND_HZ[0])
                                        & (np.abs(fr - s * hz) < self.ADJ_AROUND_HZ[1]))[0] for s in (-1, 1)}

    def set_channel_spacing(self, hz):
        """Stations 10 kHz apart (the Americas' medium wave) or 9 kHz (elsewhere, and long wave): the
        neighbours searched for, the notch, the widths (the widest regular one is the spacing: 9 kHz;
        10.2 at 10 kHz, NRSC-1), the Wide key, the width reading and PEAK MOD's path. The station's
        width and its neighbours are measured afresh."""
        hz = 9000.0 if hz == 9000 else self.SPACING_HZ
        with self._lock:
            if hz == self.spacing:
                return
            self._set_spacing(hz)
            self._edge_reset()
            self._adj_hist, self.adj_sides, self.adj_db, self.whistles = {-1: [], 1: []}, {}, -60.0, {}
            if self.mod_meter is not None:
                self.mod_if.set_taps(self._lp_taps(self.wide_hz))
            self.auto_ceiling = min(self.auto_ceiling, self.wide_hz)
            self._bw_cur = min(self._bw_cur, self.wide_hz)
            self._apply_bw(self.xwide_hz if self.wide else self._normal_bw())

    # --------------------------------------------------------------- controls
    def set_freq(self, freq):
        with self._lock:
            now = time.monotonic()
            if self._tune is None or self._tune['arrived'] is not None:     # (a run of retunes keeps
                self._tune = dict(t=now, step=0.0, ref=self._wb_shape,     # the band and level from
                                  car0=self._car_pow, arrived=None, fade0=None)   # before the first)
            self._tune.update(t=now, step=self._tune['step'] + freq - self.freq, arrived=None, fade0=None)
            self._tune_k = 0.0
            self._apply_gain()                          # quiet at once (TUNE_*)
            self.snap_wb_keep.set_n(self.TUNE_SNAP_N)
            self.freq = freq
            self.src.set_center_freq(self._lo(freq), 0)
            self._rot_hz = 0.0
            self.rot.set_phase_inc(0.0)
            self._psd, self._cnr_slow = None, None
            self._edge_reset()
            self._adj_hist, self.adj_sides, self.adj_db, self.whistles = {-1: [], 1: []}, {}, -60.0, {}
            self._update_notch()
            self._tune_cnr = []
            self._pil_hits, self.pilot_on, self.stereo_indicator = 0, False, False
            self.blend_k.set_k(0.0)
            self.current_blend = 0.0
            self._blank_until = now + self.TUNE_MAX_S + self.TUNE_HOLD_S   # until the new one is there
            self._nr_local = 1.0
            self.nr.core.reset()
            self._car_fast = True                       # pick up the new station's level at once
            self._car_fast_until = None                 # (from when it's there: _tuning)
            self.car.set_taps(self._car_alpha(self.CAR_FAST_S))
            self.nb.core.reset()
            self.sync.core.reset()
            self._sync_amps, self._fade_until, self._cnr_hold = [], -1e9, -99.0
            self._set_sync_k(1.0 if self.detector == 'sync' else 0.0)    # a new station: start clean
            self.ib.core.reset()
            self.squelch.fresh, self._sq_was = True, False
            self._reset_addons()

    def set_wide(self, on):
        """Wide key: the filter fixed at 12 kHz (11 at 9 kHz spacing), past anything a station
        should send, a neighbour's whistle notched when there is one. Off: back to the chosen width
        (auto narrows from there on noise and neighbours; fixed stays there)."""
        with self._lock:
            self.wide = bool(on)
            hz = self.xwide_hz if self.wide else self._normal_bw()
            self._bw_cur = hz
            self._apply_bw(hz)

    def set_auto_ceiling(self, hz):
        """The chosen width (2.5, 5, 8 or 10.2 kHz; 2.5, 4.5, 7 or 9 at 9 kHz spacing): the widest
        auto will open, or where fixed stays."""
        with self._lock:
            self.auto_ceiling = float(min(max(hz, self.AM_MIN_HZ), self.wide_hz))
            if self.wide:
                return
            if self.if_mode == 'fixed' or (self.if_mode == 'auto' and self._bw_cur > self.auto_ceiling):
                self._bw_cur = self.auto_ceiling
                self._apply_bw(self.auto_ceiling)

    def set_detector(self, mode):
        """'auto' (synchronous on a fading carrier, otherwise the envelope), 'envelope' or
        'sync'. Never synchronous with an AM stereo pilot."""
        if mode in ('auto', 'envelope', 'sync'):
            with self._lock:
                self.detector = mode

    def _set_sync_k(self, k):
        self.sync_k = float(min(max(k, 0.0), 1.0))
        self.det_env.set_k(1.0 - self.sync_k)
        self.det_sync.set_k(self.sync_k)

    def _detector_update(self, now, amp):
        """Each update (about 20 ms), with the carrier's amplitude through the synchronous path's
        narrow filter (a mush zone beats far slower than it; noise pulses barely move it): watch
        for fades, choose the detector, and move the crossfade toward it."""
        dt = 0.02 if self._sync_t is None else min(max(now - self._sync_t, 0.0), 0.2)
        self._sync_t = now
        if now >= self._blank_until + 0.5 and amp > 0:            # settled after tuning
            self._sync_amps = [(t, a) for t, a in self._sync_amps if now - t < self.SYNC_WIN_S]
            self._sync_amps.append((now, amp))
            lo, hi = min(a for _, a in self._sync_amps), max(a for _, a in self._sync_amps)
            if hi >= lo * 10 ** (self.SYNC_FADE_DB / 20):
                self._fade_until = now + self.SYNC_HOLD_S
        if self._cnr_slow is not None:
            self._cnr_hold = max(self._cnr_slow, self._cnr_hold - self.SYNC_CNR_FALL * dt)
        carrier = self._cnr_hold >= self.SYNC_MIN_CNR_DB
        # (with the squelch on, transmissions coming and going aren't fading)
        want = self.detector == 'sync' or (self.detector == 'auto' and now < self._fade_until and carrier
                                           and not self.squelch.level)
        self.sync_want = bool(want and not self.pilot_on)
        target = 1.0 if self.sync_want else 0.0
        if self.sync_k != target:
            step = self.SYNC_SLEW * dt
            self._set_sync_k(self.sync_k + max(-step, min(step, target - self.sync_k)))

    def set_stereo_system(self, mode):
        """'auto' (by the pilot: 25 Hz C-QUAM, 15 Hz Kahn), 'cquam' or 'kahn'."""
        if mode in ('auto', 'cquam', 'kahn'):
            self.stereo_mode = mode
            if mode != 'auto':
                self.stereo_system = mode
            self._apply_decoder()

    def _apply_decoder(self):
        kahn = self.stereo_system == 'kahn'
        self.cq_k.set_k(0.0 if kahn else 1.0)
        self.kahn_k.set_k(1.0 if kahn else 0.0)
        self.glitch.core.cquam = not kahn               # what C-QUAM can send: its glitch test
        self.pilot_hz = 15 if kahn else 25

    def set_blankers(self, impulse, noise):
        """impulse: True / False; noise: 'off', 'low', 'med' or 'high'."""
        self.ib_on = bool(impulse)
        self.nb_level = noise if noise in self.NB_K else 'off'
        self.ib.core.set_k(self.IB_K if self.ib_on else None)
        self.glitch.core.on = self.ib_on
        self.nb.core.set_k(self.NB_K.get(self.nb_level))

    def blanker_stats(self):
        """(spikes patched a minute, share of the time the noise blanker patches in percent,
        stereo glitches muted a minute)."""
        return (self.ib.core.pulses.per_min, 100.0 * self.nb.core.frac,
                self.glitch.core.glitches.per_min)

    def set_force_mono(self, on):
        """Mono: ignore the C-QUAM stereo (the blend goes to mono, STEREO goes out)."""
        self.force_mono = bool(on)

    def set_squelch(self, level):
        """0: open; 1..9: shut until a carrier this far over the noise is heard (LEVEL_DB in
        radio/squelch.py)."""
        level = int(min(max(level, 0), len(CarrierSquelchCore.LEVEL_DB) - 1))
        with self._lock:
            was, self.squelch.level = self.squelch.level, level
            if bool(was) != bool(level) and not self._car_fast:
                self.car.set_taps(self._car_alpha(self.SQ_CAR_S if level else self.CAR_SLOW_S))
            if bool(was) != bool(level):
                self._cnr_slow, self._psd, self._sq_was = None, None, False

    @property
    def SEEK_MIN_DB(self):
        """Search stops, and TUNED lights, on a carrier this far above the noise; with the squelch
        on, on one that opens it."""
        return CarrierSquelchCore.LEVEL_DB[self.squelch.level] or self.SEEK_DB

    @property
    def squelch_level(self):
        return self.squelch.level

    @property
    def squelch_open(self):
        """Somebody is heard (with the squelch on)."""
        return bool(self.squelch.level and self.squelch.core.open)

    def set_stereo_blend(self, on):
        """Blend toward mono as the signal gets noisy, or (off) full stereo whenever the pilot is there."""
        self.stereo_blend = bool(on)

    def set_if_mode(self, mode):
        """'auto': the filter narrows by itself on noise and loud neighbours, never wider
        than the chosen width; 'fixed': it stays at the chosen width. ('wide' and 'narrow',
        from older settings, hold it at 10.2 or 4 kHz.) The Wide key overrides all of them."""
        if mode in ('auto', 'fixed', 'wide', 'narrow'):
            with self._lock:
                self.if_mode = mode
                if self.wide:
                    return
                hz = self._normal_bw()
                self._bw_cur = hz
                self._apply_bw(hz)

    def set_manual_gain(self, db):
        self.gain_db = float(db)
        if self.am_source != 'direct_q':
            self.src.set_gain_mode(False, 0)
            self.src.set_gain(self.gain_db, 0)

    def set_agc(self, on):
        self.agc_enabled = bool(on)
        if self.am_source != 'direct_q':
            self.src.set_gain_mode(bool(on), 0)

    NRSC_POLE_HZ, NRSC_ZERO_HZ = 2122.0, 8700.0      # NRSC-1-C receiver de-emphasis

    def set_nrsc_deemphasis(self, on):
        """NRSC-1 modified 75 us de-emphasis: a pole at 2122 Hz and a zero at
        8700 Hz, the complement of the AM pre-emphasis most US stations transmit
        (-10 dB at 10 kHz). Matched-z at the audio rate, which lands within
        0.04 dB of NRSC-1-C Table 2 from 50 Hz to 10 kHz. Off = flat."""
        self.nrsc_on = bool(on)
        if self.nrsc_on:
            fs = float(self.audio_rate)
            p = math.exp(-2 * math.pi * self.NRSC_POLE_HZ / fs)
            z = math.exp(-2 * math.pi * self.NRSC_ZERO_HZ / fs)
            g = (1 - p) / (1 - z)                        # unity at low frequencies
            b, a = [g, -g * z], [1.0, -p]
        else:
            b, a = [1.0, 0.0], [1.0, 0.0]
        for ch in ("l", "r"):
            getattr(self, f"nrsc_{ch}").set_taps(b, a)

    def signal_level(self):
        """(carrier dBFS, tuner gain dB): no tuner with direct sampling, and an unknown gain
        while the tuner's own AGC has it."""
        if self.am_source == 'direct_q':
            return self.channel_dbfs, 0.0
        return self.channel_dbfs, (None if self.agc_enabled or self.own_gain else self.gain_db)

    def readout(self):
        """ADV text for AM."""
        st = 'STEREO' if self.stereo_indicator else ('pilot, blended to mono' if self.pilot_on else 'mono')
        bw = f'{self.bw / 1e3:4.1f} kHz' + (' + notch' if self.notch_on else '')
        rest = (f"   AM enhancer {self.restore_band[0] / 1e3:.1f}-{self.restore_band[1] / 1e3:.1f} kHz"
                f" {100 * self._restore_k:.0f}%" if self.restore_on and self.restore_band and self._restore_k > 0
                else '   AM enhancer waiting' if self.restore_on else '')
        adj = ', '.join(f"{'+' if sd > 0 else '-'}{self.spacing / 1e3:g} kHz {db:+.0f} dB (whistle {abs(hz):.0f} Hz)"
                        for sd, (hz, db) in sorted(self.adj_sides.items())) or 'none'
        mode = 'Wide key' if self.wide else self.if_mode
        occ = (f'{self.occupied_khz:4.1f} kHz' + ('' if self.station_set else ' (settling)')
               if self.occupied_khz else '  --    ')
        det = ('synchronous' if self.sync_k >= 0.5 else 'envelope') + (
            ' (AM stereo pilot)' if self.pilot_on and self.detector != 'envelope'
            else ' (fading)' if self.detector == 'auto' and self.sync_want else '')
        src = devices.NAMES[self.device] if self.device != 'rtl' else {
            'direct_q': 'Q-branch direct sampling', 'native': 'native HF tuning',
            'upconverter': f'upconverter +{self.UPCONVERTER_HZ / 1e6:.0f} MHz'}[self.am_source]
        nr = f"hiss reduction -{self.nr_reduction_db:.1f} dB" if self.nr_on else 'hiss reduction off'
        notches = sorted(f for f in self.hum_notches if f)
        hum = ('hum filter off' if not self.hum_on else
               f"hum: {self.hum_mains:.2f} Hz mains, notches at {' '.join(f'{f:.0f}' for f in notches)} Hz"
               if notches else 'no hum found')
        lv = self.squelch.level
        sq = f"   squelch {lv}, {'station heard' if self.squelch_open else 'shut'}" if lv else ''
        return (f"C/N      {self.cnr_db:5.1f} dB in 10 kHz   carrier {self.channel_dbfs:6.1f} dBFS"
                + (f"   audio {20 * math.log10(self._quiet_k):+.0f} dB (noise)" if self._quiet_k < 0.99 else '')
                + (sq or f"{'  (PLL locked)' if self.locked else ''}") + "\n"
                f"IF       {bw:23s} {mode:8s}  station {occ}  neighbours {adj}"
                f"   carrier offset {self.carrier_hz:+6.1f} Hz\n"
                f"Stereo   {'Kahn ISB' if self.stereo_system == 'kahn' else 'C-QUAM'} {st}   "
                f"pilot {self.pilot_hz} Hz {100 * self.pilot_level:4.1f}% "
                f"({self.pilot_ratio_db:+5.1f} dB)  blend {self.current_blend:4.2f}"
                + (f"   carrier pinched off {self.glitch.core.patched.per_min / 60:.0f} a second, patched"
                   if self.ib_on and self.glitch.core.patched.per_min >= 30 else '') + "\n"
                f"Detector {self.detector}: {det}{rest}\n"
                f"Clean-up {nr}   {hum}\n"
                f"Clip     {self.clip_pct:6.3f} %   source: {src}"
                f"   blankers: {describe(self.ib_on, self.nb_level)}" + self._addons_readout())

    def addon_tap(self):
        """Add-ons listen to the 48 kHz channel, frequency-corrected and filtered, before the
        carrier lock: one that needs a locked carrier runs its own, as fast or slow as it needs
        (this receiver's 4 Hz lock is tuned for C-QUAM)."""
        return (self.if_filter, 0)

    # ---------------------------------------------------------------- update
    def _station_edge(self, P, n_bin):
        """Where the station's sidebands meet the noise (Hz from the carrier, 0 if nowhere): the
        two sides folded, the weaker at each frequency, so a neighbour's splatter on one side
        doesn't widen it; the median of each 125 Hz step, so a neighbour's carrier (the 10 or 9 kHz
        whistle) doesn't count; contiguous from the carrier, a gap of EDGE_GAP_STEPS ending it.
        Read against the noise just past any station (the floor near the station can sit a few
        dB over the band's, n_bin, on medium wave at night or beside faint neighbours); None
        when that's far over the band's floor: a static crash, or neighbours on both sides,
        would read as a wide station."""
        fold = np.minimum(P[self._edge_pos], P[self.CH_N - self._edge_pos])
        local = float(np.median(fold[self._edge_beyond]))
        if not local <= self.EDGE_LOCAL_MAX * n_bin:
            return None
        n_bin = max(n_bin, local)
        edge, gap = 0.0, 0
        for top, ix in self._edge_rings:
            if np.median(fold[ix]) >= self.EDGE_OVER * n_bin:
                edge, gap = top, 0
            else:
                gap += 1
                if gap >= self.EDGE_GAP_STEPS:
                    break
        return edge

    def _edge_reset(self):
        """A new station: measure its width afresh."""
        self._edge_first, self._edge_wider = None, []
        self.station_hz, self.station_set, self.occupied_khz = None, False, None
        self._reach_hist, self.station_reach = [], False

    def _measure_reach(self, now, P):
        """Whether a full-width station sends all of the Wide filter's 12 kHz (REACH_*): read only with
        the Wide key on, the station's width set at 10.2 kHz, and no neighbour; held otherwise."""
        if not (self.wide and self.spacing == self.SPACING_HZ and self.station_set
                and (self.station_hz or 0.0) >= self.AM_WIDE_HZ and not self.adj_sides):
            return
        fold = np.minimum(P[self._edge_pos], P[self.CH_N - self._edge_pos])    # the weaker side
        top = float(np.mean(fold[self._reach])) / self._reach_h2[0]
        floor = float(np.mean(fold[self._reach_floor])) / self._reach_h2[1]
        hist = [h for h in self._reach_hist if now - h[0] < self.REACH_WIN_S] + [(now, top >= self.EDGE_OVER * floor)]
        self._reach_hist = hist
        share = sum(h[1] for h in hist) / len(hist)
        if hist[-1][0] - hist[0][0] >= self.REACH_WIN_S / 2:
            self.station_reach = share >= (self.REACH_OFF if self.station_reach else self.REACH_ON)

    def _snap(self, edge):
        """A measured edge (Hz) to the width a station uses: the 500 Hz grid, 10.2 kHz on top (9 at
        9 kHz spacing), 5 kHz at least for a broadcast station (4.5)."""
        if edge <= 0:
            return None
        w = math.floor((edge + self.EDGE_STEP_HZ) / self.SNAP_HZ) * self.SNAP_HZ
        if w >= self.wide_hz - self.SNAP_HZ / 2:
            return self.wide_hz
        return max(self.snap_from_hz if edge >= self.SNAP_BROADCAST_HZ else self.AM_MIN_HZ, w)

    def _measure_edge(self, now, P):
        """The station's width: the widest reading while settling after tuning, snapped, then set;
        afterwards it only widens, on EDGE_WIDEN_N readings a step wider within EDGE_WIDEN_WIN_S
        (treble comes and goes, so one reading isn't enough, nor is a stretch without treble a
        reason to narrow)."""
        edge = self._station_edge(P, self._n0_hz * self.ch_rate)    # noise per bin: per Hz x rate
        if edge is None:
            return
        w = self._snap(edge)
        if not self.station_set:
            if w and self._edge_first is None:
                self._edge_first = now
            if w and (self.station_hz is None or w > self.station_hz):
                self.station_hz = w
            if self._edge_first is not None and now - self._edge_first >= self.EDGE_SETTLE_S:
                self.station_set = True
        else:
            self._edge_wider = [(t, x) for t, x in self._edge_wider if now - t < self.EDGE_WIDEN_WIN_S]
            if w and w > self.station_hz:
                self._edge_wider.append((now, w))
                if len(self._edge_wider) >= self.EDGE_WIDEN_N:
                    self.station_hz = min(x for _, x in self._edge_wider)
                    self._edge_wider = []
        self.occupied_khz = self.station_hz / 1e3 if self.station_hz else None

    def update_blend(self):
        """Called every ~20 ms by the GUI: measurements, IF bandwidth, stereo."""
        now = time.monotonic()
        with self._lock:
            dt = min(now - self._t_last, 0.2)
            self._t_last = now

            # wideband snapshot: noise floor, composite level, clipping
            wb = self.snap_wb.level()
            fresh = False
            if len(wb) == self.WB_N and np.any(np.asarray(wb)):
                if self._last_wb is None or wb[0] != self._last_wb:
                    self._last_wb = wb[0]
                    fresh = True
                    x = np.asarray(wb)
                    P = np.abs(np.fft.fftshift(np.fft.fft(x * self._wbw))) ** 2 / self._wbw_wp
                    self._wb_shape = self._band_shape(P)
                    k = self.WB_N // 10
                    # (with |FFT(x w)|^2 / sum(w^2), white noise shows its total power in
                    # every bin: per Hz is that over the whole sample rate)
                    n0 = (float(np.percentile(P[k:-k], self.NOISE_PCT)) / self._pct_mean
                          / self.samp_rate)
                    if n0 > 0 and math.isfinite(n0):
                        self._n0_hz = n0 if self._n0_hz is None else 0.8 * self._n0_hz + 0.2 * n0
                    self.composite_dbfs = 10 * math.log10(max(float(np.mean(np.abs(x) ** 2)), 1e-12))
                    self.clip_pct = 100.0 * float(np.mean((np.abs(x.real) > 0.98) | (np.abs(x.imag) > 0.98)))
            # lost-dongle watchdog (the GUI reconnects on repeated errors); samples are
            # counted, so a steady signal (or the 8-bit Q branch sitting on one value)
            # can't look stalled
            self._watchdog(now, fresh)
            self._settle_audio(now)

            try:
                self._measure(now)
            except Exception as e:                       # never a reason to stop
                if not getattr(self, '_said', False):
                    self._said = True
                    print(f"AM measurement: {type(e).__name__}: {e}")
            self._tuning(now, fresh)
            self._quiet(dt)
            self._restore(dt)
            self._update_addons(now)

    def _band_shape(self, P):
        """The wideband spectrum's shape for the tuning mute: dB over its median, the stations
        (TUNE_BAND_DB up, capped at 30) against zero, the dongle's centre and band edges left out."""
        L = 10 * np.log10(np.maximum(P, 1e-30))
        L = np.clip(L - np.median(L) - self.TUNE_BAND_DB, 0.0, 30.0)
        k = self.WB_N // 10
        L[:k], L[-k:] = 0.0, 0.0
        L[self.WB_N // 2 - 4:self.WB_N // 2 + 5] = 0.0
        return L

    def _band_moved(self, ref, now_shape, step):
        """Has the band in the snapshot moved by the tuning step since ref? None when it can't
        tell (a step past 40% of the band, or no stations to see)."""
        s = int(round(-step / (self.samp_rate / self.WB_N)))
        if ref is None or now_shape is None or s == 0 or abs(s) > 0.4 * self.WB_N or np.count_nonzero(ref) < 3:
            return None
        a, b = (ref[:-s], now_shape[s:]) if s > 0 else (ref[-s:], now_shape[:s])

        def cos(u, v):
            d = math.sqrt(float(np.dot(u, u)) * float(np.dot(v, v)))
            return float(np.dot(u, v)) / d if d > 0 else 0.0
        moved, same = cos(a, b), cos(ref, now_shape)
        return moved > 0.3 and moved > same + 0.15

    def _tuning(self, now, fresh):
        """The tuning mute (TUNE_*): wait for the new frequency, then for its carrier estimate and
        a C/N reading, then fade in."""
        t = self._tune
        if t is None:
            return
        if t['arrived'] is None:
            moved = self._band_moved(t['ref'], self._wb_shape, t['step']) if fresh else False
            jump = (moved is None and t['car0'] and self._car_pow and
                    abs(10 * math.log10(max(self._car_pow, 1e-20) / t['car0'])) >= self.TUNE_JUMP_DB)
            if moved or jump or now - t['t'] >= self.TUNE_MAX_S:
                t['arrived'] = now
                self._blank_until = now + self.TUNE_HOLD_S
                self._car_fast_until = now + self.TUNE_HOLD_S + self.CAR_FAST_FOR_S
                self.snap_wb_keep.set_n(self._wb_keep_n)
            return
        if t['fade0'] is None:
            if now >= t['arrived'] + self.TUNE_HOLD_S and (self._cnr_slow is not None or not self._n0_hz):
                t['fade0'] = now
            return
        x = min(1.0, (now - t['fade0']) / self.TUNE_FADE_S)
        self._tune_k = math.sin(0.5 * math.pi * x) ** 2
        if x >= 1.0:
            self._tune = None
        self._apply_gain()

    def _quiet(self, dt):
        """Bring the audio down as the C/N falls toward nothing there (QUIET_CNR_DB); after a retune
        straight to where the first reading says (the sound is muted until then)."""
        if self._cnr_slow is None:                        # just tuned: as it was until measured
            return
        if self._tune is not None:
            dt = 1e3
        lo, hi = self.QUIET_CNR_DB
        frac = min(max((self._cnr_slow - lo) / (hi - lo), 0.0), 1.0)
        if self.squelch.level:                           # the squelch decides, all or nothing
            frac = 1.0
        target = 10 ** (-self.QUIET_DB * (1.0 - frac) / 20)
        k = self._quiet_k + (1 - math.exp(-max(dt, 0.0) / self.QUIET_S)) * (target - self._quiet_k)
        if abs(target - k) < 2e-3:
            k = target
        if k != self._quiet_k:
            self._quiet_k = k
            self._apply_gain()

    def set_noise_reduction(self, on):
        """Noise reduction (NR_*): on, or an exact pass-through (still one frame late)."""
        with self._lock:
            self.nr_on = bool(on)
            self.nr.core.depth_db = self._nr_depth()

    def _nr_depth(self):
        """How far the noise reduction may go now: NR_DEPTH_DB, eased off on a clean signal
        (NR_EASE_CNR_DB); none while it's off."""
        if not self.nr_on:
            return 0.0
        if self._cnr_slow is None:
            return self.NR_DEPTH_DB
        lo, hi = self.NR_EASE_CNR_DB
        return self.NR_DEPTH_DB * min(max((hi - self._cnr_slow) / (hi - lo), 0.0), 1.0)

    @property
    def nr_reduction_db(self):
        """What the noise reduction takes off L+R just now, averaged over the station's width (dB)."""
        return self.nr.core.reduction_db if self.nr_on else 0.0

    def set_hum_filter(self, on):
        """Hum filter (HUM_*): notches where the finder hears mains hum, or none."""
        with self._lock:
            self.hum_on = bool(on)
            self._hum_update()

    def set_restore_highs(self, on):
        """Restore highs: 10.2 to 12.5 kHz made up from the band below, on a full-width station."""
        with self._lock:
            self.restore_on = bool(on)

    def _restore_taps(self, lo, hi):
        """A complex band-pass, lo to hi Hz, positive frequencies only, at a gain of 2: the band's
        analytic signal (the positive half alone is half the band: its real part half as loud)."""
        n, m = self.RESTORE_TAPS, (self.RESTORE_TAPS - 1) // 2
        k = np.arange(n) - m
        half = (hi - lo) / 2 / self.audio_rate
        h = 2 * half * np.sinc(2 * half * k) * np.kaiser(n, 7.0)
        h = 2.0 * h / np.sum(h) * np.exp(2j * np.pi * (lo + hi) / 2 / self.audio_rate * k)
        return [complex(v) for v in h]

    def _restore(self, dt):
        """The AM enhancer (once 'restore highs'): whether, and how much (RESTORE_*); 10.2 kHz stations
        only (10 kHz spacing): to 12.5 kHz, or with the Wide key on a station sending all 12 kHz
        (station_reach), to 15."""
        wide = self.AM_WIDE_HZ
        full = (self.restore_on and self.spacing == self.SPACING_HZ and self.station_set
                and (self.station_hz or 0.0) >= wide and self._cnr_slow is not None)
        reach = full and self.wide and self.station_reach and self.bw >= self.xwide_hz
        on = full and ((self.bw >= wide and not self.wide) or reach)
        frac = 0.0
        if on:
            lo, hi = self.RESTORE_CNR_DB
            frac = min(max((self._cnr_slow - lo) / (hi - lo), 0.0), 1.0)
            edge = self.xwide_hz if reach else wide
            band = (edge, self.RESTORE_WIDE_TOP_HZ if reach else self.RESTORE_TOP_HZ)
            if self.restore_band != band:
                self.restore_band = band               # the band under it, shifted up by half the width
                taps = self._restore_taps(edge / 2, edge / 2 + band[1] - band[0])
                for ch in ('l', 'r'):
                    getattr(self, f"rbp_{ch}").set_taps(taps)
                    getattr(self, f"rrot_{ch}").set_phase_inc(2 * math.pi * (edge / 2) / self.audio_rate)
        k = self._restore_k + (1 - math.exp(-max(dt, 0.0) / 0.3)) * (frac - self._restore_k)
        if abs(frac - k) < 2e-3:
            k = frac
        if k != self._restore_k:
            self._restore_k = k
            g = k * 10 ** (self.RESTORE_DB / 20)
            for ch in ('l', 'r'):
                getattr(self, f"rk_{ch}").set_k(g)

    def _measure_squelched(self):
        """The C/N with the squelch on, from its own look at the channel (a carrier off frequency
        counts). Between transmissions the readings show an empty channel, but what follows the C/N
        (the hiss reduction, the filter) keeps the last one's, ready for the next."""
        q, heard = self.squelch.core.cn_db, self.squelch_open
        self._note_cnr(q)
        if self._cnr_slow is None:
            self._cnr_slow = self.SQ_START_DB
        if heard:
            self._cnr_slow = q if not self._sq_was else self._cnr_slow + 0.1 * (q - self._cnr_slow)
        self._sq_was = heard
        self.cnr_db = self.raw_cnr_db = self.pre_cnr_db = self.spec_snr_db = self._cnr_slow if heard else q

    def _measure(self, now):
        self._detector_update(now, self.sync.core.carrier)    # the carrier through the narrow filter
        # carrier-to-noise, 20 ms windows
        cp = self.car_probe.level()
        if cp != self._last_car:
            self._last_car = cp
            C = cp / (self._win * self._win)
            self._car_pow = C
            self.channel_dbfs = 10 * math.log10(max(C, 1e-15))
            if self._n0_hz and now >= self._blank_until:
                q = 10 * math.log10(max(C, 1e-20) / (self._n0_hz * 1e4))
                q = min(max(q, -10.0), 80.0)
                if self.squelch.level:
                    self._measure_squelched()
                else:
                    self._note_cnr(q)
                    self._cnr_slow = q if self._cnr_slow is None else self._cnr_slow + 0.1 * (q - self._cnr_slow)
                    self.cnr_db = self.raw_cnr_db = self.pre_cnr_db = self.spec_snr_db = self._cnr_slow

        # channel spectrum: carrier offset, adjacent carriers
        ch = self.snap_ch.level()
        if len(ch) == self.CH_N and (self._last_ch is None or ch[0] != self._last_ch) \
                and np.any(np.asarray(ch)):
            self._last_ch = ch[0]
            X = np.abs(np.fft.fftshift(np.fft.fft(np.asarray(ch) * self._hann))) ** 2 / self._hann_wp
            on, heard = self.squelch.level > 0, self.squelch_open
            self._psd = X if self._psd is None or (on and not self._sq_was) else 0.7 * self._psd + 0.3 * X
            fr, P = self._fr, self._psd
            if on:                                       # one look: a transmission's first must do
                P = X
            near = np.where(np.abs(fr) < (self.SQ_REACH_HZ if on else 400))[0]
            i = near[np.argmax(P[near])]
            if 0 < i < len(P) - 1:                       # parabolic peak
                a, b, c = np.log(P[i - 1] + 1e-30), np.log(P[i] + 1e-30), np.log(P[i + 1] + 1e-30)
                d = 0.5 * (a - c) / (a - 2 * b + c) if (a - 2 * b + c) != 0 else 0.0
                off = fr[i] + d * (fr[1] - fr[0])
            else:
                off = fr[i]
            self.carrier_hz = off
            own = P[i]
            if on:                                       # a transmission: put right at once if it's far off
                clear = own > self.SQ_CLEAR * float(np.median(P[np.abs(fr) < self.SQ_REACH_HZ]))
                steer = off if clear and abs(off) > self.SQ_OFF_HZ and self._sq_steered else 0.0
                self._sq_steered = not steer             # (the next look may still be from before it)
            else:
                steer = 0.5 * off if abs(off) > 0.5 else 0.0
            if now >= self._blank_until and steer:       # steer the coarse correction
                self._rot_hz += steer
                self.rot.set_phase_inc(-2 * math.pi * self._rot_hz / self.ch_rate)
            if now >= self._blank_until:
                self._neighbours(now, P, own)
            if self._n0_hz and now >= self._blank_until and (not on or heard):
                self._measure_edge(now, P)
                self._measure_reach(now, P)
                self._nr_floor(P)
            self.locked = bool(self.pll.lock_detector()) if hasattr(self.pll, 'lock_detector') else True
        if self.squelch.level:                          # (TUNED: somebody is there)
            self.locked = self.squelch_open

        # IF bandwidth
        if not self.wide and self.if_mode == 'auto' and self._cnr_slow is not None and now >= self._blank_until:
            tgt = np.interp(self._cnr_slow, [t[0] for t in self.bw_table], [t[1] for t in self.bw_table])
            for lvl, lim in self.adj_table:
                if self.adj_db >= lvl:
                    tgt = min(tgt, lim)
            if self.station_hz and not self.squelch.level:   # no wider than the station sends (a few
                # words don't tell: with the squelch on it goes by the C/N)
                tgt = min(tgt, self.station_hz)
            tgt = float(min(max(tgt, self.AM_MIN_HZ), self.auto_ceiling))
            dt = 0.02
            rate = self.BW_SLEW_IN if tgt < self._bw_cur else self.BW_SLEW_OUT
            self._bw_cur += max(-rate * dt, min(rate * dt, tgt - self._bw_cur))
            if abs(self._bw_cur - self.bw) >= self.BW_STEP or \
                    (self._bw_cur >= self.wide_hz) != (self.bw >= self.wide_hz):
                self._apply_bw(self._bw_cur)

        # C-QUAM pilot: 25 Hz in L-R, a second at a time
        pv = self.pil_probe.level()
        if len(pv) == 1024 and (self._last_pil is None or pv[0] != self._last_pil) and np.any(np.asarray(pv)):
            self._last_pil = pv[0]
            x = np.asarray(pv)
            w = np.hanning(len(x))
            Y = np.abs(np.fft.rfft((x - np.mean(x)) * w, 8 * len(x)))      # zero-padded: 25 Hz lands on a bin,
            f = np.fft.rfftfreq(8 * len(x), 1 / 1000.0)                     # not between two (1.8 dB low before)
            nb = np.median(Y[((f > 4) & (f < 11.5)) | ((f > 19) & (f < 21.5)) | ((f > 31) & (f < 45))])

            def line_at(f0):
                m = (f > f0 - 2.5) & (f < f0 + 2.5)
                i = int(np.argmax(Y[m]))
                pk = Y[m][i]
                side = Y[(np.abs(f - f0) > 3.0) & (np.abs(f - f0) < 4.5)].max()
                if abs(f[m][i] - f0) > self.PILOT_TOL_HZ or pk < side * 10 ** (self.PILOT_LINE_DB / 20):
                    return 0.0
                return pk
            pk25, pk15 = line_at(25.0), line_at(15.0)
            lv25, lv15 = 2 * pk25 / np.sum(w) / self._pil_gain, 2 * pk15 / np.sum(w) / self._pil_gain15
            r25, r15 = (20 * math.log10(max(p, 1e-12) / max(nb, 1e-12)) for p in (pk25, pk15))
            ok = lambda lv, r: lv >= self.PILOT_MIN and r >= self.PILOT_RATIO_DB
            if self.stereo_mode == 'auto':                  # like the multi-system radios: the pilot picks
                was = self.stereo_system
                if ok(lv15, r15) and (not ok(lv25, r25) or lv15 > lv25):
                    self.stereo_system = 'kahn'
                elif ok(lv25, r25):
                    self.stereo_system = 'cquam'
                if self.stereo_system != was:
                    self._apply_decoder()
            kahn = self.stereo_system == 'kahn'
            self.pilot_level, self.pilot_ratio_db = (lv15, r15) if kahn else (lv25, r25)
            present = self.pilot_level >= self.PILOT_MIN and self.pilot_ratio_db >= self.PILOT_RATIO_DB
            gone = self.pilot_level < self.PILOT_MIN * 0.5 or self.pilot_ratio_db < self.PILOT_RATIO_DB - 4
            if present and now >= self._blank_until:
                self._pil_hits = min(self._pil_hits + 1, 3)
            elif gone:
                self._pil_hits = max(self._pil_hits - 1, 0)
            if self._pil_hits >= 2:
                self.pilot_on = True
            elif self._pil_hits == 0:
                self.pilot_on = False

        # (An add-on that reports the station as mono no longer holds stereo off: a pilot this
        # receiver hears wins, so a false report can't lock out a real stereo station.)

        # stereo blend: only with the pilot, and as the carrier-to-noise allows
        tb = 0.0
        if self.pilot_on and self._cnr_slow is not None and not self.force_mono:
            tb = (self._cnr_slow - self.STEREO_MONO_DB) / (self.STEREO_FULL_DB - self.STEREO_MONO_DB)
            tb = min(max(tb, 0.0), 1.0) if self.stereo_blend else 1.0
        self.current_blend += max(-0.04, min(0.04, tb - self.current_blend))
        self.blend_k.set_k(self.current_blend)
        self.glitch.core.counting = self.current_blend > 0     # a glitch is news only in stereo
        self.stereo_indicator = self.pilot_on and self.current_blend >= 0.3
        self._nr_update()
        self._hum_update()

    def _hum_update(self):
        """Notches on the lines the hum finder names (HUM_*). A notch keeps its line while that's
        named, so it's re-tuned (which restarts it) only when its line comes, goes or moves."""
        mains, hz, lines = self.hum_find.core.result
        want = [f for f, _ in lines][:self.HUM_MAX] if self.hum_on else []
        self.hum_mains = hz if want else None
        new = [None] * self.HUM_MAX
        for i, f in enumerate(self.hum_notches):           # each notch to the line it's on, if named
            near = [w for w in want if f is not None and abs(w - f) < 1.0]
            if near:
                want.remove(near[0])
                new[i] = f if abs(near[0] - f) < self.HUM_MOVE_HZ else near[0]
        for w in want:
            new[new.index(None)] = w
        for i, (was, f) in enumerate(zip(self.hum_notches, new)):
            if was != f:
                b, a = notch_taps(f, self.HUM_NOTCH_HZ, self.ch_rate)
                self.hum_s[i].set_taps(b, a)
                self.hum_d[i].set_taps(b, a)
        self.hum_notches = new

    def _nr_floor(self, P):
        """The noise beside the station (NR_LOCAL_MAX): the weaker side's mean over EDGE_BEYOND_HZ,
        the channel filter's droop there taken out, over the band's floor."""
        side = min(float(np.mean(P[self._nr_beyond])), float(np.mean(P[self.CH_N - self._nr_beyond])))
        r = side / self._nr_h2_beyond / (self._n0_hz * self.ch_rate)
        self._nr_local = min(max(r, 1.0), self.NR_LOCAL_MAX)

    def _nr_update(self):
        """Tell the noise reducer the hiss to expect in L+R and L-R: the noise density over the
        carrier's power (from the C/N reading, 10 kHz in it), raised to the floor beside the
        station, through the channel and IF filters; half of it lands in each detected part (L+R
        the in-phase, L-R the quadrature). Nothing to take off while the C/N is unknown."""
        core = self.nr.core
        core.set_stereo(self.current_blend > 0)
        depth = self._nr_depth()                        # (eased off as the signal cleans up)
        if depth != core.depth_db:
            core.depth_db = depth
        if self._cnr_slow is None:
            if np.any(core.noise):
                core.set_noise(np.zeros(len(core.f)))
            return
        if self._nr_bw != self.bw:
            h = np.asarray(self._lp_taps(self.bw))
            k = np.arange(len(h))
            self._nr_hif = np.abs(np.exp(-2j * np.pi * np.outer(core.f, k) / self.ch_rate) @ h) ** 2
            self._nr_bw = self.bw
        n = 10 ** (-self._cnr_slow / 10) / 1e4 * self._nr_local
        core.set_noise(0.5 * n * self._nr_h2 * self._nr_hif)
