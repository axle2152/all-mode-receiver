"""
radio/devices.py - the radios the receivers take their samples from
====================================================================
Every receiver works from 960 ksps, as an RTL-SDR tuned near the station hands them over. Another
device stands in through DeviceSource: it opens the device at a rate of its own and hands on
exactly that, 960 ksps centred where the receiver tuned, answering the same calls osmosdr's source
does (the ten the receivers make). Which device is in the osmosdr arguments the receivers are
given ('rtl=0', 'hackrf=0', 'airspyhf=0'); its options travel there too, as keys of our own
(x_rate, x_amp), taken out before osmosdr sees them.

  rtl       an RTL-SDR: osmosdr's own source, as it always was.
  hackrf    a HackRF One, at 2, 4 or 8 Msps (Settings > Device). Its converter puts a spike at the
            centre of what it sends, so it's tuned OFFSET_HZ above where the receiver asked and the
            samples shifted back: the spike lands outside the band kept. 4 and 8 Msps come down to
            2 in one cheap step, then 12/25 to 960 ksps. Gain is set in its two stages (the LNA,
            0 to 40 dB in 8s, and the VGA, 0 to 62 in 2s) from one table of totals, the LNA taking
            about two fifths. Its RF amp (+14 dB) is never touched unless allowed (x_amp=1), and
            then only at the top of the table: amps die, and a HackRF with a dead one still
            receives with it off. osmosdr's plain set_gain() is the amp: it's never called.
            No AGC of its own: asked for one (the AM receiver's tuner AGC), it holds AUTO_DB.
  airspyhf  an Airspy HF+ (Discovery), at 912 ksps (or the rate it offers nearest under 960),
            resampled up to 960 ksps. osmosdr gives it no gain controls at all: its own AGC sets
            them, so the gain is never known (OWN_GAIN). No centre spike.

Coverage (where a device can be tuned) is per device: the HF+ has a gap from 31 to 64 MHz.
"""
import math
from fractions import Fraction

try:
    from gnuradio import gr, blocks, filter
    from gnuradio.filter import firdes
except ImportError:                      # the facts below still serve (settings, --help)
    gr = None

KINDS = ('rtl', 'hackrf', 'airspyhf')
NAMES = {'rtl': 'RTL-SDR', 'hackrf': 'HackRF One', 'airspyhf': 'Airspy HF+'}
COVERAGE = {'rtl': ((100e3, 1766e6),),
            'hackrf': ((100e3, 6000e6),),                 # specified from 1 MHz; it hears below
            'airspyhf': ((0.5e3, 31e6), (64e6, 260e6))}       # (some give 60 MHz: the safer edge)
OWN_GAIN = {'airspyhf'}                                   # its own AGC: the gain is never known
HACKRF_RATES = (2e6, 4e6, 8e6)
START_GAIN = {'rtl': 8.7, 'hackrf': 40.0, 'airspyhf': 0.0}  # where a device's gain starts (dB)


def _pairs(args):
    """osmosdr's arguments ('numchan=1 rtl=0,direct_samp=2') as (key, value) pairs, in order."""
    out = []
    for part in args.replace(',', ' ').split():
        k, _, v = part.partition('=')
        out.append((k, v))
    return out


def kind(args):
    """Which device the arguments open."""
    keys = {k for k, _ in _pairs(args)}
    return 'hackrf' if 'hackrf' in keys else 'airspyhf' if 'airspyhf' in keys else 'rtl'


def args_for(dev, hackrf_rate=2e6, hackrf_amp=False):
    """The arguments that open a device, with its options."""
    if dev == 'hackrf':
        return f'numchan=1 hackrf=0 x_rate={int(hackrf_rate)} x_amp={int(bool(hackrf_amp))}'
    if dev == 'airspyhf':
        return 'numchan=1 airspyhf=0'
    return 'numchan=1 rtl=0'


def covers(dev, freq):
    """The device can be tuned to freq."""
    return any(lo <= freq <= hi for lo, hi in COVERAGE[dev])


def limits(dev):
    """(lowest, highest) the device reaches, its gaps aside."""
    spans = COVERAGE[dev]
    return spans[0][0], spans[-1][1]


def hackrf_split(total):
    """A HackRF total gain (dB, even) as (LNA, VGA, amp): the LNA about two fifths, in its 8 dB
    steps; above 102 dB (both full) the amp's 14 dB, the rest split as before."""
    amp = total > 102
    t = total - 14 if amp else total
    lna = min(40, 8 * int(round(0.4 * t / 8)))
    return lna, int(min(max(t - lna, 0), 62)), amp


def hackrf_gains(amp_ok):
    """The HackRF's gain table (totals in dB): 0 to 102 in 2s, and to 116 with the amp allowed."""
    return [float(g) for g in range(0, 117 if amp_ok else 103, 2)]


# The tuner AGC ceilings (dB) the receivers keep for an RTL's R82xx, by device: the HackRF's
# table runs far higher. FM: its own AGC judges each step up by the C/N it earns; the others:
# up while the band is quiet.
AGC_MAX = {'hackrf': {'FM': 64.0, None: 80.0}}


def agc_max(dev, band, default):
    """A receiver's tuner AGC ceiling on this device (the RTL's: its own default)."""
    table = AGC_MAX.get(dev)
    if table is None:
        return default
    return table.get(band, table[None])


class _Gains:
    """What osmosdr's get_gain_range() gives: values()."""

    def __init__(self, values):
        self._v = list(values)

    def values(self):
        return list(self._v)


def _low_pass(gain, fs, flat, deep):
    """Flat (within 0.3 dB) to `flat`, 75 dB down or more from `deep`. firdes.low_pass with a
    Blackman window is flat to cutoff - transition/2 but deep only from cutoff + transition
    (measured: at cutoff + transition/2 it's barely 30 dB down)."""
    tw = (deep - flat) / 1.5
    return firdes.low_pass(gain, fs, flat + tw / 2, tw, filter.window.WIN_BLACKMAN)


def _resampler_taps(interp, dev_rate, rate, passband):
    """A rational resampler's filter (at dev_rate x interp): flat to passband, and down by the
    time anything could fold back onto it (going down in rate) or its images begin (going up)."""
    stop = rate - passband if rate < dev_rate else dev_rate - passband
    return _low_pass(interp, dev_rate * interp, passband, stop)


if gr is not None:
    class DeviceSource(gr.hier_block2):
        """A HackRF or an Airspy HF+ in the RTL's place: rate (the receiver's) complex samples centred
        where set_center_freq() asks. opener(args) opens the device (osmosdr.source; a test's
        pretend one)."""
        OFFSET_HZ = 640e3        # HackRF: tuned this far above; its spike lands well past the band kept
        PASSBAND_HZ = 360e3      # flat this far either side of the centre (the receivers use far less:
                                 # FM's widest path is +/-120 kHz); at 2 Msps offset + passband <= 1 MHz
        AUTO_DB = 56.0           # HackRF: a tuner AGC asked for, it holds this (LNA 24, VGA 32)
        HF_RATE = 912e3          # Airspy HF+: its highest rate under 960 ksps
        LUMP = 1 << 15           # samples handed on at a time (34 ms at 960 ksps)

        def __init__(self, dev, args, rate, opener):
            gr.hier_block2.__init__(self, 'device', gr.io_signature(0, 0, 0),
                                    gr.io_signature(1, 1, gr.sizeof_gr_complex))
            self.kind, self.rate = dev, float(rate)
            pairs = _pairs(args)
            opts = {k: v for k, v in pairs if k.startswith('x_')}
            self.dev = opener(' '.join(k + ('=' + v if v else '') for k, v in pairs if not k.startswith('x_')))
            self.centre, self.auto, self.gain_db = None, False, 0.0
            if dev == 'hackrf':
                self.dev_rate = float(opts.get('x_rate') or HACKRF_RATES[0])
                if self.dev_rate not in HACKRF_RATES:
                    self.dev_rate = HACKRF_RATES[0]
                self.amp_ok = opts.get('x_amp') == '1'
                self.offset = self.OFFSET_HZ
                self.gains = hackrf_gains(self.amp_ok)
                self.dev.set_sample_rate(self.dev_rate)
                self.dev.set_bandwidth(0, 0)               # its own choice for the rate (1.75 MHz at 2 Msps)
                self.dev.set_gain(0, 'RF', 0)              # the amp off, whatever was set before
            else:
                self.dev_rate = self._hf_rate()
                self.amp_ok, self.offset, self.gains = False, 0.0, [0.0]
                self.dev.set_sample_rate(self.dev_rate)
            # down to 2 Msps first (4 and 8 Msps), shifted as it goes: flat to PASSBAND_HZ, and down
            # wherever it would fold, at 2 Msps, into what the resampler after it keeps (a wide
            # transition: a few dozen taps)
            d1 = max(1, int(round(self.dev_rate / 2e6))) if dev == 'hackrf' else 1
            if d1 > 1:
                mid = self.dev_rate / d1
                taps1 = _low_pass(1.0, self.dev_rate, self.PASSBAND_HZ, mid - (self.rate - self.PASSBAND_HZ))
            else:
                mid, taps1 = self.dev_rate, [1.0]
            if d1 > 1:
                self.shift = filter.freq_xlating_fir_filter_ccf(d1, taps1, -self.offset, self.dev_rate)
            elif self.offset:                          # no rate to change: a rotator is cheaper
                self.shift = blocks.rotator_cc(2 * math.pi * self.offset / self.dev_rate)
            else:                                      # (the Airspy: nothing to shift)
                self.shift = None
            fr = Fraction(int(round(self.rate)), int(round(mid))).limit_denominator(1000)
            self.interp, self.decim = fr.numerator, fr.denominator
            taps2 = _resampler_taps(self.interp, mid, self.rate, min(self.PASSBAND_HZ, 0.4 * min(mid, self.rate)))
            self.resamp = filter.rational_resampler_ccf(self.interp, self.decim, taps2)
            # handed on as a dongle would, in lumps: left to itself the resampler passes on whatever
            # it has, and every block after it runs that much more often (FM took 116% of a core
            # against 70%)
            self.resamp.set_output_multiple(self.LUMP)
            self.connect(*[b for b in (self.dev, self.shift, self.resamp) if b is not None], self)

        def _hf_rate(self):
            """The Airspy's rate: HF_RATE if it offers it, else its highest under the receiver's."""
            try:
                rates = sorted(float(r) for r in self.dev.get_sample_rates().values())
            except Exception:
                rates = []
            if not rates or self.HF_RATE in rates:
                return self.HF_RATE
            under = [r for r in rates if r <= self.rate]
            return under[-1] if under else rates[0]

        # ---- what the receivers call (osmosdr's source)
        def set_sample_rate(self, rate, *a):
            return self.rate                               # fixed when opened: the receiver's

        def get_sample_rate(self, *a):
            return self.rate

        def set_center_freq(self, freq, *a):
            self.centre = float(freq)
            self.dev.set_center_freq(self.centre + self.offset, 0)
            return self.centre

        def get_center_freq(self, *a):
            return self.centre

        def set_freq_corr(self, ppm, *a):
            return self.dev.set_freq_corr(ppm, 0)

        def set_dc_offset_mode(self, mode, *a):
            return mode                                    # the spike is left outside (HackRF), or none

        def set_iq_balance_mode(self, mode, *a):
            return mode

        def set_antenna(self, name, *a):
            return name

        def set_bandwidth(self, bw, *a):
            return bw                                      # the device's filter suits its own rate

        def get_gain_range(self, *a):
            return _Gains(self.gains)

        def set_gain_mode(self, automatic, *a):
            """A tuner AGC: the HF+ has its own, always on; the HackRF has none, so it holds AUTO_DB."""
            self.auto = bool(automatic)
            if self.auto and self.kind == 'hackrf':
                self._hackrf_gain(self.AUTO_DB)
            return self.auto

        def set_gain(self, gain, *a):
            if self.kind == 'hackrf' and not (a and isinstance(a[0], str)):
                self._hackrf_gain(gain)
            return self.gain_db

        def _hackrf_gain(self, gain):
            g = min(self.gains, key=lambda x: abs(x - float(gain)))
            lna, vga, amp = hackrf_split(g)
            if amp and not self.amp_ok:                    # (the table holds none: never)
                return
            self.dev.set_gain(14.0 if amp else 0.0, 'RF', 0)
            self.dev.set_gain(float(lna), 'IF', 0)
            self.dev.set_gain(float(vga), 'BB', 0)
            self.gain_db = g
else:
    DeviceSource = None


def open_source(args, rate, opener):
    """The source the receivers read: osmosdr's own for an RTL-SDR (as it always was), else a
    DeviceSource around the device."""
    dev = kind(args)
    if dev == 'rtl':
        return opener(args)
    return DeviceSource(dev, args, rate, opener)


__all__ = ['KINDS', 'NAMES', 'COVERAGE', 'OWN_GAIN', 'HACKRF_RATES', 'kind', 'args_for', 'covers',
           'limits', 'hackrf_split', 'hackrf_gains', 'agc_max', 'DeviceSource', 'open_source']
