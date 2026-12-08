"""
radio/ui/bandplan.py - the bands behind the Bands panel, and the modes they're played in
=========================================================================================
Each band key tunes to a band: its edges, its tuning step, the mode it's usually heard in,
and the parts of it with a usual mode of their own (the CW end of an amateur band, say).
Picking a band, or tuning into one of those parts, picks that mode; where there's no usual
mode, the radio stays in the one it's in.

Seven regions (Settings > Region, set_region): the Americas (ITU Region 2, US channel plans and
amateur privileges), Europe & Africa and the UK & Ireland (Region 1), Asia-Pacific, Japan,
Australia and New Zealand (Region 3), each simplified to where each mode is usually heard. The
shortwave broadcast bands are the same everywhere; BANDS, BY_KEY and HOME are the region's.

Modes, and the receiver each needs (the receivers declare BAND = 'AM', 'FM', ...):

    AM     AM                        receiver 'AM'
    SAM_U  synchronous AM, upper     receiver 'HF' (in this order, AM's key steps AM, SAM_U, SAM_L)
    SAM_L  synchronous AM, lower     receiver 'HF'
    FM     broadcast FM (+/-75 kHz)  receiver 'FM'
    NFM    narrow FM (+/-5 kHz)      receiver 'NFM'  (FM's key steps FM, NFM, NFM2)
    NFM2   narrow FM (+/-2.5 kHz)    receiver 'NFM'
    USB    upper sideband            receiver 'HF'   (SSB's key steps USB, LSB)
    LSB    lower sideband            receiver 'HF'
    CW     Morse                     receiver 'HF'
"""
from collections import namedtuple

MODES = ('AM', 'SAM_U', 'SAM_L', 'FM', 'NFM', 'NFM2', 'USB', 'LSB', 'CW')
MODE_RX = {'AM': 'AM', 'SAM_U': 'HF', 'SAM_L': 'HF', 'FM': 'FM', 'NFM': 'NFM', 'NFM2': 'NFM',
           'USB': 'HF', 'LSB': 'HF', 'CW': 'HF'}
MODE_KEYS = ('AM', 'FM', 'SSB', 'CW')                   # the mode keys on the tuner
KEY_MODES = {'AM': ('AM', 'SAM_U', 'SAM_L'), 'FM': ('FM', 'NFM', 'NFM2'), 'SSB': ('USB', 'LSB'),
             'CW': ('CW',)}
MODE_KEY = {m: k for k, ms in KEY_MODES.items() for m in ms}
MODE_LEGEND = {'AM': 'AM', 'SAM_U': 'AM', 'SAM_L': 'AM', 'FM': 'FM', 'NFM': 'FM', 'NFM2': 'FM',
               'USB': 'USB', 'LSB': 'LSB', 'CW': 'CW'}
MODE_TEXT = {'AM': 'AM', 'SAM_U': 'SYNC AM USB', 'SAM_L': 'SYNC AM LSB', 'FM': 'FM',
             'NFM': 'FM NARROW', 'NFM2': 'FM NARROW 2.5', 'USB': 'USB', 'LSB': 'LSB', 'CW': 'CW'}
DATA_MODES = ('AM', 'SAM_U', 'SAM_L', 'FM')             # can carry station data (RDS, PMDS...)
FINE_STEP = {'AM': 100, 'SAM_U': 10, 'SAM_L': 10, 'FM': 5000, 'NFM': 500, 'NFM2': 500,   # Hz, Fine tune
             'USB': 10, 'LSB': 10, 'CW': 10}
MODE_STEP = {'USB': 100, 'LSB': 100, 'CW': 100}         # Hz: the tuning keys' step, where finer than the band's
# The HF receiver's filters (Hz), stepped by the Width key, and where each mode starts
FILTERS = {'USB': (1800, 2400, 2700, 3000), 'LSB': (1800, 2400, 2700, 3000), 'CW': (250, 500, 1000, 2400),
           'SAM_U': (3000, 4500, 6000, 8000), 'SAM_L': (3000, 4500, 6000, 8000)}
DEFAULT_FILTER = {'USB': 2700, 'LSB': 2700, 'CW': 500, 'SAM_U': 4500, 'SAM_L': 4500}

# group: (title on the panel, its row)
GROUPS = {'shortwave': ('SHORTWAVE (METRES)', 0), 'broadcast': ('BROADCAST', 0),
          'amateur': ('AMATEUR (METRES)', 1), 'public': ('PUBLIC SERVICE', 2),
          'personal': ('PERSONAL', 2)}

Band = namedtuple('Band', 'key label group name lo hi step mode parts origin ranges offsets channels')
# key: unique id; label: on the key; name: on the display; lo, hi, step in Hz; mode: usual mode
# (or None); parts: ((lo, hi, mode), ...) with a usual mode of their own; origin: the channel
# raster starts here (FM's odd tenths), else lo; ranges: for a key that steps through ranges
# ((lo, hi, step, name), ...); offsets: repeater offsets ((lo, hi, Hz), ...); channels: a
# channelized band's channels in number order ((label, Hz, repeater offset Hz), ...): tuning
# steps channel to channel, and the CH digits show the channel


def _b(key, label, group, name, lo, hi, step, mode, parts=(), origin=None, ranges=(), offsets=(), channels=()):
    return Band(key, label, group, name, lo, hi, step, mode, tuple(parts), lo if origin is None else origin,
                tuple(ranges), tuple(offsets), tuple(channels))


def _chans(pairs, offsets=None):
    offsets = offsets or {}
    return tuple((str(n), round(f * 1e6, 1), offsets.get(n, 0.0)) for n, f in pairs)


# US channel plans
CB_CHANNELS = _chans(enumerate((26.965, 26.975, 26.985, 27.005, 27.015, 27.025, 27.035, 27.055, 27.065, 27.075,
                                27.085, 27.105, 27.115, 27.125, 27.135, 27.155, 27.165, 27.175, 27.185, 27.205,
                                27.215, 27.225, 27.255, 27.235, 27.245, 27.265, 27.275, 27.285, 27.295, 27.305,
                                27.315, 27.325, 27.335, 27.345, 27.355, 27.365, 27.375, 27.385, 27.395, 27.405), 1))
FRS_CHANNELS = _chans(enumerate((462.5625, 462.5875, 462.6125, 462.6375, 462.6625, 462.6875, 462.7125,
                                 467.5625, 467.5875, 467.6125, 467.6375, 467.6625, 467.6875, 467.7125,
                                 462.5500, 462.5750, 462.6000, 462.6250, 462.6500, 462.6750, 462.7000, 462.7250), 1),
                      offsets={n: 5e6 for n in range(15, 23)})       # GMRS repeaters on 15-22: input +5 MHz
WX_CHANNELS = _chans(enumerate((162.550, 162.400, 162.475, 162.425, 162.450, 162.500, 162.525), 1))
MURS_CHANNELS = _chans(enumerate((151.820, 151.880, 151.940, 154.570, 154.600), 1))
# marine VHF, US: the simplex channels (18 for 18A and so on: the CH digits hold two), and the
# coast station's side of the duplex ones (what you hear from shore)
MARINE_CHANNELS = _chans((
    (6, 156.300), (8, 156.400), (9, 156.450), (10, 156.500), (11, 156.550), (12, 156.600), (13, 156.650),
    (14, 156.700), (16, 156.800), (17, 156.850), (18, 156.900), (19, 156.950), (20, 161.600), (21, 157.050),
    (22, 157.100), (23, 157.150), (24, 161.800), (25, 161.850), (26, 161.900), (27, 161.950), (28, 162.000),
    (63, 156.175), (65, 156.275), (66, 156.325), (67, 156.375), (68, 156.425), (69, 156.475), (70, 156.525),
    (71, 156.575), (72, 156.625), (73, 156.675), (74, 156.725), (77, 156.875), (78, 156.925), (79, 156.975),
    (80, 157.025), (81, 157.075), (82, 157.125), (83, 157.175), (84, 161.825), (85, 161.875), (86, 161.925),
    (87, 157.375), (88, 157.425)))


def _tv_sound(n):
    """US TV channel n's sound carrier, MHz: 5.75 MHz above the channel's lower edge (the picture's
    carrier 1.25 MHz up, the sound's 4.5 MHz above it). Channels are 6 MHz wide: 2-4 from 54 MHz,
    5-6 from 76 (72-76 MHz is something else), 7-13 from 174, 14 up from 470."""
    edge = (54 + 6 * (n - 2) if n <= 4 else 76 + 6 * (n - 5) if n <= 6 else
            174 + 6 * (n - 7) if n <= 13 else 470 + 6 * (n - 14))
    return edge + 5.75


# TV: 2 to 36. Analog (NTSC) TV is gone, and since the 600 MHz auction channels 38 up are mobile
# phone spectrum (37 was always radio astronomy's); the radio hears a channel's sound, FM like a
# broadcast station's but +/-25 kHz (BTSC stereo with that add-on). Its own transmitters, or
# what's left on the air (FM6 stations on 87.75 MHz, beside their digital picture). Analog only:
# digital TV (ATSC) carries its sound in the data of the whole 6 MHz channel, more than an RTL-SDR
# takes in (2.4 Msps).
TV_CHANNELS = _chans((n, _tv_sound(n)) for n in range(2, 37))


k, M = 1e3, 1e6
# the 2 m repeater sub-bands (US): input below the output on 145.1-145.5 and 146.6-147.0
_2M_OFF = ((145.1 * M, 145.5 * M, -600 * k), (146.0 * M, 146.4 * M, 600 * k), (146.6 * M, 147.0 * M, -600 * k),
           (147.0 * M, 147.4 * M, 600 * k))

_AMERICAS = (
    # ---- shortwave broadcast (ITU), AM, 5 kHz channels
    _b('SW120', '120', 'shortwave', '120 m BROADCAST', 2300 * k, 2495 * k, 5 * k, 'AM'),
    _b('SW90', '90', 'shortwave', '90 m BROADCAST', 3200 * k, 3400 * k, 5 * k, 'AM'),
    _b('SW75', '75', 'shortwave', '75 m BROADCAST', 3900 * k, 4000 * k, 5 * k, 'AM'),
    _b('SW60', '60', 'shortwave', '60 m BROADCAST', 4750 * k, 5060 * k, 5 * k, 'AM'),
    _b('SW49', '49', 'shortwave', '49 m BROADCAST', 5900 * k, 6200 * k, 5 * k, 'AM'),
    _b('SW41', '41', 'shortwave', '41 m BROADCAST', 7200 * k, 7450 * k, 5 * k, 'AM'),
    _b('SW31', '31', 'shortwave', '31 m BROADCAST', 9400 * k, 9900 * k, 5 * k, 'AM'),
    _b('SW25', '25', 'shortwave', '25 m BROADCAST', 11600 * k, 12100 * k, 5 * k, 'AM'),
    _b('SW22', '22', 'shortwave', '22 m BROADCAST', 13570 * k, 13870 * k, 5 * k, 'AM'),
    _b('SW19', '19', 'shortwave', '19 m BROADCAST', 15100 * k, 15800 * k, 5 * k, 'AM'),
    _b('SW16', '16', 'shortwave', '16 m BROADCAST', 17480 * k, 17900 * k, 5 * k, 'AM'),
    _b('SW15', '15', 'shortwave', '15 m BROADCAST', 18900 * k, 19020 * k, 5 * k, 'AM'),
    _b('SW13', '13', 'shortwave', '13 m BROADCAST', 21450 * k, 21850 * k, 5 * k, 'AM'),
    _b('SW11', '11', 'shortwave', '11 m BROADCAST', 25670 * k, 26100 * k, 5 * k, 'AM'),
    # ---- broadcast
    _b('LW', 'LW', 'broadcast', 'LONG WAVE', 153 * k, 279 * k, 9 * k, 'AM'),
    _b('MW', 'MW', 'broadcast', 'MEDIUM WAVE', 530 * k, 1710 * k, 10 * k, 'AM'),
    _b('FM', 'FM', 'broadcast', 'FM BROADCAST', 87.5 * M, 107.9 * M, 200 * k, 'FM'),
    _b('TV', 'TV', 'broadcast', 'NTSC TV SOUND', 54 * M, 608 * M, 10 * k, 'FM',  # off a channel: 10 kHz steps
       ranges=((54 * M, 88 * M, 10 * k, 'NTSC TV VHF LOW'),                     # (stations sat 10 kHz off,
               (174 * M, 216 * M, 10 * k, 'NTSC TV VHF HIGH'),                  # against co-channel beats)
               (470 * M, 608 * M, 10 * k, 'NTSC TV UHF')),
       channels=TV_CHANNELS),
    # ---- amateur (US privileges, simplified: CW at the bottom, then phone)
    _b('HAM160', '160', 'amateur', '160 m AMATEUR', 1800 * k, 2000 * k, 1 * k, 'LSB',
       parts=((1800 * k, 1840 * k, 'CW'),)),
    _b('HAM80', '80', 'amateur', '80 m AMATEUR', 3500 * k, 4000 * k, 1 * k, 'LSB',
       parts=((3500 * k, 3600 * k, 'CW'),)),
    _b('HAM60', '60', 'amateur', '60 m AMATEUR', 5330.5 * k, 5406.5 * k, 0.5 * k, 'USB'),
    _b('HAM40', '40', 'amateur', '40 m AMATEUR', 7000 * k, 7300 * k, 1 * k, 'LSB',
       parts=((7000 * k, 7125 * k, 'CW'),)),
    _b('HAM30', '30', 'amateur', '30 m AMATEUR', 10100 * k, 10150 * k, 0.5 * k, 'CW'),
    _b('HAM20', '20', 'amateur', '20 m AMATEUR', 14000 * k, 14350 * k, 1 * k, 'USB',
       parts=((14000 * k, 14150 * k, 'CW'),)),
    _b('HAM17', '17', 'amateur', '17 m AMATEUR', 18068 * k, 18168 * k, 1 * k, 'USB',
       parts=((18068 * k, 18110 * k, 'CW'),)),
    _b('HAM15', '15', 'amateur', '15 m AMATEUR', 21000 * k, 21450 * k, 1 * k, 'USB',
       parts=((21000 * k, 21200 * k, 'CW'),)),
    _b('HAM12', '12', 'amateur', '12 m AMATEUR', 24890 * k, 24990 * k, 1 * k, 'USB',
       parts=((24890 * k, 24930 * k, 'CW'),)),
    _b('HAM10', '10', 'amateur', '10 m AMATEUR', 28000 * k, 29700 * k, 1 * k, 'USB',
       parts=((28000 * k, 28300 * k, 'CW'), (29000 * k, 29200 * k, 'AM'), (29500 * k, 29700 * k, 'NFM')),
       offsets=((29620 * k, 29680 * k, -100 * k),)),
    _b('HAM6', '6', 'amateur', '6 m AMATEUR', 50 * M, 54 * M, 5 * k, 'NFM',
       parts=((50.0 * M, 50.1 * M, 'CW'), (50.1 * M, 50.6 * M, 'USB')),
       offsets=((52.8 * M, 54.0 * M, -1 * M), (51.6 * M, 52.0 * M, -500 * k))),
    _b('HAM2', '2', 'amateur', '2 m AMATEUR', 144 * M, 148 * M, 5 * k, 'NFM',
       parts=((144.0 * M, 144.1 * M, 'CW'), (144.1 * M, 144.3 * M, 'USB')), offsets=_2M_OFF),
    _b('HAM125', '1.25', 'amateur', '1.25 m AMATEUR', 222 * M, 225 * M, 5 * k, 'NFM',
       parts=((222.0 * M, 222.05 * M, 'CW'), (222.05 * M, 222.15 * M, 'USB')),
       offsets=((223.85 * M, 225.0 * M, -1.6 * M),)),
    _b('HAM70', '70cm', 'amateur', '70 cm AMATEUR', 420 * M, 450 * M, 5 * k, 'NFM',
       parts=((432.0 * M, 432.07 * M, 'CW'), (432.07 * M, 433.0 * M, 'USB')),
       offsets=((442 * M, 445 * M, 5 * M), (447 * M, 450 * M, -5 * M))),
    _b('HAM33', '33cm', 'amateur', '33 cm AMATEUR', 902 * M, 928 * M, 12.5 * k, 'NFM',
       parts=((903.0 * M, 903.1 * M, 'CW'), (903.1 * M, 903.4 * M, 'USB')),
       offsets=((927 * M, 928 * M, -25 * M),)),
    _b('HAM23', '23cm', 'amateur', '23 cm AMATEUR', 1240 * M, 1300 * M, 25 * k, 'NFM',
       parts=((1296.0 * M, 1296.05 * M, 'CW'), (1296.05 * M, 1296.3 * M, 'USB')),
       offsets=((1282 * M, 1288 * M, -12 * M),)),
    # ---- public service
    _b('AIR', 'Air', 'public', 'AIR BAND', 118 * M, 137 * M, 25 * k, 'AM'),
    _b('MARINE', 'Marine', 'public', 'MARINE VHF', 156.0 * M, 162.025 * M, 25 * k, 'NFM',
       channels=MARINE_CHANNELS),
    _b('WX', 'Weather', 'public', 'NOAA WEATHER', 162.400 * M, 162.550 * M, 25 * k, 'NFM', channels=WX_CHANNELS),
    _b('PUBLIC', 'Police/Fire', 'public', 'PUBLIC SAFETY', 150.8 * M, 174 * M, 12.5 * k, 'NFM2',
       ranges=((150.8 * M, 174 * M, 12.5 * k, 'PUBLIC SAFETY VHF'),
               (450 * M, 470 * M, 12.5 * k, 'PUBLIC SAFETY UHF'),
               (851 * M, 869 * M, 12.5 * k, 'PUBLIC SAFETY 800'))),
    # ---- personal
    _b('CB', 'CB', 'personal', 'CB', 26.965 * M, 27.405 * M, 10 * k, 'AM', channels=CB_CHANNELS),
    _b('FRS', 'FRS/GMRS', 'personal', 'FRS / GMRS', 462.5500 * M, 467.7250 * M, 12.5 * k, 'NFM',
       origin=462.5500 * M, channels=FRS_CHANNELS),
    _b('MURS', 'MURS', 'personal', 'MURS', 151.820 * M, 154.600 * M, 5 * k, 'NFM', channels=MURS_CHANNELS),
)

# Where a band starts the first time its key is pressed (else its bottom edge): a calling
# or watch channel, or where its phone part begins.
_AMERICAS_HOME = {'FM': 90.5 * M, 'MW': 1000 * k, 'HAM160': 1900 * k, 'HAM80': 3850 * k, 'HAM40': 7200 * k,
        'HAM20': 14200 * k, 'HAM17': 18130 * k, 'HAM15': 21300 * k, 'HAM12': 24950 * k, 'HAM10': 28400 * k,
        'HAM6': 52.525 * M, 'HAM2': 146.52 * M, 'HAM125': 223.5 * M, 'HAM70': 446.0 * M,
        'HAM33': 927.5 * M, 'HAM23': 1294.5 * M, 'AIR': 118.0 * M, 'MARINE': 156.8 * M, 'WX': 162.55 * M,
        'CB': 27.185 * M, 'FRS': 462.5625 * M, 'MURS': 151.82 * M}


# ---------------------------------------------------------------------------
# Other regions (Settings > Region). The shortwave broadcast bands are the same everywhere (ITU);
# the rest follows each region's channel plans and amateur band plans (the IARU's for its ITU
# region, the national society's where a country differs), simplified as the Americas' are: where
# each mode is usually heard, and the usual repeater offsets where they're settled. A band a
# region doesn't have (MURS, NOAA weather, police and fire, which are digital nearly everywhere
# else) isn't offered there.
# ---------------------------------------------------------------------------

_SHORTWAVE = tuple(b for b in _AMERICAS if b.group == 'shortwave')
_LW = next(b for b in _AMERICAS if b.key == 'LW')


def _ham(key, label, name, lo, hi, step, mode, cw=None, more=(), offsets=()):
    """An amateur band: its CW part at the bottom (cw = (lo, hi)), then any other parts."""
    parts = ((cw[0], cw[1], 'CW'),) if cw else ()
    return _b(key, label, 'amateur', name, lo, hi, step, mode, parts=parts + tuple(more), offsets=offsets)


def _hf_hams(b160, b80, b40, cw160, cw80, cw40, cw17, cw12, am10, fm10, b60=True, mode160='LSB'):
    """The HF amateur bands: 160, 80, 60 (where it's allocated), 40 by region; 30 to 10 m the
    same worldwide, their CW parts by the region's band plan (cw17, cw12: where CW ends)."""
    out = [_ham('HAM160', '160', '160 m AMATEUR', b160[0], b160[1], 1 * k, mode160, cw=cw160),
           _ham('HAM80', '80', '80 m AMATEUR', b80[0], b80[1], 1 * k, 'LSB', cw=cw80)]
    if b60:                                    # WRC-15's 60 m band
        out.append(_ham('HAM60', '60', '60 m AMATEUR', 5351.5 * k, 5366.5 * k, 0.5 * k, 'USB'))
    out += [_ham('HAM40', '40', '40 m AMATEUR', b40[0], b40[1], 1 * k, 'LSB', cw=cw40),
            _ham('HAM30', '30', '30 m AMATEUR', 10100 * k, 10150 * k, 0.5 * k, 'CW'),
            _ham('HAM20', '20', '20 m AMATEUR', 14000 * k, 14350 * k, 1 * k, 'USB', cw=(14000 * k, 14070 * k)),
            _ham('HAM17', '17', '17 m AMATEUR', 18068 * k, 18168 * k, 1 * k, 'USB', cw=(18068 * k, cw17)),
            _ham('HAM15', '15', '15 m AMATEUR', 21000 * k, 21450 * k, 1 * k, 'USB', cw=(21000 * k, 21070 * k)),
            _ham('HAM12', '12', '12 m AMATEUR', 24890 * k, 24990 * k, 1 * k, 'USB', cw=(24890 * k, cw12)),
            _ham('HAM10', '10', '10 m AMATEUR', 28000 * k, 29700 * k, 1 * k, 'USB', cw=(28000 * k, 28070 * k),
                 more=((am10[0], am10[1], 'AM'), (fm10, 29700 * k, 'NFM')),
                 offsets=((29620 * k, 29680 * k, -100 * k),))]
    return out


def _vhf_hams(b6, fm6, off6, b2, step2, ssb2, off2, b70, cw70, ssb70, off70, b23, cw23, ssb23, off23,
              step70=12.5 * k, step23=25 * k):
    """6 m (SSB and CW at the bottom, FM above fm6), 2 m, 70 cm and 23 cm (FM, with CW and SSB
    parts), each with its repeater offsets."""
    return [_ham('HAM6', '6', '6 m AMATEUR', b6[0], b6[1], 5 * k, 'USB', cw=(50.0 * M, 50.1 * M),
                 more=((fm6, b6[1], 'NFM'),), offsets=off6),
            _ham('HAM2', '2', '2 m AMATEUR', b2[0], b2[1], step2, 'NFM', cw=(144.0 * M, ssb2[0]),
                 more=((ssb2[0], ssb2[1], 'USB'),), offsets=off2),
            _ham('HAM70', '70cm', '70 cm AMATEUR', b70[0], b70[1], step70, 'NFM', cw=cw70,
                 more=((cw70[1], ssb70, 'USB'),), offsets=off70),
            _ham('HAM23', '23cm', '23 cm AMATEUR', b23[0], b23[1], step23, 'NFM', cw=cw23,
                 more=((cw23[1], ssb23, 'USB'),), offsets=off23)]


def _air(step):
    return _b('AIR', 'Air', 'public', 'AIR BAND', 118 * M, 137 * M, step, 'AM')


def _marine_intl():
    """International marine VHF (ITU Radio Regulations Appendix 18): the simplex channels, and the
    coast station's side of the duplex ones (4.6 MHz above the ship's), as on the US table. 87
    and 88 as ship-to-ship (their coast sides carry AIS data); 75 and 76 are guard channels."""
    simplex = {6, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 67, 68, 69, 70, 71, 72, 73, 74, 77, 87, 88}
    pairs = []
    for n in list(range(1, 29)) + [n for n in range(60, 89) if n not in (75, 76)]:
        ship = 156.000 + 0.05 * n if n <= 28 else 156.025 + 0.05 * (n - 60)
        pairs.append((n, round(ship if n in simplex else ship + 4.6, 4)))
    return _b('MARINE', 'Marine', 'public', 'MARINE VHF', 156.0 * M, 162.025 * M, 25 * k, 'NFM',
              channels=_chans(pairs))


def _tv(system, chans, ranges):
    """A region's analog TV channels, each on its sound carrier, on the FM receiver; ranges
    ((lo MHz, hi MHz, name), ...): TV pressed again goes to the next; between them isn't TV."""
    lo, hi = ranges[0][0] * M, ranges[-1][1] * M
    rs = tuple((a * M, b * M, 10 * k, name) for a, b, name in ranges) if len(ranges) > 1 else ()
    name = f'{system} TV SOUND' if rs else ranges[0][2]
    return _b('TV', 'TV', 'broadcast', name, lo, hi, 10 * k, 'FM', ranges=rs, channels=chans)


# Analog TV channel plans, each channel on its sound carrier (MHz). PAL's sound is FM +/-50 kHz,
# 5.5 MHz above the picture (6.0 in the UK and Ireland); NTSC's +/-25 kHz, 4.5 above. The
# picture sits 1.25 MHz above the channel's lower edge everywhere. Channels now given to mobile
# phones are left off: in Europe, Asia and New Zealand 49 up (the 700 and 800 MHz bands), in
# Australia 52 up, in Japan 53 up.
_JAPAN_VHF = (90, 96, 102, 170, 176, 182, 188, 192, 198, 204, 210, 216)       # J1-J12: 7 and 8 overlap
JAPAN_TV = _chans([(n, e + 5.75) for n, e in zip(range(1, 13), _JAPAN_VHF)]
                  + [(n, 470 + 6 * (n - 13) + 5.75) for n in range(13, 53)])
CCIR_TV = _chans([(n, 47 + 7 * (n - 2) + 6.75) for n in (2, 3, 4)]               # E2-E4 (7 MHz)
                 + [(n, 174 + 7 * (n - 5) + 6.75) for n in range(5, 13)]          # E5-E12
                 + [(n, 470 + 8 * (n - 21) + 6.75) for n in range(21, 49)])       # UHF (8 MHz)
UK_TV = _chans((n, 470 + 8 * (n - 21) + 7.25) for n in range(21, 49))             # System I, UHF only
# Australia's VHF: 10 and 11 where they've been since 2001, and 12 added then (5A and 9A, a
# regional channel and a digital one, left off: the CH digits show numbers); UHF 7 MHz from 28
_AU_VHF = (46.25, 57.25, 64.25, 86.25, 95.25, 102.25, 175.25, 182.25, 189.25, 196.25, 210.25, 217.25, 224.25)
AU_TV = _chans([(n, v + 5.5) for n, v in zip(range(0, 13), _AU_VHF)]
               + [(n, 527.25 + 7 * (n - 28) + 5.5) for n in range(28, 52)])
_NZ_VHF = (45.25, 55.25, 62.25, 175.25, 182.25, 189.25, 196.25, 203.25, 210.25, 217.25, 224.25)
NZ_TV = _chans([(n, v + 5.5) for n, v in zip(range(1, 12), _NZ_VHF)]
               + [(n, 471.25 + 8 * (n - 21) + 5.5) for n in range(21, 49)])
_PAL_RANGES = ((47, 68, 'PAL TV VHF LOW'), (174, 230, 'PAL TV VHF HIGH'), (470, 694, 'PAL TV UHF'))

# Personal radio outside the Americas
CEPT_CB = CB_CHANNELS                           # Europe's 40 CB channels: the same frequencies, FM
UK_CB_CHANNELS = _chans((n, 27.60125 + 0.01 * (n - 1)) for n in range(1, 41))    # the UK's "27/81"
PMR446_CHANNELS = _chans((n, 446.00625 + 0.0125 * (n - 1)) for n in range(1, 17))
JAPAN_CB_CHANNELS = _chans(enumerate((26.968, 26.976, 27.040, 27.080, 27.088, 27.112, 27.120, 27.144), 1))
# Australia's UHF CB (New Zealand's PRS uses the same band): 80 channels 12.5 kHz apart, 1-40 on
# the old 25 kHz raster, 41-80 between them; 22 and 23 (telemetry) and 61-63 (reserved) left off.
# Repeaters output on 1-8 and 41-48, their inputs 750 kHz up (31-38, 71-78)
UHF_CB_CHANNELS = _chans([(n, 476.425 + 0.025 * (n - 1)) for n in range(1, 41) if n not in (22, 23)]
                         + [(n, 476.4375 + 0.025 * (n - 41)) for n in range(41, 81) if n not in (61, 62, 63)],
                         offsets={n: 0.75e6 for n in list(range(1, 9)) + list(range(41, 49))})


def _cb(name, chans, mode, lo=26.965 * M, hi=27.405 * M, step=10 * k, origin=None, key='CB', label='CB'):
    return _b(key, label, 'personal', name, lo, hi, step, mode, origin=origin, channels=chans)


_PMR446 = _b('PMR446', 'PMR446', 'personal', 'PMR446', 446.00625 * M, 446.19375 * M, 12.5 * k, 'NFM2',
             channels=PMR446_CHANNELS)
_UHF_CB_PLAN = dict(lo=476.425 * M, hi=477.4125 * M, step=12.5 * k, origin=476.425 * M)


_R1_HF = dict(b160=(1810 * k, 2000 * k), b80=(3500 * k, 3800 * k), b40=(7000 * k, 7200 * k),
              cw160=(1810 * k, 1838 * k), cw80=(3500 * k, 3570 * k), cw40=(7000 * k, 7040 * k),
              cw17=18095 * k, cw12=24915 * k, am10=(29000 * k, 29100 * k), fm10=29500 * k)
_R1_VHF = dict(b6=(50 * M, 52 * M), fm6=51.0 * M, off6=((51.81 * M, 52.0 * M, -600 * k),),
               b2=(144 * M, 146 * M), step2=12.5 * k, ssb2=(144.15 * M, 144.4 * M),
               off2=((145.6 * M, 145.8 * M, -600 * k),),
               b70=(430 * M, 440 * M), cw70=(432.0 * M, 432.1 * M), ssb70=432.4 * M,
               off70=((438.65 * M, 439.4375 * M, -7.6 * M),),
               b23=(1240 * M, 1300 * M), cw23=(1296.0 * M, 1296.15 * M), ssb23=1296.8 * M,
               off23=((1297.0 * M, 1297.5 * M, -6 * M),))
# the UK's 70 cm repeaters are the other way round from Europe's: outputs on 433.0-433.375, inputs
# 1.6 MHz up; and the 7.6 MHz pairs output around 430.8-431.0 with their inputs at 438.4-438.6
_UK_VHF = dict(_R1_VHF, off70=((430.8 * M, 431.0 * M, 7.6 * M), (433.0 * M, 433.4 * M, 1.6 * M)))
_4M = _ham('HAM4', '4', '4 m AMATEUR', 70.0 * M, 70.5 * M, 12.5 * k, 'NFM', cw=(70.0 * M, 70.1 * M),
           more=((70.1 * M, 70.25 * M, 'USB'),))
_R1_HOME = {'MW': 999 * k, 'FM': 98.0 * M, 'HAM160': 1850 * k, 'HAM80': 3700 * k, 'HAM40': 7100 * k,
            'HAM20': 14200 * k, 'HAM17': 18130 * k, 'HAM15': 21300 * k, 'HAM12': 24950 * k, 'HAM10': 28400 * k,
            'HAM6': 50.15 * M, 'HAM4': 70.45 * M, 'HAM2': 145.5 * M, 'HAM70': 433.5 * M, 'HAM23': 1297.5 * M,
            'AIR': 118.0 * M, 'MARINE': 156.8 * M, 'CB': 27.185 * M, 'CBUK': 27.78125 * M, 'PMR446': 446.00625 * M}


def _r1(uk):
    """Europe & Africa, and the UK & Ireland (ITU Region 1)."""
    vhf = _vhf_hams(**(_UK_VHF if uk else _R1_VHF))           # 6 m, then 4 m, then 2 m and up
    return (_SHORTWAVE
            + (_LW, _b('MW', 'MW', 'broadcast', 'MEDIUM WAVE', 531 * k, 1602 * k, 9 * k, 'AM'),
               _b('FM', 'FM', 'broadcast', 'FM BROADCAST', 87.5 * M, 108 * M, 100 * k, 'FM'),
               _tv('PAL', UK_TV, ((470, 694, 'PAL TV UHF'),)) if uk else _tv('PAL', CCIR_TV, _PAL_RANGES))
            + tuple(_hf_hams(**_R1_HF)) + (vhf[0], _4M) + tuple(vhf[1:])
            + (_air(25e3 / 3), _marine_intl())                       # airband: 8.33 kHz channels
            + (_cb('CB (CEPT)', CEPT_CB, 'NFM2'),)
            + ((_cb('UK CB', UK_CB_CHANNELS, 'NFM2', lo=27.60125 * M, hi=27.99125 * M, origin=27.60125 * M,
                    key='CBUK', label='UK CB'),) if uk else ())
            + (_PMR446,))


_R3_HF = dict(b160=(1800 * k, 2000 * k), b80=(3500 * k, 3900 * k), b40=(7000 * k, 7200 * k),
              cw160=(1800 * k, 1840 * k), cw80=(3500 * k, 3535 * k), cw40=(7000 * k, 7030 * k),
              cw17=18100 * k, cw12=24920 * k, am10=(29000 * k, 29200 * k), fm10=29500 * k)
_R3_VHF = dict(b6=(50 * M, 54 * M), fm6=51.0 * M, off6=(),
               b2=(144 * M, 148 * M), step2=5 * k, ssb2=(144.1 * M, 144.5 * M), off2=(),
               b70=(430 * M, 440 * M), cw70=(432.0 * M, 432.1 * M), ssb70=432.4 * M, off70=(),
               b23=(1240 * M, 1300 * M), cw23=(1296.0 * M, 1296.15 * M), ssb23=1296.8 * M, off23=())
_R3_HOME = dict(_R1_HOME, HAM2=145.0 * M, HAM70=433.0 * M, HAM23=1296.2 * M, UHFCB=476.675 * M)


def _r3(mw_hi, b160, b80, b40, vhf, tv, personal):
    """Asia-Pacific (ITU Region 3), and Australia and New Zealand within it."""
    return (_SHORTWAVE
            + (_LW, _b('MW', 'MW', 'broadcast', 'MEDIUM WAVE', 531 * k, mw_hi, 9 * k, 'AM'),
               _b('FM', 'FM', 'broadcast', 'FM BROADCAST', 87.5 * M, 108 * M, 100 * k, 'FM'), tv)
            + tuple(_hf_hams(**dict(_R3_HF, b160=b160, b80=b80, b40=b40))) + tuple(_vhf_hams(**vhf))
            + (_air(25 * k), _marine_intl()) + tuple(personal))


_AU_VHF_HAMS = dict(_R3_VHF, b70=(420 * M, 450 * M), off6=((53.0 * M, 54.0 * M, -1 * M),), step2=12.5 * k,
                    ssb2=(144.1 * M, 144.4 * M),
                    off2=((146.6 * M, 147.0 * M, -600 * k), (147.0 * M, 147.4 * M, 600 * k)),
                    off70=((438.0 * M, 439.0 * M, -7 * M),))                  # the WIA's -7 MHz pairs (2015)
_NZ_VHF_HAMS = dict(_R3_VHF, step2=12.5 * k, ssb2=(144.1 * M, 144.4 * M),
                    off2=((146.0 * M, 147.025 * M, -600 * k), (147.025 * M, 148.0 * M, 600 * k)),
                    off70=((438.0 * M, 440.0 * M, -5 * M),))
_UHF_CB = _cb('UHF CB', UHF_CB_CHANNELS, 'NFM2', key='UHFCB', label='UHF', **_UHF_CB_PLAN)
_NZ_PRS = _cb('PRS (UHF CB)', UHF_CB_CHANNELS, 'NFM2', key='UHFCB', label='PRS', **_UHF_CB_PLAN)


def _japan():
    """Japan (Region 3, with its own FM band, 76-95 MHz since the wide-FM extension, and the JARL's
    band plan: no 60 m; 2 m 144-146; repeaters only on 70 cm (outputs 439-440, input 5 MHz down)
    and 23 cm (outputs 1291-1293, input 20 MHz down); 29 MHz FM repeaters as elsewhere)."""
    hf = _hf_hams(b160=(1800 * k, 1875 * k), b80=(3500 * k, 3805 * k), b40=(7000 * k, 7200 * k),
                  cw160=None, cw80=(3500 * k, 3520 * k), cw40=(7000 * k, 7030 * k), cw17=18100 * k,
                  cw12=24920 * k, am10=(29000 * k, 29200 * k), fm10=29300 * k, b60=False, mode160='CW')
    vhf = _vhf_hams(b6=(50 * M, 54 * M), fm6=51.0 * M, off6=(), b2=(144 * M, 146 * M), step2=10 * k,
                    ssb2=(144.1 * M, 144.5 * M), off2=(), b70=(430 * M, 440 * M), cw70=(430.0 * M, 430.1 * M),
                    ssb70=430.7 * M, off70=((439.0 * M, 440.0 * M, -5 * M),), b23=(1260 * M, 1300 * M),
                    cw23=(1294.0 * M, 1294.1 * M), ssb23=1294.5 * M, off23=((1291.0 * M, 1293.0 * M, -20 * M),),
                    step70=10 * k, step23=10 * k)
    return (_SHORTWAVE
            + (_LW, _b('MW', 'MW', 'broadcast', 'MEDIUM WAVE', 531 * k, 1602 * k, 9 * k, 'AM'),
               _b('FM', 'FM', 'broadcast', 'FM BROADCAST', 76 * M, 95 * M, 100 * k, 'FM'),
               _tv('NTSC', JAPAN_TV, ((90, 108, 'NTSC TV VHF LOW'), (170, 222, 'NTSC TV VHF HIGH'),
                                      (470, 710, 'NTSC TV UHF'))))
            + tuple(hf) + tuple(vhf) + (_air(25 * k), _marine_intl())
            + (_cb('CB', JAPAN_CB_CHANNELS, 'AM', lo=26.968 * M, hi=27.144 * M, step=4 * k),))


# region: (name on Settings, bands, homes, FM de-emphasis us, TV de-emphasis us, the groups' lines)
_NTSC_INFO = 'long and medium wave (AM), FM, NTSC TV'
_PAL_INFO = 'long and medium wave (AM), FM, PAL TV'
_GROUP_INFO = {'broadcast': _NTSC_INFO,
               'shortwave': 'broadcast bands, 120 m to 11 m, in AM',
               'amateur': '160 m to 23 cm, each part in its own mode',
               'public': 'air (AM), marine, weather, police, fire',
               'personal': 'CB (AM), FRS/GMRS and MURS'}
_ELSEWHERE_INFO = dict(_GROUP_INFO, broadcast=_PAL_INFO, public='air (AM) and marine')
Region = namedtuple('Region', 'key name bands home fm_us tv_us info')
REGIONS = (
    Region('americas', 'Americas', _AMERICAS, _AMERICAS_HOME, 75, 75, _GROUP_INFO),
    Region('europe', 'Europe & Africa', _r1(False), _R1_HOME, 50, 50,
           dict(_ELSEWHERE_INFO, personal='CB (FM) and PMR446')),
    Region('uk', 'UK & Ireland', _r1(True), _R1_HOME, 50, 50,
           dict(_ELSEWHERE_INFO, personal='CB (FM), UK CB and PMR446')),
    Region('asia', 'Asia-Pacific', _r3(1602 * k, (1800 * k, 2000 * k), (3500 * k, 3900 * k), (7000 * k, 7200 * k),
                                       _R3_VHF, _tv('PAL', CCIR_TV, _PAL_RANGES), (_cb('CB', CB_CHANNELS, 'AM'),)),
           _R3_HOME, 50, 50, dict(_ELSEWHERE_INFO, personal='CB (AM)')),
    Region('japan', 'Japan', _japan(), dict(_R3_HOME, FM=80.0 * M, HAM160=1810 * k, HAM80=3550 * k,
                                            HAM70=433.0 * M, HAM23=1295.0 * M, CB=26.968 * M), 50, 75,
           dict(_ELSEWHERE_INFO, broadcast=_NTSC_INFO, personal='CB (AM, 8 channels)')),
    Region('australia', 'Australia',
           _r3(1701 * k, (1800 * k, 1875 * k), (3500 * k, 3800 * k), (7000 * k, 7300 * k), _AU_VHF_HAMS,
               _tv('PAL', AU_TV, ((45, 70, 'PAL TV VHF LOW'), (85, 108, 'PAL TV VHF MID'),
                                  (174, 230, 'PAL TV VHF HIGH'), (526, 694, 'PAL TV UHF'))),
               (_cb('CB', CB_CHANNELS, 'AM'), _UHF_CB)),
           dict(_R3_HOME, HAM2=146.5 * M, HAM70=439.0 * M), 50, 50,
           dict(_ELSEWHERE_INFO, personal='CB (AM) and UHF CB')),
    Region('nz', 'New Zealand',
           _r3(1701 * k, (1800 * k, 1950 * k), (3500 * k, 3900 * k), (7000 * k, 7300 * k), _NZ_VHF_HAMS,
               _tv('PAL', NZ_TV, ((44, 68, 'PAL TV VHF LOW'), (174, 230, 'PAL TV VHF HIGH'),
                                  (470, 694, 'PAL TV UHF'))),
               (_cb('CB', CB_CHANNELS, 'AM'), _NZ_PRS)),
           dict(_R3_HOME, HAM2=146.5 * M, HAM70=433.5 * M), 50, 50,
           dict(_ELSEWHERE_INFO, personal='CB (AM) and PRS (UHF CB)')),
)
REGION_KEYS = tuple(r.key for r in REGIONS)
ALL_KEYS = frozenset(b.key for r in REGIONS for b in r.bands)    # any region's (settings keep them all)
REGION = BANDS = BY_KEY = HOME = _SPEC = None


def set_region(key):
    """Use region `key`'s band plan (Settings > Region): BANDS, BY_KEY and HOME follow it."""
    global REGION, BANDS, BY_KEY, HOME, _SPEC
    _SPEC = next(r for r in REGIONS if r.key == key)
    REGION, BANDS, HOME = key, _SPEC.bands, _SPEC.home
    BY_KEY = {b.key: b for b in BANDS}


set_region('americas')


def region_name(key=None):
    return next(r.name for r in REGIONS if r.key == (key or REGION))


def group_info(group):
    """What a Bands group holds in this region, for the Bands & Modes display."""
    return _SPEC.info[group]


def am_spacing(key):
    """Band `key`'s channel spacing for the AM receiver's neighbour handling: 9 kHz where the band
    steps 9 kHz (medium wave outside the Americas, long wave everywhere), else 10 kHz."""
    b = BY_KEY.get(key)
    return 9000 if b is not None and b.step == 9 * k else 10000


def fm_deemphasis_us(key):
    """The de-emphasis for band `key` on the FM receiver: the TV band's system's (NTSC 75 us, PAL
    50), else the region's FM broadcasting's (75 us in the Americas, 50 almost everywhere else)."""
    return _SPEC.tv_us if key == 'TV' else _SPEC.fm_us


def home(b, i=0):
    """Where band b (or range i of a stepping key) starts the first time."""
    if b.ranges:
        return b.ranges[i % len(b.ranges)][0]
    return HOME.get(b.key, b.lo)


def band(key):
    return BY_KEY[key]


def in_band(b, freq):
    """freq is within the band (or within one of a stepping key's ranges)."""
    return any(lo - 1 <= freq <= hi + 1 for lo, hi in spans(b))


def spans(b):
    return [(lo, hi) for lo, hi, _, _ in b.ranges] if b.ranges else [(b.lo, b.hi)]


def band_for(freq, prefer=None):
    """The band a frequency falls in: `prefer` if it's in it, else the narrowest that holds it."""
    if prefer is not None and prefer in BY_KEY and in_band(BY_KEY[prefer], freq):
        return BY_KEY[prefer]
    held = [b for b in BANDS if in_band(b, freq)]
    return min(held, key=lambda b: b.hi - b.lo) if held else None


def range_for(b, freq):
    """For a key that steps through ranges, the one freq is in: (lo, hi, step, name)."""
    for r in b.ranges:
        if r[0] - 1 <= freq <= r[1] + 1:
            return r
    return (b.lo, b.hi, b.step, b.name)


def usual_mode(b, freq):
    """The mode freq is usually heard in on band b (a part's own, else the band's), or None."""
    for lo, hi, mode in b.parts:
        if lo <= freq < hi:
            return mode
    return b.mode


def snap(b, freq, step=None):
    """The nearest channel on band b, within its edges (or its range's); on a finer raster when
    `step` is given (SSB's 100 Hz)."""
    lo, hi, band_step, _ = range_for(b, freq)
    step = step or band_step
    origin = b.origin if not b.ranges else lo
    n = round((freq - origin) / step)
    f = origin + n * step
    while f < lo - 1:
        f += step
    while f > hi + 1:
        f -= step
    return round(f, 1)


def step(b, freq):
    return range_for(b, freq)[2]


def channel_at(b, freq):
    """The label of the channel on exactly freq (within 1 Hz), or None."""
    for label, f, _ in b.channels:
        if abs(f - freq) < 1:
            return label
    return None


def nearest_channel(b, freq):
    return min(b.channels, key=lambda ch: abs(ch[1] - freq))[1]


def next_channel(b, freq, direction):
    """The next channel in number order (round to the other end); from off a channel, the
    nearest one first."""
    i = min(range(len(b.channels)), key=lambda j: abs(b.channels[j][1] - freq))
    if abs(b.channels[i][1] - freq) >= 1:
        return b.channels[i][1]
    return b.channels[(i + direction) % len(b.channels)][1]


def channel_freq(b, number):
    """The frequency of channel `number` (as typed), or None."""
    for label, f, _ in b.channels:
        if label == str(number):
            return f
    return None


def top_channel(b):
    return max(int(label) for label, _, _ in b.channels)


def repeater_offset(b, freq):
    """The usual repeater offset for an output on freq (Hz, signed), or 0."""
    for label, f, off in b.channels:
        if abs(f - freq) < 1:
            return off
    for lo, hi, off in b.offsets:
        if lo <= freq < hi:
            return off
    return 0.0


def display_name(b, freq):
    return range_for(b, freq)[3]
