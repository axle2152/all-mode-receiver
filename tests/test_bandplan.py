#!/usr/bin/env python3
"""
test_bandplan.py - the bands behind the Bands panel. Needs neither GNU Radio nor a screen.

    python3 tests/test_bandplan.py

Checks every band is sane (edges, step, keys unique, the panel's labels), the mode each band
and each part of a band is usually heard in (CW at the bottom of the amateur bands, AM on
shortwave, narrow FM on 2 m...), snapping to channels (FM's odd tenths, CB, a stepping key's
ranges, SSB's finer raster), the channelized bands' channel tables, the HF filters (CB's out-of-order 23, stepping, GMRS repeater
pairs), the repeater offsets, and which band a frequency falls in.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from radio.ui import bandplan as B  # noqa: E402

failed = 0
k, M = 1e3, 1e6


def check(name, ok, detail=''):
    global failed
    failed += not ok
    print(f"  {'ok  ' if ok else 'FAIL'} {name:52s} {detail}")


def main():
    print('Every band')
    keys = [b.key for b in B.BANDS]
    check('keys are unique', len(keys) == len(set(keys)))
    bad = [b.key for b in B.BANDS if not (0 < b.lo < b.hi and 0 < b.step < b.hi - b.lo)]
    check('edges and steps make sense', not bad, ', '.join(bad))
    bad = [b.key for b in B.BANDS if b.mode is not None and b.mode not in B.MODES]
    bad += [f'{b.key} part' for b in B.BANDS for lo, hi, m in b.parts
            if m not in B.MODES or not (b.lo <= lo < hi <= b.hi)]
    check('modes are known, parts lie inside their band', not bad, ', '.join(bad))
    bad = [b.key for b in B.BANDS if b.group not in B.GROUPS]
    check('every band belongs to a panel group', not bad, ', '.join(bad))
    sw = [b.label for b in B.BANDS if b.group == 'shortwave']
    ham = [b.label for b in B.BANDS if b.group == 'amateur']
    check("shortwave keys as on the mock-up", sw == ['120', '90', '75', '60', '49', '41', '31', '25',
                                                     '22', '19', '16', '15', '13', '11'], ' '.join(sw))
    check("amateur keys as on the mock-up", ham == ['160', '80', '60', '40', '30', '20', '17', '15', '12',
                                                    '10', '6', '2', '1.25', '70cm', '33cm', '23cm'], ' '.join(ham))
    check('broadcast: LW, MW, FM, TV together',
          [b.label for b in B.BANDS if b.group == 'broadcast'] == ['LW', 'MW', 'FM', 'TV'])
    bad = [b.key for b in B.BANDS if b.hi > 1766 * M or b.lo < 100 * k]
    check("all within an RTL-SDR's reach (100 kHz to 1766 MHz)", not bad, ', '.join(bad))

    print('The mode each band and part is usually heard in')
    for key, f, want in (('MW', 1080 * k, 'AM'), ('SW41', 7335 * k, 'AM'), ('FM', 90.5 * M, 'FM'),
                         ('HAM40', 7030 * k, 'CW'), ('HAM40', 7200 * k, 'LSB'), ('HAM80', 3550 * k, 'CW'),
                         ('HAM80', 3885 * k, 'LSB'), ('HAM20', 14070 * k, 'CW'), ('HAM20', 14250 * k, 'USB'),
                         ('HAM30', 10120 * k, 'CW'), ('HAM10', 28400 * k, 'USB'), ('HAM10', 29100 * k, 'AM'),
                         ('HAM10', 29600 * k, 'NFM'), ('HAM6', 50.125 * M, 'USB'), ('HAM6', 52.525 * M, 'NFM'),
                         ('HAM2', 144.2 * M, 'USB'), ('HAM2', 146.52 * M, 'NFM'), ('HAM70', 446.0 * M, 'NFM'),
                         ('AIR', 121.5 * M, 'AM'), ('WX', 162.55 * M, 'NFM'), ('MARINE', 156.8 * M, 'NFM'),
                         ('CB', 27.185 * M, 'AM'), ('FRS', 462.5625 * M, 'NFM'), ('PUBLIC', 155.0 * M, 'NFM2')):
        got = B.usual_mode(B.band(key), f)
        check(f'{key} at {f / M:g} MHz', got == want, f'{got} (want {want})')
    bad = [m for m in B.MODES if m not in B.MODE_RX or m not in B.MODE_KEY or m not in B.MODE_LEGEND]
    check('every mode has a receiver, a key and a legend', not bad, ', '.join(bad))
    check('only AM and FM kinds can carry station data', set(B.DATA_MODES) == {'AM', 'SAM_U', 'SAM_L', 'FM'})

    print('Channels')
    for key, f, want in (('FM', 90.45 * M, 90.5 * M), ('FM', 87.4 * M, 87.5 * M), ('FM', 108.5 * M, 107.9 * M),
                         ('MW', 1083 * k, 1080 * k), ('SW41', 7337 * k, 7335 * k), ('CB', 27.187 * M, 27.185 * M),
                         ('AIR', 121.51 * M, 121.5 * M), ('FRS', 462.56 * M, 462.5625 * M),
                         ('PUBLIC', 460.004 * M, 460.0 * M), ('PUBLIC', 860.009 * M, 860.0125 * M)):
        got = B.snap(B.band(key), f)
        check(f'{key}: {f / M:g} MHz snaps to {want / M:g}', abs(got - want) < 1, f'{got / M:g}')
    check("SSB's 100 Hz raster: 14200.07 kHz snaps to 14200.1", abs(B.snap(B.band('HAM20'), 14200.07 * k, 100) - 14200.1 * k) < 1)
    check('60 m keeps its half-kHz origin on it', abs(B.snap(B.band('HAM60'), 5357.04 * k, 100) - 5357.0 * k) < 1)
    bad = [m for m in B.FILTERS if B.DEFAULT_FILTER[m] not in B.FILTERS[m] or B.MODE_RX[m] != 'HF']
    check("each HF mode's filter starts on one of its widths", not bad, ', '.join(bad))
    check('SSB and CW tune in 100 Hz steps', all(B.MODE_STEP[m] == 100 for m in ('USB', 'LSB', 'CW')))
    pub = B.band('PUBLIC')
    check('Police/Fire steps through VHF, UHF and 800 MHz', [r[3] for r in pub.ranges] ==
          ['PUBLIC SAFETY VHF', 'PUBLIC SAFETY UHF', 'PUBLIC SAFETY 800'])
    check('its display name follows the range', B.display_name(pub, 460 * M) == 'PUBLIC SAFETY UHF')

    print('Repeater offsets')
    for key, f, want in (('HAM2', 146.94 * M, -600 * k), ('HAM2', 147.06 * M, 600 * k), ('HAM2', 145.31 * M, -600 * k),
                         ('HAM2', 146.52 * M, 0), ('HAM70', 442.1 * M, 5 * M), ('HAM70', 448.0 * M, -5 * M),
                         ('HAM125', 224.5 * M, -1.6 * M), ('HAM6', 53.03 * M, -1 * M), ('HAM10', 29.62 * M, -100 * k),
                         ('FRS', 462.6 * M, 5 * M)):
        got = B.repeater_offset(B.band(key), f)
        check(f'{key} output {f / M:g} MHz', got == want, f'{got / k:+g} kHz')

    print('Channelized bands')
    cb, wx, frs, mar, murs = (B.band(x) for x in ('CB', 'WX', 'FRS', 'MARINE', 'MURS'))
    bad = [f'{b.key} {l}' for b in B.BANDS for l, f, _ in b.channels if not b.lo - 1 <= f <= b.hi + 1]
    bad += [b.key for b in B.BANDS if b.channels and len({l for l, _, _ in b.channels}) != len(b.channels)]
    check('channels inside their band, numbers unique', not bad, ', '.join(bad))
    check('channel counts: CB 40, FRS/GMRS 22, WX 7, MURS 5',
          [len(b.channels) for b in (cb, frs, wx, murs)] == [40, 22, 7, 5])
    for b, n, f in ((cb, 19, 27.185), (cb, 23, 27.255), (cb, 24, 27.235), (cb, 40, 27.405), (wx, 1, 162.550),
                    (wx, 6, 162.500), (frs, 1, 462.5625), (frs, 15, 462.550), (frs, 22, 462.725),
                    (mar, 16, 156.800), (mar, 22, 157.100), (murs, 5, 154.600)):
        got = B.channel_freq(b, n)
        check(f'{b.key} channel {n} is {f:g} MHz', got is not None and abs(got - f * M) < 1, f'{(got or 0) / M:g}')
    steps = [B.channel_at(cb, B.next_channel(cb, B.channel_freq(cb, n), +1)) for n in (22, 23, 24, 40)]
    check('CB steps in channel order: 22>23>24>25, 40>1', steps == ['23', '24', '25', '1'], ' '.join(steps))
    check('CB down from 1 goes to 40', B.channel_at(cb, B.next_channel(cb, B.channel_freq(cb, 1), -1)) == '40')
    check('off a channel, a step goes to the nearest first', B.next_channel(cb, 27.183 * M, +1) == 27.185 * M)
    check('27.183 MHz snaps to channel 19', B.channel_at(cb, B.nearest_channel(cb, 27.183 * M)) == '19')
    check('GMRS repeaters on 15-22 (+5 MHz), none on FRS 1-7',
          B.repeater_offset(frs, B.channel_freq(frs, 18)) == 5 * M and B.repeater_offset(frs, B.channel_freq(frs, 3)) == 0)
    check('top channel numbers: CB 40, marine 88', (B.top_channel(cb), B.top_channel(mar)) == (40, 88))
    tv = B.band('TV')
    check('TV: channels 2 to 36, on the FM receiver', [l for l, _, _ in tv.channels] == [str(n) for n in range(2, 37)]
          and B.MODE_RX[tv.mode] == 'FM' and B.top_channel(tv) == 36)
    for n, f in ((2, 59.75), (4, 71.75), (5, 81.75), (6, 87.75), (7, 179.75), (13, 215.75), (14, 475.75),
                 (24, 535.75), (36, 607.75)):
        got = B.channel_freq(tv, n)
        check(f'TV channel {n} sounds on {f:g} MHz', got is not None and abs(got - f * M) < 1, f'{(got or 0) / M:g}')
    steps = [B.channel_at(tv, B.next_channel(tv, B.channel_freq(tv, n), +1)) for n in (4, 6, 13, 36)]
    check('TV steps 4>5, 6>7, 13>14, 36>2 over the gaps', steps == ['5', '7', '14', '2'], ' '.join(steps))
    check('TV steps through VHF low, VHF high and UHF, named NTSC', [r[3] for r in tv.ranges] ==
          ['NTSC TV VHF LOW', 'NTSC TV VHF HIGH', 'NTSC TV UHF'])
    check('off a channel, TV tunes in 10 kHz steps', abs(B.snap(tv, 535.7537 * M) - 535.75 * M) < 1
          and B.step(tv, 535.75 * M) == 10 * k)

    print('Which band a frequency is in')
    for f, prefer, want in ((7200 * k, None, 'SW41'), (7100 * k, None, 'HAM40'), (162.55 * M, None, 'WX'),
                            (156.8 * M, None, 'MARINE'), (153.0 * M, None, 'MURS'), (90.5 * M, None, 'FM'),
                            (7200 * k, 'HAM40', 'HAM40'), (5 * M, None, 'SW60'), (300 * M, None, None),
                            (535.75 * M, None, 'TV'), (179.75 * M, None, 'TV'), (87.75 * M, None, 'FM'),
                            (87.75 * M, 'TV', 'TV'), (100 * M, 'TV', 'FM'), (146.52 * M, 'TV', 'HAM2')):
        got = B.band_for(f, prefer)
        got = got.key if got else None
        check(f'{f / M:g} MHz' + (f' (on {prefer})' if prefer else ''), got == want, f'{got} (want {want})')

    regions()
    print('\nAll passed.' if not failed else f'\n{failed} failed.')
    return 1 if failed else 0


def regions():
    """Settings > Region: every region's plan sane, and its channel tables where they count."""
    print('Regions')
    check('seven regions', B.REGION_KEYS == ('americas', 'europe', 'uk', 'asia', 'japan', 'australia', 'nz'))
    titles = {'broadcast': 'BROADCAST', 'shortwave': 'SHORTWAVE', 'amateur': 'AMATEUR', 'public': 'PUBLIC',
              'personal': 'PERSONAL'}
    for r in B.REGIONS:
        B.set_region(r.key)
        bad = [b.key for b in B.BANDS if not (0 < b.lo < b.hi and 0 < b.step < b.hi - b.lo)]
        bad += [f'{b.key} part' for b in B.BANDS for lo, hi, m in b.parts
                if m not in B.MODES or not (b.lo <= lo < hi <= b.hi)]
        bad += [f'{b.key} {l}' for b in B.BANDS for l, f, _ in b.channels if not B.in_band(b, f)]
        bad += [b.key for b in B.BANDS if b.channels and len({l for l, _, _ in b.channels}) != len(b.channels)]
        bad += [f'{b.key} offsets' for b in B.BANDS for lo, hi, _ in b.offsets if not b.lo <= lo < hi <= b.hi]
        bad += [b.key for b in B.BANDS if b.hi > 1766 * M or b.lo < 100 * k or b.group not in B.GROUPS]
        bad += [b.key for b in B.BANDS if b.mode not in B.MODES]
        bad += [k_ for k_ in B.HOME if k_ in B.BY_KEY and not B.in_band(B.BY_KEY[k_], B.HOME[k_])]
        bad += [g for g in titles if not any(b.group == g for b in B.BANDS)]
        bad += [g for g in titles if len(titles[g]) + 2 + len(B.group_info(g)) > 50]
        bad += ['keys repeat'] if len(B.BY_KEY) != len(B.BANDS) else []
        check(f'{r.name}: every band sane, homes in their bands', not bad, ', '.join(bad))
        sw = [b.key for b in B.BANDS if b.group == 'shortwave']
        check(f'{r.name}: the same shortwave bands', len(sw) == 14 and B.BY_KEY['SW31'].lo == 9400 * k)

    def at(region, key, n, mhz):
        B.set_region(region)
        got = B.channel_freq(B.band(key), n)
        check(f'{region} {key} {n} on {mhz:g} MHz', got is not None and abs(got - mhz * M) < 1,
              f'{(got or 0) / M:g}')
    for n, f in ((2, 53.75), (4, 67.75), (5, 180.75), (12, 229.75), (21, 476.75), (48, 692.75)):
        at('europe', 'TV', n, f)
    for n, f in ((21, 477.25), (36, 597.25), (48, 693.25)):
        at('uk', 'TV', n, f)
    for n, f in ((1, 95.75), (3, 107.75), (4, 175.75), (7, 193.75), (8, 197.75), (12, 221.75), (13, 475.75),
                 (52, 709.75)):
        at('japan', 'TV', n, f)
    for n, f in ((0, 51.75), (2, 69.75), (3, 91.75), (5, 107.75), (6, 180.75), (10, 215.75), (12, 229.75),
                 (28, 532.75), (51, 693.75)):
        at('australia', 'TV', n, f)
    for n, f in ((1, 50.75), (3, 67.75), (4, 180.75), (11, 229.75), (21, 476.75), (48, 692.75)):
        at('nz', 'TV', n, f)
    for region, key, n, f in (('europe', 'PMR446', 1, 446.00625), ('europe', 'PMR446', 16, 446.19375),
                              ('uk', 'CBUK', 1, 27.60125), ('uk', 'CBUK', 40, 27.99125), ('europe', 'CB', 19, 27.185),
                              ('japan', 'CB', 1, 26.968), ('japan', 'CB', 8, 27.144),
                              ('australia', 'UHFCB', 1, 476.425), ('australia', 'UHFCB', 40, 477.400),
                              ('australia', 'UHFCB', 41, 476.4375), ('australia', 'UHFCB', 80, 477.4125),
                              ('nz', 'UHFCB', 11, 476.675), ('europe', 'MARINE', 16, 156.8),
                              ('europe', 'MARINE', 1, 160.65), ('europe', 'MARINE', 60, 160.625),
                              ('europe', 'MARINE', 88, 157.425), ('japan', 'MARINE', 28, 162.0)):
        at(region, key, n, f)
    B.set_region('australia')
    ucb = B.band('UHFCB')
    check('UHF CB: no 22, 23, 61-63; repeaters 1-8, 41-48 in 750 kHz up',
          all(B.channel_freq(ucb, n) is None for n in (22, 23, 61, 62, 63))
          and B.repeater_offset(ucb, B.channel_freq(ucb, 3)) == 750 * k
          and B.repeater_offset(ucb, B.channel_freq(ucb, 45)) == 750 * k
          and B.repeater_offset(ucb, B.channel_freq(ucb, 11)) == 0)
    check("Australia: 40 m to 7.3 MHz, MW to 1701 kHz", B.band('HAM40').hi == 7300 * k and B.band('MW').hi == 1701 * k)
    check('Australia: 70 cm repeaters -7 MHz', B.repeater_offset(B.band('HAM70'), 438.5 * M) == -7 * M)
    check('New Zealand calls its UHF CB PRS', (B.set_region('nz') or B.band('UHFCB').label) == 'PRS')
    B.set_region('europe')
    check('Europe: MW 531-1602 kHz in 9 kHz, FM 87.5-108 in 100 kHz',
          (B.band('MW').lo, B.band('MW').hi, B.band('MW').step, B.band('FM').hi, B.band('FM').step)
          == (531 * k, 1602 * k, 9 * k, 108 * M, 100 * k))
    check('Europe: airband in 8.33 kHz channels', abs(B.snap(B.band('AIR'), 118.009 * M) - 118.008333 * M) < 1)
    check('Europe: 40 m 7.0-7.2, 2 m 144-146, a 4 m band', B.band('HAM40').hi == 7200 * k
          and B.band('HAM2').hi == 146 * M and 'HAM4' in B.BY_KEY)
    check('Europe: 70 cm repeaters -7.6 MHz, CB in FM', B.repeater_offset(B.band('HAM70'), 439.0 * M) == -7.6 * M
          and B.band('CB').mode == 'NFM2')
    check('Europe: no MURS, weather, police, FRS', not {'MURS', 'WX', 'PUBLIC', 'FRS'} & set(B.BY_KEY))
    check('Europe: TV 49 up is mobile phones now', B.channel_freq(B.band('TV'), 49) is None
          and B.band_for(700 * M) is None)
    B.set_region('uk')
    check("UK: 70 cm repeaters reversed (433.2 out, +1.6 MHz)", B.repeater_offset(B.band('HAM70'), 433.2 * M) == 1.6 * M)
    B.set_region('japan')
    check('Japan: FM 76-95 MHz, no 60 m, 2 m 144-146', (B.band('FM').lo, B.band('FM').hi) == (76 * M, 95 * M)
          and 'HAM60' not in B.BY_KEY and B.band('HAM2').hi == 146 * M)
    check('Japan: 90 MHz is FM; 95.75 on TV is channel 1', B.band_for(90 * M).key == 'FM'
          and B.band_for(95.75 * M, 'TV').key == 'TV' and B.channel_at(B.band('TV'), 95.75 * M) == '1')
    check('Japan: 70 cm repeaters -5 MHz, none on 2 m', B.repeater_offset(B.band('HAM70'), 439.5 * M) == -5 * M
          and not B.band('HAM2').offsets)
    check('Japan: TV ends at 52 (53 up is mobile)', B.top_channel(B.band('TV')) == 52)
    for region, fm, tv in (('americas', 75, 75), ('europe', 50, 50), ('japan', 50, 75), ('australia', 50, 50)):
        B.set_region(region)
        check(f'{region}: de-emphasis FM {fm} us, TV {tv} us',
              (B.fm_deemphasis_us('FM'), B.fm_deemphasis_us('TV')) == (fm, tv))
    B.set_region('americas')


if __name__ == '__main__':
    sys.exit(main())
