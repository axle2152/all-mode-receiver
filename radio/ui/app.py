"""
radio/ui/app.py - The tuner and monitor window itself (TunerApp) and main().

TunerApp builds the window, runs the receiver in a thread of its own, and ticks the displays. What
it does is in mixins, a module each: the settings file (persist.py), tuning, bands and presets
(tuning.py), the tuner's display (display.py), the Bands & Modes unit (bands_unit.py), the Monitor
unit (monitor_unit.py), the recorder (recording.py), and the Settings and Advanced windows
(settings.py, advanced.py). They share the window's state as attributes of self; the window's
tables are in tables.py.
"""
import gc
import threading
import time
import traceback
import tkinter as tk
from collections import deque

from PIL import Image, ImageDraw, ImageTk

from .. import devices
from .advanced import AdvancedWindow
from .art import _rrect, panel_plate
from .backend import AMReceiver, FMStereoReceiver, HFReceiver, NFMReceiver
from . import bandplan as BP
from .bands_unit import BandsUnit
from .cli import build_parser
from .constants import (
    DIRECT_WAIT_S, LAMP_TEST_S, UI_TICK_MS, FIT_WIDTH, SCALE_MAX, SCALE_MIN)
from .crt import Crt
from .display import TunerDisplay
from .fonts import draw_text, font, text_width, use_nimbus_in_tk
from .monitor import DelayLine, MonitorLogic
from .monitor_unit import MonitorUnit
from .persist import SettingsFile
from .. import recorder as REC
from .recording import Recording
from .settings import SettingsWindow
from .tables import FREQ_ATTR, RX_CLASS, MENU_GROUPS, TUNER_BANDS
from .theme import (
    ADV_KEY, BANDS_KEY, DIRECT_KEY, FINE_DN, FINE_UP, TUNER_BAND_KEYS, BANDS_H, BASE_H, BASE_W,
    COLOR_DEFAULTS, COLOR_PANEL, CRT_BOX, CRT_WIN, FILTER_DN, FILTER_UP, GROUP_KEYS, MENU_BOX,
    MENU_WIN, N_SOFT, PLAIN_FINISH, theme_colors, theme_plain,
    REV_KEY, SOFT_X0, SOFT_X1, SOFT_Y, SQL_DN, SQL_UP, TONE_KEY, ECHO_KEY, FINISHES, FREEZE_KEY,
    ENH_KEY, HOLD_KEY, IF_KEY, KEY_PX, LABEL_PX, LABEL_Y, LOWER_LABEL_Y, MEM_KEY, METER_KEY, MONITOR_KEY,
    MONO_KEY, MPX_KEY, PAD_GAP, PAD_PX, PAD_ROWS, PAD_W, PAD_X, PLAY_KEY, POWER_KEY, PPM_KEY,
    RACK_GAP, REC_KEY, RESET_KEY, ROW3_LABEL_Y, STOP_KEY, SET_KEY, SMALL_PX, SS, TUNE_DOWN,
    TUNE_UP, VFD_BOX, VU_KEY, WIN)
from .tuning import Tuning
from .vfd import MenuVfd, MonitorVfd, TunerVfd
from .widgets import Key
from ..winpower import full_speed


# ---------------------------------------------------------------------------
# The tuner and monitor
# ---------------------------------------------------------------------------

class TunerApp(SettingsFile, Tuning, TunerDisplay, BandsUnit, MonitorUnit, Recording,
               SettingsWindow, AdvancedWindow):
    def __init__(self, root, scale=None, freq=None, rf_gain=None, agc=None, lmr_gain=1.0,
                 log_path=None, record_iq=None, am_source=None, upconverter_hz=None,
                 audio_device='', device=None):
        self.root, self.s = root, scale
        saved = self._load_settings()                   # the settings file (persist.SETTINGS), and
        self._apply_settings(saved, self._load_head_unit_settings())   # each setting's attribute
        self.theme_tweaks['classic'] = saved.get('colors', {})         # (CLASSIC's: as before themes)
        if rf_gain is not None:                         # the command line's, over the file's
            self.rf_gain = rf_gain
        if agc is not None:
            self.agc_on = agc
        if device is not None and device != self.device:   # --device: from its own starting gain
            self.device, self.rf_gain = device, devices.START_GAIN[device] if rf_gain is None else rf_gain
        if scale is None:                               # --scale overrides Settings > Size
            self.s = self._scale_for(self.ui_size)

        if freq is not None:
            self.band = self._family_for(freq)
            setattr(self, FREQ_ATTR[self.band], freq)
        if RX_CLASS.get(self.band) is None:
            self.band = 'FM'
        self.am_source, self.upconverter_hz = am_source or 'direct_q', upconverter_hz
        self.audio_device = audio_device or ''         # GNU Radio sound output; '' = system default
        self.fm_freq = self._fit('FM', self.fm_freq)
        self.am_freq = self._fit('AM', self.am_freq)
        self.nfm_freq = self._fit('NFM', self.nfm_freq)
        self.hf_freq = self._fit('HF', self.hf_freq)
        self.freq = getattr(self, FREQ_ATTR[self.band])
        if not devices.covers(self.device, self.freq):  # left there on a device that reached it
            self.band, self.freq = 'FM', self.fm_freq   # (FM broadcast: every device has it)
        self._home_ask_until = 0.0
        self.bandkey = self._start_band_key(saved.get('bandkey'))
        self.mode = self._start_mode(saved.get('mode'))
        self.menu_group = saved.get('menu_group') or BP.band(self.bandkey).group   # what the soft keys pick
        self.menu_page = self._page_of(self.menu_group)
        self._menu_band = self.bandkey
        self._menu_shown = None
        self.tsq_hz, self._tsq_freq = None, None        # tone squelch: its tone, and the channel it's for
        self.rev_from, self._rev_input = None, None     # Rev: the repeater's output, and the input tuned
        self._here = None                               # a recalled preset's offset and tone, for its channel
        self._heard = None                              # (channel, CTCSS tone) last heard there
        self._mode_applied = None
        self._rec = None                                # a recording in progress (_rec_start)
        self._playback = None                           # a recording playing in place of the dongle
        self._rec_check_t = 0.0
        self._rec_key_t = -1e9                          # Rec last pressed (a double click is one press)
        self._rec_lock = threading.RLock()              # the recorder and the backend thread
        self._live_tb = None                            # the receiver once started (recorders join it)
        self.freeze     = False
        self.lmr_gain   = lmr_gain
        self._backend_args = dict(lmr_gain=lmr_gain, log_path=log_path, record_iq=record_iq)
        self._run_mode = None                           # (band, AM source, FM device args) running now
        self._pending_mode = None                       # what a queued restart will open

        self.tb = None
        self.running, self._radio_run, self._restart_req = True, True, False
        self._power_job = None
        self._status = 'Connecting...'
        self._error_count, self._MAX_ERRORS = 0, 5

        now = time.monotonic()
        self._tuned_t = self._tb_t = now
        self._lamp_until = now + LAMP_TEST_S if self.power_on else 0.0
        self._seek_state, self._seek_job = None, None
        self._hold_job = None
        self._entry, self._entry_job = None, None
        self._memory_until = 0.0
        self._last_ch = None
        self._flash = None
        self._q_on = False
        self._sig, self._sig_t = 0.0, now
        self._sm, self._sm_t = 0.0, now                  # the S-meter's bar, smoothed
        self._cal_label, self._cal_msg = None, None     # Settings > S-meter: status, last result
        self._shown = self._mshown = None
        self._rt_text, self._rt_pos, self._rt_t = '', 0, 0.0
        self._sync_seen_t = 0.0                         # station data last in sync (_rds_fields)
        self._direct, self._direct_t, self._dm_msg = None, 0.0, None   # direct entry; a short message
        self._lag, self._lag_tb, self._lag_t = None, None, now     # (meters, front end) seconds behind
        self._rx_line = DelayLine()                                 # tuner indicators, as measured
        self._mon_q, self._mon_last = deque(), None                 # monitor readings, waiting for the audio

        self.mon = MonitorLogic(self.meter_mode, self.peak_hold)
        self._mon_t = now
        self._mon_settle_until = now + 1.0
        self._mon_reset_req = False
        self._meters_missing = False
        self._mpx_stats, self._mpx_t = {}, 0.0
        self._ifs, self._echo, self._echo_t = None, None, 0.0
        self._mpx_avg = self._am_if_avg = None
        self._errors = set()
        self._adv_visible = False
        self._slider_auto_val = None
        self._lag_label = None

        use_nimbus_in_tk(self.root)
        self._build_ui()
        self._build_advanced()
        self._build_settings()
        threading.Thread(target=self._run_backend_loop, daemon=True).start()
        self.root.after(UI_TICK_MS, self._tick)
        self.root.protocol('WM_DELETE_WINDOW', self._on_close)

    # ------------------------------------------------------------------
    # Back end lifecycle (the head unit's pattern)
    # ------------------------------------------------------------------

    def _run_backend_loop(self):
        while self.running:
            if not self._radio_run:
                time.sleep(0.1)
                continue
            self._error_count = 0
            self._set_status('Connecting...')
            try:
                self._restart_req = False
                am_src, fm_args = self._source_for(self.band, self.freq)
                self._run_mode = (self.band, am_src, fm_args)
                pb = self._playback                       # a recording in place of the dongle
                rx = (lambda cls: REC.played(cls, pb['path'], pb['meta'])) if pb else (lambda cls: cls)
                if self.band == 'AM':
                    self.tb = rx(AMReceiver)(freq=self.freq, rf_gain=self.rf_gain, agc=self.agc_on,
                                         am_source=am_src, upconverter_hz=self.upconverter_hz,
                                         device_args=fm_args, audio_device=self.audio_device)
                elif self.band == 'NFM':
                    self.tb = rx(NFMReceiver)(freq=self.freq, rf_gain=self.rf_gain, agc=self.agc_on,
                                          device_args=fm_args, audio_device=self.audio_device,
                                          width=self._nfm_width())
                elif self.band == 'HF':
                    m = self._hf_mode()
                    self.tb = rx(HFReceiver)(freq=self.freq, rf_gain=self.rf_gain, agc=self.agc_on,
                                         am_source=am_src, upconverter_hz=self.upconverter_hz,
                                         device_args=fm_args, audio_device=self.audio_device, mode=m,
                                         width=self.hf_widths[m])
                else:
                    self.tb = rx(FMStereoReceiver)(freq=self.freq, rf_gain=self.rf_gain, agc=self.agc_on,
                                               device_args=fm_args, audio_device=self.audio_device,
                                               **self._backend_args)
                tb = self.tb
                g = 10 ** (self.output_db / 20)
                tb.set_output_gain(g, g)
                tb.set_tone(0, 0)                          # flat, like a component tuner
                self._apply_dsp(tb)
                self._apply_mono()
                self._radio_mute()
                tb.start()
                with self._rec_lock:                       # a recording carries on into it
                    self._live_tb = tb
                    self._rec_attach(tb)
                self._tb_t = self._tuned_t = time.monotonic()
                self._mon_settle_until = self._tb_t + 1.0     # its filters' start-up burst isn't program
                self._mon_reset_req = True
                self._set_status('Ready')
                self._blend_loop()
            except Exception as e:
                self._set_status(f'Error: {e}')
            finally:
                with self._rec_lock:                       # the recorder leaves it alone now
                    self._live_tb = None
                tb, self.tb = self.tb, None
                if tb is not None:
                    if tb.device == self.device and not tb.own_gain:   # (a device switch: its own)
                        self.rf_gain = tb.gain_db
                        self.agc_on = tb.agc_enabled
                    try:
                        tb.stop()                # (a top block has no close(): dropping it releases
                        tb.wait()                # the device, below)
                    except Exception as e:
                        self._report('receiver stop', e)
                tb = None                        # drop the last reference so the dongle is
                gc.collect()                     # released before the next attempt opens it
            if not self.running:
                break
            if not self._radio_run:
                self._set_status('Off')
                continue
            if self._restart_req:
                continue
            self._set_status('Dongle lost, retrying in 3 s...')
            for _ in range(30):
                if not self.running:
                    break
                time.sleep(0.1)

    def _blend_loop(self):
        while self.running and self._radio_run and not self._restart_req:
            try:
                self.tb.update_blend()
                self._error_count = 0
            except Exception as e:
                self._error_count += 1
                if self._error_count >= self._MAX_ERRORS:
                    print(f'Receiver stopped: {type(e).__name__}: {e}')   # why, in the terminal
                    if not isinstance(e, RuntimeError):
                        traceback.print_exc()
                    return
            time.sleep(0.02)

    def _set_status(self, msg):
        self._status = msg
        if msg not in ('Ready', 'Off', 'Connecting...'):
            print(msg)
        try:
            self.root.after(0, self._update_title)
        except (tk.TclError, RuntimeError):            # the window is closing: no title to update
            pass
        except Exception as e:
            self._report('status', e)

    def _update_title(self):
        t = self.badge or 'Stereo Tuner'
        if self._status not in ('Ready', 'Off', ''):
            t += f'  ({self._status})'
        self.root.title(t)
        if getattr(self, 'status_var', None) is not None:
            self.status_var.set(self._status)

    def _report(self, where, e):
        key = (where, type(e).__name__)
        if key not in self._errors:
            self._errors.add(key)
            traceback.print_exc()

    # ------------------------------------------------------------------
    # Audio and DSP state
    # ------------------------------------------------------------------

    def _moving(self):
        return bool(self._seek_state)

    def _radio_mute(self):
        tb = self.tb
        if tb is not None:
            tb.set_mute((not self.power_on) or self._moving())

    def _apply_mono(self):
        """Mono: FM zeroes the L-R gain; AM ignores the C-QUAM stereo. STEREO stays dark."""
        tb = self.tb
        if tb is not None and tb.has('mono'):
            tb.set_force_mono(self.fm_mono)

    def _apply_output(self):
        if self.tb is not None:
            g = 10 ** (self.output_db / 20)
            self.tb.set_output_gain(g, g)

    # What each enhancement's setting counts as while the Enhance key is up. The settings themselves
    # stay as they are, for when it's down again. (A filter width chosen by hand isn't one.)
    BYPASSED = dict(blend_on=False, hicut_on=False, eq_mode='off', dip_hicut=False, noise_red=False,
                    am_detector='envelope', am_restore=False, am_nr=False, am_hum=False, am_ib=False,
                    am_nb='off', am_auto_width=False)

    def _enh(self, name):
        """An enhancement's setting as it counts now: its own, or none with the Enhance key up."""
        v = getattr(self, name)
        if self.enhance:
            return v
        if name == 'if_mode':                          # broadcast FM's filter: no narrowing by itself
            return 'wide' if v == 'auto' else v
        return self.BYPASSED[name]

    def _apply_enhancements(self, tb):
        """Every enhancement the receiver has, set as the settings and the Enhance key say."""
        if tb.has('fm_helpers'):
            tb.set_enhancements(blend=self._enh('blend_on'), hicut=self._enh('hicut_on'))
            tb.set_dip_hicut(self._enh('dip_hicut'))
            tb.set_noise_reduction(self._enh('noise_red'))
        if tb.has('echo'):
            tb.set_eq_mode(self._enh('eq_mode'))
        if tb.has('fm_bandwidth'):
            tb.set_if_mode(self._enh('if_mode'))
        if tb.has('am_width'):
            tb.set_if_mode('auto' if self._enh('am_auto_width') else 'fixed')
        if tb.has('am_stereo'):
            tb.set_stereo_blend(self.enhance)
        if tb.has('am_sync'):
            tb.set_detector(self._enh('am_detector'))
        if tb.has('am_restore'):
            tb.set_restore_highs(self._enh('am_restore'))
        if tb.has('am_nr'):
            tb.set_noise_reduction(self._enh('am_nr'))
        if tb.has('am_hum'):
            tb.set_hum_filter(self._enh('am_hum'))
        if tb.has('blankers'):
            tb.set_blankers(impulse=self._enh('am_ib'), noise=self._enh('am_nb'))

    def _toggle_enhance(self):
        """The Enhance key, E, or Settings > Reception: every enhancement as set, or none at all."""
        self.enhance = not self.enhance
        if self.tb is not None:
            self._apply_enhancements(self.tb)
        self._message('ENHANCEMENTS ON' if self.enhance else 'ENHANCEMENTS OFF')
        if getattr(self, '_enhance_var', None) is not None:
            self._enhance_var.set(self.enhance)
        self._refresh_keys()
        self._save_settings()

    def _apply_dsp(self, tb):
        """Every setting the receiver has a feature for (Receiver.FEATURES)."""
        if tb.has('am_width'):
            tb.set_auto_ceiling(self._am_width())       # (first: fixed or AUTO starts from it)
        self._apply_enhancements(tb)
        if tb.has('am_width'):
            tb.set_wide(self.am_wide)
        if tb.has('nrsc'):
            tb.set_nrsc_deemphasis(self.am_nrsc)
        if tb.has('am_stereo'):
            tb.set_stereo_system(self.am_stereo)
        if tb.has('sca'):
            tb.set_sca_deemphasis(self.sca_deemph)
        self._mode_applied = None                      # a new receiver: send it all (a new one can
        self._apply_mode(tb)                           # reuse a gone one's id, so never assume)

    def _nfm_width(self):
        return self.mode if self.mode in ('NFM', 'NFM2') else 'NFM'

    def _hf_mode(self):
        return self.mode if self.mode in BP.FILTERS else 'USB'

    def _apply_mode(self, tb=None):
        """What the window keeps for the mode, sent when it changes: narrow FM's width (from the
        mode), squelch and tone squelch; the HF receiver's mode and filter; broadcast FM's
        de-emphasis for the band and region. None restarts."""
        self._am_width_labels()                         # Settings > AM width: the band's spacing's widths
        tb = tb or self.tb
        if tb is None:
            return
        m = self._hf_mode()
        deemph = BP.fm_deemphasis_us(self.bandkey) if tb.has('fm_deemphasis') else None
        spacing = self._am_spacing() if tb.has('am_spacing') else None
        want = (id(tb), self._nfm_width(), self.squelch_level if self.squelch_on else 0, self.tsq_hz,
                m, self.hf_widths[m], deemph, spacing)
        if want == self._mode_applied:
            return
        self._mode_applied = want
        if deemph is not None:                          # the region's FM, or the TV band's system
            tb.set_deemphasis(deemph)
        if spacing is not None:                         # 9 or 10 kHz: the neighbours, widths...
            tb.set_channel_spacing(spacing)
            tb.set_auto_ceiling(self._am_width())       # the chosen width, in that spacing's list
        if tb.has('nfm_width'):
            tb.set_width(want[1])
        if tb.has('squelch'):
            tb.set_squelch(want[2])
        if tb.has('ctcss'):
            tb.set_tone_squelch(want[3])
        if tb.has('hf_mode'):
            tb.set_mode(m, want[5])

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _scale_for(self, size):
        """The panels' scale for Settings > Size on this screen. 'fit': FIT_WIDTH of the screen's
        width, within its height (a 1080p screen gets about 1.17, a 4K one about 2.3); a chosen
        size, as given, unless the screen is too small for it."""
        r = self.root
        h = 2 * BASE_H + BANDS_H + 2 * RACK_GAP         # the tuner, the bands and the monitor
        sw, sh = r.winfo_screenwidth(), r.winfo_screenheight()
        room = min((sw - 20) / BASE_W, (sh - 100) / h)
        want = FIT_WIDTH * sw / BASE_W if size == 'fit' else float(size)
        return max(SCALE_MIN, min(SCALE_MAX, want, room))

    def _rescale(self, s):
        """Redraw the two panels at scale s (Settings > Size), in place."""
        if abs(s - self.s) < 1e-3:
            return
        self.s = s
        for cv in (self.canvas, self.bcanvas, self.mcanvas):
            cv.destroy()
        self._shown = self._mshown = None
        self._build_ui()

    def _build_ui(self):
        s = self.s
        W, H = round(BASE_W * s), round(BASE_H * s)
        self._update_title()
        self.root.resizable(False, False)
        self.root.configure(bg='#161616')
        self.canvas = c = tk.Canvas(self.root, width=W, height=H, highlightthickness=0, bd=0)
        c.pack()
        self.bcanvas = bc = tk.Canvas(self.root, width=W, height=round(BANDS_H * s), highlightthickness=0, bd=0)
        if self.bands_on:
            bc.pack(pady=(round(RACK_GAP * s), 0))
        self.mcanvas = mc = tk.Canvas(self.root, width=W, height=H, highlightthickness=0, bd=0)
        if self.monitor_on:
            mc.pack(pady=(round(RACK_GAP * s), 0))

        self._plate_item = c.create_image(0, 0, anchor='nw')
        self._bplate_item = bc.create_image(0, 0, anchor='nw')
        self._mplate_item = mc.create_image(0, 0, anchor='nw')
        self._render_plates()

        plain = self._plain_look()
        self.vfd = TunerVfd(s, self._colors_for('tuner'), plain)
        self.vfd_item = c.create_image(round(VFD_BOX[0] * s), round(VFD_BOX[1] * s), anchor='nw')
        for seq in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
            c.bind(seq, self._wheel)
        c.tag_bind(self.vfd_item, '<ButtonRelease-1>', self._vfd_click)

        self.mvfd = MonitorVfd(s, self._colors_for('monitor'), plain)
        self.vfd.glow = self.mvfd.glow = self.glow
        self.mvfd_item = mc.create_image(round(VFD_BOX[0] * s), round(VFD_BOX[1] * s), anchor='nw')
        self.crt = Crt(s)
        self._crt_shown = None                          # the scope's frame on the screen now
        self.crt.set_colors(self._colors_for('screen'), plain)
        self.crt_item = mc.create_image(round(CRT_BOX[0] * s), round(CRT_BOX[1] * s), anchor='nw')
        self.menu = MenuVfd(s, self._colors_for('tuner'), plain)
        self.menu.glow = self.glow
        self.menu_item = bc.create_image(round(MENU_BOX[0] * s), round(MENU_BOX[1] * s), anchor='nw')
        self._menu_shown = None

        self.keys = []
        K = lambda cv, *a, **kw: self.keys.append(Key(cv, *a, s=s, **kw)) or self.keys[-1]
        K(c, POWER_KEY, on_press=self._toggle_power, latched=lambda: self.power_on)
        K(c, BANDS_KEY, legend='Bands', size=KEY_PX, on_press=self._toggle_bands,
          latched=lambda: self.bands_on)
        K(c, MONITOR_KEY, legend='Monitor', size=KEY_PX, on_press=self._toggle_monitor,
          latched=lambda: self.monitor_on)
        K(c, ADV_KEY, legend='Advanced', size=KEY_PX, on_press=self._toggle_advanced,
          latched=lambda: self._adv_visible)
        K(c, SET_KEY, legend='Settings', size=KEY_PX - 1, on_press=self._toggle_settings,
          latched=lambda: getattr(self, '_set_visible', False))
        for i, n in enumerate((1, 2, 3, 4, 5, 6, 7, 8, 9, 0)):
            row, col = divmod(i, 5)
            x0 = PAD_X + col * (PAD_W + PAD_GAP)
            y0, y1 = PAD_ROWS[row]
            K(c, (x0, y0, x0 + PAD_W, y1), legend=str(n), size=PAD_PX, on_press=lambda n=n: self._digit(n))
        K(c, MEM_KEY, legend='Memory', size=KEY_PX, on_press=self._memory)
        K(c, MONO_KEY, legend='Mono', size=KEY_PX, on_press=self._toggle_mono, latched=lambda: self.fm_mono)
        K(c, METER_KEY, legend='S units', size=KEY_PX - 1, on_press=self._meter_toggle,
          latched=lambda: self.meter_view.get(self.band, 'Q') == 'S')
        K(c, ENH_KEY, legend='Enhance', size=KEY_PX - 1, on_press=self._toggle_enhance,
          latched=lambda: self.enhance)
        K(c, TUNE_DOWN, legend='Down', icon='left', size=KEY_PX,
          on_press=lambda: self._tune_press(-1), on_release=self._tune_release)
        K(c, TUNE_UP, legend='Up', icon='right', size=KEY_PX,
          on_press=lambda: self._tune_press(+1), on_release=self._tune_release)
        K(c, FINE_DN, icon='left', size=KEY_PX, on_press=lambda: self._fine(-1))
        K(c, FINE_UP, icon='right', size=KEY_PX, on_press=lambda: self._fine(+1))
        for box, (label, _) in zip(TUNER_BAND_KEYS, TUNER_BANDS):
            K(c, box, legend=label, size=KEY_PX, on_press=lambda l=label: self._tuner_band(l),
              latched=lambda l=label: self._tuner_band_lit(l))
        K(c, DIRECT_KEY, legend='Direct', size=KEY_PX, on_press=self._direct_toggle,
          latched=lambda: self._direct is not None)
        # the Bands & Modes unit
        for i, box in enumerate(self._soft_boxes()):
            K(bc, box, on_press=lambda i=i: self._soft(i))
        for box, (gid, label) in zip(GROUP_KEYS, MENU_GROUPS):
            K(bc, box, legend=label, size=KEY_PX - 1, on_press=lambda g=gid: self._menu_group_key(g),
              latched=lambda g=gid: self.menu_group == g)
        K(bc, FILTER_DN, icon='left', size=KEY_PX, on_press=lambda: self._filter_step(-1))
        K(bc, FILTER_UP, icon='right', size=KEY_PX, on_press=lambda: self._filter_step(+1))
        K(bc, SQL_DN, legend='-', size=KEY_PX + 3, on_press=lambda: self._squelch_step(-1))
        K(bc, SQL_UP, legend='+', size=KEY_PX + 3, on_press=lambda: self._squelch_step(+1))
        K(bc, REV_KEY, legend='Rev', size=KEY_PX, on_press=self._rev_key, latched=lambda: self.rev_from is not None)
        K(bc, TONE_KEY, legend='Tone', size=KEY_PX, on_press=self._tone_key, latched=lambda: self.tsq_hz is not None)

        K(mc, RESET_KEY, legend='Reset', size=KEY_PX, on_press=self._mon_reset)
        K(mc, PPM_KEY, legend='PPM', size=KEY_PX, on_press=lambda: self._set_meter_mode('ppm'),
          latched=lambda: self.meter_mode == 'ppm')
        K(mc, VU_KEY, legend='VU', size=KEY_PX, on_press=lambda: self._set_meter_mode('vu'),
          latched=lambda: self.meter_mode == 'vu')
        K(mc, HOLD_KEY, legend='Hold', size=KEY_PX, on_press=self._toggle_hold, latched=lambda: self.peak_hold)
        for box, mode, legend in ((IF_KEY, 'IF', 'IF'), (MPX_KEY, 'MPX', 'MPX'), (ECHO_KEY, 'ECHO', 'Echo')):
            K(mc, box, legend=legend, size=KEY_PX, on_press=lambda m=mode: self._set_scope(m),
              latched=lambda m=mode: self.scope_mode == m)
        K(mc, FREEZE_KEY, legend='Freeze', size=KEY_PX, on_press=self._toggle_freeze,
          latched=lambda: self.freeze)
        K(c, REC_KEY, legend='Rec', icon='rec', size=KEY_PX, on_press=self._rec_key,
          latched=lambda: self._rec is not None)
        K(c, PLAY_KEY, legend='Play', icon='play', size=KEY_PX, on_release=self._play_key,
          latched=lambda: self._playback is not None)     # (its file dialog opens as the key comes up)
        K(c, STOP_KEY, legend='Stop', icon='stop', size=KEY_PX, on_press=self._stop_key)

        r = self.root
        r.bind('<Return>', lambda e: self._direct_toggle())
        r.bind('<KP_Enter>', lambda e: self._direct_toggle())
        r.bind('<Escape>', lambda e: self._direct_cancel())
        r.bind('<BackSpace>', lambda e: self._direct_back())
        for seq in ('<period>', '<KP_Decimal>'):
            r.bind(seq, lambda e: self._direct_key('.'))
        r.bind('<Left>', lambda e: self._step(-1, manual=True))
        r.bind('<Right>', lambda e: self._step(+1, manual=True))
        r.bind('<Shift-Left>', lambda e: self._search_key(-1))
        r.bind('<Shift-Right>', lambda e: self._search_key(+1))
        for n in range(10):
            r.bind(str(n), lambda e, n=n: self._digit(n))
        for ch, fn in (('m', self._memory), ('f', lambda: self._band_key('FM')),
                       ('a', lambda: self._band_key('MW')), ('o', self._toggle_mono),
                       ('w', lambda: self._filter_step(+1, wrap=True)), ('p', self._toggle_power),
                       ('d', self._direct_toggle), ('i', self._addon_window),
                       ('s', self._meter_toggle), ('r', self._rec_key),
                       ('e', self._toggle_enhance), ('c', self._sca_key)):
            r.bind(ch, lambda e, fn=fn: fn())
            r.bind(ch.upper(), lambda e, fn=fn: fn())
        self._refresh_vfd(force=True)
        self._refresh_menu(force=True)

    @property
    def colors(self):
        """The colours changed on top of the theme in use (Settings > Colours' swatches), by key.
        Each theme keeps its own (theme_tweaks); CLASSIC's are the settings file's 'colors'."""
        return self.theme_tweaks.setdefault(self.color_theme, {})

    @colors.setter
    def colors(self, d):
        self.theme_tweaks[self.color_theme] = d

    def _colors_for(self, panel):
        """A display's colours over the defaults: its theme's, and any changed on top of it."""
        out = {k: v for k, v in theme_colors(self.color_theme).items()
               if COLOR_PANEL[k] == panel and v and v != COLOR_DEFAULTS[k]}
        out.update((k, v) for k, v in self.colors.items() if COLOR_PANEL.get(k) == panel)
        return out

    def _plain_look(self):
        """The high-contrast theme: the displays plain, the panels black."""
        return theme_plain(self.color_theme)

    def _finish_now(self):
        """The panels' finish: the high-contrast theme's black while it's chosen, else Settings'."""
        return PLAIN_FINISH if self._plain_look() else self.finish

    def _render_plates(self):
        s = self.s
        finish = self._finish_now()
        self._ink = FINISHES[finish]                    # the printing, lips and wells for the finish
        W, H = round(BASE_W * s), round(BASE_H * s)
        for kind, item, canvas, bh, seed in (('tuner', self._plate_item, self.canvas, BASE_H, 11),
                                             ('bands', self._bplate_item, self.bcanvas, BANDS_H, 31),
                                             ('monitor', self._mplate_item, self.mcanvas, BASE_H, 23)):
            H = round(bh * s)
            plate = panel_plate(finish, W, H, s, seed=seed).convert('RGBA')
            art = Image.new('RGBA', (round(BASE_W * s * SS), round(bh * s * SS)), (0, 0, 0, 0))
            d = ImageDraw.Draw(art)
            {'tuner': self._draw_tuner_panel, 'bands': self._draw_menu_panel,
             'monitor': self._draw_monitor_panel}[kind](d)
            plate.alpha_composite(art.resize((W, H), Image.LANCZOS))
            ph = ImageTk.PhotoImage(plate)
            setattr(self, f'_{kind}_plate_img', ph)
            canvas.itemconfig(item, image=ph)
            canvas.tag_lower(item)

    def _draw_bezel(self, d, box):
        k = self.s * SS
        x0, y0, x1, y1 = box
        P = lambda *v: [x * k for x in v]
        _rrect(d, P(x0 - 1, y0 + 1, x1 + 1, y1 + 2), 7 * k, self._ink['lip'] + (255,))
        _rrect(d, P(x0 - 1, y0 - 1, x1 + 1, y1 + 1), 7 * k, (58, 59, 62, 255))
        _rrect(d, P(x0, y0, x1, y1), 6 * k, (6, 8, 8, 255))

    def _draw_wells(self, d, boxes):
        k = self.s * SS
        P = lambda *v: [x * k for x in v]
        for bx0, by0, bx1, by1 in boxes:
            _rrect(d, P(bx0 - 2.5, by0 - 1.5, bx1 + 2.5, by1 + 3.5), 3.5 * k, self._ink['lip'] + (255,))
            _rrect(d, P(bx0 - 2.5, by0 - 2.5, bx1 + 2.5, by1 + 2.5), 3.5 * k, self._ink['well'] + (255,))

    def _nameplate(self, d, text):
        k = self.s * SS
        px = 23.0
        f = font('badge', px * k)
        while px > 12 and text_width(text, f, 1.4 * k) > 160 * k:
            px -= 1
            f = font('badge', px * k)
        draw_text(d, 30 * k, 50 * k, text, f, self._ink['print'], tracking=1.4 * k)

    def _draw_tuner_panel(self, d):
        k = self.s * SS
        lab, small = font('label', LABEL_PX * k), font('label', SMALL_PX * k)
        self._draw_bezel(d, WIN)
        boxes = [POWER_KEY, BANDS_KEY, MONITOR_KEY, REC_KEY, PLAY_KEY, STOP_KEY, ADV_KEY, SET_KEY,
                 MEM_KEY, MONO_KEY, METER_KEY, ENH_KEY,
                 TUNE_DOWN, TUNE_UP, FINE_DN, FINE_UP, DIRECT_KEY] + list(TUNER_BAND_KEYS)
        for i in range(10):
            row, col = divmod(i, 5)
            xa = PAD_X + col * (PAD_W + PAD_GAP)
            boxes.append((xa, PAD_ROWS[row][0], xa + PAD_W, PAD_ROWS[row][1]))
        self._draw_wells(d, boxes)
        pad_r = PAD_X + 5 * PAD_W + 4 * PAD_GAP
        for x, y, text in ((POWER_KEY[0], LABEL_Y, 'Power'), (BANDS_KEY[0], LABEL_Y, 'Show'),
                           (REC_KEY[0], LOWER_LABEL_Y, 'Recorder'), (ADV_KEY[0], ROW3_LABEL_Y, 'Open'),
                           (PAD_X, LABEL_Y, 'Presets 1-24'),
                           (MONO_KEY[0], ROW3_LABEL_Y, 'Stereo'), (METER_KEY[0], ROW3_LABEL_Y, 'Display'),
                           (ENH_KEY[0], ROW3_LABEL_Y, 'Processing'),
                           (TUNE_DOWN[0], LABEL_Y, 'Tuning'), (FINE_DN[0], LOWER_LABEL_Y, 'Fine tune'),
                           (TUNER_BAND_KEYS[0][0], ROW3_LABEL_Y, 'Band'),
                           (DIRECT_KEY[0], LOWER_LABEL_Y, 'Frequency')):
            draw_text(d, x * k, y * k, text, lab, self._ink['print'])
        draw_text(d, pad_r * k, LABEL_Y * k, 'To store: Memory, then channel', small, self._ink['soft'], align='r')
        draw_text(d, TUNE_UP[2] * k, LABEL_Y * k, 'Tap for manual, hold for auto', small,
                  self._ink['soft'], align='r')
        draw_text(d, TUNE_UP[2] * k, ROW3_LABEL_Y * k, 'SW again: the next band', small,
                  self._ink['soft'], align='r')

    @staticmethod
    def _soft_boxes():
        """The ten keys under the Bands & Modes display."""
        gap = 8
        w = (SOFT_X1 - SOFT_X0 - gap * (N_SOFT - 1)) / N_SOFT
        return [(SOFT_X0 + i * (w + gap), SOFT_Y[0], SOFT_X0 + i * (w + gap) + w, SOFT_Y[1]) for i in range(N_SOFT)]

    def _draw_menu_panel(self, d):
        k = self.s * SS
        lab, small = font('label', LABEL_PX * k), font('label', SMALL_PX * k)
        self._nameplate(d, 'Bands & Modes')
        self._draw_bezel(d, MENU_WIN)
        self._draw_wells(d, self._soft_boxes() + list(GROUP_KEYS)
                         + [FILTER_DN, FILTER_UP, SQL_DN, SQL_UP, REV_KEY, TONE_KEY])
        for x, y, text in ((REV_KEY[0], LOWER_LABEL_Y, 'Repeater'), (GROUP_KEYS[0][0], LABEL_Y, 'Bands'),
                           (FILTER_DN[0], FILTER_DN[1] - 8, 'Filter'), (SQL_DN[0], SQL_DN[1] - 8, 'Squelch')):
            draw_text(d, x * k, y * k, text, lab, self._ink['print'])
        draw_text(d, SOFT_X1 * k, (SOFT_Y[1] + 20) * k, 'The keys under the display do what it shows above them',
                  small, self._ink['soft'], align='r')

    def _draw_monitor_panel(self, d):
        k = self.s * SS
        lab, small = font('label', LABEL_PX * k), font('label', SMALL_PX * k)
        self._nameplate(d, 'Monitor')
        self._draw_bezel(d, WIN)
        self._draw_bezel(d, CRT_WIN)
        self._draw_wells(d, [RESET_KEY, PPM_KEY, VU_KEY, HOLD_KEY, IF_KEY, MPX_KEY, ECHO_KEY, FREEZE_KEY])
        draw_text(d, RESET_KEY[0] * k, LOWER_LABEL_Y * k, 'Loudness', lab, self._ink['print'])
        draw_text(d, PPM_KEY[0] * k, LABEL_Y * k, 'Meter', lab, self._ink['print'])
        draw_text(d, HOLD_KEY[0] * k, LABEL_Y * k, 'Peak', lab, self._ink['print'])
        draw_text(d, IF_KEY[0] * k, LOWER_LABEL_Y * k, 'Screen', lab, self._ink['print'])
        draw_text(d, FREEZE_KEY[2] * k, ROW3_LABEL_Y * k, 'Freeze holds the trace', small, self._ink['soft'],
                  align='r')

    def _wheel(self, e):
        x0, y0, x1, y1 = (v * self.s for v in WIN)
        if not (x0 <= e.x <= x1 and y0 <= e.y <= y1):
            return
        if getattr(e, 'num', None) == 4 or getattr(e, 'delta', 0) > 0:
            self._step(+1, manual=True)
        else:
            self._step(-1, manual=True)

    def _refresh_keys(self):
        for key in self.keys:
            key.refresh()

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------

    def _tick(self):
        if not self.running:
            return
        now = time.monotonic()
        self._refresh_keys()                    # latches whose state changed elsewhere
        self._apply_mode()                      # a band or a band's part changed the mode
        self._rec_tick(now)                     # the recorder: disk space, parts, a new receiver
        if self._set_visible and self._tab_var.get() == 'presets':
            self._presets_refresh()             # (another band, a preset stored)
        if self._direct is not None and now - self._direct_t > DIRECT_WAIT_S:
            self._direct = None
        self._lag_update(now)
        if self._set_visible and self._lag_label is not None:
            lag = self._lag
            self._lag_label.config(text='' if lag is None else
                                   f'audio trails the meters by {lag[0]:.2f} s')
        if self._set_visible and self._cal_label is not None:
            self._cal_label.config(text=self._smeter_status(now))
        try:
            self._refresh_vfd()
        except Exception as e:
            self._report('tuner display', e)
        try:
            self._refresh_menu()
        except Exception as e:
            self._report('Bands & Modes display', e)
        try:
            self._monitor_step(now)
        except Exception as e:
            self._report('monitor', e)
        tb = self.tb
        if tb is not None and self.agc_on:
            g = tb.gain_db
            self.rf_gain = g
            if self._set_visible and abs(self.gain_var.get() - g) > 0.05:
                self._slider_auto_val = g
                self.gain_var.set(g)
                self._update_gain_label(g)
        self.root.after(UI_TICK_MS, self._tick)

    # ------------------------------------------------------------------
    # Close
    # ------------------------------------------------------------------

    def _on_close(self):
        if self._seek_state:
            self.freq = self._seek_state['start']
        self._seek_state = None
        if self._rec is not None:
            self._rec_stop()
        self._save_settings()
        self.running = False
        tb, self.tb = self.tb, None
        if tb is not None:
            try:
                tb.stop()
                tb.wait()
            except Exception as e:
                self._report('receiver stop', e)
        self.root.destroy()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    a = build_parser().parse_args()
    if not full_speed():
        print('Windows would not promise full speed: on battery, the sound may drop out when the '
              'window is in the background')

    root = tk.Tk()
    TunerApp(root, scale=a.scale, freq=a.freq, rf_gain=a.gain,
             agc=False if a.no_agc else None, lmr_gain=a.lmr_gain,
             log_path=a.log, record_iq=a.record_iq,
             am_source=a.am_source, upconverter_hz=a.upconverter_hz,
             audio_device=a.audio_device, device=a.device)
    root.mainloop()
