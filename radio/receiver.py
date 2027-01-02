"""
radio/receiver.py - what every receiver shares
==============================================
Receiver is the base of the AM and FM receivers (and the modes still to come):

  dongle input   _make_source() and _make_audio_sink(), the one place the dongle and the
                 sound card are opened, so tests (and recordings) can stand in. Another device
                 than an RTL-SDR (a HackRF, an Airspy HF+: radio/devices.py) stands in there too,
                 handing on what an RTL would
  watchdog       no samples from the dongle for STALL_S (START_S just after start()) raises
                 from update_blend(), so the tuner can reconnect. Samples are counted at the
                 receiver's first block, so a steady signal can't look like a lost dongle.
  tone controls  bass and treble first-order shelves at the audio rate, then just enough
                 headroom that a full boost can't clip
  add-ons        decoders installed separately (radio/addons.py, docs/ADDONS.md): a
                 receiver that offers addon_tap() starts them once its blocks are built
  recording      the dongle's IQ and the audio sent to the sound card (radio/recorder.py),
                 their writers connected only while recording (the flowgraph paused a moment)

A receiver says which band it is (BAND) and what it can do (FEATURES). The window shows
the controls for the features a receiver has, and calls nothing else on it.
"""
import math
import threading
import time

import numpy as np
from gnuradio import gr, blocks, filter, audio
import osmosdr

from . import addons as _addons
from . import devices


# R82xx tuner gain steps (dB), when the dongle doesn't list its own
R82XX_GAINS = [0.0, 0.9, 1.4, 2.7, 3.7, 7.7, 8.7, 12.5, 14.4, 15.7, 16.6, 19.7, 20.7, 22.9,
               25.4, 28.0, 29.7, 32.8, 33.8, 36.4, 37.2, 38.6, 40.2, 42.1, 43.4, 43.9, 44.5,
               48.0, 49.6]


def _gain_table(src, device):
    """The tuner's gain steps (dB): what the dongle lists (the R82xx's if it lists too few), or
    another device's own table (radio/devices.py: one step, 0, for one that sets its own)."""
    try:
        vals = list(src.get_gain_range().values())
    except Exception:
        vals = []
    if len(vals) >= 5 or device != 'rtl':
        return sorted(set(round(v, 1) for v in vals))
    return list(R82XX_GAINS)


class TunerGain:
    """A receiver's own tuner AGC (narrow FM, HF), for a receiver that measures the wideband level
    and clipping (self.composite_dbfs, self.clip_pct): the tuner's gain stepped down on clipping or
    a loud band, up after a clean spell, so the gain is always known (the S-meter needs it). No
    tuner with direct sampling. Call _gain_setup() once the source is open, _agc() on each new
    wideband reading."""
    AGC_HI_DBFS      = -10.0        # wideband level: above this (or clipping), back off
    AGC_LO_DBFS      = -24.0        # below this, clean for AGC_UP_WAIT_S, more gain
    AGC_CLIP_PCT     = 0.01
    AGC_UP_WAIT_S    = 2.0
    AGC_STEP_DB      = 3.0
    AGC_MAX_DB       = 40.2
    AGC_SETTLE_S     = 0.25

    def signal_level(self):
        """(passband dBFS, tuner gain dB): no tuner with direct sampling, an unknown gain on a
        device that sets its own."""
        return self.channel_dbfs, (None if self.own_gain else 0.0 if self.direct else self.gain_db)

    def _gain_setup(self, rf_gain, agc, direct):
        self.direct = bool(direct)
        self.agc_enabled = bool(agc) and not self.direct and not self.own_gain
        self.src.set_gain_mode(False, 0)                # this receiver's own AGC, or manual
        if self.device != 'rtl':                        # another device's table runs higher
            self.AGC_MAX_DB = devices.agc_max(self.device, self.BAND, self.AGC_MAX_DB)
        self.gains = _gain_table(self.src, self.device)
        self._gain_idx = int(np.argmin([abs(g - float(rf_gain)) for g in self.gains]))
        self.gain_db = 0.0 if self.direct else self.gains[self._gain_idx]
        if not self.direct:
            self.src.set_gain(self.gain_db, 0)
        self._agc_t = self._agc_clean_t = time.monotonic()

    def set_manual_gain(self, db):
        with self._lock:
            self.agc_enabled = False
            if not self.direct:
                self._gain_idx = int(np.argmin([abs(g - float(db)) for g in self.gains]))
                self.gain_db = self.gains[self._gain_idx]
                self.src.set_gain(self.gain_db, 0)

    def set_agc(self, on):
        with self._lock:
            self.agc_enabled = bool(on) and not self.direct and not self.own_gain
            self._agc_clean_t = time.monotonic()

    def _agc(self, now):
        """Tuner gain: back off on clipping or a loud band, step up after a clean spell."""
        if not self.agc_enabled or now - self._agc_t < self.AGC_SETTLE_S:
            return
        loud = self.clip_pct > self.AGC_CLIP_PCT or self.composite_dbfs > self.AGC_HI_DBFS
        quiet = self.composite_dbfs < self.AGC_LO_DBFS
        if not quiet or loud:
            self._agc_clean_t = now
        idx = self._gain_idx
        if loud:
            while idx > 0 and self.gains[self._gain_idx] - self.gains[idx] < self.AGC_STEP_DB:
                idx -= 1
        elif quiet and now - self._agc_clean_t > self.AGC_UP_WAIT_S:
            while idx + 1 < len(self.gains) and self.gains[idx + 1] <= self.AGC_MAX_DB and \
                    self.gains[idx] - self.gains[self._gain_idx] < self.AGC_STEP_DB:
                idx += 1
            self._agc_clean_t = now
        if idx != self._gain_idx:
            self._gain_idx = idx
            self.gain_db = self.gains[idx]
            self.src.set_gain(self.gain_db, 0)
            self._agc_t = now


class Receiver(gr.top_block):
    BAND = None
    # What this receiver can do, and what each feature promises:
    #   'mono'          set_force_mono(on)
    #   'fm_helpers'    set_enhancements(blend, hicut), set_dip_hicut(on), set_noise_reduction(on)
    #   'echo'          the echo canceller: set_eq_mode(mode), eq_taps()
    #   'fm_bandwidth'  broadcast FM's filter: set_if_mode('auto' | 'wide' | 'narrow')
    #   'sca'           set_sca(None | 67 | 92), sca (what plays), sca_heard() (those there),
    #                   sca_level(ch), set_sca_deemphasis(us): programs on FM's subcarriers
    #   'fm_deemphasis' set_deemphasis(us): broadcast FM's de-emphasis, 75 (the Americas) or 50
    #   'am_width'      set_auto_ceiling(hz), set_if_mode('auto' | 'fixed'), set_wide(on)
    #   'am_stereo'     set_stereo_system('auto' | 'cquam' | 'kahn'), set_stereo_blend(on)
    #   'am_sync'       set_detector('auto' | 'envelope' | 'sync'), sync_k (0 envelope .. 1 sync)
    #   'am_restore'    set_restore_highs(on)
    #   'am_nr'         set_noise_reduction(on), nr_reduction_db (what it takes off just now)
    #   'am_hum'        set_hum_filter(on), hum_notches (Hz, None for a notch not in use), hum_mains
    #   'am_squelch'    set_squelch(level), 0 open to 9; squelch_open (somebody is heard)
    #   'nrsc'          set_nrsc_deemphasis(on)
    #   'am_spacing'    set_channel_spacing(hz): stations 10 kHz apart (the Americas' medium wave) or 9 kHz
    #   'blankers'      set_blankers(impulse, noise), blanker_stats()
    #   'rds'           station data in rds_ps, rds_rt, rds_pi and the other rds_ fields
    FEATURES = frozenset()

    # What the window may call on any receiver: set_freq, set_output_gain, set_mute, set_tone,
    # set_agc, set_manual_gain, update_blend, snapshot, cnr_since_tune, audio_lag, monitor,
    # addon_stereo, signal_level, and the gr.top_block start / stop / wait.
    #
    # signal_level() -> (dBFS, gain dB): the station's level relative to the converter's full
    # scale, and the tuner gain ahead of it (None while the tuner's own AGC picks the gain, so
    # nobody can know it). The window turns that into dBm for the S-meter.

    # ---- watchdog ----
    STALL_S          = 2.0    # no samples for this long = dongle gone (raises, so a GUI can
                              # reconnect; e.g. after the laptop sleeps)
    START_S          = 8.0    # first samples may take this long after start()

    # ---- tone controls ----
    TONE_BASS_HZ     = 120.0  # first-order shelf corners
    TONE_TREBLE_HZ   = 4000.0
    TONE_RANGE_DB    = 12.0
    HEADROOM_DB      = 12.0   # fixed attenuation so a full boost can't clip (TONE_MAKEUP off)
    TONE_MAKEUP      = True   # attenuate only by the biggest boost (+ TONE_SAFETY_DB):
                              # flat tone plays at full level, +6 dB bass gives back 6 dB
    TONE_SAFETY_DB   = 1.0
    # The sound card's cushion. A dongle hands over its samples in lumps (an RTL-SDR's are 136 ms at
    # 960 ksps), so the sound comes out in lumps too; a sound card that starts with nothing in hand
    # runs dry ("aU", a click, a gap) whenever a lump comes a little later than the one before,
    # which a busy computer makes often (December 2026: the owner heard more of it, on AM, with a
    # transmit flowgraph running beside it). So each receiver hands the sound card this much
    # silence the moment it starts, and stays that far ahead: a lump has to come this much late
    # before anything is heard. It adds as much delay (audio_lag counts it, for the meters)
    AUDIO_CUSHION_S  = 0.2
    # Samples the dongle gave that never reached the receiver (dropped when the computer falls
    # behind, silently: an RTL-SDR says nothing): counted against the clock, and said in the
    # terminal when DROP_REPORT_S more have gone missing (a lump either way is the dongle's rhythm)
    DROP_REPORT_S    = 0.3
    DROP_SETTLE_S    = 3.0    # counted from this long after the first samples
    live = True               # a dongle, not a recording (radio/recorder.py's played() says False)

    def __init__(self, name):
        gr.top_block.__init__(self, name)
        self._wb_seen = time.monotonic()      # last time samples were seen arriving
        self._got_samples = False             # any since start()
        self._n_in = 0                        # samples taken from the dongle, at last look
        self._flowing = False                 # start() has returned: see _counting()
        self._drop = None                     # (time, samples in) counted from; the deficit said
        self.addons = []                      # add-ons running on this receiver
        self.station = {}                     # what they last reported (radio/addons.py)
        self._addons_again = False            # a retune's second reset is due (_update_addons)
        self._blank_until = 0.0               # a receiver's tuning blank ends (its own set_freq)
        self._iq_rec = self._audio_feed = None  # recordings in progress (radio/recorder.py)

    # What the window reads from any receiver. One without the thing keeps it at this, its "none"
    # (no carrier lock, no AM stereo system, no AM stereo pilot, no meters); one that has it sets
    # its own.
    # ch_rate: the 48 kHz channel the AM family works in (FM's composite is at mpx_rate).
    locked = False
    stereo_system = ''
    pilot_on = False
    # The device the samples come from (radio/devices.py), and whether it sets its own gain (then
    # never known); an RTL-SDR's receivers keep these as they are.
    device = 'rtl'
    own_gain = False
    ch_rate = 48000
    audio_meter = mod_meter = None      # the meters' taps (radio/meters.py), for monitor()

    def has(self, feature):
        return feature in self.FEATURES

    def cnr_since_tune(self):
        """The carrier-to-noise readings since the last retune (seek judges a station on them)."""
        with self._lock:
            return list(self._tune_cnr)

    def monitor(self):
        """Meter readings since the last call (mod in percent), or None."""
        if self.audio_meter is None:
            return None
        return dict(audio=self.audio_meter.read(), mod=self.mod_meter.read())

    # ------------------------------------------------- the rest of the interface
    def audio_lag(self):
        """(meters, front end) seconds the sound card trails the measurements, or None."""
        return None

    @property
    def addon_stereo(self):
        """The label of the add-on whose stereo system this station is using (it may be
        blended to mono for now), or None."""
        return None

    # ------------------------------------------------------------ recordings
    def source_freq(self):
        """The frequency the dongle (or an upconverter ahead of it) is tuned to."""
        raise NotImplementedError

    def rf_center_hz(self):
        """The radio frequency at the centre of the dongle's samples (an upconverter's shift
        taken out): an IQ recording's centre."""
        f = self.source_freq()
        if getattr(self, 'am_source', None) == 'upconverter':
            f -= self.UPCONVERTER_HZ
        return float(f)

    def _reconnect(self, change):
        """Connect or disconnect a recorder. Running, the flowgraph is paused for it (lock /
        unlock), holding _lock with _flowing off: what reads GNU Radio's sample counters checks
        _counting() under _lock (the watchdog in update_blend, audio_lag), so none is read while
        the blocks are rewired (that crashed GNU Radio 3.10.1). The counters start again from
        zero afterwards."""
        lock = getattr(self, '_lock', None) or threading.RLock()
        with lock:
            running, self._flowing = self._flowing, False
            if running:
                self.lock()
            try:
                change()
            finally:
                if running:
                    self.unlock()
                self._flowing = running

    def start_iq_recording(self, path):
        """The dongle's samples to path as interleaved signed bytes (.cs8: lossless for an RTL)."""
        if self._iq_rec is not None:
            return
        conv = blocks.complex_to_interleaved_char(False, 128.0)
        sink = blocks.file_sink(gr.sizeof_char, path, False)
        sink.set_unbuffered(False)
        self._reconnect(lambda: self.connect(self.src, conv, sink))
        self._iq_rec = (conv, sink)

    def roll_iq_recording(self, path):
        """Carry on in a new file, not a sample lost (before a file reaches 4 GB)."""
        if self._iq_rec is not None:
            self._iq_rec[1].open(path)

    def stop_iq_recording(self):
        if self._iq_rec is None:
            return
        conv, sink = self._iq_rec
        self._iq_rec = None

        def change():
            self.disconnect(self.src, conv)
            self.disconnect(conv, sink)
        self._reconnect(change)
        sink.close()

    def start_audio_recording(self, writer):
        """What goes to the sound card (both channels) to writer (radio/recorder.AudioWriter)."""
        if self._audio_feed is not None:
            return
        from .recorder import AudioFeed
        feed = AudioFeed(writer)

        def change():
            self.connect((self.headroom_l, 0), (feed, 0))
            self.connect((self.headroom_r, 0), (feed, 1))
        self._reconnect(change)
        self._audio_feed = feed                 # kept referenced: a Python block must be

    def stop_audio_recording(self):
        if self._audio_feed is None:
            return
        feed, self._audio_feed = self._audio_feed, None

        def change():
            self.disconnect((self.headroom_l, 0), (feed, 0))
            self.disconnect((self.headroom_r, 0), (feed, 1))
        self._reconnect(change)

    # -------------------------------------------------- hardware (tests replace these)
    def _make_source(self, args):
        return self._open_device(args, lambda a: osmosdr.source(args=a))

    def _open_device(self, args, opener):
        """The device the arguments name, opened with opener (osmosdr's source; a test's pretend
        one): an RTL-SDR as it is, another through radio/devices.py."""
        dev = devices.kind(args)
        if dev != 'rtl':
            self.device, self.own_gain = dev, dev in devices.OWN_GAIN
        return devices.open_source(args, self.samp_rate, opener)

    def _make_audio_sink(self, rate, device):
        return audio.sink(rate, device, True)

    # ---------------------------------------------------------------- watchdog
    def _dongle_block(self):
        """The first block after the dongle, where samples are counted."""
        raise NotImplementedError

    def _counting(self):
        """True once start() has returned. GNU Radio builds the blocks' sample counters
        (nitems_read, nitems_written) inside start(), and the window's timer can reach a new
        receiver while that's still going on: reading a counter then crashed GNU Radio 3.10.1
        outright (a segfault, which no try can catch). Read them only when this is True."""
        return self._flowing

    def _samples_in(self):
        """Samples taken from the dongle so far, or None."""
        if not self._counting():
            return None
        try:
            return int(self._dongle_block().nitems_read(0))
        except Exception:
            return None

    def _flow(self):
        """Samples moved so far from the dongle and to the sound card, for stall reports."""
        if not self._counting():
            return "counters unavailable (not started yet)"
        try:
            return (f"from dongle {self._dongle_block().nitems_read(0)} samples, "
                    f"to sound card {self.audio_sink.nitems_read(0)} samples")
        except Exception as e:
            return f"counters unavailable ({e})"

    def start(self, *args, **kwargs):
        """Start the flowgraph; the stall watchdog counts from here, not from construction
        (opening the dongle can take seconds, longer on Linux than on Windows)."""
        gr.top_block.start(self, *args, **kwargs)
        with self._lock:
            self._wb_seen = time.monotonic()
            self._got_samples = False
            self._n_in = 0
            self._drop = None
        n = int(round(self.AUDIO_CUSHION_S * self.audio_rate))
        for ch in ('l', 'r'):                    # (once running: before, GNU Radio's delay hands on twice as
            getattr(self, f"cushion_{ch}").set_dly(n)    # much, as its history and as its change)
        self._flowing = True

    def _cushion_ahead(self):
        """Samples of silence the sound card was handed ahead of the program (AUDIO_CUSHION_S). The
        sound card's counter counts them as played, though none of the program is in them; and
        they sit in its buffer, so what it plays trails by that much more (audio_lag adds both).
        (After a recorder is joined GNU Radio's counters start again: then none is counted.)"""
        return self.cushion_l.nitems_written(0) - self.cushion_l.nitems_read(0)

    def _watchdog(self, now, fresh=False):
        """Call from update_blend(). fresh: the receiver's own snapshot shows new samples.
        Raises RuntimeError once the dongle has been silent too long."""
        n_in = self._samples_in()                # counted, so a steady signal can't look stalled
        if fresh or (n_in is not None and n_in != self._n_in):
            if n_in is not None:
                self._n_in = n_in
            self._wb_seen = now
            self._got_samples = True
        elif now - self._wb_seen > (self.STALL_S if self._got_samples else self.START_S):
            raise RuntimeError(f"no samples from the dongle for {now - self._wb_seen:.1f} s; "
                               f"{self._flow()}")
        if self.live and self._got_samples and n_in is not None:
            self._count_drops(now, n_in)

    def _count_drops(self, now, n_in):
        """Samples missing against the clock since the first ones (plus DROP_SETTLE_S): the dongle
        dropped them, or they're still queued because the receiver fell behind. Said in the
        terminal each time DROP_REPORT_S more are missing. (GNU Radio's counters start again
        when a recorder is joined: so does the count.)"""
        if self._drop is None or (self._drop[1] is not None and n_in < self._drop[1]):
            self._drop = (now + self.DROP_SETTLE_S, None, 0.0)
            return
        t0, n0, said = self._drop
        if n0 is None:
            if now >= t0:
                self._drop = (now, n_in, 0.0)
            return
        missing = ((now - t0) * self.samp_rate - (n_in - n0)) / self.samp_rate
        if missing - said >= self.DROP_REPORT_S:
            print(f"Samples missing: {1e3 * (missing - said):.0f} ms more of the dongle's never reached the "
                  f"receiver ({missing:.1f} s in {now - t0:.0f} s): the computer is falling behind "
                  f"(dropped, or queued)", flush=True)
            self._drop = (t0, n0, missing)

    # ----------------------------------------------------------- tone controls
    # x + (gb-1)*LP(x) + (gt-1)*(x - LP'(x)) are exact first-order shelves; only gains
    # change, so nothing clicks.
    def _shelf_a(self, hz):
        return 1 - math.exp(-2 * math.pi * hz / self.audio_rate)

    def _make_tone(self, ch, headroom):
        """The tone and headroom blocks for one channel ('l' or 'r'), flat."""
        ab, at = self._shelf_a(self.TONE_BASS_HZ), self._shelf_a(self.TONE_TREBLE_HZ)
        setattr(self, f"tone_bass_lp_{ch}", filter.single_pole_iir_filter_ff(ab))
        setattr(self, f"tone_bass_k_{ch}", blocks.multiply_const_ff(0.0))
        setattr(self, f"tone_tre_lp_{ch}", filter.single_pole_iir_filter_ff(at))
        setattr(self, f"tone_tre_hp_{ch}", blocks.sub_ff(1))
        setattr(self, f"tone_tre_k_{ch}", blocks.multiply_const_ff(0.0))
        setattr(self, f"tone_sum_{ch}", blocks.add_ff(1))
        setattr(self, f"headroom_{ch}", blocks.multiply_const_ff(headroom))
        setattr(self, f"cushion_{ch}", blocks.delay(gr.sizeof_float, 0))   # AUDIO_CUSHION_S, from start()

    def _connect_tone(self, src, ch, idx):
        """src -> tone controls -> headroom -> sound card input idx."""
        c = self.connect
        g = lambda n: getattr(self, f"{n}_{ch}")
        c(src, (g("tone_sum"), 0))
        c(src, g("tone_bass_lp"), g("tone_bass_k"), (g("tone_sum"), 1))
        c(src, (g("tone_tre_hp"), 0))
        c(src, g("tone_tre_lp"), (g("tone_tre_hp"), 1))
        c(g("tone_tre_hp"), g("tone_tre_k"), (g("tone_sum"), 2))
        c(g("tone_sum"), g("headroom"), g("cushion"), (self.audio_sink, idx))

    def set_tone(self, bass_db, treble_db):
        """Bass / treble in dB (+/-TONE_RANGE_DB). For a cut the shelf corner
        moves (bass up by 1/g, treble down by g) so cut mirrors boost exactly;
        the one-pole filters keep their state, so nothing clicks."""
        r = self.TONE_RANGE_DB
        gb = 10 ** (min(max(bass_db, -r), r) / 20)
        gt = 10 ** (min(max(treble_db, -r), r) / 20)
        fb = self.TONE_BASS_HZ / (gb if gb < 1 else 1.0)
        ft = self.TONE_TREBLE_HZ * (gt if gt < 1 else 1.0)
        ab, at = self._shelf_a(fb), self._shelf_a(ft)
        hr = 10 ** (-self._tone_atten_db(bass_db, treble_db) / 20)
        for ch in ("l", "r"):
            getattr(self, f"tone_bass_lp_{ch}").set_taps(ab)
            getattr(self, f"tone_bass_k_{ch}").set_k(gb - 1)
            getattr(self, f"tone_tre_lp_{ch}").set_taps(at)
            getattr(self, f"tone_tre_k_{ch}").set_k(gt - 1)
            getattr(self, f"headroom_{ch}").set_k(hr)

    def _tone_atten_db(self, bass_db, treble_db):
        """Attenuation after the tone controls. With TONE_MAKEUP, just enough
        for the biggest boost to fit (plus a little), so the level stays put."""
        if not self.TONE_MAKEUP:
            return self.HEADROOM_DB
        r = self.TONE_RANGE_DB
        return max(0.0, min(bass_db, r), min(treble_db, r)) + self.TONE_SAFETY_DB

    # ----------------------------------------------------------------- add-ons
    def addon_tap(self):
        """(block, port) an add-on listens to, or None if this receiver takes no add-ons."""
        return None

    def _attach_addons(self):
        """Start the installed add-ons for this band. Call once the flowgraph is built."""
        if self.addon_tap() is not None:
            self.addons = _addons.attach(self)
            if self.addons:
                self._clear_station()

    def _clear_station(self):
        """Every station data field back to 'nothing decoded'. A receiver with RDS of its
        own keeps those fields to itself: add-on data there stays in self.station."""
        self.station = {}
        for a in self.addons:
            a.data = {}
        if self.has('rds'):
            return
        for attr, empty in _addons.STATION_DEFAULTS.items():
            setattr(self, attr, list(empty) if isinstance(empty, list) else empty)

    def _reset_addons(self):
        """On a retune: the add-ons start over, and the old station's data is cleared; and again
        when the receiver's tuning blank is over (see _update_addons)."""
        if not self.addons:
            return
        for a in self.addons:
            a.reset()
        self._clear_station()
        self._addons_again = True

    def _update_addons(self, now):
        """From update_blend(): what the add-ons report fills the station data fields. A retune's
        reset is done twice, as the FM receiver does its own RDS decoder's: at once, and again once
        the tuning blank (_blank_until) is over and the samples from before the retune have gone
        through. An add-on's decoder may only start over when its next samples arrive (PMDS's
        does), and what it reports in between is still the old station."""
        # (getattr: the PMDS repository's test runs this on a bare stand-in receiver)
        if getattr(self, '_addons_again', False) and now >= self._blank_until:
            self._addons_again = False
            for a in self.addons:
                a.reset()
            self._clear_station()
        for a in self.addons:
            data = a.update(now)
            if data:
                a.data.update(data)                 # each add-on's own, for stereo add-ons
                self.station.update(data)
                if self.has('rds'):                 # the receiver's own RDS fills those
                    continue
                for key, attr in _addons.STATION_FIELDS.items():
                    if key in data:
                        setattr(self, attr, data[key])

    def _addons_readout(self):
        return ''.join('\n' + a.readout() for a in self.addons if a.readout())


class ChannelReceiver(Receiver):
    """The receivers that take 960 ksps from the dongle and work on a 48 kHz channel cut out of it by a
    frequency-translating filter (self.xlate): AM, HF (SSB, CW, sync AM) and narrow FM. They share
    the volume and mute (through their own _apply_gain), how far the sound card trails their
    measurements, their snapshots and the C/N kept for seek. Each names the block its meters tap
    (LAG_TAP: audio-rate samples) and the one its 'pre' and 'post' snapshot shows (SNAP_DETAIL)."""
    LAG_TAP = SNAP_DETAIL = None

    def set_mute(self, muted):
        with self._lock:
            self._muted = bool(muted)
            self._apply_gain()

    def set_output_gain(self, left, right):
        with self._lock:
            self._out_gain = (max(0.0, float(left)), max(0.0, float(right)))
            self._apply_gain()

    def _dongle_block(self):
        return self.xlate

    def audio_lag(self):
        """How far the sound card trails what this receiver measures, in seconds: (meters, front
        end), from the samples queued between the meters' tap (LAG_TAP) or the channel translator
        and the audio sink, and the cushion of silence ahead of them (AUDIO_CUSHION_S)."""
        with self._lock:                   # not mid-rewire (_reconnect)
            if not self._counting():
                return None
            try:
                held = self._cushion_ahead()
                played = self.audio_sink.nitems_read(0) - held      # (of the program: not the silence)
                tap = getattr(self, self.LAG_TAP).nitems_written(0) * self.audio_rate / self.ch_rate
                front = self.xlate.nitems_written(0) * self.audio_rate / (self.samp_rate / self.DECIM1)
            except Exception:
                return None
        r = float(self.audio_rate)                      # queued in GNU Radio, then behind the cushion
        return max(0.0, tap - played + held) / r, max(0.0, front - played + held) / r

    def snapshot(self, kind):
        if kind == 'iq':
            return np.asarray(self.snap_ch.level(), dtype=np.complex64)
        if kind in ('pre', 'post'):
            return np.asarray(getattr(self, self.SNAP_DETAIL).level(), dtype=np.complex64)
        if kind == 'mpx':
            return np.asarray(self.snap_aud.level(), dtype=np.float32)
        return np.zeros(0, np.complex64)

    def _note_cnr(self, q):
        """A C/N reading for seek (cnr_since_tune): the last 100 to 200 kept."""
        self._tune_cnr.append(q)
        if len(self._tune_cnr) > 200:
            del self._tune_cnr[:100]
