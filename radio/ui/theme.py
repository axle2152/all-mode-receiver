"""
radio/ui/theme.py - Artwork geometry, colours and the panel layout.
"""
import numpy as np


# ---------------------------------------------------------------------------
# Look
# ---------------------------------------------------------------------------

BASE_W, BASE_H = 1480, 200            # one unit at scale 1.0
RACK_GAP = 4                          # dark gap between the stacked units
SS = 2                                # supersampling for drawn artwork

PLATE_RGB  = (201, 201, 196)
PRINT      = (43, 44, 47)
PRINT_SOFT = (98, 99, 104)
WELL       = (21, 22, 24)
LIP        = (236, 236, 231)
KEY_TOP, KEY_BOT = (72, 74, 79), (44, 45, 49)
KEY_DN_TOP, KEY_DN_BOT = (52, 53, 57), (36, 37, 40)
KEY_SIDE   = (17, 18, 20)
KEY_HI     = (104, 106, 112)
KEY_TEXT   = (232, 232, 226)
REC_RED    = (214, 58, 46)                # the record key's dot

# Panel finishes (Settings > Panel > Finish): the plate (None: woodgrain, art.wood_plate), the
# printing on it and its softer notes, and each key well's lip and floor. Silver is the above.
FINISHES = {
    'silver':    dict(plate=PLATE_RGB, print=PRINT, soft=PRINT_SOFT, lip=LIP, well=WELL),
    'gunmetal':  dict(plate=(62, 63, 66), print=(218, 218, 212), soft=(156, 157, 158),
                      lip=(104, 105, 108), well=(12, 12, 13)),
    'champagne': dict(plate=(206, 193, 162), print=(48, 42, 33), soft=(110, 98, 80),
                      lip=(240, 232, 210), well=(22, 20, 17)),
    'wood':      dict(plate=None, print=(238, 226, 198), soft=(196, 172, 136),
                      lip=(146, 100, 62), well=(20, 13, 8)),
}
FINISH_NAMES = (('silver', 'SILVER'), ('gunmetal', 'GUNMETAL'), ('champagne', 'CHAMPAGNE'),
                ('wood', 'WOODGRAIN'))

PHOSPHOR     = np.array((95, 243, 208), np.float32)    # VFD blue-green
PHOSPHOR_HOT = np.array((255, 118, 84), np.float32)    # red-filtered segments
GHOST        = np.array((16, 30, 28), np.float32)
GLASS_MID    = np.array((7, 15, 14), np.float32)
GLASS_EDGE   = np.array((2, 6, 6), np.float32)
GLASS_TINT   = np.array((0.86, 0.93, 1.0), np.float32)  # reflections: cool daylight

# Front glass over the displays (0 turns a part off). Reflections add light
# in cool daylight; the strengths are 0-255 levels at their brightest.
GLASS_SHEEN    = 24.0     # the window-shaped reflection: crisp leading edge, soft tail
GLASS_STREAK   = 13.0     # a narrow second reflection beside it
GLASS_FRESNEL  = 17.0     # glass reflects more toward the top (you look up at it)
GLASS_BEVEL    = 85.0     # light caught along the top edge of the pane
GLASS_UNDER    = 26.0     # and refracted through its bottom edge
GLASS_HAZE     = 2.5      # a faint lift of the blacks: the glass is never perfectly clear
GLASS_DUST     = 0.11     # specks and hairline scratches
GLASS_SMOKE    = 0.93     # transmission of the smoked glass

P31        = np.array((110, 255, 150), np.float32)     # CRT green
CRT_BG     = np.array((5, 11, 8), np.float32)
CRT_GRAT   = np.array((30, 74, 50), np.float32)        # scale illumination: lines
CRT_TEXT   = np.array((125, 210, 160), np.float32)     # ... and lettering, kept readable

# ---- Colours you can change in Settings. Every lit element of both VFDs and
# the CRT belongs to one of these; unlit segments take a faint tint of their own
# colour, the way a coloured filter over a real VFD tints the dark segments too.
_PH, _HOT = '#5ff3d0', '#ff7654'
COLOR_ITEMS = {
    'tuner': (('freq', 'Frequency digits', _PH), ('units', 'kHz / MHz', _PH),
              ('leg_FM', 'FM', _PH), ('leg_AM', 'AM', _PH), ('leg_AUTO', 'AUTO', _PH),
              ('leg_STEREO', 'STEREO', _PH), ('leg_MONO', 'MONO', _PH), ('leg_RDS', 'RDS', _PH),
              ('leg_USB', 'USB', _PH), ('leg_LSB', 'LSB', _PH), ('leg_CW', 'CW', _PH),
              ('leg_TONE', 'TONE', _PH),
              ('leg_TUNED', 'TUNED', _PH), ('leg_MEMORY', 'MEMORY', _PH),
              ('leg_PLAY', 'PLAY (a recording)', _PH), ('leg_REC', 'REC', _HOT),
              ('signal', 'Signal bar', _PH), ('sig_label', 'Meter scale, UNCAL', _PH),
              ('ch_label', 'CH label', _PH), ('ch_digits', 'Channel digits', _PH),
              ('rds_call', 'RDS call letters', _PH), ('rds_pty', 'RDS programme type', _PH),
              ('rds_ps', 'RDS station name', _PH),
              ('rds_rt', 'RadioText, band, messages', _PH), ('menu', 'Bands & Modes display', _PH)),
    'monitor': (('lr', 'L / R bars', _PH), ('lr_hot', 'L / R above 0 dBFS', _HOT),
                ('mod', 'MOD bar', _PH), ('mod_hot', 'MOD above 100%', _HOT),
                ('lufs', 'LUFS bar', _PH), ('hold', 'Peak-hold marker', None),
                ('rowlab', 'Bar labels', _PH), ('scale', 'Scale numbers', _PH),
                ('stat_PPM', 'PPM', _PH), ('stat_VU', 'VU', _PH), ('stat_HOLD', 'HOLD', _PH),
                ('stat_OVER', 'OVER', _HOT), ('stat_NOISY', 'NOISY', _PH),
                ('num_int', 'Integrated', _PH), ('num_short', 'Short term', _PH),
                ('num_lra', 'Range', _PH), ('num_tp', 'True peak', _PH),
                ('num_mod', 'Peak mod', _PH), ('num_pilot', 'Pilot', _PH),
                ('num_labels', 'Readout labels', _PH), ('num_units', 'Readout units', _PH)),
    'screen': (('crt_trace', 'Trace', '#6eff96'), ('crt_scale', 'Scale lines', '#1e4a32'),
               ('crt_text', 'Scale lettering', '#7dd2a0')),
}
COLOR_DEFAULTS = {k: d for items in COLOR_ITEMS.values() for k, _, d in items}
COLOR_PANEL = {k: panel for panel, items in COLOR_ITEMS.items() for k, _, _ in items}


def rgb_of(hexcol):
    return np.array([int(hexcol[i:i + 2], 16) for i in (1, 3, 5)], np.float32)


def hex_of(rgb):
    return '#%02x%02x%02x' % tuple(int(round(min(255, max(0, v)))) for v in rgb)


def ghost_of(rgb):
    """An unlit segment under a filter of this colour, in room light."""
    return rgb * 0.11 + np.array((5, 4, 4), np.float32)


# Printed text and key legends, px at scale 1.0 (13 px is about 10 pt on a 96 dpi screen)
LABEL_PX, SMALL_PX = 13.0, 11.5       # printed labels, and the softer notes
KEY_PX, PAD_PX = 13.0, 16.0           # key legends, and the preset keys' digits

# Tuner layout (base coordinates): three rows of keys either side of the display
POWER_KEY  = (30, 51, 86, 77)
BANDS_KEY  = (96, 51, 148, 77)          # shows or hides the Bands panel
MONITOR_KEY = (154, 51, 216, 77)        # shows or hides the monitor unit
REC_KEY, PLAY_KEY, STOP_KEY = (30, 107, 86, 133), (95, 107, 151, 133), (160, 107, 216, 133)   # Recorder
ADV_KEY    = (30, 159, 120, 185)        # the Advanced window
SET_KEY    = (128, 159, 216, 185)       # Settings
WIN        = (230, 20, 830, 180)
VFD_BOX    = (233, 23, 827, 177)
PAD_X, PAD_W, PAD_GAP = 866, 52, 8
PAD_ROWS   = ((51, 87), (97, 133))
MEM_KEY    = (866, 159, 930, 185)
MONO_KEY   = (938, 159, 998, 185)
METER_KEY  = (1006, 159, 1070, 185)     # S units (or signal quality) on the signal bar
TUNE_DOWN  = (1192, 51, 1314, 83)
TUNE_UP    = (1328, 51, 1450, 83)
DIRECT_KEY = (1370, 107, 1450, 133)     # type a frequency on the preset keys
FINE_DN    = (1192, 107, 1232, 133)     # fine tune: a small nudge down / up
FINE_UP    = (1240, 107, 1280, 133)
TUNER_BAND_KEYS = tuple((1192 + i * 66, 159, 1252 + i * 66, 185) for i in range(4))   # FM AM LW SW
LABEL_Y, LOWER_LABEL_Y, ROW3_LABEL_Y = 43, 99, 151

# Bands & Modes layout (base coordinates): a dot-matrix display with ten soft keys under it
# (the display labels them), group keys, Filter and Squelch at the right, Rev and Tone at the left.
# Its 50 columns are 18 px apart (DOT_PITCH below), five over each soft key, which sit 90 px apart
# under them; a label's underline (the cursor row) marks the band or mode in use.
BANDS_H    = 200
MENU_WIN   = (230, 20, 1150, 134)
MENU_BOX   = (233, 23, 1147, 131)
MENU_ROWS, MENU_COLS = 4, 50
MENU_X0, MENU_ROW_Y = 9, (8, 31, 54, 79)
SOFT_X0, SOFT_X1, SOFT_Y, N_SOFT = 244, 1136, (148, 174), 10
GROUP_KEYS = tuple((1192 + c * 88, (51, 91)[r], 1274 + c * 88, (81, 121)[r]) for r in range(2) for c in range(3))
FILTER_DN, FILTER_UP = (1192, 152, 1250, 178), (1256, 152, 1314, 178)
SQL_DN, SQL_UP = (1328, 152, 1386, 178), (1392, 152, 1450, 178)
REV_KEY, TONE_KEY = (30, 107, 100, 133), (108, 107, 178, 133)

# Monitor layout
RESET_KEY  = (30, 107, 104, 133)
CRT_WIN    = (836, 20, 1156, 180)
CRT_BOX    = (839, 23, 1153, 177)
PPM_KEY    = (1192, 51, 1250, 83)
VU_KEY     = (1258, 51, 1316, 83)
HOLD_KEY   = (1392, 51, 1450, 83)
IF_KEY     = (1192, 107, 1250, 133)
MPX_KEY    = (1258, 107, 1316, 133)
ECHO_KEY   = (1324, 107, 1382, 133)
FREEZE_KEY = (1392, 107, 1450, 133)

# Tuner VFD layout, relative to VFD_BOX: legends, italic frequency digits with
# the signal meter and channel, and a dot-matrix row for RDS underneath.
# The frequency (radio/ui/frequency.py): seven big digits down to 1 kHz, each with a decimal
# point after it, then three small digits for what's below 1 kHz, against the unit.
LEG_PX, UNIT_PX, SCALE_PX = 13.0, 14.0, 11.0    # legends, kHz / MHz, the signal scale
LEG_Y      = 19
LEGENDS    = (('AM', 12), ('FM', 43), ('USB', 72), ('LSB', 110), ('CW', 146),
              ('AUTO', 186), ('STEREO', 236), ('MONO', 303), ('RDS', 357), ('TONE', 396),
              ('TUNED', 453), ('MEMORY', 514))      # MEMORY over the channel; room for DejaVu, the widest
DIG_TOP, DIG_H, DIG_W, DIG_T = 32, 46, 24, 4.4
DIG_SLANT  = 0.18                     # italic, about 10 degrees
DIG_X      = tuple(10 + i * 35 for i in range(7))
FINE_TOP, FINE_H, FINE_W, FINE_T = 50, 28, 14, 3.0
FINE_X     = (263, 282, 301)
DP_GAP, DP_SIZE = 3.0, 4.4            # a decimal point sits this far right of its digit's foot
UNIT_X, KHZ_Y, MHZ_Y = 324, 58, 78
SIG_X, SIG_W, SIG_PITCH, SIG_H0, SIG_H1, SIG_BOT = 360, 8, 11, 8, 30, 70    # whole pixels at 100%
SIG_RISE   = 9                        # the first 9 bars rise; the rest stand at full height
# The signal meter shows S units or signal quality, its scale under it (label, bar it sits under)
S_SCALE    = (('1', 0), ('3', 2), ('5', 4), ('7', 6), ('9', 8), ('+20', 10), ('+40', 12), ('+60', 14))
Q_SCALE    = (('POOR', 2), ('FAIR', 7), ('GOOD', 12))
SCALE_Y, UNCAL_Y = 86, 36             # baselines: the scale, and UNCAL over the end of the bar
CH_LABEL_X  = 529
CH_TOP, CH_H, CH_W, CH_T = 50, 28, 13, 3.0
CH_X        = (548, 567)
# The dot matrix (here and on Bands & Modes): 5x7 characters of 2 px dots 3 px apart at 100%, so
# every dot is the same square of whole pixels (radio/ui/vfd.py dot_grid: at other sizes the largest
# whole number of pixels that fits). A character takes six dot pitches, 18 px; a row of text is 20 px.
DOT_PITCH, DOT_SIZE = 3, 2
DOT_X0, DOT_COLS = 20, 31             # both rows: 31 character cells from x = 20
DOT_TOP, LINE2_TOP = 100, 125         # the station row and the second row (RadioText)
LINE2_N     = DOT_COLS
# The station row: call letters at the left, the programme type in the middle ('Religious Music',
# the longest, is 15), the station name at the right. Anything else there (the band, a stereo
# system, a preset's name, a message) is centred on the whole row.
DOT_FIELDS  = (('call', 0, 4), ('pty', 5, 17), ('ps', 23, 8))   # name, first cell, characters
PRESET_NAME_N = 17                    # a preset's name, at most (centred on the station row)
DOT_BLUR    = 1.3                     # dots glow less than the big segments
ALWAYS_LIT  = ('CH',)
LEGENDS2    = (('PLAY', 12), ('REC', 56))  # under the frequency digits: playing a recording, recording
LEG2_Y      = 93

# Monitor VFD layout, relative to VFD_BOX
MON_LAB_PX, MON_SMALL_PX = 12.0, 11.0     # row and readout labels; scales and units
MB_X0, MB_X1, MB_SEGS = 46, 376, 30      # segments 11 px apart: whole pixels at 100%
MB_ROWS   = (('L', 10, 20), ('R', 25, 35), ('MOD', 62, 72), ('LUFS', 99, 109))
MB_SCALE  = {'L': 'dB', 'R': 'dB', 'MOD': 'MOD', 'LUFS': 'LUFS'}
SCALES    = {'dB':   dict(lo=-42.0, step=1.5, marks=(-40, -30, -20, -10, -6, -3, 0), y=51, hot=0.0),
             'MOD':  dict(lo=0.0, step=5.0, marks=(0, 25, 50, 75, 100, 125, 150), y=88, hot=100.0),
             'LUFS': dict(lo=-41.0, step=1.2, marks=(-40, -30, -20, -10, -5), y=125, hot=None)}
MON_STATS = (('PPM', 46), ('VU', 82), ('HOLD', 110), ('OVER', 158), ('NOISY', 206))
STAT_Y    = 146
NUM_W, NUM_H, NUM_T, NUM_PITCH = 10, 19, 2.6, 13
NUMS      = (('int', 'INTEGRATED', 410, 22, ('LUFS',)),
             ('short', 'SHORT TERM', 410, 72, ('LUFS',)),
             ('lra', 'RANGE', 410, 122, ('LU',)),
             ('tp', 'TRUE PEAK', 504, 22, ('dBTP',)),       # units end by 592 even in DejaVu
             ('mod', 'PEAK MOD', 504, 72, ('kHz', '%')),
             ('pilot', 'PILOT', 504, 122, ('%',)))

# Scope (CRT) lettering
CRT_LAB_PX, CRT_SMALL_PX = 10.5, 9.5

# Advanced window (the head unit's dimensions)
SPEC_W, SPEC_H  = 512, 190
SPEC_RANGE_DB   = 70
SPEC_AVG        = 0.35
IF_H            = 150
CONST_SIZE      = 180
CONST_DECAY     = 0.82
DASH_BG      = '#0a0f0e'
DASH_W       = SPEC_W + 40 + 10 + 190
SEG_OFF      = '#14211f'
SEG_ON       = {'good': '#3ae070', 'fair': '#f2c232', 'poor': '#ff4b3a', 'help': '#00e8cc'}
LAMP_OFF     = '#18201f'
LAMP_INK_OFF = '#34433f'
SCOPE_FG     = {'before': (255, 150, 50), 'after': (0, 232, 204)}
HIST_BEFORE, HIST_AFTER, HIST_SHADE = '#b8742a', '#00e8cc', '#0e322c'
EQ_RESP      = '#d8d8d8'
LEGEND_LIT   = '#00e8cc'
FACE_FG      = '#9a9a9a'
BUTTON_SMALL = (56, 24)
BUTTON_TRIM  = '#000000'
BUTTON_BRUSH = 0.11
THEME = dict(tints={None: ('#f2f2f2', '#a4a4a4'), 'green': ('#cdf3da', '#4f9f6a')},
             ink='#202020', bevel=('#ffffff', '#6a6a6a'), bevel_down=('#7a7a7a', '#e0e0e0'))
