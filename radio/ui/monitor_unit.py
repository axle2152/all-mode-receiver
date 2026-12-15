"""
radio/ui/monitor_unit.py - The Monitor unit: its keys, the meters shown in step with the audio, and the scope screen.
A mixin of the window (TunerApp, radio/ui/app.py), moved from it unchanged.
"""
import math
import time

import numpy as np
from PIL import ImageTk

from .art import num_chars
from .constants import (
    AM_MOD_MAX_ADJ_DB, AM_MOD_MIN_CNR_DB, LAG_MAX_S, LAG_SELF_S, LAG_SMOOTH_S, MILES_PER_US,
    MOD_MIN_CNR_DB, MON_SETTLE_S, MPX_STATS_S, OVER_LAMP_S, PILOT_COMP, RDS_CAL_STEREO_TOOL,
    RDS_COMP, RDS_CREST)
from .theme import RACK_GAP, SPEC_AVG
from .vfd import MonitorVfd
from .tables import NO_MOD


class MonitorUnit:
    """The Monitor unit: its keys, the meters synced to the audio, the scope screen."""

    def _mon_retuned(self):
        self._mon_settle_until = time.monotonic() + MON_SETTLE_S[self.band]
        self._mon_reset_req = True
        self._ifs, self._echo, self._mpx_avg, self._am_if_avg = None, None, None, None
        self._mpx_stats = {}


    def _toggle_bands(self):
        """The Bands key, or Settings > Panel: show or hide the Bands panel."""
        self.bands_on = not self.bands_on
        if self.bands_on:
            self.bcanvas.pack(after=self.canvas, pady=(round(RACK_GAP * self.s), 0))
        else:
            self.bcanvas.pack_forget()
        if getattr(self, '_bands_var', None) is not None:
            self._bands_var.set(self.bands_on)
        self._refresh_keys()
        self._save_settings()


    def _toggle_monitor(self):
        self.monitor_on = not self.monitor_on
        if self.monitor_on:
            self.mcanvas.pack(pady=(round(RACK_GAP * self.s), 0))
            self._mshown = None
        else:
            self.mcanvas.pack_forget()
        if getattr(self, '_mon_var', None) is not None:
            self._mon_var.set(self.monitor_on)
        self._save_settings()


    def _set_meter_mode(self, mode):
        self.meter_mode = self.mon.mode = mode
        self._refresh_keys()
        self._save_settings()


    def _toggle_hold(self):
        self.peak_hold = self.mon.hold_on = not self.peak_hold
        self._refresh_keys()
        self._save_settings()


    def _set_scope(self, mode):
        self.scope_mode = mode
        self.freeze = False
        self._refresh_keys()
        self._save_settings()


    def _toggle_freeze(self):
        if self.power_on:
            self.freeze = not self.freeze
        self._refresh_keys()


    def _mon_reset(self):
        self.mon.reset()

    # ---- sync to audio
    def _lag_update(self, now):
        """Track how far the sound card trails the meters (smoothed; reset per flowgraph)."""
        dt, self._lag_t = now - self._lag_t, now
        tb = self.tb
        if tb is not self._lag_tb:
            self._lag_tb, self._lag = tb, None
        if tb is None:
            return
        try:
            raw = tb.audio_lag()
        except Exception as e:
            self._report('audio lag', e)
            return
        if not raw:
            return
        raw = tuple(min(LAG_MAX_S, max(0.0, v)) for v in raw)
        if self._lag is None:
            self._lag = raw
        else:
            a = 1 - math.exp(-max(0.0, dt) / LAG_SMOOTH_S)
            self._lag = tuple(o + a * (r - o) for o, r in zip(self._lag, raw))


    def _delays(self):
        """(meters, indicators): how long to hold readings back, less the displays' own lag."""
        if not self.sync_audio or self._lag is None:
            return 0.0, 0.0
        return max(0.0, self._lag[0] - LAG_SELF_S), max(0.0, self._lag[1] - LAG_SELF_S)


    def _monitor_step(self, now):
        """Take a reading now, queue it with what it needs to be shown, and show
        the readings the audio has caught up with."""
        tb = self.tb
        if self._mon_reset_req:                # a retune: start over when the audio gets there
            self._mon_reset_req = False
            self._mon_q.append(dict(t=now, reset=True))
        m = None
        if tb is not None:
            try:
                m = tb.monitor()
            except Exception as e:
                self._report('monitor', e)
        if tb is not None and m is None and not self._meters_missing:
            self._meters_missing = True
            print('The monitor needs rx_meters.py next to fm_stereo.py (and the patched receivers).')
        shown = self.monitor_on and self.root.state() != 'iconic'     # not hidden, not minimised
        settling = (tb is None or not self.power_on or self._moving() or now < self._mon_settle_until)
        item = dict(t=now, m=m, band=self.band, settling=settling, keep=self._q_on)
        if m is not None and not settling:
            fm = self.band == 'FM'
            if fm:                                 # judged before the equalizer, like the path itself
                item['valid'] = tb.pre_cnr_db >= MOD_MIN_CNR_DB
            elif tb.has('squelch'):                # narrow FM: a station heard, clean enough
                item['valid'] = tb.squelch_open and tb.cnr_db >= MOD_MIN_CNR_DB
                item['full'] = tb.dev_khz          # 100% = 5 or 2.5 kHz
            else:                                  # AM, sync AM: locked, and clean enough to mean
                item['valid'] = self._am_mod_gate(tb) is None
            pilot = None
            if fm and tb.pilot_level / 1.8 * 100 >= 1.0:
                pilot = tb.pilot_level / 1.8 * 100 * PILOT_COMP
            elif not fm and tb.pilot_on:
                pilot = tb.pilot_level * 100
            item['pilot'] = pilot
            if shown and not self.freeze:
                try:
                    item['scope'] = (self.scope_mode, self._scope_traces(tb))
                except Exception as e:
                    self._report('scope', e)
            try:
                self._mpx_stats_update(tb, now)
            except Exception as e:
                self._report('mpx stats', e)
        self._mon_q.append(item)

        play = now - self._delays()[0]
        while self._mon_q and (self._mon_q[0]['t'] <= play or len(self._mon_q) > 400):
            it = self._mon_q.popleft()
            if it.get('reset'):
                self.mon.reset()
                self._mon_last = None
                continue
            dt = min(0.25, max(0.0, it['t'] - self._mon_t))
            self._mon_t = it['t']
            if it['m'] is not None and not it['settling']:
                self.mon.feed(it['m'], it['t'], dt, it['band'], it['keep'], it['valid'], it.get('full', 75.0))
            else:
                self.mon.idle(it['t'], dt)
                if it['settling']:
                    self.mon.gonio = None
            self._mon_last = it
        if not shown:                          # the readings go on (loudness and the like);
            return                             # nothing drawn that can't be seen
        last = self._mon_last
        live = bool(last) and last['m'] is not None and not last['settling']
        st = self._monitor_state(now, play, live, last.get('pilot') if last else None)
        key = self._state_key(st)
        if key != self._mshown:
            self._mshown = key
            self._mvfd_img = ImageTk.PhotoImage(self.mvfd.render(st))
            self.mcanvas.itemconfig(self.mvfd_item, image=self._mvfd_img)
        self._crt_step(last, live)


    def _am_mod_gate(self, tb):
        """AM and sync AM: why the modulation can't be measured now, or None if it can."""
        if self.mode in NO_MOD:
            return 'no carrier'
        if not tb.locked:
            return 'no carrier lock'
        if tb.cnr_db < AM_MOD_MIN_CNR_DB:
            return f'C/N under {AM_MOD_MIN_CNR_DB:g} dB'
        if self.band == 'AM' and tb.adj_db >= AM_MOD_MAX_ADJ_DB:
            return f'a carrier {self._am_spacing() / 1000:g} kHz away at {tb.adj_db:+.0f} dB'
        return None


    def _monitor_state(self, now, play, live, pilot):
        """now: for the power-on lamp test; play: the time the audio has reached."""
        if not self.power_on:
            return None
        if now < self._lamp_until:
            return {'all': True}
        mon, sc = self.mon, MonitorVfd.seg_index
        bars = {}
        for ch, row in ((0, 'L'), (1, 'R')):
            hold = sc('dB', mon.hold[ch][0]) - 1 if self.peak_hold else None
            bars[row] = (sc('dB', mon.level(ch)), hold)
        hold = sc('MOD', mon.mod_bar_hold[0]) - 1 if self.peak_hold and mon.mod_valid else None
        bars['MOD'] = (sc('MOD', mon.mod_bar), hold)
        bars['LUFS'] = (sc('LUFS', mon.loud.momentary() if live else None), None)
        stats = {'PPM' if self.meter_mode == 'ppm' else 'VU'}
        if self.peak_hold:
            stats.add('HOLD')
        if play - mon.last_over < OVER_LAMP_S:
            stats.add('OVER')
        if live and not mon.mod_valid and self.mode not in NO_MOD:   # SSB, CW: nothing to measure
            stats.add('NOISY')
        fm = self.band in ('FM', 'NFM')                 # deviation in kHz, both ways
        pk = mon.mod_peak() if live else None
        nums = {}

        def put(name, v, unit):
            chars, dp = num_chars(v)
            nums[name] = (chars, dp, unit)
        put('int', mon.loud.integrated(play), 'LUFS')
        put('short', mon.loud.short_term() if live else None, 'LUFS')
        put('lra', mon.loud.lra(play), 'LU')
        put('tp', mon.tp_max, 'dBTP')
        if self.peak_mode == 'frequent':
            mod_v = mon.frequent_peak(play, 'both' if fm else 'neg') if live and mon.mod_valid else None
        else:
            mod_v = (pk[1] if fm else max(pk[2], pk[3])) if pk else None
        put('mod', mod_v, 'kHz' if fm else '%')
        put('pilot', pilot if live else None, '%')
        return dict(bars=bars, stats=frozenset(stats), nums=nums)


    def _crt_step(self, last, live):
        on = self.power_on
        traces, stems = (), None
        if live and not self.freeze and last.get('scope') and last['scope'][0] == self.scope_mode:
            traces, stems = last['scope'][1]
        img = self.crt.frame(on, self.scope_mode, self.band,
                             gonio=self.mon.gonio if live else None,
                             corr=self.mon.corr if live else None,
                             traces=traces, stems=stems, frozen=self.freeze and on)
        if img is self._crt_shown:              # frozen, or off and faded: already on the screen
            return
        self._crt_shown = img
        self._crt_img = ImageTk.PhotoImage(img)
        self.mcanvas.itemconfig(self.crt_item, image=self._crt_img)


    @staticmethod
    def _bins(x, y, n=180):
        """Reduce a trace to n columns (peak of each), like a spectrum analyser's display."""
        m = len(x) // n * n
        if m < n:
            return np.asarray(x), np.asarray(y)
        return np.asarray(x[:m]).reshape(n, -1).mean(1), np.asarray(y[:m]).reshape(n, -1).max(1)


    def _scope_traces(self, tb):
        mode, fm = self.scope_mode, self.band == 'FM'
        if mode == 'IF':
            if fm:
                ifs = self._if_spectra(tb)
                if not ifs:
                    return (), None
                f, top = ifs['f'], ifs['top']
                sel = (f >= -120) & (f <= 120)
                xs = (f[sel] + 120) / 240
                xa, ya = self._bins(xs, (ifs['pre'][sel] - (top - 60)) / 60)
                xb, yb = self._bins(xs, (ifs['post'][sel] - (top - 60)) / 60)
                return [(xa, ya, 0.4), (xb, yb, 1.0)], None
            x = np.asarray(tb.snapshot('iq'))
            if len(x) < 64 or not np.any(x):
                return (), None
            n = len(x)
            w = np.hanning(n)
            p = np.fft.fftshift(np.abs(np.fft.fft(x * w)) ** 2) / np.sum(w) ** 2
            self._am_if_avg = p if self._am_if_avg is None or len(self._am_if_avg) != n else \
                self._am_if_avg + SPEC_AVG * (p - self._am_if_avg)
            db = 10 * np.log10(self._am_if_avg + 1e-20)
            f = np.fft.fftshift(np.fft.fftfreq(n, 1 / tb.ch_rate)) / 1e3
            top = math.ceil(db.max() / 10) * 10
            sel = np.abs(f) <= 24
            xb, yb = self._bins((f[sel] + 24) / 48, (db[sel] - (top - 60)) / 60)
            return [(xb, yb, 1.0)], None
        if mode == 'MPX':
            x = np.asarray(tb.snapshot('mpx'), np.float64)
            if len(x) < 64 or not np.any(x):
                return (), None
            n = len(x)
            w = np.hanning(n)
            full = tb.MPX_FULL
            p = (2 * np.abs(np.fft.rfft((x - x.mean()) * w)) / np.sum(w) / full) ** 2
            self._mpx_avg = p if self._mpx_avg is None or len(self._mpx_avg) != len(p) else \
                self._mpx_avg + SPEC_AVG * (p - self._mpx_avg)
            db = 10 * np.log10(self._mpx_avg + 1e-20)
            f = np.fft.rfftfreq(n, 1 / tb.mpx_rate) / 1e3
            fmax = 100.0 if fm else 12.0
            sel = f <= fmax
            xb, yb = self._bins(f[sel] / fmax, (db[sel] + 60) / 60)
            return [(xb, yb, 1.0)], None
        if mode == 'ECHO' and fm:
            prof = self._echo_profile(tb)
            if not prof:
                return (), None
            return (), ((prof['delays'] + 20) / 270, (prof['db'] + 40) / 40)
        return (), None


    def _if_spectra(self, tb):
        """Channel spectra before and after the equalizer, smoothed (shared with Advanced)."""
        now = time.monotonic()
        if self._ifs is not None and now - self._ifs['t'] < 0.04:
            return self._ifs
        pre, post = np.asarray(tb.snapshot('pre')), np.asarray(tb.snapshot('post'))
        n = len(pre)
        if n < 64 or len(post) != n or not np.any(pre):
            return self._ifs
        w = np.hanning(n)
        sw = np.sum(w) ** 2
        spec = lambda z: np.fft.fftshift(np.abs(np.fft.fft(z * w)) ** 2) / sw
        a, b = spec(pre), spec(post)
        old = self._ifs
        if old is not None and len(old['pa']) == n:
            a = old['pa'] + SPEC_AVG * (a - old['pa'])
            b = old['pb'] + SPEC_AVG * (b - old['pb'])
        pre_db, post_db = 10 * np.log10(a + 1e-20), 10 * np.log10(b + 1e-20)
        top = math.ceil(max(pre_db.max(), post_db.max()) / 10) * 10
        self._ifs = dict(t=now, f=np.fft.fftshift(np.fft.fftfreq(n, 1 / tb.mpx_rate)) / 1e3,
                         pa=a, pb=b, pre=pre_db, post=post_db, top=top, n=n)
        return self._ifs


    def _echo_profile(self, tb):
        """The channel the equalizer is undoing: invert its taps (regularized),
        put the strongest path at 0 and read the echoes off by delay."""
        now = time.monotonic()
        if self._echo is not None and now - self._echo_t < 0.25:
            return self._echo
        if not tb.has('echo'):
            return None
        h, wgt = tb.eq_taps()
        h = np.asarray(h, np.complex128)
        if len(h) < 4 or not np.any(h):
            return None
        n = 1024
        H = np.fft.fft(h, n)
        p = np.abs(H) ** 2
        mag = np.abs(np.fft.ifft(np.conj(H) / (p + 0.02 * p.max())))
        k0 = int(np.argmax(mag))
        fs = float(tb.mpx_rate)
        idx = np.arange(-int(20e-6 * fs), int(250e-6 * fs) + 1)
        db = 20 * np.log10(np.maximum(mag[(k0 + idx) % n] / mag[k0], 1e-6))
        delays = idx / fs * 1e6
        echoes = [(delays[i], delays[i] * MILES_PER_US, db[i]) for i in range(1, len(idx) - 1)
                  if idx[i] >= 2 and db[i] > -30 and db[i] >= db[i - 1] and db[i] >= db[i + 1]]
        echoes.sort(key=lambda e: -e[2])
        self._echo = dict(delays=delays, db=db, echoes=echoes[:3], weight=wgt,
                          active=bool(tb.eq_active))
        self._echo_t = now
        return self._echo


    def _mpx_stats_update(self, tb, now):
        """RDS injection and subcarriers from the composite (FM, twice a second)."""
        if self.band != 'FM' or now - self._mpx_t < MPX_STATS_S:
            return
        self._mpx_t = now
        x = np.asarray(tb.snapshot('mpx'), np.float64)
        n = len(x)
        if n < 1024 or not np.any(x):
            return
        w = np.hanning(n)
        P = np.abs(np.fft.rfft((x - x.mean()) * w)) ** 2
        f = np.fft.rfftfreq(n, 1 / tb.mpx_rate)
        norm = 2.0 / (n * np.sum(w ** 2))                     # band sum -> mean power
        band = lambda a, b: P[(f >= a) & (f < b)]
        dens = lambda a, b: float(np.mean(band(a, b))) if np.any((f >= a) & (f < b)) else 0.0
        rds_bins = band(54.6e3, 59.4e3)
        floor = dens(60.5e3, 63.5e3)
        rds_pow = max(float(np.sum(rds_bins)) - floor * len(rds_bins), 0.0) * norm
        ref = max(dens(75e3, 84e3), 1e-30)
        self._mpx_stats = dict(
            rds=math.sqrt(2 * rds_pow) / 1.8 * 100 * RDS_CREST * RDS_COMP
                * (RDS_CAL_STEREO_TOOL if self.rds_scale == 'stereo_tool' else 1.0),
            sca67=10 * math.log10(max(dens(62e3, 72e3), 1e-30) / ref) > 8.0,
            sca92=10 * math.log10(max(dens(87e3, 97e3), 1e-30) / ref) > 8.0)
