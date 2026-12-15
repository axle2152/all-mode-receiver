"""
radio/ui/recording.py - The recorder (Rec, Stop: IQ and audio) and playing an IQ recording in place of the dongle (Play).
A mixin of the window (TunerApp, radio/ui/app.py), moved from it unchanged.
"""
import os
import re
import shutil
import time

from .constants import REC_GUARD_S, RTL_RANGE, _ASSET_DIR
from .. import recorder as REC
from . import bandplan as BP
from .tables import FREQ_ATTR


class Recording:
    """The recorder (Rec, Stop) and playing an IQ recording (Play)."""

    def _rec_key(self):
        """Rec: record what Settings > Recorder says (IQ, audio or both); pressed again, stop.
        Pressed twice within REC_GUARD_S (a double click), it's one press: Stop always stops."""
        now = time.monotonic()
        if now - self._rec_key_t < REC_GUARD_S:
            return
        self._rec_key_t = now
        if self._rec is not None:
            self._rec_stop()
        else:
            self._rec_start()


    def _stop_key(self):
        """Stop: the recording in progress; else the recording playing (the dongle comes back)."""
        if self._rec is not None:
            self._rec_stop()
        elif self._playback is not None:
            self._play_stop()


    def _rec_name(self):
        """A recording's name: when, where and in what mode (2026-12-08_190312_146.94MHz_NFM)."""
        f = self._out_freq()
        where = (f'{f / 1e3:.3f}'.rstrip('0').rstrip('.') + 'kHz' if f < 30e6 else
                 f'{f / 1e6:.6f}'.rstrip('0').rstrip('.') + 'MHz')
        return f"{time.strftime('%Y-%m-%d_%H%M%S')}_{where}_{re.sub(r'[^A-Za-z0-9]+', '', self.mode)}"


    @staticmethod
    def _rec_rate(iq_rate, audio):
        """Bytes a second a recording takes: IQ at iq_rate samples a second (two bytes each), and
        audio (an AudioWriter, or (format, rate) before one is made)."""
        if audio is not None and not isinstance(audio, tuple):
            audio = (audio.fmt, audio.rate)
        return 2 * (iq_rate or 0) + (REC.audio_bytes_per_s(*audio) if audio else 0)


    def _disk_ok(self, rate, folder=None):
        """Room on the recordings' disk (folder's) for rate bytes a second, a reserve kept free."""
        try:
            return shutil.disk_usage(folder or self.rec_folder).free > REC.reserve_bytes(rate)
        except OSError:
            return False


    def _iq_meta(self, tb, part=1):
        """What a recording's .json says: enough to play it back where it was made."""
        return {'format': 'cs8', 'rate': float(tb.samp_rate), 'rf_center_hz': tb.rf_center_hz(),
                'freq': float(self._out_freq()), 'band': self.band, 'mode': self.mode,
                'band_key': self.bandkey, 'source': 'playback' if self._playback else self.am_source,
                'device': tb.device,
                'gain_db': round(float(tb.gain_db), 1), 'agc': bool(tb.agc_enabled), 'part': part,
                'started': time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'made_by': 'all-mode-receiver'}


    def _iq_open(self, rec, tb):
        """Start (or after a gap, carry on in a new part of) the IQ recording on receiver tb."""
        n = rec['iq_part'] = rec.get('iq_part', 0) + 1
        path = rec['base'] + ('.cs8' if n == 1 else f'_{n}.cs8')
        tb.start_iq_recording(path)
        REC.write_meta(path, self._iq_meta(tb, n))
        rec['iq'] = path
        rec['files'].append(path)


    def _rec_start(self):
        if not self.power_on:
            return
        iq = self.rec_what in ('iq', 'both')
        audio = self.rec_what in ('audio', 'both')
        if iq and self._playback is not None:          # a recording of a recording: it's on disk
            if not audio:
                self._message('PLAYING: NO IQ RECORDING')
                return
            iq = False
        fmt = self.rec_audio_fmt if REC.mp3_available() else 'wav'
        try:
            os.makedirs(self.rec_folder, exist_ok=True)
        except OSError as e:
            print(f'Recorder: no folder {self.rec_folder}: {e}')
            self._message('REC: CANNOT MAKE THE FOLDER')
            return
        with self._rec_lock:
            tb = self._live_tb
            if tb is None or tb is not self.tb or self._restart_req:
                self._message('REC: TUNER NOT READY')
                return
            rate = self._rec_rate(tb.samp_rate if iq else 0, (fmt, tb.audio_rate) if audio else None)
            if not self._disk_ok(rate):
                self._message('REC: DISK NEARLY FULL')
                return
            rec = dict(base=os.path.join(self.rec_folder, self._rec_name()), t0=time.monotonic(),
                       tb=tb, iq=None, writer=None, files=[], error=None)
            try:
                if audio:
                    rec['writer'] = REC.AudioWriter(f"{rec['base']}.{fmt}", tb.audio_rate, fmt)
                    rec['files'].append(rec['writer'].paths[0])
                    tb.start_audio_recording(rec['writer'])
                if iq:
                    self._iq_open(rec, tb)
            except Exception as e:
                print(f'Recorder: could not start: {type(e).__name__}: {e}')
                for stop in (tb.stop_audio_recording, tb.stop_iq_recording):
                    try:
                        stop()
                    except Exception as e2:
                        self._report('recorder stop', e2)
                if rec['writer'] is not None:
                    rec['writer'].close()
                self._message('REC: COULD NOT START')
                return
            self._rec = rec
        what = ' AND '.join(w for w, on in (('IQ', iq), (f'AUDIO ({fmt.upper()})', audio)) if on)
        self._message(f'REC: {what}')
        self._refresh_keys()


    def _rec_attach(self, tb):
        """(the backend thread, holding _rec_lock) A new receiver started while recording: a change
        of band, or the dongle back after it was lost. The audio carries on in the same file; IQ
        carries on in a new part (a gap in it, and its own .json)."""
        rec = self._rec
        if rec is None or rec['tb'] is tb:
            return
        rec['tb'] = tb
        try:
            if rec['writer'] is not None:
                tb.start_audio_recording(rec['writer'])
            if rec['iq'] is not None:
                self._iq_open(rec, tb)
        except Exception as e:
            rec['error'] = f'{type(e).__name__}: {e}'


    def _rec_stop(self, why=None):
        """Stop recording and finish the files (why: a message to show instead of the length)."""
        with self._rec_lock:
            rec, self._rec = self._rec, None
            if rec is None:
                return
            if rec['tb'] is self._live_tb:              # (a receiver being replaced: gone with it)
                for stop in (rec['writer'] and rec['tb'].stop_audio_recording,
                             rec['iq'] and rec['tb'].stop_iq_recording):
                    try:
                        if stop:
                            stop()
                    except Exception as e:
                        self._report('recorder', e)
        w = rec['writer']
        if w is not None:
            w.close()
            rec['files'] += w.paths[1:]
            if w.dropped:
                print(f'Recorder: {w.dropped} pieces of audio dropped (the disk fell behind)')
        secs = int(time.monotonic() - rec['t0'])
        length = f'{secs // 3600}:{secs // 60 % 60:02d}:{secs % 60:02d}' if secs >= 3600 else \
            f'{secs // 60}:{secs % 60:02d}'
        print(f"Recorded {length}: {', '.join(rec['files'])}")
        self._message(why or f'REC STOPPED  {length}', secs=4 if why else 2.5)
        self._refresh_keys()


    def _rec_tick(self, now):
        """Once a second while recording: stop before the disk fills (or on a write error), and
        start a new part of an IQ file before it reaches 4 GB."""
        rec = self._rec
        if rec is None or now - self._rec_check_t < 1.0:
            return
        self._rec_check_t = now
        w = rec['writer']
        error = rec['error'] or (w.error if w is not None else None)
        if error:
            print(f'Recorder: {error}')
            self._rec_stop('REC STOPPED: WRITE ERROR')
            return
        tb = rec['tb']
        if not self._disk_ok(self._rec_rate(tb.samp_rate if rec['iq'] else 0, w), os.path.dirname(rec['base'])):
            self._rec_stop('REC STOPPED: DISK NEARLY FULL')
            return
        try:
            big = rec['iq'] is not None and os.path.getsize(rec['iq']) >= REC.ROLL_BYTES
        except OSError:
            big = False
        if big:
            with self._rec_lock:
                if self._rec is rec and rec['tb'] is self._live_tb:
                    n = rec['iq_part'] = rec['iq_part'] + 1
                    path = f"{rec['base']}_{n}.cs8"
                    try:
                        tb.roll_iq_recording(path)
                        REC.write_meta(path, self._iq_meta(tb, n))
                        rec['iq'] = path
                        rec['files'].append(path)
                    except Exception as e:
                        rec['error'] = f'{type(e).__name__}: {e}'


    def _iq_locked(self):
        """Recording IQ, the frequency stays put (a recording is of one tuning): say so."""
        if self._rec is not None and self._rec['iq'] is not None:
            self._message('IQ REC: STOP IT TO TUNE')
            return True
        return False

    # ---- playing an IQ recording in place of the dongle
    def _play_key(self):
        """Play: choose an IQ recording (.cs8, or rtl_sdr's .cu8) to play in place of the dongle."""
        from tkinter import filedialog
        if self._iq_locked():
            return
        start = self.rec_folder if os.path.isdir(self.rec_folder) else _ASSET_DIR
        path = filedialog.askopenfilename(parent=self.root, title='Play an IQ recording', initialdir=start,
                                          filetypes=[('IQ recordings', '*.cs8 *.cu8'), ('All files', '*')])
        if path:
            self._play_file(path)


    def _ask_meta(self, path):
        """A recording without a .json (rtl_sdr's): ask its sample rate and where it was tuned, and
        keep the answers beside it."""
        from tkinter import simpledialog
        unsigned = path.lower().endswith('.cu8')
        ksps = simpledialog.askfloat('Play', f'{os.path.basename(path)}\n\nIts sample rate, ksps:',
                                     initialvalue=2048 if unsigned else 960, minvalue=200, maxvalue=20000,
                                     parent=self.root)
        if ksps is None:
            return None
        mhz = simpledialog.askfloat('Play', 'The frequency the dongle was tuned to, MHz:',
                                    initialvalue=round(self._out_freq() / 1e6, 6), minvalue=0.01,
                                    maxvalue=RTL_RANGE[1] / 1e6, parent=self.root)
        if mhz is None:
            return None
        meta = {'format': 'cu8' if unsigned else 'cs8', 'rate': ksps * 1e3, 'rf_center_hz': mhz * 1e6}
        try:
            REC.write_meta(path, meta)
        except OSError:
            pass
        return meta


    def _play_file(self, path):
        """Play an IQ recording in place of the dongle, tuned where it was made: tuning anywhere
        inside it works as on the air. A recording made here plays in the band and mode it was
        made in."""
        meta = REC.read_meta(path) or self._ask_meta(path)
        if meta is None or not isinstance(meta.get('rf_center_hz'), (int, float)):
            return
        if self._rec is not None and self._rec['iq'] is not None:
            self._rec_stop()
        if not self.power_on:
            self._toggle_power()
        self._playback = dict(path=path, meta=meta)
        freq = meta.get('freq', meta['rf_center_hz'])
        family = meta.get('band') if meta.get('band') in FREQ_ATTR else None
        mode = meta.get('mode') if meta.get('mode') in BP.MODES else None
        lo, hi = self._play_span()
        if not lo <= freq <= hi:
            freq = meta['rf_center_hz']
        self._go_to(float(freq), family=family, mode=mode)
        self._restart_req, self._pending_mode = True, (self.band,) + self._source_for(self.band, self.freq)
        self._message('PLAYING ' + os.path.basename(path).upper())
        self._refresh_keys()


    def _play_span(self):
        """(lo, hi) Hz the recording playing holds."""
        m = self._playback['meta']
        return m['rf_center_hz'] - 0.45 * m['rate'], m['rf_center_hz'] + 0.45 * m['rate']


    def _play_check(self):
        """Tuned outside the recording playing: say so (nothing's there to hear)."""
        if self._playback is not None:
            lo, hi = self._play_span()
            if not lo <= self.freq <= hi:
                self._message('OUTSIDE THE RECORDING')


    def _play_stop(self):
        self._playback = None
        self._restart_req, self._pending_mode = True, (self.band,) + self._source_for(self.band, self.freq)
        self._message('PLAYBACK STOPPED')
        self._refresh_keys()
