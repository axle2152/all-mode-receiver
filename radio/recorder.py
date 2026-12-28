"""
radio/recorder.py - recordings: the dongle's IQ, and the audio you hear
======================================================================
IQ          what the dongle sends, as interleaved signed 8-bit samples (.cs8: lossless for an
            RTL-SDR, whose converter has 8 bits), beside a .json saying where and how it was
            made (sample rate, the frequency the dongle was tuned to, receiver, mode...). Two
            bytes a sample: 1.9 MB a second at 960 ksps, what every receiver takes (FM took 2.4
            Msps, 4.8 MB a second, until December 2026: its recordings play, resampled).
            Receiver.start_iq_recording connects the writer only while recording.
playback    PlaybackSource stands in for the dongle: the file, in real time, over and over,
            shifted so a station sits where tuning to it would put it; tuning anywhere inside
            the recording's span works as on the air. A recording at another rate (rtl_sdr's
            2.048 Msps, say) is resampled to the receiver's. .cu8 (rtl_sdr's unsigned bytes)
            plays too.
audio       AudioWriter: what goes to the sound card, stereo at the audio rate, as MP3 (with the
            lameenc package: pip install lameenc) or WAV, written by a thread of its own so the
            flowgraph never waits on the disk. AudioFeed is the GNU Radio block that hands it the
            samples; it lives in whichever receiver is running, so a recording carries on across
            a change of band.
"""
import json
import os
import queue
import threading
import wave

import numpy as np
from gnuradio import gr, blocks

IQ_EXTS = ('.cs8', '.cu8')
ROLL_BYTES = 3_900_000_000          # a new file before 4 GB (FAT32, and the WAV header's limit)
RTL_LUMP = 131072                   # samples an RTL-SDR hands over at a time (256 kB transfers)
RESERVE_BYTES = 1 << 30             # a recording stops before the disk has less than this free,
RESERVE_S = 30                      # plus this many seconds of it (the window checks each second)


def meta_path(path):
    return path + '.json'


def write_meta(path, meta):
    with open(meta_path(path), 'w', encoding='utf-8') as f:
        json.dump(meta, f, indent=1)


def read_meta(path):
    """A recording's .json (rate, rf_center_hz, ...), or None. Older bench recordings
    (blanker_check, crosby_check) name the station's frequency only: rf_center_hz is filled
    in from it and the receiver's offset."""
    try:
        with open(meta_path(path), encoding='utf-8') as f:
            meta = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(meta, dict) or not isinstance(meta.get('rate'), (int, float)):
        return None
    if 'rf_center_hz' not in meta and isinstance(meta.get('freq'), (int, float)):
        meta['rf_center_hz'] = float(meta['freq']) + float(meta.get('lo_offset', 0.0))
    return meta


def played(cls, path, meta):
    """Receiver class cls with a recording in place of the dongle (its _make_source, the one
    place the dongle is opened, as the tests stand in a pretend one)."""
    class Played(cls):
        live = False                        # paced by the clock here: nothing to drop (receiver.py)
        def _make_source(self, args):
            return PlaybackSource(path, meta, self.samp_rate)
    Played.__name__ = cls.__name__
    return Played


def reserve_bytes(rate):
    """Free space below which a recording of rate bytes a second stops (or won't start)."""
    return RESERVE_BYTES + RESERVE_S * rate


def audio_bytes_per_s(fmt, rate):
    """How fast an audio recording grows: MP3 at its bit rate, WAV 16-bit stereo."""
    return AudioWriter.MP3_KBPS * 125 if fmt == 'mp3' else 4 * int(rate)


def mp3_available():
    try:
        import lameenc  # noqa: F401
        return True
    except ImportError:
        return False


class PlaybackSource(gr.hier_block2):
    """A recording in place of the dongle (see the module's notes). meta: rate, rf_center_hz and
    format ('cs8' or 'cu8'); rate: the receiver's sample rate."""

    def __init__(self, path, meta, rate):
        gr.hier_block2.__init__(self, 'playback', gr.io_signature(0, 0, 0),
                                gr.io_signature(1, 1, gr.sizeof_gr_complex))
        self.path, self.rate = path, float(rate)
        self.file_rate = float(meta['rate'])
        self.rf_center = float(meta.get('rf_center_hz', 0.0))
        self.centre = self.rf_center
        unsigned = meta.get('format') == 'cu8' or path.lower().endswith('.cu8')
        self.src = blocks.file_source(gr.sizeof_char, path, True)
        if unsigned:                                # rtl_sdr: 0..255, 127.5 is zero
            self.to_c = blocks.uchar_to_float()
            self.deint = blocks.deinterleave(gr.sizeof_float)
            self.zero = (blocks.add_const_ff(-127.5), blocks.add_const_ff(-127.5))
            self.f2c = blocks.float_to_complex()
            self.scale = blocks.multiply_const_cc(1 / 128.0)
            self.connect(self.src, self.to_c, self.deint)
            self.connect((self.deint, 0), self.zero[0], (self.f2c, 0))
            self.connect((self.deint, 1), self.zero[1], (self.f2c, 1))
            last = self.scale
            self.connect(self.f2c, last)
        else:
            self.to_c = blocks.interleaved_char_to_complex(False, 128.0)
            self.connect(self.src, self.to_c)
            last = self.to_c
        self.thr = blocks.throttle(gr.sizeof_gr_complex, self.file_rate)
        # In the dongle's lumps, not a steady trickle: the receivers' Python blocks cost per
        # call, and a trickle had them called many times as often (a third more CPU, measured).
        self.thr.set_output_multiple(max(1, int(round(RTL_LUMP * self.file_rate / self.rate))))
        self.connect(last, self.thr)
        # the station where tuning to it puts it: shifted at the file's own rate, ahead of any
        # resampling, so a recording wider than the receiver's rate can be tuned to its edges
        self.rot = blocks.rotator_cc(0.0)
        self.connect(self.thr, self.rot)
        last = self.rot
        if abs(self.file_rate - self.rate) > 1:     # another rate: resampled to the receiver's
            from gnuradio.filter import pfb
            self.resamp = pfb.arb_resampler_ccf(self.rate / self.file_rate, flt_size=32)
            self.connect(last, self.resamp)
            last = self.resamp
        self.connect(last, self)

    def set_center_freq(self, f, *a):
        """The receiver tunes: the recording moves so what was at f is at the centre."""
        self.centre = float(f)
        self.rot.set_phase_inc(2 * np.pi * (self.rf_center - self.centre) / self.file_rate)
        return f

    def get_center_freq(self, *a):
        return self.centre

    def span(self):
        """(lo, hi) Hz the recording holds: its centre +/- 45% of its rate."""
        return self.rf_center - 0.45 * self.file_rate, self.rf_center + 0.45 * self.file_rate

    def get_gain_range(self, *a):
        raise RuntimeError('a recording has no gain table')

    def __getattr__(self, name):                    # gain, sample rate, direct sampling: nothing to do
        if name.startswith('__'):
            raise AttributeError(name)
        try:            # GNU Radio 3.10.1 reaches the hier block's own methods (connect...) this way
            return getattr(object.__getattribute__(self, '_impl'), name)
        except AttributeError:
            return lambda *a, **k: 0


class AudioWriter:
    """Writes stereo float audio (feed() from any thread) to an MP3 or WAV file in a thread of its
    own. A WAV over ROLL_BYTES carries on in a new file (name_2.wav ...). close() finishes it."""
    MP3_KBPS = 160

    def __init__(self, path, rate, fmt='mp3'):
        self.fmt, self.rate = fmt, int(rate)
        self.paths = [path]
        self.dropped = 0                # pieces dropped because the disk fell seconds behind
        self.bytes = 0                  # written so far (all parts)
        self.frames = 0                 # stereo samples written
        self.error = None
        self._q = queue.Queue(maxsize=400)          # about 4 s of 10 ms pieces
        self._open(path)
        self._t = threading.Thread(target=self._run, name='audio-writer', daemon=True)
        self._t.start()

    def _open(self, path):
        if self.fmt == 'mp3':
            import lameenc
            self._enc = lameenc.Encoder()
            self._enc.set_bit_rate(self.MP3_KBPS)
            self._enc.set_in_sample_rate(self.rate)
            self._enc.set_channels(2)
            self._enc.set_quality(2)
            self._f = open(path, 'wb')
        else:
            self._f = wave.open(path, 'wb')
            self._f.setnchannels(2)
            self._f.setsampwidth(2)
            self._f.setframerate(self.rate)
        self._part_bytes = 0

    def feed(self, left, right):
        """A piece of audio (two float arrays). Never blocks: if the disk falls behind by seconds,
        the piece is dropped (counted) rather than stall the radio."""
        x = np.empty(2 * len(left), np.int16)
        x[0::2] = np.clip(np.asarray(left) * 32767.0, -32768, 32767)
        x[1::2] = np.clip(np.asarray(right) * 32767.0, -32768, 32767)
        try:
            self._q.put_nowait(x)
        except queue.Full:
            self.dropped += 1

    def _write(self, pcm):
        if self.fmt == 'mp3':
            out = self._enc.encode(pcm.tobytes())
            self._f.write(out)
            n = len(out)
        else:
            if self._part_bytes + 2 * len(pcm) > ROLL_BYTES:      # a new part before 4 GB
                self._f.close()
                base, ext = os.path.splitext(self.paths[0])
                self.paths.append(f'{base}_{len(self.paths) + 1}{ext}')
                self._open(self.paths[-1])
            self._f.writeframes(pcm.tobytes())
            n = 2 * len(pcm)
        self._part_bytes += n
        self.bytes += n
        self.frames += len(pcm) // 2

    def _run(self):
        while True:
            pcm = self._q.get()
            if pcm is None:
                break
            if self.error:
                continue
            try:
                self._write(pcm)
            except Exception as e:                  # a full or vanished disk: stop writing, say so
                self.error = f'{type(e).__name__}: {e}'
        try:
            if self.fmt == 'mp3':
                tail = self._enc.flush()
                self._f.write(tail)
                self.bytes += len(tail)
            self._f.close()
        except Exception as e:
            self.error = self.error or f'{type(e).__name__}: {e}'

    def close(self):
        """Finish the file (what's queued is written first)."""
        self._q.put(None)
        self._t.join(timeout=10)

    @property
    def seconds(self):
        return self.frames / self.rate


class AudioFeed(gr.sync_block):
    """Two float inputs (left, right) handed to an AudioWriter; outputs nothing."""

    def __init__(self, writer):
        gr.sync_block.__init__(self, name='audio_feed', in_sig=[np.float32, np.float32], out_sig=None)
        self.writer = writer

    def work(self, input_items, output_items):
        n = len(input_items[0])
        self.writer.feed(input_items[0][:n], input_items[1][:n])
        return n
