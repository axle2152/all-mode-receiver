"""
radio/ui/persist.py - The settings file (quartz_tuner_settings.json): reading, checking and writing it.

Every setting is one entry of SETTINGS, in the order the file keeps them: its key in the file, the
window's attribute it sets, its default, its check, how the file keeps it, and whether the head
unit's file (retro-stereo-receiver's, read on the first run) has it too. _load_settings checks the
file against it, _apply_settings gives the window its values (or the defaults), _save_settings
writes it back. A new setting is a new entry. A few settings' values depend on others when the
window starts (the band and mode to start in, the Bands & Modes group): their entries set no
attribute, and the window's start-up code reads them from what _load_settings returns.

A mixin of the window (TunerApp, radio/ui/app.py).
"""
import json
import os
import re

from .. import devices
from .. import recorder as REC
from .constants import (
    AM_MAX, AM_MIN, AM_WIDTHS, BADGE_DEFAULT, BANDS, FM_MAX, FM_MIN, GLOW_DEFAULT, HEAD_UNIT_SETTINGS,
    N_CHANNELS, OUTPUT_DB_DEFAULT, RTL_RANGE, SETTINGS_FALLBACK, SETTINGS_NAME, SQUELCH_DEFAULT, SSB_FINES,
    SSB_STEPS, _ASSET_DIR, UI_SIZES)
from . import smeter
from . import bandplan as BP
from .theme import COLOR_DEFAULTS, FINISHES, PRESET_NAME_N, THEMES
from .tables import FREQ_ATTR, MENU_GROUPS

MISSING = object()                      # a check's answer for "not a value of this setting"


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _one_of(choices):
    def check(w, v):
        try:
            return v if v in choices else MISSING
        except TypeError:                   # (a list or a dict in the file: not one of them)
            return MISSING
    return check


class Setting:
    """One setting in the file.
    key      its name in the file
    attr     the window's attribute it sets (None: the window's start-up code reads it from what
             _load_settings returns)
    default  its value when the file has none: a value, or a function (window, saved) for one
             made fresh or worked out
    check    (window, value in the file) -> its value, or MISSING
    save     (window) -> what the file keeps; None: read only (an older file's)
    head     the head unit's file has it too, under the same key: its value on the first run"""
    __slots__ = ('key', 'attr', 'default', 'check', 'save', 'head')

    def __init__(self, key, attr, default, check, save, head=False):
        self.key, self.attr, self.default, self.check, self.save, self.head = key, attr, default, check, save, head

    def default_for(self, w, saved):
        return self.default(w, saved) if callable(self.default) else self.default


def _plain(key, attr, default, check, out=None, head=False):
    """A setting kept as the window's attribute is (or through out)."""
    return Setting(key, attr, default, check,
                   (lambda w: getattr(w, attr)) if out is None else (lambda w: out(getattr(w, attr))), head)


def _flag(key, attr, default, head=False):
    return _plain(key, attr, default, lambda w, v: v if isinstance(v, bool) else MISSING, bool, head)


def _choice(key, attr, default, choices, head=False):
    return _plain(key, attr, default, _one_of(choices), head=head)


def _number(key, attr, default, lo, hi, out=float, head=False):
    return _plain(key, attr, default, lambda w, v: float(v) if _num(v) and lo <= v <= hi else MISSING, out, head)


def _freq(key, family, unit, default, places):
    """Where a receiver was left (the band in use: where it is now), in kHz or MHz."""
    lo, hi = RTL_RANGE
    return Setting(key, FREQ_ATTR[family], default,
                   lambda w, v: v * unit if _num(v) and lo / unit <= v <= hi / unit else MISSING,
                   lambda w: round(w._last_freq(family) / unit, places))


def _hf_widths(w, v):
    if not isinstance(v, dict):
        return MISSING
    return {**BP.DEFAULT_FILTER, **{m: int(x) for m, x in v.items() if m in BP.FILTERS and x in BP.FILTERS[m]}}


def _squelch_level(w, v):
    return int(v) if _num(v) and int(v) == v and 1 <= v <= 9 else MISSING


def _rec_fmt(w, v):
    if v not in ('mp3', 'wav'):
        return MISSING
    return 'wav' if v == 'mp3' and not REC.mp3_available() else v


def _presets(w, v):
    if not isinstance(v, dict):
        return MISSING
    out = {key: [w._parse_channel(c) for c in lst] for key, lst in v.items()
           if key in BP.ALL_KEYS and isinstance(lst, list) and len(lst) == N_CHANNELS}
    return out or MISSING                   # none: an older file's list, or the first run's


def _channels(w, v):
    """An older file's single list of 24, before presets were by band."""
    if not (isinstance(v, list) and len(v) == N_CHANNELS):
        return MISSING
    return [w._parse_channel(c) for c in v]


def _known(table):
    """A check against a bandplan table read at check time: Settings > Region swaps them."""
    return lambda w, v: _one_of(getattr(BP, table))(w, v)


def _ui_size(w, v):
    return v if v == 'fit' or (_num(v) and v in UI_SIZES) else MISSING


def _home_channels(w, v):
    if not isinstance(v, dict):
        return MISSING
    return {key: float(x) for key, x in v.items()                            # other regions' kept
            if key in BP.ALL_KEYS and _num(x) and (key not in BP.BY_KEY or BP.channel_at(BP.band(key), x))}


def _band_freqs(w, v):
    if not isinstance(v, dict):
        return MISSING
    return {key: float(x) for key, x in v.items()
            if isinstance(key, str) and key.split('#')[0] in BP.ALL_KEYS and _num(x)
            and RTL_RANGE[0] <= x <= RTL_RANGE[1]}


def _last_sw(w, v):
    try:
        return v if v in BP.BY_KEY and BP.band(v).group == 'shortwave' else MISSING
    except TypeError:
        return MISSING


def _am_normal_hz(w, v):
    if v in AM_WIDTHS:
        return v
    return 5000 if v == 6000 else MISSING    # 6 kHz no longer offered: the next one down


def _colors(w, v):
    if not isinstance(v, dict):
        return MISSING
    return {k: x.lower() for k, x in v.items()
            if k in COLOR_DEFAULTS and isinstance(x, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', x)}


def _theme_colors(w, v):
    """The colours changed on top of each theme but CLASSIC (whose are 'colors', as before themes)."""
    if not isinstance(v, dict):
        return MISSING
    out = {}
    for name, x in v.items():
        c = _colors(w, x) if name in THEMES and name != 'classic' else MISSING
        if c is not MISSING and c:
            out[name] = c
    return out


def _meter_view(w, v):
    if not isinstance(v, dict):
        return MISSING
    return {'AM': 'Q', 'FM': 'Q', **{b: x for b, x in v.items() if b in BANDS and x in ('S', 'Q')}}


def _smeter_cal(w, v):
    if not isinstance(v, dict):
        return MISSING
    return {p: {'db': float(c['db']), 'mhz': float(c['mhz'])} for p, c in v.items()
            if p in smeter.PATHS and isinstance(c, dict) and _num(c.get('db'))
            and -150 <= c['db'] <= 150 and _num(c.get('mhz'))}


def _pi_calls(w, v):
    return w._clean_calls(v) if isinstance(v, dict) else MISSING


def _sorted(d):
    return dict(sorted(d.items()))


SETTINGS = (
    _choice('band', 'band', 'FM', FREQ_ATTR),
    _freq('last_fm_mhz', 'FM', 1e6, 90.5e6, 4),
    _flag('override', 'override', False),                                   # Band limits: Override
    _freq('last_am_khz', 'AM', 1e3, 750e3, None),
    _freq('last_nfm_mhz', 'NFM', 1e6, 146.52e6, 6),
    _freq('last_hf_khz', 'HF', 1e3, 14.2e6, 3),
    _plain('hf_widths', 'hf_widths', lambda w, s: dict(BP.DEFAULT_FILTER), _hf_widths, _sorted),   # by mode
    _choice('ssb_step', 'ssb_step', BP.MODE_STEP['USB'], SSB_STEPS),         # SSB and CW: tuning keys (Hz)
    _choice('rec_what', 'rec_what', 'audio', ('iq', 'audio', 'both')),       # Recorder
    _plain('rec_audio_fmt', 'rec_audio_fmt', lambda w, s: 'mp3' if REC.mp3_available() else 'wav', _rec_fmt),
    _plain('rec_folder', 'rec_folder', lambda w, s: os.path.join(_ASSET_DIR, 'recordings'),
           lambda w, v: v if isinstance(v, str) and v.strip() else MISSING),
    _choice('ssb_fine', 'ssb_fine', BP.FINE_STEP['USB'], SSB_FINES),         # ...and Fine tune
    _flag('squelch', 'squelch_on', True),                                    # narrow FM: the Squelch key
    _plain('squelch_level', 'squelch_level', SQUELCH_DEFAULT, _squelch_level, int),   # ...and its level
    _flag('am_squelch', 'am_squelch_on', True),                              # ...and the air band's, CB's (AM)
    _plain('am_squelch_level', 'am_squelch_level', SQUELCH_DEFAULT, _squelch_level, int),
    Setting('presets', 'presets', lambda w, s: w._presets_from(s.get('channels')) or w._seed_presets(), _presets,
            lambda w: {key: [w._channel_text(c) for c in lst] for key, lst in w.presets.items() if any(lst)}),
    Setting('channels', None, None, _channels, None),                        # (an older file's presets)
    _flag('fm_mono', 'fm_mono', False),
    _flag('enhancements', 'enhance', True),                                 # the Enhance key: all or none
    _flag('power', 'power_on', True),
    _number('output_db', 'output_db', OUTPUT_DB_DEFAULT, -40, 6),
    _flag('agc', 'agc_on', True, head=True),
    _number('gain_db', 'rf_gain', 8.7, 0, 120, lambda v: round(float(v), 1), head=True),   # (HackRF: to 116)
    _flag('stereo_blend', 'blend_on', True, head=True),
    _flag('hi_cut', 'hicut_on', True, head=True),
    _choice('eq_mode', 'eq_mode', 'auto', ('off', 'on', 'auto'), head=True),
    _choice('if_mode', 'if_mode', 'auto', ('auto', 'wide', 'narrow'), head=True),
    _flag('dip_hicut', 'dip_hicut', True, head=True),
    _flag('noise_reduction', 'noise_red', True, head=True),
    _plain('badge', 'badge', BADGE_DEFAULT, lambda w, v: v[:24] if isinstance(v, str) else MISSING),
    _choice('sca_deemph_us', 'sca_deemph', 150, (150, 75)),                  # subcarrier programs (SCA)
    _flag('monitor', 'monitor_on', True),
    _flag('bands', 'bands_on', True),
    _plain('ui_size', 'ui_size', 'fit', _ui_size),
    _choice('finish', 'finish', 'silver', FINISHES),
    Setting('bandkey', None, None, _known('BY_KEY'), lambda w: w.bandkey),       # (it and the next two
    _choice('region', 'region', 'americas', BP.REGION_KEYS),                    # depend on the band and
    Setting('mode', None, None, _known('MODES'), lambda w: w.mode),             # frequency: start-up code)
    _plain('last_sw', 'last_sw', 'SW31', _last_sw),                         # the tuner's SW key goes back
    Setting('menu_group', None, None, _one_of(dict(MENU_GROUPS)), lambda w: w.menu_group),
    _plain('home_channels', 'home_channels', lambda w, s: {}, _home_channels,
           lambda d: {key: round(v, 1) for key, v in d.items()}),           # channelized bands
    _flag('channel_steps', 'channel_steps', True),                          # step channel to channel
    _choice('band_key_goes', 'band_key_goes', 'home', ('home', 'last')),     # their key: home or last
    Setting('band_freqs', 'band_freqs', lambda w, s: {}, _band_freqs,       # each band: where it was left
            lambda w: {key: round(v, 1) for key, v in w._band_freqs_now().items()}),
    _choice('meter_mode', 'meter_mode', 'ppm', ('ppm', 'vu')),
    _flag('peak_hold', 'peak_hold', True),
    _choice('scope_mode', 'scope_mode', 'IF', ('IF', 'MPX', 'ECHO')),
    _choice('peak_mode', 'peak_mode', 'frequent', ('frequent', 'highest')),
    _choice('rds_scale', 'rds_scale', 'standard', ('standard', 'stereo_tool')),
    _number('glow', 'glow', GLOW_DEFAULT, 0, 1.5, lambda v: round(float(v), 2)),
    _flag('sync_audio', 'sync_audio', True),
    _flag('am_nrsc', 'am_nrsc', False),
    _flag('am_wide', 'am_wide', False),
    _choice('am_stereo', 'am_stereo', 'auto', ('auto', 'cquam', 'kahn')),
    _choice('am_detector', 'am_detector', 'auto', ('auto', 'envelope', 'sync')),
    _flag('am_restore', 'am_restore', False),
    _flag('am_nr', 'am_nr', True),
    _flag('am_hum', 'am_hum', True),
    _flag('am_ib', 'am_ib', True),
    _choice('am_nb', 'am_nb', 'off', ('off', 'low', 'med', 'high')),
    _plain('am_normal_hz', 'am_normal_hz', 8000, _am_normal_hz, int),
    _flag('am_auto_width', 'am_auto_width', True),
    _choice('color_theme', 'color_theme', 'classic', THEMES),                # Settings > Colours
    Setting('colors', None, None, _colors,                                   # CLASSIC's changed colours
            lambda w: _sorted(w.theme_tweaks.get('classic', {}))),
    _plain('theme_colors', 'theme_tweaks', lambda w, s: {}, _theme_colors,   # the other themes'
           lambda d: {name: _sorted(c) for name, c in sorted(d.items()) if name != 'classic' and c}),
    _plain('meter_view', 'meter_view', lambda w, s: {'AM': 'Q', 'FM': 'Q'}, _meter_view, _sorted),   # 'S' or 'Q'
    _plain('smeter_cal', 'smeter_cal', lambda w, s: {}, _smeter_cal,         # input path -> {'db', 'mhz'}
           lambda d: {p: dict(c) for p, c in sorted(d.items())}),
    _plain('pi_calls', 'pi_calls', lambda w, s: {}, _pi_calls, _sorted, head=True),
    _choice('device', 'device', 'rtl', devices.KINDS),                      # Settings > Device
    _plain('hackrf_rate', 'hackrf_rate', devices.HACKRF_RATES[0],
           lambda w, v: float(v) if _num(v) and float(v) in devices.HACKRF_RATES else MISSING, float),
    _flag('hackrf_amp', 'hackrf_amp', False),                               # its RF amp: off unless allowed
)
REGION = next(s for s in SETTINGS if s.key == 'region')


class SettingsFile:
    """The settings file: reading it (SETTINGS checked, with the head unit's first-run values),
    the window's values from it, the presets' text form, and writing it."""

    @staticmethod
    def _read_json(paths):
        for p in paths:
            try:
                with open(p, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except (OSError, ValueError):
                continue
        return {}

    def _load_settings(self):
        """The settings file's values that pass their checks, by key. The region first (and set):
        which bands there are decides what some of the others may be."""
        raw = self._read_json([os.path.join(_ASSET_DIR, SETTINGS_NAME), SETTINGS_FALLBACK])
        region = REGION.check(self, raw.get('region'))
        self.region = REGION.default if region is MISSING else region
        BP.set_region(self.region)
        saved = {}
        for s in SETTINGS:
            v = s.check(self, raw.get(s.key)) if s.key in raw else MISSING
            if v is not MISSING:
                saved[s.key] = v
        return saved

    def _load_head_unit_settings(self):
        """First-run values from retro-stereo-receiver's head-unit settings file (read only): the
        settings it shares (head), checked as ours."""
        raw = self._read_json(HEAD_UNIT_SETTINGS)
        out = {}
        for s in SETTINGS:
            if s.head and s.key in raw:
                v = s.check(self, raw[s.key])
                if v is not MISSING:
                    out[s.key] = v
        return out

    def _apply_settings(self, saved, head):
        """Each setting's attribute: the file's value, else the head unit's (on the first run), else
        its default."""
        for s in SETTINGS:
            if s.attr is None:
                continue
            v = saved.get(s.key, MISSING)
            if v is MISSING and s.head:
                v = head.get(s.key, MISSING)
            setattr(self, s.attr, s.default_for(self, saved) if v is MISSING else v)

    def _last_freq(self, family):
        """Where a receiver was left: the one in use, where it is now (a repeater's output with
        Rev on)."""
        return self._out_freq() if self.band == family else getattr(self, FREQ_ATTR[family])

    def _save_settings(self):
        data = {s.key: s.save(self) for s in SETTINGS if s.save is not None}
        for path in (os.path.join(_ASSET_DIR, SETTINGS_NAME), SETTINGS_FALLBACK):
            tmp = path + '.tmp'
            try:
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(data, f, indent=2)
                os.replace(tmp, path)
                return True
            except OSError:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        self._set_status('Could not save settings')
        return False

    @staticmethod
    def _clean_calls(calls):
        return {k.upper(): v.upper() for k, v in calls.items()
                if isinstance(k, str) and isinstance(v, str)
                and re.fullmatch(r'[0-9A-Fa-f]{4}', k) and re.fullmatch(r'[A-Za-z]{3,4}', v)}

    def _seed_presets(self):
        """First run: the head unit's FM presets on FM 1-4 and its AM presets on MW 1-4."""
        head = self._read_json(HEAD_UNIT_SETTINGS)
        fm = head.get('presets_mhz') or [90.1, 90.5, 94.5, 96.1]
        am = head.get('am_presets_khz') or [680, 750, 1380, 1690]
        out = {'FM': [None] * N_CHANNELS, 'MW': [None] * N_CHANNELS}
        for i, v in enumerate(fm[:4]):
            if isinstance(v, (int, float)) and FM_MIN / 1e6 <= v <= FM_MAX / 1e6:
                out['FM'][i] = {'band': 'FM', 'freq': self._snap_in('FM', v * 1e6)}
        for i, v in enumerate(am[:4]):
            if isinstance(v, (int, float)) and AM_MIN / 1e3 <= v <= AM_MAX / 1e3:
                out['MW'][i] = {'band': 'AM', 'freq': self._snap_in('AM', v * 1e3)}
        return out

    def _presets_from(self, chans):
        """An older settings file's single list of 24 (FM and AM mixed): each preset goes to the
        band it's in (FM, MW, a shortwave band...), in the same place."""
        out = {}
        for i, c in enumerate(chans or []):
            if c:
                b = self._band_for_family(c['freq'], c['band'])
                key = b.key if b is not None else ('FM' if c['band'] == 'FM' else 'MW')
                out.setdefault(key, [None] * N_CHANNELS)[i] = c
        return out

    def _parse_channel(self, c):
        """A preset from the settings file: 'FM 90.5', 'AM 1080', 'AM 7335 SAM_U' (a mode other than
        the receiver's plain one), 'NFM 146.94 OFS-600 PL100.0 TSQ' (a repeater: its offset in kHz,
        its CTCSS tone, and tone squelch on), 'HF 14.0525 CW W500' (SSB, CW, sync AM: the filter);
        a name given it last, in quotes ('NFM 146.94 OFS-600 PL100.0 "W4DOC"')."""
        if not isinstance(c, str):
            return None
        m = re.fullmatch(r'(.*?)\s+"([^"]*)"\s*', c)
        name = self._preset_label(m.group(2)) if m else ''
        parts = (m.group(1) if m else c).split()
        if len(parts) < 2 or parts[0] not in FREQ_ATTR:
            return None
        try:
            v = float(parts[1])
        except ValueError:
            return None
        hz = v * (1e3 if parts[0] == 'AM' else 1e6)
        lo, hi = RTL_RANGE
        if not lo <= hz <= hi:
            return None
        out = {'band': parts[0], 'freq': round(hz, 1)}   # as stored (fine tuning keeps its Hz)
        for tok in parts[2:]:
            try:
                if tok in BP.MODES:
                    if BP.MODE_RX[tok] != parts[0]:
                        return None
                    out['mode'] = tok
                elif tok.startswith('OFS'):
                    out['offset'] = float(tok[3:]) * 1e3
                elif tok.startswith('PL'):
                    out['tone'] = float(tok[2:])
                elif tok == 'TSQ':
                    out['tsq'] = True
                elif tok.startswith('W'):
                    out['width'] = int(tok[1:])
                else:
                    return None
            except ValueError:
                return None
        if 'tone' not in out:
            out.pop('tsq', None)
        if out.get('width') not in BP.FILTERS.get(out.get('mode'), ()):
            out.pop('width', None)
        if name:
            out['name'] = name
        return out

    @staticmethod
    def _preset_label(text):
        """A preset's name as kept: one line, no quotes, as long as the dot matrix shows."""
        return ' '.join(str(text).replace('"', "'").split())[:PRESET_NAME_N]

    @staticmethod
    def _channel_text(c):
        if not c:
            return None
        mode = c.get('mode')
        words = [mode] if mode and mode != c['band'] else []      # the plain mode needs no word
        if c.get('offset'):
            words.append(f"OFS{c['offset'] / 1e3:+g}")
        if c.get('tone'):
            words.append(f"PL{c['tone']:.1f}")
        if c.get('tsq'):
            words.append('TSQ')
        if c.get('width'):
            words.append(f"W{c['width']}")
        if c.get('name'):
            words.append(f'"{c["name"]}"')
        tail = ''.join(' ' + w for w in words)
        if c['band'] == 'AM':
            return f"AM {c['freq'] / 1e3:.3f}".rstrip('0').rstrip('.') + tail
        return f"{c['band']} " + f"{c['freq'] / 1e6:.6f}".rstrip('0').rstrip('.') + tail
