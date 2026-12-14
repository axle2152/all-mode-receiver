"""
radio/ui/persist.py - The settings file (quartz_tuner_settings.json): reading, checking and writing it.
A mixin of the window (TunerApp, radio/ui/app.py), moved from it unchanged.
"""
import json
import os
import re

from .constants import (
    AM_MAX, AM_MIN, AM_WIDTHS, BANDS, FM_MAX, FM_MIN, HEAD_UNIT_SETTINGS, N_CHANNELS, RTL_RANGE,
    SETTINGS_FALLBACK, SETTINGS_NAME, SSB_FINES, SSB_STEPS, _ASSET_DIR, UI_SIZES)
from . import smeter
from . import bandplan as BP
from .theme import COLOR_DEFAULTS, FINISHES, PRESET_NAME_N
from .tables import FREQ_ATTR, MENU_GROUPS


class SettingsFile:
    """The settings file: reading it (validated, with defaults and the head unit's
    first-run values), the presets' text form, and writing it."""

    @staticmethod
    def _read_json(paths):
        for p in paths:
            try:
                with open(p, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except (OSError, ValueError):
                continue
        return {}


    def _load_head_unit_settings(self):
        """First-run defaults from retro-stereo-receiver's head-unit settings file (read only)."""
        raw, out = self._read_json(HEAD_UNIT_SETTINGS), {}
        for key, name in (('stereo_blend', 'blend'), ('hi_cut', 'hicut'), ('dip_hicut', 'dip_hicut'),
                          ('noise_reduction', 'noise_red'), ('agc', 'agc')):
            if isinstance(raw.get(key), bool):
                out[name] = raw[key]
        if raw.get('eq_mode') in ('off', 'on', 'auto'):
            out['eq_mode'] = raw['eq_mode']
        if raw.get('if_mode') in ('auto', 'wide', 'narrow'):
            out['if_mode'] = raw['if_mode']
        g = raw.get('gain_db')
        if isinstance(g, (int, float)) and not isinstance(g, bool) and 0 <= g <= 50:
            out['gain'] = float(g)
        if isinstance(raw.get('pi_calls'), dict):
            out['pi_calls'] = self._clean_calls(raw['pi_calls'])
        return out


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


    def _load_settings(self):
        raw = self._read_json([os.path.join(_ASSET_DIR, SETTINGS_NAME), SETTINGS_FALLBACK])
        out = {}
        num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
        self.override = raw.get('override') is True
        self.region = raw.get('region') if raw.get('region') in BP.REGION_KEYS else 'americas'
        BP.set_region(self.region)                      # first: it decides which bands there are
        if raw.get('band') in FREQ_ATTR:
            out['band'] = raw['band']
        v = raw.get('last_fm_mhz')
        if num(v) and RTL_RANGE[0] / 1e6 <= v <= RTL_RANGE[1] / 1e6:
            out['fm_freq'] = v * 1e6
        v = raw.get('last_am_khz')
        if num(v) and RTL_RANGE[0] / 1e3 <= v <= RTL_RANGE[1] / 1e3:
            out['am_freq'] = v * 1e3
        v = raw.get('last_nfm_mhz')
        if num(v) and RTL_RANGE[0] / 1e6 <= v <= RTL_RANGE[1] / 1e6:
            out['nfm_freq'] = v * 1e6
        v = raw.get('last_hf_khz')
        if num(v) and RTL_RANGE[0] / 1e3 <= v <= RTL_RANGE[1] / 1e3:
            out['hf_freq'] = v * 1e3
        if raw.get('rec_what') in ('iq', 'audio', 'both'):
            out['rec_what'] = raw['rec_what']
        if raw.get('rec_audio_fmt') in ('mp3', 'wav'):
            out['rec_audio_fmt'] = raw['rec_audio_fmt']
        if isinstance(raw.get('rec_folder'), str) and raw['rec_folder'].strip():
            out['rec_folder'] = raw['rec_folder']
        if raw.get('ssb_step') in SSB_STEPS:
            out['ssb_step'] = raw['ssb_step']
        if raw.get('ssb_fine') in SSB_FINES:
            out['ssb_fine'] = raw['ssb_fine']
        if isinstance(raw.get('hf_widths'), dict):
            out['hf_widths'] = {m: int(v) for m, v in raw['hf_widths'].items()
                                if m in BP.FILTERS and v in BP.FILTERS[m]}
        v = raw.get('squelch_level')
        if num(v) and int(v) == v and 1 <= v <= 9:
            out['squelch_level'] = int(v)
        chans = raw.get('channels')                    # before presets were by band
        if isinstance(chans, list) and len(chans) == N_CHANNELS:
            out['channels'] = [self._parse_channel(c) for c in chans]
        if isinstance(raw.get('presets'), dict):
            out['presets'] = {key: [self._parse_channel(c) for c in lst]
                              for key, lst in raw['presets'].items()
                              if key in BP.ALL_KEYS and isinstance(lst, list) and len(lst) == N_CHANNELS}
        for key in ('fm_mono', 'power', 'agc', 'monitor', 'bands', 'peak_hold', 'squelch'):
            if isinstance(raw.get(key), bool):
                out[key] = raw[key]
        for key, name in (('stereo_blend', 'blend'), ('hi_cut', 'hicut'), ('dip_hicut', 'dip_hicut'),
                          ('noise_reduction', 'noise_red')):
            if isinstance(raw.get(key), bool):
                out[name] = raw[key]
        if raw.get('eq_mode') in ('off', 'on', 'auto'):
            out['eq_mode'] = raw['eq_mode']
        if raw.get('if_mode') in ('auto', 'wide', 'narrow'):
            out['if_mode'] = raw['if_mode']
        if raw.get('meter_mode') in ('ppm', 'vu'):
            out['meter_mode'] = raw['meter_mode']
        if raw.get('scope_mode') in ('IF', 'MPX', 'ECHO'):
            out['scope_mode'] = raw['scope_mode']
        if raw.get('peak_mode') in ('frequent', 'highest'):
            out['peak_mode'] = raw['peak_mode']
        v = raw.get('glow')
        if num(v) and 0 <= v <= 1.5:
            out['glow'] = float(v)
        if isinstance(raw.get('sync_audio'), bool):
            out['sync_audio'] = raw['sync_audio']
        if isinstance(raw.get('am_nrsc'), bool):
            out['am_nrsc'] = raw['am_nrsc']
        if isinstance(raw.get('am_wide'), bool):
            out['am_wide'] = raw['am_wide']
        if raw.get('am_stereo') in ('auto', 'cquam', 'kahn'):
            out['am_stereo'] = raw['am_stereo']
        if raw.get('am_detector') in ('auto', 'envelope', 'sync'):
            out['am_detector'] = raw['am_detector']
        if isinstance(raw.get('am_restore'), bool):
            out['am_restore'] = raw['am_restore']
        if isinstance(raw.get('am_nr'), bool):
            out['am_nr'] = raw['am_nr']
        if isinstance(raw.get('am_hum'), bool):
            out['am_hum'] = raw['am_hum']
        if isinstance(raw.get('am_ib'), bool):
            out['am_ib'] = raw['am_ib']
        if raw.get('am_nb') in ('off', 'low', 'med', 'high'):
            out['am_nb'] = raw['am_nb']
        if raw.get('am_normal_hz') in AM_WIDTHS:
            out['am_normal_hz'] = raw['am_normal_hz']
        elif raw.get('am_normal_hz') == 6000:              # no longer offered: the next one down
            out['am_normal_hz'] = 5000
        if isinstance(raw.get('am_auto_width'), bool):
            out['am_auto_width'] = raw['am_auto_width']
        if raw.get('rds_scale') in ('standard', 'stereo_tool'):
            out['rds_scale'] = raw['rds_scale']
        if isinstance(raw.get('meter_view'), dict):
            out['meter_view'] = {b: v for b, v in raw['meter_view'].items() if b in BANDS and v in ('S', 'Q')}
        if isinstance(raw.get('smeter_cal'), dict):
            out['smeter_cal'] = {p: {'db': float(c['db']), 'mhz': float(c['mhz'])}
                                 for p, c in raw['smeter_cal'].items()
                                 if p in smeter.PATHS and isinstance(c, dict) and num(c.get('db'))
                                 and -150 <= c['db'] <= 150 and num(c.get('mhz'))}
        if isinstance(raw.get('colors'), dict):
            out['colors'] = {k: v.lower() for k, v in raw['colors'].items()
                             if k in COLOR_DEFAULTS and isinstance(v, str) and re.fullmatch(r'#[0-9a-fA-F]{6}', v)}
        v = raw.get('output_db')
        if num(v) and -40 <= v <= 6:
            out['output_db'] = float(v)
        v = raw.get('gain_db')
        if num(v) and 0 <= v <= 50:
            out['gain'] = float(v)
        if isinstance(raw.get('badge'), str):
            out['badge'] = raw['badge'][:24]
        v = raw.get('ui_size')
        if v == 'fit' or (num(v) and v in UI_SIZES):
            out['ui_size'] = v
        if raw.get('finish') in FINISHES:
            out['finish'] = raw['finish']
        if raw.get('bandkey') in BP.BY_KEY:
            out['bandkey'] = raw['bandkey']
        if raw.get('last_sw') in BP.BY_KEY and BP.band(raw['last_sw']).group == 'shortwave':
            out['last_sw'] = raw['last_sw']
        if raw.get('menu_group') in dict(MENU_GROUPS):
            out['menu_group'] = raw['menu_group']
        if isinstance(raw.get('home_channels'), dict):
            out['home_channels'] = {key: float(v) for key, v in raw['home_channels'].items()   # other
                                    if key in BP.ALL_KEYS and num(v)                            # regions' kept
                                    and (key not in BP.BY_KEY or BP.channel_at(BP.band(key), v))}
        if isinstance(raw.get('channel_steps'), bool):
            out['channel_steps'] = raw['channel_steps']
        if raw.get('band_key_goes') in ('home', 'last'):
            out['band_key_goes'] = raw['band_key_goes']
        if raw.get('mode') in BP.MODES:
            out['mode'] = raw['mode']
        if isinstance(raw.get('band_freqs'), dict):
            out['band_freqs'] = {key: float(v) for key, v in raw['band_freqs'].items()
                                 if isinstance(key, str) and key.split('#')[0] in BP.ALL_KEYS and num(v)
                                 and RTL_RANGE[0] <= v <= RTL_RANGE[1]}
        if isinstance(raw.get('pi_calls'), dict):
            out['pi_calls'] = self._clean_calls(raw['pi_calls'])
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


    def _save_settings(self):
        last = {b: self._out_freq() if self.band == b else getattr(self, a) for b, a in FREQ_ATTR.items()}
        data = {
            'band': self.band,
            'last_fm_mhz': round(last['FM'] / 1e6, 4),
            'override': bool(self.override),
            'last_am_khz': round(last['AM'] / 1e3),
            'last_nfm_mhz': round(last['NFM'] / 1e6, 6),
            'last_hf_khz': round(last['HF'] / 1e3, 3),
            'hf_widths': dict(sorted(self.hf_widths.items())),
            'ssb_step': self.ssb_step,
            'rec_what': self.rec_what,
            'rec_audio_fmt': self.rec_audio_fmt,
            'rec_folder': self.rec_folder,
            'ssb_fine': self.ssb_fine,
            'squelch': bool(self.squelch_on),
            'squelch_level': int(self.squelch_level),
            'presets': {key: [self._channel_text(c) for c in lst] for key, lst in self.presets.items() if any(lst)},
            'fm_mono': bool(self.fm_mono),
            'power': bool(self.power_on),
            'output_db': float(self.output_db),
            'agc': bool(self.agc_on),
            'gain_db': round(float(self.rf_gain), 1),
            'stereo_blend': bool(self.blend_on),
            'hi_cut': bool(self.hicut_on),
            'eq_mode': self.eq_mode,
            'if_mode': self.if_mode,
            'dip_hicut': bool(self.dip_hicut),
            'noise_reduction': bool(self.noise_red),
            'badge': self.badge,
            'monitor': bool(self.monitor_on),
            'bands': bool(self.bands_on),
            'ui_size': self.ui_size,
            'finish': self.finish,
            'bandkey': self.bandkey,
            'region': self.region,
            'mode': self.mode,
            'last_sw': self.last_sw,
            'menu_group': self.menu_group,
            'home_channels': {key: round(v, 1) for key, v in self.home_channels.items()},
            'channel_steps': bool(self.channel_steps),
            'band_key_goes': self.band_key_goes,
            'band_freqs': {key: round(v, 1) for key, v in self._band_freqs_now().items()},
            'meter_mode': self.meter_mode,
            'peak_hold': bool(self.peak_hold),
            'scope_mode': self.scope_mode,
            'peak_mode': self.peak_mode,
            'rds_scale': self.rds_scale,
            'glow': round(float(self.glow), 2),
            'sync_audio': bool(self.sync_audio),
            'am_nrsc': bool(self.am_nrsc),
            'am_wide': bool(self.am_wide),
            'am_stereo': self.am_stereo,
            'am_detector': self.am_detector,
            'am_restore': bool(self.am_restore),
            'am_nr': bool(self.am_nr),
            'am_hum': bool(self.am_hum),
            'am_ib': bool(self.am_ib),
            'am_nb': self.am_nb,
            'am_normal_hz': int(self.am_normal_hz),
            'am_auto_width': bool(self.am_auto_width),
            'colors': dict(sorted(self.colors.items())),
            'meter_view': dict(sorted(self.meter_view.items())),
            'smeter_cal': {p: dict(c) for p, c in sorted(self.smeter_cal.items())},
            'pi_calls': dict(sorted(self.pi_calls.items())),
        }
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
