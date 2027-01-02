"""
radio/ui/display.py - The tuner's display: the signal meter (quality or S units), the legends, the text rows
(station data, the band, messages) and direct frequency entry.
A mixin of the window (TunerApp, radio/ui/app.py), moved from it unchanged.
"""
import time

from PIL import ImageTk

from .constants import (
    RDS_RT_PAUSE_S, RDS_SCROLL_S, SIG_FALL_PER_S, SIG_RANGE, SIG_STEPS,
    STATION_HOLD_S, TUNED_HYST_DB, TUNED_SETTLE_S)
from .frequency import as_text, freq_digits
from .. import devices
from . import smeter
from .tips import _pty_name
from . import bandplan as BP
from .theme import LINE2_N, SCALE_Y, SIG_BOT, SIG_H1, SIG_PITCH, SIG_X, VFD_BOX


class TunerDisplay:
    """The tuner's display: the signal meter, the frequency and legends, the text rows,
    messages and direct frequency entry."""

    def _tuned(self, tb, now):
        if (tb is None or self._moving() or now - self._tuned_t < TUNED_SETTLE_S
                or now - self._tb_t < TUNED_SETTLE_S):
            self._q_on = False
            return False
        if (self.band == 'AM' or self.mode in ('SAM_U', 'SAM_L')) and not tb.locked:
            self._q_on = False
            return False
        q = tb.cnr_db
        thr = tb.SEEK_MIN_DB
        if q >= thr:
            self._q_on = True
        elif q < thr - TUNED_HYST_DB:
            self._q_on = False
        return self._q_on


    def _signal_steps(self, tb, now):
        dt, self._sig_t = now - self._sig_t, now
        if tb is None or self._moving() or now - self._tuned_t < TUNED_SETTLE_S:
            target = 0.0
        else:
            lo, hi = SIG_RANGE[self.band]
            q = tb.cnr_db
            target = SIG_STEPS * min(1.0, max(0.0, (q - lo) / (hi - lo)))
        self._sig = target if target >= self._sig else max(target, self._sig - SIG_FALL_PER_S * dt)
        return int(round(self._sig))

    # ---- the S-meter
    def _input_path(self):
        """Which calibration readings use: direct sampling, or the tuner below / above 30 MHz."""
        band, am_src, fm_args = self._run_mode or ((self.band,) + self._source_for(self.band, self.freq))
        direct = am_src == 'direct_q' if band in ('AM', 'HF') else 'direct_samp' in fm_args
        return smeter.path_for(direct, self.freq, devices.kind(fm_args))


    def _smeter_reading(self, tb):
        """(dBm, uncalibrated, path, gain known) for the station now, or None."""
        if tb is None:
            return None
        dbfs, gain = tb.signal_level()
        path = self._input_path()
        if path == 'direct':
            gain = 0.0                                 # no tuner ahead of the converter
        cal = self.smeter_cal.get(path)
        dbm = smeter.to_dbm(dbfs, gain or 0.0, smeter.GUESS_CAL_DB if cal is None else cal['db'])
        return dbm, cal is None or gain is None, path, gain is not None


    def _smeter_steps(self, tb, now):
        """(bars lit, UNCAL) for the meter in S units: rises at once, falls like the quality bar."""
        dt, self._sm_t = now - self._sm_t, now
        r = self._smeter_reading(tb)
        settling = self._moving() or now - self._tuned_t < TUNED_SETTLE_S
        target = 0.0 if r is None or settling else smeter.segments(r[0], self.freq)
        self._sm = target if target >= self._sm else max(target, self._sm - SIG_FALL_PER_S * dt)
        return int(round(self._sm)), r is None or r[1]


    def _meter_toggle(self):
        """S, the METER button or a click on the meter: S units or signal quality, per band."""
        self.meter_view[self.band] = 'S' if self.meter_view.get(self.band, 'Q') == 'Q' else 'Q'
        self._save_settings()
        self._refresh_vfd(force=True)


    def _vfd_click(self, e):
        x, y = e.x / self.s - VFD_BOX[0], e.y / self.s - VFD_BOX[1]
        if SIG_X - 12 <= x <= SIG_X + SIG_STEPS * SIG_PITCH and SIG_BOT - SIG_H1 - 12 <= y <= SCALE_Y + 4:
            self._meter_toggle()


    def _smeter_calibrate(self, known_dbm):
        """Settings > S-meter: the station tuned now is known_dbm strong. Returns what happened."""
        tb, now = self.tb, time.monotonic()
        if tb is None or not self.power_on:
            return 'Turn the radio on and tune to the signal first.'
        if not self._tuned(tb, now):
            return 'Tune to the signal first (TUNED lit).'
        dbm, _, path, gain_known = self._smeter_reading(tb)
        if not gain_known:
            return "Turn the tuner's AGC off first: with it on, the gain is unknown."
        dbfs, gain = tb.signal_level()
        self.smeter_cal[path] = {'db': round(smeter.calibration_for(known_dbm, dbfs,
                                                                     0.0 if path == 'direct' else gain), 2),
                                 'mhz': round(self.freq / 1e6, 4)}
        self._save_settings()
        return f'Calibrated {smeter.PATHS[path]} at {as_text(self.freq, self._step_hz())}.'


    def _smeter_clear(self):
        path = self._input_path()
        self.smeter_cal.pop(path, None)
        self._save_settings()
        return f'Calibration for {smeter.PATHS[path]} cleared.'


    def _smeter_status(self, now):
        """The line under Settings > S-meter: the reading now, and this path's calibration."""
        if self._cal_msg is not None and now < self._cal_msg[1]:
            return self._cal_msg[0]
        r = self._smeter_reading(self.tb)
        if r is None:
            return ''
        dbm, _, path, gain_known = r
        cal = self.smeter_cal.get(path)
        where = smeter.PATHS[path]
        how = (f"calibrated at {as_text(cal['mhz'] * 1e6, 1e3)}" if cal else 'not calibrated')
        note = '' if gain_known else "; tuner AGC on, so the gain is unknown"
        return f'Now {dbm:.1f} dBm ({smeter.s_text(dbm, self.freq)}). {where[0].upper()}{where[1:]}: {how}{note}.'


    def _vfd_state(self):
        if not self.power_on:
            return None
        now = time.monotonic()
        blink = int(now * 3) % 2 == 0
        tb = self.tb
        big, dots, fine, unit = freq_digits(self.freq, self._step_hz())

        # What the receiver measures now, then shown as of when the audio you're
        # hearing was received (Settings > Panel > Sync to audio)
        rx = dict(stereo=tb is not None and not self._moving() and tb.stereo_indicator,
                  tuned=self._tuned(tb, now),
                  rds=(tb is not None and (tb.has('rds') or bool(tb.addons)) and not self._moving()
                       and tb.rds_synced),
                  sig=self._signal_steps(tb, now), smeter=self._smeter_steps(tb, now),
                  text=self._rds_fields(tb, now))
        self._rx_line.push(now, rx)
        shown = self._rx_line.at(now - self._delays()[1]) or rx

        legends = {BP.MODE_LEGEND[self.mode]}
        if self._moving():
            legends.add('AUTO')
        mono = self.fm_mono
        if mono:
            legends.add('MONO')
        if shown['stereo'] and not mono:
            legends.add('STEREO')
        if shown['tuned']:
            legends.add('TUNED')
        if shown['rds']:
            legends.add('RDS')
        if self.tsq_hz is not None and self.band == 'NFM':
            legends.add('TONE')
        if self._rec is not None:
            legends.add('REC')
        if self._playback is not None:
            legends.add('PLAY')
        if self._memory_until > now:
            if blink:
                legends.add('MEMORY')
        else:
            self._memory_until = 0.0

        def ch_chars(n):
            return (str(n // 10) if n >= 10 else ' ', str(n % 10))

        if self._entry is not None:
            ch = (' ', str(self._entry)) if blink else (' ', ' ')
        elif self._flash and now < self._flash[1]:
            ch = ch_chars(self._flash[0]) if blink else (' ', ' ')
        elif self._channels_on():                       # a channelized band: its channel number
            label = BP.channel_at(self._plan(), self.freq) or ''
            ch = (' ' + label)[-2:] if len(label) <= 2 else label[:2]
            ch = tuple(ch) if label else (' ', ' ')
        else:
            self._flash = None
            n = self._channel_now()
            ch = ch_chars(n) if n else (' ', ' ')

        view = self.meter_view.get(self.band, 'Q')
        sig, uncal = shown['smeter'] if view == 'S' else (shown['sig'], False)
        fields, top, line2 = self._text_lines(tb, shown['text'])
        live = self._live_text(now, blink)              # an entry or a message: on the top row
        if live is not None:
            fields, top = None, live
        state = dict(legends=frozenset(legends), fixed=True, unit=unit, freq=(big, dots, fine),
                     sig=sig, meter=view, uncal=uncal, ch=ch,
                     rds=fields or ('', '', ''), top=top, line2=line2)
        if now < self._lamp_until:
            state['all'] = True
        return state

    # ---- direct frequency entry and messages
    def _message(self, text, secs=2.5):
        self._dm_msg = (text, time.monotonic() + secs)


    def _live_text(self, now, blink):
        """What the dot matrix's top row shows right now, ahead of the station: an entry in
        progress or a message, centred. Live, never held back for audio sync. (The exact
        frequency, off the band or off its raster, is on the frequency digits.)"""
        if self._direct is not None:
            unit = 'MHz' if self.band == 'FM' or '.' in self._direct else 'kHz'
            return f"FREQ  {self._direct}{'_' if blink else ' '} {unit}"
        if self._dm_msg is not None:
            if now < self._dm_msg[1]:
                return self._dm_msg[0]
            self._dm_msg = None
        return None


    def _direct_start(self):
        if not self.power_on:
            return
        self._seek_cancel()
        self._entry_cancel()
        self._memory_until = 0.0
        self._direct, self._direct_t = '', time.monotonic()


    def _direct_key(self, ch):
        if self._direct is None or len(self._direct) >= 9 or (ch == '.' and '.' in self._direct):
            return
        self._direct += ch
        self._direct_t = time.monotonic()


    def _direct_back(self):
        if self._direct:
            self._direct = self._direct[:-1]
            self._direct_t = time.monotonic()


    def _direct_cancel(self):
        self._direct = None


    def _direct_toggle(self):
        """FREQ button, D or Enter: start an entry, or tune to the one typed."""
        if self._direct is None:
            self._direct_start()
        else:
            self._direct_enter()


    def _direct_enter(self):
        text, self._direct = self._direct, None
        hz, why = self._parse_direct(text or '')
        if hz is None:
            self._message(why)
            return
        if self._go_to(hz):
            self._last_ch = None
            self._save_settings()


    def _parse_direct(self, text):
        """Typed digits to Hz. FM: tenths of a MHz (885 = 88.5), whole MHz, or kHz;
        a decimal means MHz. AM: kHz, or MHz with a decimal."""
        if not text or text == '.':
            return None, 'NO FREQUENCY'
        try:
            v = float(text)
        except ValueError:
            return None, 'NOT A FREQUENCY'
        if '.' in text:
            cands = [v * 1e6]
        elif self.band == 'FM':
            cands = [v * 1e5, v * 1e6, v * 1e3]
        elif self.band == 'NFM':
            cands = [v * 1e3, v * 1e6, v * 1e5]
        else:
            cands = [v * 1e3, v * 1e6]
        rlo, rhi = self._limits(self.band)
        for c in cands:                                 # the first reading that's in a band
            if BP.band_for(c, prefer=self.bandkey) is not None:
                return c, ''
        for c in cands:
            if rlo <= c <= rhi:
                return (c, '') if self.override else (None, 'OUT OF BAND: OVERRIDE OFF')
        return None, 'OUT OF RANGE'


    def _text_lines(self, tb, station):
        """The tuner's two text rows: (the station's call letters, programme type and name, or
        None; what to centre on the top row in their place; the second row). The station's own
        data (RDS, RBDS, PMDS) when it sends some, its RadioText below; else a stereo system
        (C-QUAM STEREO), a preset's name or the band, centred. The mode and filter are on the
        Bands & Modes display; with that unit hidden, the second row shows them when there's
        no RadioText."""
        detail = '' if self.bands_on else self._mode_detail()
        fields, centre, rt = station if self.mode in BP.DATA_MODES else (None, '', '')
        sca, heard = self._sca()
        if sca:                                        # a subcarrier's program, and whose it is
            name = ' '.join(f.strip() for f in (fields[0], fields[2]) if f.strip()) if fields else ''
            return None, f'SCA {sca} kHz', name if sca in heard else 'NO SUBCARRIER'
        if fields is not None and not any(f.strip() for f in fields):
            fields = None                              # (no name or call letters yet)
        if fields is None and not centre:
            b = self._plan()
            centre = self._preset_name() or (BP.display_name(b, self.freq) if BP.in_band(b, self.freq) else '')
        return fields, centre, rt or detail


    def _mode_detail(self):
        """The mode, and what goes with it: AM's filter, a channelized band's channel."""
        parts = [BP.MODE_TEXT[self.mode]]
        if self._filter_text():
            parts.append(self._filter_text())
        label = BP.channel_at(self._plan(), self.freq)
        if label is not None:
            parts.append(f'CHANNEL {label}')
        if self.band == 'NFM':
            off = self._offset_here()
            if self.rev_from is not None:
                parts.append('REV ' + self._offset_text(off))
            elif off:
                parts.append(self._offset_text(off))
            tone = self._known_tone()
            if self.tsq_hz is not None:
                parts.append(f'TSQ {self.tsq_hz:.1f}')
            elif tone:
                parts.append(f'PL {tone:.1f}')
        short = [p.replace('CHANNEL ', 'CH ') for p in parts]
        for text in ('  '.join(parts), ' '.join(parts), ' '.join(short),
                     ' '.join(p.replace('FILTER ', '') for p in short)):
            if len(text) <= LINE2_N:
                return text
        short = [p.replace('FILTER ', '') for p in short]
        while len(short) > 1 and len(' '.join(short)) > LINE2_N:   # leave off whole parts, never cut
            short.pop()
        return ' '.join(short)[:LINE2_N]


    def _rds_fields(self, tb, now):
        """What the station sends, for the dot matrix: ((call letters, programme type, station
        name) or None, a stereo system to name in their place, a window of RadioText). RadioText
        longer than the row scrolls one character per RDS_SCROLL_S (the head unit's marquee
        pace), pausing on the start of the text."""
        n_rt = LINE2_N
        nothing = (None, '', '')
        if tb is None or self._moving() or now - self._tuned_t < TUNED_SETTLE_S:
            return nothing
        if tb.rds_synced or self._sync_seen_t < self._tuned_t:
            self._sync_seen_t = now
        data = tb.rds_pi is not None and now - self._sync_seen_t <= STATION_HOLD_S
        if self.band == 'AM' and not (tb.addons and data):  # (held through a dropout, then gone)
            if not tb.stereo_indicator:
                return nothing
            return None, 'KAHN ISB STEREO' if tb.stereo_system == 'kahn' else 'C-QUAM STEREO', ''
        if not data:                                    # a stereo add-on's system is named,
            st = tb.addon_stereo                          # as AM stereo is
            return None, f'{st} STEREO' if st and tb.stereo_indicator else '', ''
        call = (self._call_for(tb) or '')[:4]
        pty = tb.rds_pty
        pty = _pty_name(pty, True if self.band == 'AM' else None).upper() if pty else ''
        ps = (tb.rds_ps or '').strip()[:8]
        alert = tb.station.get('alert', 0)              # an add-on's alert: blink ALERT or TEST
        if alert:                                       # over the station name
            ps = ('ALERT' if alert >= 2 else 'TEST') if int(now * 2) % 2 == 0 else ''
        rt = ' '.join((tb.rds_rt or '').split())
        if rt != self._rt_text:
            self._rt_text, self._rt_pos, self._rt_t = rt, 0, now
        if len(rt) <= n_rt:
            window = rt
        else:
            loop = rt + ' ' * 4
            if now - self._rt_t >= (RDS_RT_PAUSE_S if self._rt_pos == 0 else RDS_SCROLL_S):
                self._rt_t = now
                self._rt_pos = (self._rt_pos + 1) % len(loop)
            window = (loop + loop)[self._rt_pos:self._rt_pos + n_rt]
        return (call.ljust(4), pty, ps.center(8)), '', window


    @staticmethod
    def _state_key(st):
        if st is None:
            return None
        def norm(v):
            if isinstance(v, dict):
                return tuple(sorted((k, norm(x)) for k, x in v.items()))
            if isinstance(v, (set, frozenset)):
                return tuple(sorted(v))
            return v
        return norm(st)


    def _refresh_vfd(self, force=False):
        st = self._vfd_state()
        key = self._state_key(st)
        if not force and key == self._shown:
            return
        self._shown = key
        self._vfd_img = ImageTk.PhotoImage(self.vfd.render(st))
        self.canvas.itemconfig(self.vfd_item, image=self._vfd_img)
