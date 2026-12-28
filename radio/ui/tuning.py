"""
radio/ui/tuning.py - Power, bands and modes, tuning and seek, and the presets.
A mixin of the window (TunerApp, radio/ui/app.py), moved from it unchanged.
"""
import time

import numpy as np

from .. import devices
from .backend import AMReceiver, _AM_ERR
from .constants import (
    BANDS, ENTRY_WAIT_S, FM_DEVICE_ARGS, HOLD_TO_SEARCH_S, LAMP_TEST_S, MEMORY_WAIT_S, N_CHANNELS,
    POWER_SLEEP_S, RTL_RANGE, SEEK_CONFIRM_N, SEEK_QUICK_N, SEEK_TIMEOUT_S,
    TUNER_MIN, XOVER_HZ)
from . import bandplan as BP
from .tables import FAMILY_MODE, FREQ_ATTR, RX_CLASS, TUNER_BANDS


class Tuning:
    """Power, bands, modes, tuning, seek and the presets."""

    def _toggle_power(self):
        self._seek_cancel()
        self._entry_cancel()
        self._memory_until = 0.0
        self.power_on = not self.power_on
        if self.power_on:
            if self._power_job:
                self.root.after_cancel(self._power_job)
                self._power_job = None
            self._radio_run = True
            now = time.monotonic()
            self._lamp_until = now + LAMP_TEST_S
            self._tuned_t = now
            self._mon_retuned()
        else:
            if self._rec is not None:                   # off: a recording ends
                self._rec_stop()
            if self._power_job:
                self.root.after_cancel(self._power_job)
            self._power_job = self.root.after(int(POWER_SLEEP_S * 1000), self._radio_sleep)
            self.freeze = False
        self._radio_mute()
        self._refresh_keys()
        self._save_settings()


    def _radio_sleep(self):
        self._power_job = None
        if not self.power_on:
            self._radio_run = False


    def _start_band_key(self, saved):
        """The band key to start on: the saved one if it holds the frequency on this receiver,
        else the band the frequency is in (FM or MW if none: Band limits: Override)."""
        b = self._band_for_family(self.freq, self.band, prefer=saved)
        return b.key if b is not None else {'FM': 'FM', 'AM': 'MW', 'NFM': 'HAM2', 'HF': 'HAM20'}[self.band]


    def _start_mode(self, saved):
        """The mode to start in: the saved one if this receiver plays it, else the band's usual."""
        if saved in BP.MODES and BP.MODE_RX[saved] == self.band:
            return saved
        m = BP.usual_mode(BP.band(self.bandkey), self.freq)
        return m if m and BP.MODE_RX[m] == self.band else FAMILY_MODE[self.band]


    @staticmethod
    def _family_for(freq):
        """The receiver for a frequency given at start: its band's usual one (else AM below
        30 MHz, FM above)."""
        b = BP.band_for(freq)
        rx = BP.MODE_RX.get(BP.usual_mode(b, freq)) if b is not None else None
        return rx if rx in FREQ_ATTR else ('AM' if freq < 30e6 else 'FM')


    def _reachable(self, freq):
        """The device can be tuned to freq (a recording playing: whatever it holds); if not, the
        tuner says so."""
        if self._playback is not None or devices.covers(self.device, freq):
            return True
        self._message(f'NOT ON THE {devices.NAMES[self.device].upper()}')
        return False


    def _rx_ok(self, mode):
        """A receiver for this mode is built (and could be loaded)."""
        return RX_CLASS.get(BP.MODE_RX.get(mode)) is not None


    def _set_mode(self, mode):
        """A Mode soft key: that mode on the frequency you're on (changing receiver if it must)."""
        if not self.power_on or mode == self.mode:
            return
        if not self._rx_ok(mode):
            self._message(f'{BP.MODE_TEXT[mode]} NOT YET')
            return
        if BP.MODE_RX[mode] != self.band and self._iq_locked():    # another receiver: a restart
            return
        self.mode = mode
        if BP.MODE_RX[mode] != self.band:
            self._switch_family(BP.MODE_RX[mode], self.freq, snap=False)
        self._apply_mode()                              # narrow FM 5 or 2.5, SSB, CW...: no restart
        self._save_settings()
        self._refresh_keys()


    def _tuner_band(self, label):
        """The tuner's band keys: FM, AM (medium wave), LW; SW goes back to the shortwave band you
        were last on, and pressed on shortwave, to the next one."""
        key = dict(TUNER_BANDS)[label]
        if label == 'SW':
            sw = [b.key for b in BP.BANDS if b.group == 'shortwave']
            key = sw[(sw.index(self.bandkey) + 1) % len(sw)] if self.bandkey in sw else \
                (self.last_sw if self.last_sw in sw else sw[0])
        self._band_key(key)


    def _tuner_band_lit(self, label):
        key = dict(TUNER_BANDS)[label]
        return BP.band(self.bandkey).group == 'shortwave' if key is None else self.bandkey == key


    def _fine(self, direction):
        """Fine tune: a small nudge off the band's raster (AM 100 Hz, SSB and CW 10 Hz or 1 Hz...)."""
        if not self.power_on:
            return
        self._seek_cancel()
        self._memory_until = 0.0
        fine = self.ssb_fine if self.mode in BP.MODE_STEP else BP.FINE_STEP[self.mode]
        self._tune_to(self.freq + direction * fine, snap=False)


    def _mode_step(self):
        """The tuning keys' step for the mode where finer than the band's: SSB and CW (Settings)."""
        return self.ssb_step if self.mode in BP.MODE_STEP else None


    def _band_for_family(self, freq, family, prefer=None):
        """The band freq falls in that the receiver `family` ('AM', 'FM') plays in its usual mode:
        `prefer` if it qualifies, else the narrowest that does."""
        cands = [BP.BY_KEY[prefer]] if prefer in BP.BY_KEY else []
        for b in cands + sorted(BP.BANDS, key=lambda b: b.hi - b.lo):
            if BP.in_band(b, freq) and BP.MODE_RX.get(BP.usual_mode(b, freq)) == family:
                return b
        return None


    def _range_index(self, b, freq):
        lo = BP.range_for(b, freq)[0]
        return next((i for i, r in enumerate(b.ranges) if r[0] == lo), 0)


    def _band_freqs_now(self):
        """band_freqs with the band (and range) in use at the frequency it's on now."""
        out = dict(self.band_freqs)
        b, f = BP.BY_KEY.get(self.bandkey), self._out_freq()   # None: not in this region's plan
        if b is not None and BP.in_band(b, f):
            out[self.bandkey] = f
            if b.ranges:
                out[f'{self.bandkey}#{self._range_index(b, f)}'] = f
        return out


    def _band_key(self, key, freq=None, mode=None, exact=False):
        """A key on the Bands panel (or a frequency typed or recalled that falls in band `key`):
        tune there, in the band's usual mode (or `mode`, a preset's). A band remembers where it was
        left; a key that steps through ranges (Police/Fire) moves to its next range when pressed
        again. `exact`: a frequency typed or recalled is tuned as it is, not put on a channel."""
        if not self.power_on or self._iq_locked():
            return False
        b = BP.band(key)
        if freq is None:
            if b.ranges and key == self.bandkey:
                i = (self._range_index(b, self.freq) + 1) % len(b.ranges)
                freq = self.band_freqs.get(f'{key}#{i}', BP.home(b, i))
                if not BP.in_band(b, freq):
                    freq = BP.home(b, i)
            elif self.band_key_goes == 'home' and key in self.home_channels:
                freq = self.home_channels[key]
            else:
                freq = self.band_freqs.get(key, BP.home(b))
            if not BP.in_band(b, freq):                # left there under another region's plan
                freq = BP.home(b)
        if b.channels and self.channel_steps and not exact:
            freq = BP.nearest_channel(b, freq)
        else:                                          # typed, recalled, or where it was left
            freq = float(round(freq))
        if not self._reachable(freq):
            return False
        if mode not in BP.MODES or not self._rx_ok(mode):
            mode = BP.usual_mode(b, freq)
        rx = BP.MODE_RX.get(mode)
        if rx == 'AM' and AMReceiver is None:
            self._set_status(f'AM unavailable: {_AM_ERR}')
            return False
        if not self._rx_ok(mode):                      # its receiver isn't built yet
            self._message('NARROW FM NOT YET' if rx == 'NFM' else 'SSB AND CW NOT YET')
            return False
        self.band_freqs = self._band_freqs_now()
        self.bandkey = key
        if b.group == 'shortwave':
            self.last_sw = key
        self.mode = mode
        if rx != self.band:
            self._switch_family(rx, freq, snap=not exact)
        else:
            self._memory_until = 0.0
            self._seek_cancel()
            self._tune_to(freq, snap=not exact)
        self._save_settings()
        self._refresh_keys()
        return True


    def _set_region(self, key):
        """Settings > Region: that region's band plan. The band in use stays if the region has it
        (where you are, if it's in the band, else where it was left there), else FM; on the new
        plan's steps or channels, in its usual mode there."""
        if key == self.region or key not in BP.REGION_KEYS:
            return
        if self._iq_locked():
            if getattr(self, '_region_var', None) is not None:
                self._region_var.set(self.region)
            return
        self.band_freqs = self._band_freqs_now()
        BP.set_region(key)
        self.region = key
        b = BP.BY_KEY.get(self.bandkey) or BP.band('FM')
        here = self._out_freq()
        freq = here if BP.in_band(b, here) else self.band_freqs.get(b.key, BP.home(b))
        if not BP.in_band(b, freq):
            freq = BP.home(b)
        self.bandkey = b.key                            # (off, it tunes there when it comes on)
        self.menu_group, self.menu_page = b.group, self._page_of(b.group)
        if self.power_on:
            self._band_key(b.key, freq=freq)
        self._menu_band = self.bandkey
        self._refresh_keys()
        self._refresh_menu(force=True)
        self._save_settings()


    def _go_to(self, freq, family=None, mode=None):
        """Tune to a frequency typed or recalled, exactly (27.150 MHz on CB stays 27.150, between
        channels): in the band it falls in, in its usual mode (a preset in the mode it was stored
        in); with Band limits: Override, anywhere, on the receiver it was stored on (or the one in
        use)."""
        if mode is None and family is not None:        # an older preset: its receiver's band
            b = self._band_for_family(freq, family, prefer=self.bandkey)
        else:
            b = BP.band_for(freq, prefer=self.bandkey)
        if b is not None:
            return self._band_key(b.key, freq, mode=mode, exact=True)
        if mode in BP.MODES:
            family = BP.MODE_RX[mode]
        if not self.override:
            self._message('OUT OF BAND')
            return False
        family = family or self.band
        lo, hi = self._limits(family)
        freq = min(max(freq, lo), hi)
        if family != self.band:
            self._switch_family(family, freq, snap=False)
        else:
            self._tune_to(freq, snap=False)
        if mode in BP.MODES and self._rx_ok(mode) and BP.MODE_RX[mode] == self.band:
            self.mode = mode
        self._save_settings()
        return True


    def _switch_family(self, band, freq, snap=True):
        """Change receiver (FM or AM) and tune to freq (on the band's steps, or with snap=False
        as it is): the receiver restarts."""
        if not self.power_on or self._iq_locked() or not self._reachable(freq):
            return
        self._memory_until = 0.0
        if band == 'AM' and AMReceiver is None:
            self._set_status(f'AM unavailable: {_AM_ERR}')
            return
        self._seek_cancel()
        setattr(self, FREQ_ATTR[self.band], self._out_freq())
        self.band = band
        if BP.MODE_RX.get(self.mode) != band:          # the new receiver's plain mode
            self.mode = FAMILY_MODE[band]
        self.freq = self._snap(freq) if snap else float(round(freq))
        self._nfm_follow()
        self._tuned_t = time.monotonic()
        self._q_on = False
        self._mon_retuned()
        self._play_check()
        self._restart_req, self._pending_mode = True, (band,) + self._source_for(band, self.freq)
        if self._adv_visible:
            self._spec_reset()
        self._save_settings()


    def _toggle_mono(self):
        if not self.power_on:
            return
        self.fm_mono = not self.fm_mono
        self._apply_mono()
        self._refresh_keys()
        self._save_settings()


    @staticmethod
    def _snap_in(band, freq):
        lo, hi, st = BANDS[band]
        n = int(round((hi - lo) / st)) + 1
        idx = min(max(int(round((freq - lo) / st)), 0), n - 1)
        return round(lo + idx * st, -3)


    def _limits(self, band):
        """Where the dongle can tune for this band."""
        if self.device != 'rtl':
            return devices.limits(self.device)
        if self.am_source in ('direct_q', 'native'):
            return RTL_RANGE                            # direct sampling / the V4's HF path below 28.8 MHz
        return (RTL_RANGE[0], 30e6) if band in ('AM', 'HF') else (TUNER_MIN, RTL_RANGE[1])


    def _source_for(self, band, freq):
        """(AM source, FM device args) for a frequency: direct sampling below the
        crossover, the quadrature tuner above, when the dongle has both. A recording playing:
        tuned as it is, no upconverter, no crossover to reopen at."""
        if self._playback is not None:
            return 'native', FM_DEVICE_ARGS
        if self.device != 'rtl':                       # another device: one way in, HF and up
            return 'native', devices.args_for(self.device, self.hackrf_rate, self.hackrf_amp)
        if self.am_source != 'direct_q':
            return self.am_source, FM_DEVICE_ARGS
        if band in ('AM', 'HF'):                       # the AM receiver's source handling
            return ('direct_q' if freq < XOVER_HZ else 'native'), FM_DEVICE_ARGS
        return 'direct_q', FM_DEVICE_ARGS + (',direct_samp=2' if freq < XOVER_HZ else '')


    def _fit(self, band, freq):
        """A frequency the receiver `band` ('AM', 'FM') will take at start: where it was left in
        any band it plays (typed or fine-tuned off the band's steps, it stays there), or with Band
        limits: Override, anywhere the tuner reaches."""
        if self.override:
            lo, hi = self._limits(band)
            return float(round(min(max(freq, lo), hi)))
        b = self._band_for_family(freq, band)
        return float(round(freq)) if b is not None else self._snap_in(band, freq)


    def _plan(self):
        return BP.band(self.bandkey)


    def _channels_on(self, freq=None):
        """A channelized band, stepping by channel, and freq within it."""
        b = self._plan()
        return bool(b.channels) and self.channel_steps and BP.in_band(b, self.freq if freq is None else freq)


    def _snap(self, freq):
        """Within the band: on its raster (a channelized band: on a channel). Outside it: clamped
        to the band, or with Band limits: Override, anywhere the tuner reaches (to 1 kHz)."""
        b = self._plan()
        if self._channels_on(freq):
            return BP.nearest_channel(b, freq)
        if BP.in_band(b, freq) or not self.override:
            return BP.snap(b, freq, self._step_hz())
        lo, hi = self._limits(self.band)
        return round(min(max(freq, lo), hi), -3)


    def _in_band(self, freq=None):
        return BP.in_band(self._plan(), self.freq if freq is None else freq)


    def _step_hz(self):
        """The tuning keys' step: the band's, or finer on SSB and CW (100 Hz)."""
        st = BP.step(self._plan(), self.freq)
        return min(st, self._mode_step() or st)


    def _next_freq(self, direction):
        """One step up or down: the next channel on a channelized band, else the band's step."""
        if self._channels_on():
            return BP.next_channel(self._plan(), self.freq, direction)
        return self._wrap(self.freq + direction * self._step_hz())


    def _nchan(self):
        """Channels in the band (or the range in use): a search gives up after one lap."""
        if self._channels_on():
            return len(self._plan().channels)
        lo, hi, _, _ = BP.range_for(self._plan(), self.freq)
        return int(round((hi - lo) / self._step_hz())) + 1


    def _wrap(self, freq):
        """A step or search past the band's edge: round to the other end, or with Band limits:
        Override, on past it."""
        b = self._plan()
        if self.override:
            lo, hi = self._limits(self.band)
            return self._snap(min(max(freq, lo), hi))
        lo, hi, _, _ = BP.range_for(b, self.freq)
        if freq > hi + 1:
            freq = lo
        elif freq < lo - 1:
            freq = hi
        return BP.snap(b, freq, self._step_hz())


    def _tune_to(self, freq, snap=True):
        b0, old = self._plan(), self.freq
        old_usual = BP.usual_mode(b0, old) if BP.in_band(b0, old) else None
        new = self._snap(freq) if snap else float(round(freq))
        if new != old and (self._iq_locked() or not self._reachable(new)):
            return
        self.freq = new
        self._nfm_follow()
        if not self._in_band():                        # past its edge (Override): the band it's in now
            b = self._band_for_family(self.freq, self.band)
            if b is not None:
                self.bandkey = b.key
        b = self._plan()
        usual = BP.usual_mode(b, self.freq) if BP.in_band(b, self.freq) else None
        if usual and usual != old_usual and usual != self.mode and self._rx_ok(usual):
            self.mode = usual                          # into a part of the band with a mode of its own
            if BP.MODE_RX[usual] != self.band:
                self._switch_family(BP.MODE_RX[usual], self.freq, snap=False)
                return
        self._tuned_t = time.monotonic()
        self._q_on = False
        self._mon_retuned()
        self._play_check()
        mode = (self.band,) + self._source_for(self.band, self.freq)
        if self._run_mode is not None:
            pending = self._pending_mode if self._restart_req else None
            if mode != (pending or self._run_mode):      # across 28.8 MHz (or back): reopen the dongle
                self._message('DIRECT SAMPLING' if self.freq < XOVER_HZ else 'QUADRATURE TUNER')
            if mode != self._run_mode or pending is not None:
                self._restart_req, self._pending_mode = True, mode   # it opens at this frequency
                return
        if self.tb:
            self.tb.set_freq(self.freq)


    def _step(self, direction, manual=False):
        if not self.power_on:
            return
        if manual:
            self._seek_cancel()
            self._entry_cancel()
            self._memory_until = 0.0
        self._tune_to(self._next_freq(direction))


    def _tune_press(self, direction):
        if not self.power_on:
            return
        self._entry_cancel()
        self._memory_until = 0.0
        if self._seek_state:
            self._seek_cancel()
            return
        self._step(direction)
        self._hold_job = self.root.after(int(HOLD_TO_SEARCH_S * 1000),
                                         lambda: self._hold_fire(direction))


    def _tune_release(self):
        if self._hold_job:
            self.root.after_cancel(self._hold_job)
            self._hold_job = None


    def _hold_fire(self, direction):
        """Held: search, starting by re-checking the channel the tap moved to."""
        self._hold_job = None
        if self._iq_locked():
            return
        self.freq = self._next_freq(-direction)
        self._search(direction)


    def _search_key(self, direction):
        if self._seek_state:
            self._seek_cancel()
        else:
            self._search(direction)


    def _search(self, direction):
        if not self.power_on or not self.tb or self._iq_locked():
            return
        self._memory_until = 0.0
        self._seek_state = dict(dir=direction, start=self.freq, steps=0, t0=0.0)
        self._radio_mute()
        self._seek_next()


    def _seek_next(self):
        st = self._seek_state
        if not st or not self.tb:
            self._seek_cancel()
            return
        st['steps'] += 1
        if st['steps'] > self._nchan():
            self._seek_finish(st['start'])
            return
        self._tune_to(self._next_freq(st['dir']))
        st['t0'] = time.monotonic()
        st.pop('verify', None)
        self._seek_job = self.root.after(60, self._seek_check)


    def _seek_check(self):
        self._seek_job = None
        st, tb = self._seek_state, self.tb
        if not st or not tb:
            self._seek_cancel()
            return
        vals = tb.cnr_since_tune()
        waited = time.monotonic() - st['t0']
        if len(vals) < SEEK_QUICK_N:
            if waited > SEEK_TIMEOUT_S:
                self._seek_next()
            else:
                self._seek_job = self.root.after(20, self._seek_check)
            return
        q = float(np.median(vals))
        thr = tb.SEEK_MIN_DB
        if len(vals) < SEEK_CONFIRM_N:
            if q < thr - 3.0:
                self._seek_next()
            else:
                self._seek_job = self.root.after(20, self._seek_check)
            return
        if q < thr:
            self._seek_next()
            return
        if 'verify' not in st:
            st['verify'] = len(vals)
        fresh = vals[st['verify']:]
        if len(fresh) < SEEK_CONFIRM_N:
            if waited > SEEK_TIMEOUT_S + 0.5:
                self._seek_next()
            else:
                self._seek_job = self.root.after(20, self._seek_check)
            return
        if float(np.median(fresh)) >= thr:
            self._seek_finish(None)
        else:
            self._seek_next()


    def _seek_finish(self, freq):
        self._seek_state = None
        if self._seek_job:
            self.root.after_cancel(self._seek_job)
            self._seek_job = None
        if freq is not None:
            self._tune_to(freq)
        else:
            self._mon_retuned()                    # measure the station it stopped on fresh
        self._radio_mute()
        self._save_settings()


    def _seek_cancel(self):
        if self._seek_state or self._seek_job:
            self._seek_finish(None)


    def _memory(self):
        if not self.power_on:
            return
        self._seek_cancel()
        self._entry_cancel()
        now = time.monotonic()
        label = BP.channel_at(self._plan(), self.freq) if self._channels_on() else None
        if label is not None:                          # a channelized band has a home channel, not presets
            if self._home_ask_until > now:
                self._home_ask_until = 0.0
                self.home_channels[self.bandkey] = self.freq
                self._message(f'HOME CHANNEL {label}')
                self._save_settings()
            else:
                self._home_ask_until = now + MEMORY_WAIT_S
                self._message(f'HOME CH {label}? MEMORY', secs=MEMORY_WAIT_S)
            return
        self._memory_until = 0.0 if self._memory_until > now else now + MEMORY_WAIT_S


    def _digit(self, n):
        if not self.power_on:
            return
        if self._direct is not None:                   # typing a frequency, not a channel
            self._direct_key(str(n))
            return
        self._seek_cancel()
        top = BP.top_channel(self._plan()) if self._channels_on() else N_CHANNELS
        e = self._entry
        if e is None:
            if n * 10 <= top:                          # could be the first of two digits: wait
                self._entry = n
                self._entry_job = self.root.after(int(ENTRY_WAIT_S * 1000), self._entry_timeout)
            else:
                self._pick(n)
            return
        self._entry_cancel()
        ch = e * 10 + n
        if 1 <= ch <= top:
            self._pick(ch)
        else:
            self._digit(n)


    def _pick(self, n):
        """A number on the keys: a channel on a channelized band, else a preset."""
        if not self._channels_on():
            self._channel(n)
            return
        f = BP.channel_freq(self._plan(), n)
        if f is None:
            self._message(f'NO CHANNEL {n}')
            return
        self._tune_to(f)
        self._save_settings()


    def _entry_timeout(self):
        self._entry_job = None
        e, self._entry = self._entry, None
        if e or (e == 0 and self._channels_on()):     # Australia's TV starts at channel 0
            self._pick(e)


    def _entry_cancel(self):
        if self._entry_job:
            self.root.after_cancel(self._entry_job)
            self._entry_job = None
        self._entry = None


    def _channel(self, n):
        now = time.monotonic()
        if self._memory_until > now:
            self._memory_until = 0.0
            entry = {'band': self.band, 'freq': self._out_freq(), 'mode': self.mode}
            if self.band == 'NFM':                     # a repeater: its offset and tone come along
                off, tone = self._offset_here(), self.tsq_hz or self._known_tone()
                if off:
                    entry['offset'] = off
                if tone:
                    entry['tone'] = tone
                if self.tsq_hz is not None:
                    entry['tsq'] = True
            if self.mode in BP.FILTERS:                # SSB, CW, sync AM: the filter comes along
                entry['width'] = self.hf_widths[self.mode]
            old = self._band_presets()[n - 1]
            if old and old.get('name') and (old['band'], round(old['freq'])) == (self.band, round(entry['freq'])):
                entry['name'] = old['name']            # stored again (a new tone): its name stays
            self._band_presets()[n - 1] = entry
            self._last_ch = n
            self._flash = (n, now + 1.2)
            self._save_settings()
            return
        c = self._band_presets()[n - 1]
        if not c:
            self._flash = (n, now + 1.2)
            return
        if not self._go_to(c['freq'], family=c['band'], mode=c.get('mode')):   # out of band: stored
            return                                                           # with the override on
        self._here = {'freq': self.freq, 'offset': c.get('offset'), 'tone': c.get('tone')}
        if c.get('tsq') and c.get('tone'):
            self.tsq_hz, self._tsq_freq = c['tone'], self.freq
        if c.get('width') and self.mode in BP.FILTERS:
            self.hf_widths[self.mode] = c['width']
            self._apply_mode()
        self._last_ch = n
        self._save_settings()


    def _band_presets(self):
        """This band's 24 presets (presets are by band)."""
        return self.presets.setdefault(self.bandkey, [None] * N_CHANNELS)


    def _preset_name(self):
        """The name given the preset tuned now (a repeater's call sign, say), or ''."""
        n = self._channel_now()
        c = (self.presets.get(self.bandkey) or [None] * N_CHANNELS)[n - 1] if n else None
        return c.get('name', '').upper() if c else ''


    def _channel_now(self):
        here = (self.band, round(self._out_freq()))
        match = lambda c: c and (c['band'], round(c['freq'])) == here
        lst = self.presets.get(self.bandkey) or [None] * N_CHANNELS
        if self._last_ch and match(lst[self._last_ch - 1]):
            return self._last_ch
        for i, c in enumerate(lst):
            if match(c):
                return i + 1
        return None
