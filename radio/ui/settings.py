"""
radio/ui/settings.py - The Settings window: reception, panel, the recorder, preset names and the
display colours.
"""
import os
import shutil
import subprocess
import sys
import time
import tkinter as tk
from collections import namedtuple

from . import bandplan as BP
from . import fonts
from .. import devices
from .. import recorder as REC
from .backend import RECEIVERS, band_has
from .constants import AM_WIDTHS, N_CHANNELS, OUTPUT_DB_CHOICES, SSB_FINES, SSB_STEPS, UI_SIZES
from .theme import (BUTTON_SMALL, COLOR_ITEMS, COLOR_PANEL, FACE_FG, PRESET_NAME_N, FINISH_NAMES,
                    THEME_NAMES, theme_colors)
from .tips import TIPS
from .widgets import SilverButton

_Kit = namedtuple('_Kit', 'tips P rb cb lab row')   # what the Settings tabs' rows are made of


class SettingsWindow:
    """The Settings window: reception, panel, the recorder, preset names and the display colours."""

    # ------------------------------------------------------------------
    # Settings window: reception, panel, and the display colours
    # ------------------------------------------------------------------

    def _build_settings(self):
        """The Settings window: its tabs in a bar, each tab built by a method of its own
        (_settings_reception ... _settings_colors), all of them in the one cell, sized for the largest."""
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.title('Settings')
        win.configure(bg='#1a1a1a')
        win.resizable(False, False)
        win.protocol('WM_DELETE_WINDOW', self._toggle_settings)
        self._set, self._set_visible = win, False
        kit = self._settings_kit()
        P, rb = kit.P, kit.rb

        bar = tk.Frame(win, bg=P)
        bar.pack(fill=tk.X, padx=10, pady=(10, 8))
        body = tk.Frame(win, bg=P)
        body.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 12))
        self._tab_var = tk.StringVar(value='reception')
        tabs = {}

        def show():
            for name, f in tabs.items():
                if name == self._tab_var.get():
                    f.grid()
                else:
                    f.grid_remove()
            self._rec_info()
            self._presets_refresh()
        for name, text in (('reception', 'RECEPTION'), ('device', 'DEVICE'), ('panel', 'PANEL'),
                           ('recorder', 'RECORDER'), ('presets', 'PRESETS'), ('colors', 'COLOURS')):
            tk.Radiobutton(bar, text=text, value=name, variable=self._tab_var, width=12, command=show,
                           **rb).pack(side=tk.LEFT, padx=1)
            f = tk.Frame(body, bg=P)
            f.grid(row=0, column=0, sticky='nw')
            tabs[name] = f
        for name, build in (('reception', self._settings_reception), ('device', self._settings_device),
                            ('panel', self._settings_panel), ('recorder', self._settings_recorder),
                            ('presets', self._settings_presets), ('colors', self._settings_colors)):
            build(tabs[name], kit)

        # every tab in the same cell, the cell sized for the largest
        win.update_idletasks()
        body.grid_columnconfigure(0, minsize=max(f.winfo_reqwidth() for f in tabs.values()))
        body.grid_rowconfigure(0, minsize=max(f.winfo_reqheight() for f in tabs.values()))
        show()


    def _settings_kit(self):
        """What the tabs' rows are made of: the tips, the background, the radio-key, check-box and
        label styles, and row(parent, title), a row with its title on the left. Made when the window
        is built (fonts.FACE_FONT is set at start-up)."""
        tips, P = self._tips, '#1a1a1a'
        rb = dict(indicatoron=False, font=fonts.FACE_FONT, fg='#cfcfcf', bg='#2a2a2a', selectcolor='#004422',
                  activebackground='#004422', activeforeground='#ffffff', relief=tk.FLAT)
        cb = dict(font=fonts.FACE_FONT, fg='#cfcfcf', bg=P, selectcolor='#2a2a2a',
                  activebackground=P, activeforeground='#ffffff', highlightthickness=0, bd=0)
        lab = dict(font=fonts.FACE_FONT, fg=FACE_FG, bg=P)

        def row(parent, title):
            fr = tk.Frame(parent, bg=P)
            fr.pack(fill=tk.X, pady=(6, 0))
            tk.Label(fr, text=title, width=18, anchor='w', **lab).pack(side=tk.LEFT)
            return fr
        return _Kit(tips, P, rb, cb, lab, row)


    def _settings_reception(self, t, kit):
        """Reception: the helpers, tuning, AM's rows, then the squelch, the tuner's gain and the S-meter."""
        self._settings_helpers(t, kit)
        self._settings_tuning(t, kit)
        self._settings_am(t, kit)
        self._settings_dongle(t, kit)


    def _settings_helpers(self, t, kit):
        """Reception: FM's helpers, its echo canceller and bandwidth, and AM's de-emphasis."""
        tips, P, rb, cb, lab, row = kit
        r = row(t, 'ENHANCEMENTS')
        self._enhance_var = tk.BooleanVar(value=self.enhance)
        w = tk.Checkbutton(r, text='On, as set below (the Enhance key). Off: none of them, on any band',
                           variable=self._enhance_var, command=self._toggle_enhance, **cb)
        w.pack(side=tk.LEFT)
        tips.bind(w, TIPS['enhance'])
        r = row(t, 'HELPERS')
        self._blend_var = tk.BooleanVar(value=self.blend_on)
        self._hicut_var = tk.BooleanVar(value=self.hicut_on)
        self._nr_var = tk.BooleanVar(value=self.noise_red)
        self._nb_var = tk.BooleanVar(value=self.dip_hicut)
        for text, var, cmd, tip in (('Stereo blend', self._blend_var, self._enh_changed, 'sw_blend'),
                                    ('Treble cut', self._hicut_var, self._enh_changed, 'sw_hicut'),
                                    ('Noise reduction', self._nr_var, self._fm_assist_changed, 'sw_nr'),
                                    ('Static cut', self._nb_var, self._fm_assist_changed, 'sw_static')):
            w = tk.Checkbutton(r, text=text, variable=var, command=cmd, **cb)
            w.pack(side=tk.LEFT, padx=(0, 12))
            tips.bind(w, TIPS[tip])
        r = row(t, 'ECHO CANCELLER')
        self._eq_var = tk.StringVar(value=self.eq_mode)
        for mo in ('off', 'on', 'auto'):
            w = tk.Radiobutton(r, text=mo.upper(), value=mo, variable=self._eq_var, width=7,
                               command=self._enh_changed, **rb)
            w.pack(side=tk.LEFT, padx=1)
            tips.bind(w, TIPS['sw_eq'])
        r = row(t, 'FM BANDWIDTH')
        self._if_var = tk.StringVar(value=self.if_mode)
        for mo in ('auto', 'wide', 'narrow'):
            w = tk.Radiobutton(r, text=mo.upper(), value=mo, variable=self._if_var, width=7,
                               command=self._if_changed, **rb)
            w.pack(side=tk.LEFT, padx=1)
            tips.bind(w, TIPS['sw_bw'])
        if band_has('FM', 'sca'):
            r = row(t, 'SCA DE-EMPHASIS')
            self._sca_var = tk.IntVar(value=self.sca_deemph)
            for us in (150, 75):
                w = tk.Radiobutton(r, text=f'{us} \u00b5s', value=us, variable=self._sca_var, width=7,
                                   command=self._sca_changed, **rb)
                w.pack(side=tk.LEFT, padx=1)
                tips.bind(w, TIPS['sca_deemph'])
        r = row(t, 'AM DE-EMPHASIS')
        self._nrsc_var = tk.BooleanVar(value=self.am_nrsc)
        w = tk.Checkbutton(r, text='NRSC-1 (modified 75 \u00b5s)', variable=self._nrsc_var,
                           command=self._nrsc_changed, **cb)
        w.pack(side=tk.LEFT)
        tips.bind(w, TIPS['nrsc'])


    def _settings_tuning(self, t, kit):
        """Reception: band limits, the region, and SSB and CW's tuning steps."""
        tips, P, rb, cb, lab, row = kit
        r = row(t, 'BAND LIMITS')
        self._ovr_var = tk.BooleanVar(value=self.override)
        w = tk.Checkbutton(r, text='Override: tune anywhere the dongle reaches', variable=self._ovr_var,
                           command=self._override_changed, **cb)
        w.pack(side=tk.LEFT)
        tips.bind(w, TIPS['override'])
        r = row(t, 'REGION')
        self._region_var = tk.StringVar(value=self.region)
        for i, reg in enumerate(BP.REGIONS):
            if i == 4:
                r = row(t, '')
            w = tk.Radiobutton(r, text=reg.name.upper(), value=reg.key, variable=self._region_var, width=16,
                               command=lambda: self._set_region(self._region_var.get()), **rb)
            w.pack(side=tk.LEFT, padx=1)
            tips.bind(w, TIPS['region'])
        if band_has('HF', 'hf_mode'):
            hz = lambda v: f'{v} Hz' if v < 1000 else f'{v // 1000} kHz'
            for title, choices, attr, tip in (('SSB / CW STEP', SSB_STEPS, 'ssb_step', 'ssbstep'),
                                              ('SSB / CW FINE TUNE', SSB_FINES, 'ssb_fine', 'ssbfine')):
                r = row(t, title)
                var = tk.IntVar(value=getattr(self, attr))
                setattr(self, f'_{attr}_var', var)
                for v in choices:
                    w = tk.Radiobutton(r, text=hz(v), value=v, variable=var, width=7, **rb,
                                       command=lambda a=attr, x=var: self._ssb_tuning_changed(a, x.get()))
                    w.pack(side=tk.LEFT, padx=1)
                    tips.bind(w, TIPS[tip])


    def _settings_am(self, t, kit):
        """Reception: AM stereo, the detector, restoring the highs, the clean-up, the blankers
        (shortwave, SSB and CW have them too) and the width."""
        tips, P, rb, cb, lab, row = kit
        r = row(t, 'AM STEREO')
        self._ams_var = tk.StringVar(value=self.am_stereo)
        for val, caption in (('auto', 'AUTO'), ('cquam', 'C-QUAM'), ('kahn', 'KAHN ISB')):
            w = tk.Radiobutton(r, text=caption, value=val, variable=self._ams_var, width=9,
                               command=self._am_stereo_changed, **rb)
            w.pack(side=tk.LEFT, padx=1)
            tips.bind(w, TIPS['amstereo'])
        if band_has('AM', 'am_sync'):
            r = row(t, 'AM DETECTOR')
            self._amdet_var = tk.StringVar(value=self.am_detector)
            for val, caption in (('auto', 'AUTO'), ('envelope', 'ENVELOPE'), ('sync', 'SYNC')):
                w = tk.Radiobutton(r, text=caption, value=val, variable=self._amdet_var, width=9,
                                   command=self._am_detector_changed, **rb)
                w.pack(side=tk.LEFT, padx=1)
                tips.bind(w, TIPS['amdet'])
        if band_has('AM', 'am_restore'):
            r = row(t, 'AM ENHANCER')
            self._amrest_var = tk.BooleanVar(value=self.am_restore)
            w = tk.Checkbutton(r, text='Treble above full-width stations: to 12.5 kHz, 15 with the Wide key',
                               variable=self._amrest_var, command=self._am_restore_changed, **cb)
            w.pack(side=tk.LEFT)
            tips.bind(w, TIPS['amrestore'])
        if band_has('AM', 'am_nr') or band_has('AM', 'am_hum'):
            r = row(t, 'AM CLEAN-UP')
            if band_has('AM', 'am_nr'):
                self._amnr_var = tk.BooleanVar(value=self.am_nr)
                w = tk.Checkbutton(r, text='HISS REDUCTION', variable=self._amnr_var,
                                   command=self._am_nr_changed, **cb)
                w.pack(side=tk.LEFT)
                tips.bind(w, TIPS['amnr'])
            if band_has('AM', 'am_hum'):
                self._amhum_var = tk.BooleanVar(value=self.am_hum)
                w = tk.Checkbutton(r, text='HUM FILTER', variable=self._amhum_var,
                                   command=self._am_hum_changed, **cb)
                w.pack(side=tk.LEFT, padx=(14, 0))
                tips.bind(w, TIPS['amhum'])
        if any(band_has(b, 'blankers') for b in RECEIVERS):     # AM, shortwave, SSB, CW
            r = row(t, 'BLANKERS')
            self._ib_var = tk.BooleanVar(value=self.am_ib)
            w = tk.Checkbutton(r, text='IMPULSE', variable=self._ib_var, command=self._blankers_changed,
                               **cb)
            w.pack(side=tk.LEFT)
            tips.bind(w, TIPS['ib'])
            w = tk.Label(r, text='NOISE', **lab)
            w.pack(side=tk.LEFT, padx=(14, 4))
            tips.bind(w, TIPS['nb'])
            self._amnb_var = tk.StringVar(value=self.am_nb)     # not _nb_var: that's Static cut's
            for val, caption in (('off', 'OFF'), ('low', 'LOW'), ('med', 'MED'), ('high', 'HIGH')):
                w = tk.Radiobutton(r, text=caption, value=val, variable=self._amnb_var, width=6,
                                   command=self._blankers_changed, **rb)
                w.pack(side=tk.LEFT, padx=1)
                tips.bind(w, TIPS['nb'])
        r = row(t, 'AM WIDTH')
        self._amw_var = tk.IntVar(value=int(self.am_normal_hz))
        self._amw_keys = []                             # labelled for the band's spacing (_am_width_labels)
        for hz in AM_WIDTHS:
            w = tk.Radiobutton(r, text=f'{hz / 1000:g} kHz', value=hz, variable=self._amw_var, width=8,
                               command=self._am_width_changed, **rb)
            w.pack(side=tk.LEFT, padx=1)
            tips.bind(w, TIPS['amwidth'])
            self._amw_keys.append(w)
        self._am_width_labels()
        self._amauto_var = tk.BooleanVar(value=self.am_auto_width)
        w = tk.Checkbutton(r, text='AUTO', variable=self._amauto_var, command=self._am_width_changed, **cb)
        w.pack(side=tk.LEFT, padx=(14, 0))
        tips.bind(w, TIPS['amauto'])


    def _settings_dongle(self, t, kit):
        """Reception: the squelch levels, the tuner's gain, and S-meter calibration."""
        tips, P, rb, cb, lab, row = kit
        self._sql_var = tk.IntVar(value=int(self.squelch_level))
        self._amsql_var = tk.IntVar(value=int(self.am_squelch_level))
        for title, var, what in (('SQUELCH', self._sql_var, 'NARROW FM'), ('', self._amsql_var, 'AIR BAND, CB (AM)')):
            r = row(t, title)
            for lv in range(1, 10):
                w = tk.Radiobutton(r, text=str(lv), value=lv, variable=var, width=3,
                                   command=self._squelch_level_changed, **rb)
                w.pack(side=tk.LEFT, padx=1)
                tips.bind(w, TIPS['squelch'])
            w = tk.Label(r, text=what, **lab)
            w.pack(side=tk.LEFT, padx=(10, 0))
            tips.bind(w, TIPS['squelch'])
        r = row(t, 'TUNER GAIN')
        self.agc_btn = SilverButton(r, size=BUTTON_SMALL, text='AGC', font=fonts.FACE_FONT, command=self._toggle_agc)
        self.agc_btn.pack(side=tk.LEFT, padx=(0, 8))
        self._style_agc_btn()
        self.gain_var = tk.DoubleVar(value=self.rf_gain)
        self._gain_scale = tk.Scale(r, variable=self.gain_var, from_=0, to=49.6, resolution=0.1,
                                    showvalue=False, orient=tk.HORIZONTAL, length=220, bg=P, fg='#555555',
                                    troughcolor='#2a2a2a', highlightthickness=0, command=self._on_gain_change)
        self._gain_scale.pack(side=tk.LEFT)
        self.gain_label = tk.Label(r, text='', font=('Courier', 9), fg='#7fbfb3', bg=P, width=11, anchor='w')
        self.gain_label.pack(side=tk.LEFT, padx=(6, 0))
        self._gain_controls()
        r = row(t, 'S-METER')
        w = tk.Label(r, text='Signal of known strength', **lab)
        w.pack(side=tk.LEFT)
        tips.bind(w, TIPS['smeter'])
        self._cal_var = tk.StringVar(value='-73')
        e = tk.Entry(r, textvariable=self._cal_var, width=7, bg='#2a2a2a', fg='#cfcfcf', justify=tk.RIGHT,
                     insertbackground='#cfcfcf', relief=tk.FLAT)
        e.pack(side=tk.LEFT, padx=(8, 3))
        e.bind('<Return>', lambda ev: self._cal_press())
        tips.bind(e, TIPS['smeter'])
        tk.Label(r, text='dBm', **lab).pack(side=tk.LEFT, padx=(0, 10))
        for text, cmd in (('CALIBRATE', self._cal_press), ('CLEAR', self._cal_clear)):
            w = tk.Button(r, text=text, font=fonts.FACE_FONT, fg='#cfcfcf', bg='#2a2a2a', relief=tk.FLAT,
                          activebackground='#3a3a3a', activeforeground='#ffffff', command=cmd)
            w.pack(side=tk.LEFT, padx=1)
            tips.bind(w, TIPS['smeter'])
        r = row(t, '')
        self._cal_label = tk.Label(r, text='', font=('Courier', 8), fg='#6f8f8a', bg=P, anchor='w')
        self._cal_label.pack(side=tk.LEFT)


    def _settings_device(self, t, kit):
        """Device: the radio the samples come from, and the HackRF's rate and RF amp."""
        tips, P, rb, cb, lab, row = kit
        r = row(t, 'DEVICE')
        self._device_var = tk.StringVar(value=self.device)
        for dev in devices.KINDS:
            w = tk.Radiobutton(r, text=devices.NAMES[dev].upper(), value=dev, variable=self._device_var,
                               width=14, command=self._device_changed, **rb)
            w.pack(side=tk.LEFT, padx=1)
            tips.bind(w, TIPS['device'])
        r = row(t, 'HACKRF RATE')
        self._hackrf_rate_var = tk.DoubleVar(value=self.hackrf_rate)
        for rate in devices.HACKRF_RATES:
            w = tk.Radiobutton(r, text=f'{rate / 1e6:g} MSPS', value=rate, variable=self._hackrf_rate_var,
                               width=9, command=self._hackrf_changed, **rb)
            w.pack(side=tk.LEFT, padx=1)
            tips.bind(w, TIPS['hackrf_rate'])
        r = row(t, 'HACKRF RF AMP')
        self._hackrf_amp_var = tk.BooleanVar(value=self.hackrf_amp)
        for val, txt in ((False, 'OFF'), (True, 'ALLOWED')):
            w = tk.Radiobutton(r, text=txt, value=val, variable=self._hackrf_amp_var, width=9,
                               command=self._hackrf_changed, **rb)
            w.pack(side=tk.LEFT, padx=1)
            tips.bind(w, TIPS['hackrf_amp'])
        for i, line in enumerate((
                'Changing the device restarts the radio, from a gain that suits it.',
                'HackRF: 2 Msps is plenty here; 4 or 8 if a strong station shows up again beside a weak one.',
                "Its RF amp: leave it OFF if yours has died (off, the signal goes around it).",
                "Below 10 MHz the HackRF is weak: medium wave is better on an RTL-SDR or the Airspy HF+.",
                "Airspy HF+: 0 to 31 MHz and 64 to 260 MHz. It sets its own gain, so the S-meter can't be "
                "calibrated on it.")):
            tk.Label(t, text=line, font=(fonts.UI_FAMILY, 8), fg='#6f8f8a', bg=P).pack(
                anchor='w', pady=(10 if i == 0 else 0, 0))


    def _settings_panel(self, t, kit):
        """Panel: the title, finish and size, which units show, channel bands, the output level, and
        the meters' peak mod, sync to audio, glass glow and RDS level."""
        tips, P, rb, cb, lab, row = kit
        r = row(t, 'WINDOW TITLE')
        self._badge_var = tk.StringVar(value=self.badge)
        be = tk.Entry(r, textvariable=self._badge_var, width=24, bg='#2a2a2a', fg='#cfcfcf',
                      insertbackground='#cfcfcf', relief=tk.FLAT)
        be.pack(side=tk.LEFT)
        be.bind('<Return>', lambda e: self._badge_changed())
        be.bind('<FocusOut>', lambda e: self._badge_changed())
        r = row(t, 'FINISH')
        self._finish_var = tk.StringVar(value=self.finish)
        self._finish_btns = []
        for val, txt in FINISH_NAMES:
            w = tk.Radiobutton(r, text=txt, value=val, variable=self._finish_var, width=12,
                               command=self._finish_changed, **rb)
            w.pack(side=tk.LEFT, padx=1)
            tips.bind(w, TIPS['finish'])
            self._finish_btns.append(w)
        r = row(t, 'SIZE')
        self._size_var = tk.StringVar(value=str(self.ui_size))
        for size in UI_SIZES:
            w = tk.Radiobutton(r, text='FIT' if size == 'fit' else f'{size * 100:.0f}%', value=str(size),
                               variable=self._size_var, width=6, command=self._size_changed, **rb)
            w.pack(side=tk.LEFT, padx=1)
            tips.bind(w, TIPS['ui_size'])
        r = row(t, 'BANDS & MODES')
        self._bands_var = tk.BooleanVar(value=self.bands_on)
        tk.Checkbutton(r, text='Show under the tuner', variable=self._bands_var, command=self._toggle_bands,
                       **cb).pack(side=tk.LEFT)
        r = row(t, 'MONITOR UNIT')
        self._mon_var = tk.BooleanVar(value=self.monitor_on)
        tk.Checkbutton(r, text='Show under the tuner', variable=self._mon_var, command=self._toggle_monitor,
                       **cb).pack(side=tk.LEFT)
        r = row(t, 'CHANNEL BANDS')
        self._chsteps_var = tk.BooleanVar(value=self.channel_steps)
        for val, txt in ((True, 'BY CHANNEL'), (False, 'ORDINARY STEPS')):
            w = tk.Radiobutton(r, text=txt, value=val, variable=self._chsteps_var, width=15,
                               command=self._channel_steps_changed, **rb)
            w.pack(side=tk.LEFT, padx=1)
            tips.bind(w, TIPS['chsteps'])
        r = row(t, 'THEIR BAND KEY')
        self._goes_var = tk.StringVar(value=self.band_key_goes)
        for val, txt in (('home', 'HOME CHANNEL'), ('last', 'WHERE I LEFT IT')):
            w = tk.Radiobutton(r, text=txt, value=val, variable=self._goes_var, width=15,
                               command=self._band_key_goes_changed, **rb)
            w.pack(side=tk.LEFT, padx=1)
            tips.bind(w, TIPS['homech'])
        r = row(t, 'OUTPUT LEVEL')
        self._out_var = tk.DoubleVar(value=self.output_db)
        for db in OUTPUT_DB_CHOICES:
            tk.Radiobutton(r, text=f'{db:+.0f} dB' if db else '0 dB', value=db, variable=self._out_var,
                           width=7, command=self._output_changed, **rb).pack(side=tk.LEFT, padx=1)
        r = row(t, 'PEAK MOD')
        self._pk_var = tk.StringVar(value=self.peak_mode)
        for mo, txt in (('frequent', 'FREQUENT'), ('highest', 'HIGHEST')):
            w = tk.Radiobutton(r, text=txt, value=mo, variable=self._pk_var, width=13,
                               command=self._peak_mode_changed, **rb)
            w.pack(side=tk.LEFT, padx=1)
            tips.bind(w, TIPS['pkmode'])
        r = row(t, 'SYNC TO AUDIO')
        self._sync_var = tk.BooleanVar(value=self.sync_audio)
        w = tk.Checkbutton(r, text='Meters and indicators', variable=self._sync_var,
                           command=self._sync_changed, **cb)
        w.pack(side=tk.LEFT)
        tips.bind(w, TIPS['sync'])
        self._lag_label = tk.Label(r, text='', font=('Courier', 8), fg='#6f8f8a', bg=P)
        self._lag_label.pack(side=tk.LEFT, padx=(14, 0))
        r = row(t, 'GLASS GLOW')
        self._glow_var = tk.DoubleVar(value=round(self.glow * 100))
        sc = tk.Scale(r, variable=self._glow_var, from_=0, to=150, resolution=5, orient=tk.HORIZONTAL,
                      length=220, showvalue=True, bg=P, fg='#9a9a9a', troughcolor='#2a2a2a',
                      highlightthickness=0, font=('Courier', 8), command=self._glow_changed)
        sc.pack(side=tk.LEFT)
        tips.bind(sc, TIPS['glow'])
        self._glow_scale = sc
        tk.Label(r, text='%', **lab).pack(side=tk.LEFT)
        self._plain_note = tk.Label(r, text='', font=(fonts.UI_FAMILY, 8), fg='#6f8f8a', bg=P)
        self._plain_note.pack(side=tk.LEFT, padx=(14, 0))
        self._plain_controls()
        r = row(t, 'RDS LEVEL')
        self._rdss_var = tk.StringVar(value=self.rds_scale)
        for mo, txt in (('standard', 'IEC 62106'), ('stereo_tool', 'STEREO TOOL')):
            w = tk.Radiobutton(r, text=txt, value=mo, variable=self._rdss_var, width=13,
                               command=self._rds_scale_changed, **rb)
            w.pack(side=tk.LEFT, padx=1)
            tips.bind(w, TIPS['rdsscale'])


    def _settings_recorder(self, t, kit):
        """Recorder: what Rec records, the audio format and the folder (the keys are on the
        tuner, under Power)."""
        tips, P, rb, cb, lab, row = kit
        note = dict(font=('Courier', 8), fg='#6f8f8a', bg=P, anchor='w')
        r = row(t, 'REC RECORDS')
        self._recwhat_var = tk.StringVar(value=self.rec_what)
        for val, txt in (('audio', 'AUDIO'), ('iq', 'IQ'), ('both', 'BOTH')):
            w = tk.Radiobutton(r, text=txt, value=val, variable=self._recwhat_var, width=9,
                               command=self._rec_what_changed, **rb)
            w.pack(side=tk.LEFT, padx=1)
            tips.bind(w, TIPS['recwhat'])
        r = row(t, 'AUDIO AS')
        mp3 = REC.mp3_available()
        self._recfmt_var = tk.StringVar(value=self.rec_audio_fmt)
        for val, txt in (('mp3', 'MP3'), ('wav', 'WAV')):
            w = tk.Radiobutton(r, text=txt, value=val, variable=self._recfmt_var, width=9,
                               command=self._rec_fmt_changed, **rb)
            if val == 'mp3' and not mp3:
                w.config(state=tk.DISABLED)
            w.pack(side=tk.LEFT, padx=1)
            tips.bind(w, TIPS['recfmt' if mp3 else 'recmp3'])
        if not mp3:
            w = tk.Label(r, text='MP3 needs lameenc:  pip install lameenc', **note)
            w.pack(side=tk.LEFT, padx=(14, 0))
            tips.bind(w, TIPS['recmp3'])
        r = row(t, 'FOLDER')
        self._recdir_label = tk.Label(r, text='', width=46, **dict(note, fg='#cfcfcf'))
        self._recdir_label.pack(side=tk.LEFT)
        tips.bind(self._recdir_label, TIPS['recdir'])
        for text, cmd in (('CHANGE', self._rec_folder_pick), ('OPEN', self._rec_folder_open)):
            w = tk.Button(r, text=text, command=cmd, **dict(font=fonts.FACE_FONT, fg='#cfcfcf', bg='#2a2a2a', relief=tk.FLAT, activebackground='#3a3a3a', activeforeground='#ffffff'))
            w.pack(side=tk.LEFT, padx=1)
            tips.bind(w, TIPS['recdir'])
        r = row(t, '')
        self._recinfo_label = tk.Label(r, text='', **note)
        self._recinfo_label.pack(side=tk.LEFT)
        for i, line in enumerate(('Rec, Play and Stop are on the tuner, under Power; R on the keyboard is Rec.',
                                  'A recording stops by itself before the disk fills.',
                                  'IQ is everything the dongle hears, for Play later; tuning is held while '
                                  'it records.',
                                  "Play takes the .cs8 recordings made here, and rtl_sdr's .cu8.")):
            tk.Label(t, text=line, font=(fonts.UI_FAMILY, 8), fg='#6f8f8a', bg=P).pack(
                anchor='w', pady=(10 if i == 0 else 0, 0))
        self._rec_info()


    def _settings_presets(self, t, kit):
        """Presets: a name for each of the band's 24 (a repeater's call sign, say)."""
        tips, P, rb, cb, lab, row = kit
        self._pre_title = tk.Label(t, text='', anchor='w', **lab)
        self._pre_title.pack(anchor='w', pady=(6, 4))
        grid = tk.Frame(t, bg=P)
        grid.pack(anchor='w')
        name_n = PRESET_NAME_N
        self._pre_rows, self._pre_shown = [], None
        for i in range(N_CHANNELS):
            col, rw = divmod(i, (N_CHANNELS + 1) // 2)
            tk.Label(grid, text=f'{i + 1:2d}', font=('Courier', 9), fg='#7fbfb3', bg=P).grid(
                row=rw, column=3 * col, sticky='e', padx=(0 if col == 0 else 24, 6), pady=1)
            freq = tk.Label(grid, text='', font=('Courier', 9), fg='#cfcfcf', bg=P, width=17, anchor='w')
            freq.grid(row=rw, column=3 * col + 1, sticky='w')
            var = tk.StringVar()
            e = tk.Entry(grid, textvariable=var, width=name_n + 1, bg='#2a2a2a', fg='#cfcfcf',
                         insertbackground='#cfcfcf', relief=tk.FLAT, highlightthickness=0)
            e.grid(row=rw, column=3 * col + 2, sticky='w', pady=1)
            e.bind('<Return>', lambda ev, i=i: self._preset_named(i))
            e.bind('<FocusOut>', lambda ev, i=i: self._preset_named(i))
            tips.bind(e, TIPS['prename'])
            self._pre_rows.append((freq, var, e))
        tk.Label(t, text="Name a preset (a repeater's call sign, say) and press Enter: the tuner shows "
                         "the name while you're on it.", font=(fonts.UI_FAMILY, 8), fg='#6f8f8a',
                 bg=P).pack(anchor='w', pady=(10, 0))


    def _settings_colors(self, t, kit):
        """Colours: a theme for every display at once, then a swatch for each of the displays'
        colours, by display. A colour changed on top of a theme is kept for that theme."""
        tips, P, rb, cb, lab, row = kit
        r = row(t, 'THEME')
        self._theme_var = tk.StringVar(value=self.color_theme)
        keys = tk.Frame(r, bg=P)
        keys.pack(side=tk.LEFT)
        for i, (val, txt) in enumerate(THEME_NAMES):
            w = tk.Radiobutton(keys, text=txt, value=val, variable=self._theme_var, width=14,
                               command=self._theme_changed, **rb)
            w.grid(row=i // 4, column=i % 4, padx=1, pady=1)
            tips.bind(w, TIPS['theme'])
        self._theme_note = tk.Label(t, text='', font=(fonts.UI_FAMILY, 8), fg='#6f8f8a', bg=P)
        self._theme_note.pack(anchor='w', pady=(4, 0))
        cols = tk.Frame(t, bg=P)
        cols.pack(anchor='w', pady=(4, 0))
        self._swatches = {}
        for ci, (panel, title) in enumerate((('tuner', 'TUNER DISPLAY'), ('monitor', 'MONITOR DISPLAY'),
                                             ('screen', 'MONITOR SCREEN'))):
            col = tk.Frame(cols, bg=P)
            col.grid(row=0, column=ci, sticky='nw', padx=(0 if ci == 0 else 24, 0))
            tk.Label(col, text=title, anchor='w', **lab).pack(anchor='w', pady=(0, 4))
            for key, label, _ in COLOR_ITEMS[panel]:
                fr = tk.Frame(col, bg=P)
                fr.pack(anchor='w', pady=1)
                sw = tk.Canvas(fr, width=34, height=16, bg=P, highlightthickness=1,
                               highlightbackground='#3a3a3a', cursor='hand2')
                sw.pack(side=tk.LEFT)
                tx = tk.Label(fr, text=label, font=(fonts.UI_FAMILY, 9), fg='#cfcfcf', bg=P, anchor='w')
                tx.pack(side=tk.LEFT, padx=(8, 0))
                sw.bind('<ButtonRelease-1>', lambda e, k=key, l=label: self._pick_color(k, l))
                for seq in ('<Button-3>', '<Button-2>'):
                    sw.bind(seq, lambda e, k=key: self._reset_color(k))
                tips.bind(sw, TIPS['swatch'])
                self._swatches[key] = (sw, tx, label)
            b = tk.Button(col, text="THEME'S", font=fonts.FACE_FONT, fg='#cfcfcf', bg='#2a2a2a', relief=tk.FLAT,
                          activebackground='#3a3a3a', activeforeground='#ffffff',
                          command=lambda pn=panel: self._reset_panel(pn))
            b.pack(anchor='w', pady=(8, 0))
            tips.bind(b, TIPS['theme_reset'])
        tk.Label(t, text="Click a swatch to choose its colour; right-click it for the theme's.",
                 font=(fonts.UI_FAMILY, 8), fg='#6f8f8a', bg=P).pack(anchor='w', pady=(10, 0))
        self._refresh_swatches()

    # ---- the recorder
    def _rec_what_changed(self):
        self.rec_what = self._recwhat_var.get()
        self._save_settings()

    def _rec_fmt_changed(self):
        self.rec_audio_fmt = self._recfmt_var.get()
        self._save_settings()

    def _rec_info(self):
        """Settings > Recorder: the folder, and how long the room left on its disk lasts."""
        lab = getattr(self, '_recdir_label', None)
        if lab is None:
            return
        folder = self.rec_folder
        lab.config(text=folder if len(folder) <= 46 else '...' + folder[-43:])
        probe = folder                                  # (made at the first recording)
        while not os.path.isdir(probe) and os.path.dirname(probe) != probe:
            probe = os.path.dirname(probe)
        try:
            free = shutil.disk_usage(probe).free
        except OSError:
            self._recinfo_label.config(text="The folder's disk can't be reached")
            return
        hours = lambda rate: max(0, free - REC.reserve_bytes(rate)) / rate / 3600
        self._recinfo_label.config(
            text=f'{free / 1e9:.1f} GB free: about {hours(2 * 960e3):.1f} h of IQ, '
                 f'{hours(REC.audio_bytes_per_s("mp3", 48000)):,.0f} h of MP3')

    def _rec_folder_pick(self):
        from tkinter import filedialog
        start = self.rec_folder if os.path.isdir(self.rec_folder) else os.path.dirname(self.rec_folder)
        path = filedialog.askdirectory(parent=self._set, title='Recordings folder', initialdir=start)
        if path:
            self.rec_folder = os.path.normpath(path)
            self._save_settings()
            self._rec_info()

    def _rec_folder_open(self):
        """The recordings folder in the file manager."""
        try:
            os.makedirs(self.rec_folder, exist_ok=True)
            if sys.platform.startswith('win'):
                os.startfile(self.rec_folder)               # noqa (Windows only)
            else:
                subprocess.Popen(['open' if sys.platform == 'darwin' else 'xdg-open', self.rec_folder])
        except (OSError, AttributeError) as e:
            print(f'Could not open {self.rec_folder}: {e}')

    # ---- preset names
    @staticmethod
    def _preset_freq_text(c):
        """A preset as the Presets tab lists it: 146.94 MHz NFM, 1080 kHz AM."""
        f = c['freq']
        text = (f'{f / 1e3:.3f}'.rstrip('0').rstrip('.') + ' kHz' if c['band'] == 'AM' else
                f'{f / 1e6:.6f}'.rstrip('0').rstrip('.') + ' MHz')
        return f"{text} {(c.get('mode') or c['band']).replace('_', '')}"

    def _presets_refresh(self):
        """Settings > Presets: the band in use's presets (when the band or a preset changes)."""
        rows = getattr(self, '_pre_rows', None)
        if not rows:
            return
        key = self.bandkey
        lst = self.presets.get(key) or [None] * N_CHANNELS
        shown = (key, tuple((c['band'], round(c['freq'])) if c else None for c in lst))
        if shown == self._pre_shown:
            return
        self._pre_shown = shown
        b = BP.BY_KEY.get(key)
        self._pre_title.config(text=f"PRESETS ON {(b.name if b else key).upper()}")
        for (freq, var, e), c in zip(rows, lst):
            if c:
                freq.config(text=self._preset_freq_text(c))
                var.set(c.get('name', ''))
                e.grid()
            else:                                       # an empty preset: nothing to name
                freq.config(text='-')
                var.set('')
                e.grid_remove()

    def _preset_named(self, i):
        """A name typed for preset i+1 of the band shown."""
        if self._pre_shown is None:
            return
        lst = self.presets.get(self._pre_shown[0]) or []
        c = lst[i] if i < len(lst) else None
        if not c:
            return
        var = self._pre_rows[i][1]
        name = self._preset_label(var.get())
        var.set(name)
        if name != c.get('name', ''):
            if name:
                c['name'] = name
            else:
                c.pop('name', None)
            self._save_settings()

    def _cal_press(self):
        """Settings > S-meter > CALIBRATE: the station tuned now is the level typed."""
        try:
            known = float(self._cal_var.get().replace('\u2212', '-'))
        except ValueError:
            msg = 'Type the signal\'s level in dBm, for example -73.'
        else:
            msg = (self._smeter_calibrate(known) if -150 <= known <= 30
                   else 'That level is out of range: -150 to +30 dBm.')
        self._cal_msg = (msg, time.monotonic() + 6.0)

    def _cal_clear(self):
        self._cal_msg = (self._smeter_clear(), time.monotonic() + 6.0)

    def _channel_steps_changed(self):
        self.channel_steps = bool(self._chsteps_var.get())
        if self._channels_on():
            self._tune_to(self.freq)                    # onto a channel
        self._save_settings()

    def _squelch_level_changed(self):
        self.squelch_level, self.am_squelch_level = int(self._sql_var.get()), int(self._amsql_var.get())
        self._apply_mode()
        self._save_settings()

    def _ssb_tuning_changed(self, attr, value):
        """Settings > SSB / CW step or fine tune."""
        setattr(self, attr, value)
        self._save_settings()

    def _band_key_goes_changed(self):
        self.band_key_goes = self._goes_var.get()
        self._save_settings()

    def _size_changed(self):
        v = self._size_var.get()
        self.ui_size = 'fit' if v == 'fit' else float(v)
        self._save_settings()
        self._rescale(self._scale_for(self.ui_size))

    def _toggle_settings(self):
        if self._set_visible:
            self._set.withdraw()
            self._set_visible = False
            return
        if not getattr(self, '_set_placed', False):
            self._set_placed = True
            self._set.update_idletasks()
            r = self.root
            x = r.winfo_rootx() + 60
            y = max(0, min(r.winfo_rooty() + r.winfo_height() + 34,
                           r.winfo_screenheight() - self._set.winfo_reqheight() - 60))
            self._set.geometry(f'+{x}+{y}')
        self._gain_sync()
        self._rec_info()
        self._presets_refresh()
        self._set.deiconify()
        self._set.lift()
        self._set_visible = True

    def _gain_sync(self):
        self._slider_auto_val = self.rf_gain
        self.gain_var.set(self.rf_gain)
        self._style_agc_btn()
        self._update_gain_label(self.rf_gain)

    def _swatch_colour(self, key):
        """A colour as the displays show it: changed on top of the theme, else the theme's (None: the
        peak-hold marker, which takes its bar's)."""
        return self.colors.get(key) or theme_colors(self.color_theme)[key]

    def _refresh_swatches(self):
        n = len(self.colors)
        name = dict(THEME_NAMES)[self.color_theme]
        self._theme_note.config(text='' if not n else
                                f"{n} colour{'s' if n > 1 else ''} changed on top of {name}: THEME'S under a "
                                f"display puts it back.")
        for key, (sw, tx, label) in self._swatches.items():
            sw.delete('all')
            c = self._swatch_colour(key)
            if c is None:                              # peak hold: takes the bar's colour
                a = self._swatch_colour('lr')
                b = self._swatch_colour('lr_hot')
                sw.create_rectangle(0, 0, 17, 17, fill=a, outline='')
                sw.create_rectangle(17, 0, 36, 17, fill=b, outline='')
                tx.config(text=label + '  (same as bar)')
            else:
                sw.create_rectangle(0, 0, 36, 18, fill=c, outline='')
                tx.config(text=label)

    def _pick_color(self, key, label):
        from tkinter import colorchooser
        cur = self._swatch_colour(key) or self._swatch_colour('lr')
        _, h = colorchooser.askcolor(color=cur, parent=self._set, title=f'Colour: {label}')
        if h:
            self.colors[key] = h.lower()
            self._colors_changed(COLOR_PANEL[key])

    def _reset_color(self, key):
        if key in self.colors:
            del self.colors[key]
            self._colors_changed(COLOR_PANEL[key])

    def _reset_panel(self, panel):
        if any(COLOR_PANEL.get(k) == panel for k in self.colors):
            self.colors = {k: v for k, v in self.colors.items() if COLOR_PANEL.get(k) != panel}
            self._colors_changed(panel)

    def _colors_changed(self, panel):
        """Recolour the display a colour belongs to."""
        self._recolour((panel,))

    def _recolour(self, panels, plain=None):
        """Recolour displays (cached, so it's quick) and save. plain: the high-contrast look, when
        the theme has changed it (None: as it is)."""
        self._refresh_swatches()
        for w in (self.root, self._set):
            w.config(cursor='watch')
        self.root.update_idletasks()
        try:
            if 'tuner' in panels:
                self.vfd.set_colors(self._colors_for('tuner'), plain)
                self.menu.set_colors(self._colors_for('tuner'), plain)
                self._refresh_vfd(force=True)
                self._refresh_menu(force=True)
            if 'monitor' in panels:
                self.mvfd.set_colors(self._colors_for('monitor'), plain)
                self._mshown = None
            if 'screen' in panels:
                self.crt.set_colors(self._colors_for('screen'), plain)
        finally:
            for w in (self.root, self._set):
                w.config(cursor='')
        self._save_settings()

    def _theme_changed(self):
        """Settings > Colours > Theme: every display in it (with its own changed colours, if any),
        and for HIGH CONTRAST the plain displays and the black panels."""
        name = self._theme_var.get()
        if name == self.color_theme:
            return
        was = self._plain_look()
        self.color_theme = name
        plain = self._plain_look()
        self._recolour(('tuner', 'monitor', 'screen'), plain)
        if plain != was:
            self._render_plates()
            self._plain_controls()

    def _plain_controls(self):
        """Settings > Panel's finish and glass glow: set aside while HIGH CONTRAST is the theme."""
        plain = self._plain_look()
        state = tk.DISABLED if plain else tk.NORMAL
        for w in self._finish_btns:
            w.config(state=state)
        self._glow_scale.config(state=state)
        self._plain_note.config(text='High contrast: black panels, no glow' if plain else '')

    def _override_changed(self):
        self.override = bool(self._ovr_var.get())
        if not self.override and not self._in_band():
            self._tune_to(self.freq)                   # back inside the band
        self._save_settings()

    def _blankers_changed(self):
        self.am_ib, self.am_nb = bool(self._ib_var.get()), self._amnb_var.get()
        if self.tb is not None and self.tb.has('blankers'):
            self.tb.set_blankers(impulse=self._enh('am_ib'), noise=self._enh('am_nb'))
        self._save_settings()

    def _am_restore_changed(self):
        self.am_restore = bool(self._amrest_var.get())
        if self.tb is not None and self.tb.has('am_restore'):
            self.tb.set_restore_highs(self._enh('am_restore'))
        self._save_settings()

    def _am_nr_changed(self):
        self.am_nr = bool(self._amnr_var.get())
        if self.tb is not None and self.tb.has('am_nr'):
            self.tb.set_noise_reduction(self._enh('am_nr'))
        self._save_settings()

    def _am_hum_changed(self):
        self.am_hum = bool(self._amhum_var.get())
        if self.tb is not None and self.tb.has('am_hum'):
            self.tb.set_hum_filter(self._enh('am_hum'))
        self._save_settings()

    def _am_detector_changed(self):
        self.am_detector = self._amdet_var.get()
        if self.tb is not None and self.tb.has('am_sync'):
            self.tb.set_detector(self._enh('am_detector'))
        self._save_settings()

    def _am_stereo_changed(self):
        self.am_stereo = self._ams_var.get()
        if self.tb is not None and self.tb.has('am_stereo'):
            self.tb.set_stereo_system(self.am_stereo)
        self._save_settings()

    def _am_width_changed(self):
        self.am_normal_hz = int(self._amw_var.get())    # (the 10 kHz list's: _am_width maps it)
        self.am_auto_width = bool(self._amauto_var.get())
        if self.tb is not None and self.tb.has('am_width'):
            self.tb.set_auto_ceiling(self._am_width())
            self.tb.set_if_mode('auto' if self._enh('am_auto_width') else 'fixed')
        self._save_settings()

    def _nrsc_changed(self):
        self.am_nrsc = bool(self._nrsc_var.get())
        if self.tb is not None and self.tb.has('nrsc'):
            self.tb.set_nrsc_deemphasis(self.am_nrsc)
        self._save_settings()

    def _sync_changed(self):
        self.sync_audio = bool(self._sync_var.get())
        self._save_settings()

    def _glow_changed(self, _v=None):
        g = float(self._glow_var.get()) / 100.0
        if abs(g - self.glow) < 1e-6:
            return
        self.glow = self.vfd.glow = self.mvfd.glow = self.menu.glow = g
        self._refresh_vfd(force=True)
        self._refresh_menu(force=True)
        self._mshown = None
        self._save_settings()

    def _rds_scale_changed(self):
        self.rds_scale = self._rdss_var.get()
        self._mpx_t = 0.0
        self._save_settings()

    def _enh_changed(self):
        self.blend_on, self.hicut_on = self._blend_var.get(), self._hicut_var.get()
        self.eq_mode = self._eq_var.get()
        if self.tb is not None and self.tb.has('fm_helpers'):
            self.tb.set_enhancements(blend=self._enh('blend_on'), hicut=self._enh('hicut_on'))
        if self.tb is not None and self.tb.has('echo'):
            self.tb.set_eq_mode(self._enh('eq_mode'))
        self._save_settings()

    def _sca_changed(self):
        self.sca_deemph = int(self._sca_var.get())
        if self.tb is not None and self.tb.has('sca'):
            self.tb.set_sca_deemphasis(self.sca_deemph)
        self._save_settings()

    def _fm_assist_changed(self):
        self.dip_hicut, self.noise_red = self._nb_var.get(), self._nr_var.get()
        if self.tb is not None and self.tb.has('fm_helpers'):
            self.tb.set_dip_hicut(self._enh('dip_hicut'))
            self.tb.set_noise_reduction(self._enh('noise_red'))
        self._save_settings()

    def _if_changed(self):
        self.if_mode = self._if_var.get()                 # FM only; AM has its own width settings
        if self.tb is not None and self.tb.has('fm_bandwidth'):
            self.tb.set_if_mode(self._enh('if_mode'))
        self._save_settings()

    def _finish_changed(self):
        """Settings > Panel > Finish: the panels redrawn in it."""
        f = self._finish_var.get()
        if f != self.finish:
            self.finish = f
            self._render_plates()
            self._save_settings()

    def _badge_changed(self):
        """Settings > Panel > Window title (the tuner's nameplate once; the panel has none now)."""
        t = self._badge_var.get().strip()[:24]
        if t != self.badge:
            self.badge = t
            self._update_title()
            self._save_settings()

    def _peak_mode_changed(self):
        self.peak_mode = self._pk_var.get()
        self._mshown = None
        self._save_settings()

    def _output_changed(self):
        self.output_db = float(self._out_var.get())
        self._apply_output()
        self._save_settings()

    def _on_gain_change(self, val):
        gain = float(val)
        if self._slider_auto_val is not None and abs(gain - self._slider_auto_val) < 0.05:
            return
        self._slider_auto_val = None
        self.agc_on = False
        if self.tb:
            self.tb.set_manual_gain(gain)
            gain = self.tb.gain_db
        self.rf_gain = gain
        self._style_agc_btn()
        self._update_gain_label(gain)

    def _toggle_agc(self):
        self.agc_on = not self.agc_on
        if self.tb:
            self.tb.set_agc(self.agc_on)
        self._style_agc_btn()
        self._update_gain_label(self.rf_gain)
        self._save_settings()

    def _style_agc_btn(self):
        self.agc_btn.set_tint('green' if self.agc_on else None)

    def _update_gain_label(self, gain):
        if self.device in devices.OWN_GAIN:
            self.gain_label.config(text='ITS OWN AGC')
            return
        self.gain_label.config(text=f"{'AGC' if self.agc_on else 'MAN'} {gain:4.1f} dB")

    def _gain_controls(self):
        """The tuner gain's slider over the device's range; nothing to set on one that sets its own."""
        top = {'rtl': 49.6, 'hackrf': max(devices.hackrf_gains(self.hackrf_amp))}.get(self.device, 0.0)
        own = self.device in devices.OWN_GAIN
        self._gain_scale.configure(to=top, state=tk.DISABLED if own else tk.NORMAL)
        self.gain_var.set(min(self.rf_gain, top))
        self._update_gain_label(self.rf_gain)

    # ---- the device (radio/devices.py)
    def _device_changed(self):
        """Settings > Device: the radio restarts on it, from its own starting gain; tuned where it
        can't go, on FM (every device has it)."""
        dev = self._device_var.get()
        if dev == self.device:
            return
        if self._iq_locked():
            self._device_var.set(self.device)
            return
        self.device, self.rf_gain = dev, devices.START_GAIN[dev]
        self._gain_controls()
        if not devices.covers(dev, self.freq):
            if self.power_on:
                self._band_key('FM')
            else:
                self.band, self.bandkey, self.freq = 'FM', 'FM', self.fm_freq
        self._device_restart()
        self._save_settings()

    def _hackrf_changed(self):
        """Settings > Device > HackRF: its rate, or its RF amp allowed or not."""
        rate, amp = float(self._hackrf_rate_var.get()), bool(self._hackrf_amp_var.get())
        if (rate, amp) == (self.hackrf_rate, self.hackrf_amp):
            return
        if self.device == 'hackrf' and self._iq_locked():
            self._hackrf_rate_var.set(self.hackrf_rate)
            self._hackrf_amp_var.set(self.hackrf_amp)
            return
        self.hackrf_rate, self.hackrf_amp = rate, amp
        if self.device == 'hackrf':
            self._gain_controls()
            self._device_restart()
        self._save_settings()

    def _device_restart(self):
        """The receiver opened again on the device as set (the backend's loop reopens it)."""
        if self.power_on and self.tb is not None:
            self._restart_req, self._pending_mode = True, (self.band,) + self._source_for(self.band, self.freq)
