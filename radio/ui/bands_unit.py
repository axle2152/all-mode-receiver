"""
radio/ui/bands_unit.py - The Bands & Modes unit: its dot-matrix menu and soft keys, the filter and squelch keys, and
narrow FM's repeater keys (Rev, Tone).
A mixin of the window (TunerApp, radio/ui/app.py), moved from it unchanged.
"""
import time

from PIL import ImageTk

from .constants import AM_SQUELCH_HZ, AM_WIDTHS, AM_WIDTHS_9
from . import bandplan as BP
from .theme import MENU_COLS, N_SOFT
from .tables import MENU_GROUPS, MENU_LABEL, MODE_GLOSSARY, MODE_SOFT, MORE, SCA_SOFT


class BandsUnit:
    """The Bands & Modes unit: its display and soft keys, the filters and squelch, the
    repeater keys (Rev, Tone)."""

    def _am_spacing(self):
        """The AM receiver's channel spacing for the band in use (10 kHz, or 9 kHz)."""
        return BP.am_spacing(self.bandkey) if self.band == 'AM' else 10000


    def _am_widths(self):
        """The AM widths on offer: 2.5, 5, 8, 10.2 kHz; 2.5, 4.5, 7, 9 where stations are 9 kHz apart."""
        return AM_WIDTHS_9 if self._am_spacing() == 9000 else AM_WIDTHS


    def _am_width(self):
        """The chosen AM width now: am_normal_hz (kept in the 10 kHz list) at its place in this list."""
        return self._am_widths()[AM_WIDTHS.index(self.am_normal_hz)]


    def _am_width_labels(self):
        """Settings > AM width's keys show the widths of the band's spacing (checked against what
        they say: cheap, and nothing to fall out of step)."""
        for w, hz in zip(getattr(self, '_amw_keys', ()), self._am_widths()):
            text = f'{hz / 1000:g} kHz'
            if w.cget('text') != text:
                w.config(text=text)


    def _filter_text(self):
        """The filter in use, for the second text row and the Width key's message."""
        if self.band == 'AM':
            if self.am_wide:
                return 'FILTER WIDE'
            return f"FILTER {'AUTO ' if self._enh('am_auto_width') else ''}{self._am_width() / 1000:g} kHz"
        if self.band == 'FM':
            return f"FILTER {self._enh('if_mode').upper()}"
        if self.band == 'HF':
            w = self.hf_widths[self._hf_mode()]
            return f'FILTER {w / 1000:g} kHz' if w >= 1000 else f'FILTER {w} Hz'
        return ''                                      # narrow FM: the mode says it


    def _filter_choices(self):
        """(the filters the mode in use offers, narrowest first, and the one in use)."""
        if self.band == 'AM':
            return list(self._am_widths()) + ['WIDE'], 'WIDE' if self.am_wide else self._am_width()
        if self.band == 'FM':
            return ['narrow', 'auto', 'wide'] if self.enhance else ['narrow', 'wide'], self._enh('if_mode')
        if self.band == 'NFM':
            return ['NFM2', 'NFM'], self._nfm_width()
        m = self._hf_mode()
        return list(BP.FILTERS[m]), self.hf_widths[m]


    def _filter_step(self, direction, wrap=False):
        """Filter narrower (-1) or wider (+1): AM 2.5, 5, 8, 10.2 kHz (2.5, 4.5, 7, 9 at 9 kHz spacing),
        then Wide (12 kHz, or 11; a
        neighbour's whistle notched); FM narrow, auto, wide; narrow FM 2.5 or 5 kHz; SSB, CW and sync AM their
        own (BP.FILTERS). W on the keyboard steps round."""
        if not self.power_on:
            return
        choices, cur = self._filter_choices()
        i = choices.index(cur) if cur in choices else len(choices) - 1
        i = (i + direction) % len(choices) if wrap else min(max(i + direction, 0), len(choices) - 1)
        new, tb = choices[i], self.tb
        if self.band == 'AM':
            self.am_wide = new == 'WIDE'
            if not self.am_wide:
                self.am_normal_hz = AM_WIDTHS[self._am_widths().index(new)]   # kept at its place
            if tb is not None and tb.has('am_width'):
                tb.set_auto_ceiling(self._am_width())
                tb.set_wide(self.am_wide)
            if getattr(self, '_amw_var', None) is not None:
                self._amw_var.set(self.am_normal_hz)
        elif self.band == 'FM':
            if new != cur:                             # (bypassed, AUTO reads as wide: kept)
                self.if_mode = new
            if tb is not None and tb.has('fm_bandwidth'):
                tb.set_if_mode(self._enh('if_mode'))
            if getattr(self, '_if_var', None) is not None:
                self._if_var.set(self.if_mode)
        elif self.band == 'NFM':
            self.mode = new
        else:
            self.hf_widths[self._hf_mode()] = new
        self._apply_mode()
        if not self.bands_on:                          # with the unit hidden, say it on the tuner
            self._message(self._filter_text() or BP.MODE_TEXT[self.mode])
        self._refresh_keys()
        self._save_settings()


    def _squelch(self):
        """The squelch the channel tuned has: 'squelch' (narrow FM) or 'am_squelch' (AM above
        26.5 MHz but for broadcast: the air band, CB), the settings' names, or None."""
        if self.band == 'NFM':
            return 'squelch'
        if self.band == 'AM' and self.freq > AM_SQUELCH_HZ and self._plan().group not in ('broadcast', 'shortwave'):
            return 'am_squelch'
        return None


    def _squelch_now(self):
        """Its level now, 0 for off or none."""
        k = self._squelch()
        return getattr(self, k + '_level') if k and getattr(self, k + '_on') else 0


    def _squelch_step(self, direction):
        """Squelch - / +: off, then levels 1 to 9 (Settings > Reception too), narrow FM's or AM's."""
        if not self.power_on:
            return
        k = self._squelch()
        if k is None:
            self._message('SQUELCH: NFM, AIR BAND, CB')
            return
        level = min(max(self._squelch_now() + direction, 0), 9)
        setattr(self, k + '_on', level > 0)
        if level:
            setattr(self, k + '_level', level)
        var = getattr(self, {'squelch': '_sql_var', 'am_squelch': '_amsql_var'}[k], None)
        if var is not None:
            var.set(getattr(self, k + '_level'))
        if not self.bands_on:
            self._message(f'SQUELCH {level}' if level else 'SQUELCH OFF')
        self._apply_mode()
        self._save_settings()

    # ---- the Bands & Modes display
    def _page_of(self, group):
        """The page of a long group (shortwave, amateur) the band in use is on."""
        keys = [b.key for b in BP.BANDS if b.group == group]
        if len(keys) <= N_SOFT or self.bandkey not in keys:
            return 0
        return keys.index(self.bandkey) // (N_SOFT - 1)


    def _menu_items(self):
        """What the soft keys do now: [(label, action, the band or mode it picks)] for the group
        shown; a long group's pages end in MORE."""
        g = self.menu_group
        if g == 'mode':
            return [(lab, (lambda m=m: self._set_mode(m)), m) for m, lab in MODE_SOFT]
        items = [(MENU_LABEL.get(b.key, b.label), (lambda key=b.key: self._band_key(key)), b.key)
                 for b in BP.BANDS if b.group == g]
        if len(items) <= N_SOFT:
            return items + self._sca_items(N_SOFT - len(items))
        per = N_SOFT - 1
        pages = [items[i:i + per] for i in range(0, len(items), per)]
        self.menu_page %= len(pages)
        return pages[self.menu_page] + [(MORE, self._menu_more, None)]


    def _sca(self):
        """(the subcarrier playing, or None; those there) on broadcast FM; (None, ()) elsewhere."""
        tb = self.tb
        if tb is None or self.band != 'FM' or not tb.has('sca'):
            return None, ()
        return tb.sca, tb.sca_heard()


    def _sca_items(self, room):
        """The last soft keys, on a station with a subcarrier program: MAIN, and each one there."""
        playing, heard = self._sca()
        if self.menu_group != BP.band(self.bandkey).group or not (heard or playing):
            return []
        keys = [(lab, (lambda c=c: self._sca_play(c)), f'sca{c}') if c in (None, playing) or c in heard
                else ('', lambda: None, None) for c, lab in SCA_SOFT]
        return [('', lambda: None, None)] * (room - len(keys)) + keys


    def _sca_play(self, channel):
        """Play a subcarrier's program (67, 92), or the station's own again (None)."""
        tb = self.tb
        if not self.power_on or tb is None or not tb.has('sca'):
            return
        tb.set_sca(channel)
        self._message(f'SCA {channel} kHz' if channel else 'MAIN PROGRAM')
        self._refresh_keys()


    def _sca_key(self):
        """C on the keyboard: the next of the station's programs, main, 67, 92, of those there."""
        playing, heard = self._sca()
        if self.band != 'FM':
            self._message('SCA: BROADCAST FM ONLY')
            return
        ring = [None] + [c for c, _ in SCA_SOFT if c and (c in heard or c == playing)]
        if len(ring) == 1:
            self._message('NO SCA HERE')
            return
        self._sca_play(ring[(ring.index(playing) + 1) % len(ring)])


    def _menu_more(self):
        self.menu_page += 1


    def _soft(self, i):
        """A key under the display: what the display shows above it."""
        if not self.power_on:
            return
        items = self._menu_items()
        if i < len(items):
            items[i][1]()
        self._refresh_keys()
        self._refresh_menu()


    def _menu_group_key(self, group):
        """A group key: its bands (or the modes) on the soft keys; pressed again, a long group's
        next page."""
        if not self.power_on:
            return
        if self.menu_group == group:
            self.menu_page += 1
        else:
            self.menu_group, self.menu_page = group, self._page_of(group)
        self._menu_band = self.bandkey                 # chosen now: the band's own group can wait
        self._refresh_keys()
        self._refresh_menu()
        self._save_settings()


    @staticmethod
    def _fit_row(parts, n=MENU_COLS):
        """Parts on one display row: three spaces between them, two or one if it's tight. Parts that
        still don't fit are left off from the end, whole (a cut number reads as another number);
        only the first is ever cut."""
        parts = [p for p in parts if p]
        while len(parts) > 1:
            for sep in ('   ', '  ', ' '):
                text = sep.join(parts)
                if len(text) <= n:
                    return text
            parts.pop()
        return parts[0][:n] if parts else ''


    @staticmethod
    def _in_khz(b):
        """Long, medium and shortwave broadcast read in kHz; amateur and the rest in MHz."""
        return b.hi < 1.8e6 or b.group == 'shortwave'


    def _range_text(self, b):
        lo, hi, _, _ = BP.range_for(b, self._out_freq())
        if self._in_khz(b):
            return f'{lo / 1e3:g}-{hi / 1e3:g} kHz'
        p = next((p for p in (3, 4, 5) if all(abs(f / 1e6 - round(f / 1e6, p)) < 1e-9 for f in (lo, hi))), 5)
        return f'{lo / 1e6:.{p}f}-{hi / 1e6:.{p}f} MHz'          # PMR446's 446.00625 needs five


    def _menu_info(self):
        """The second row: about the band in use (its range and modes, or a repeater's input and
        tone), or the group shown, or the modes."""
        g, b, out = self.menu_group, self._plan(), self._out_freq()
        title = dict(MENU_GROUPS)[g].upper()
        if g == 'mode':                 # the mode in use first: the glossary alone read as a status
            return self._fit_row([f'NOW {BP.MODE_TEXT[self.mode]}', *MODE_GLOSSARY])
        off = self._offset_here() if self.band == 'NFM' else 0
        if off:
            tone = self._known_tone()
            return self._fit_row([f'REPEATER  {out / 1e6:.3f} out, {(out + off) / 1e6:.3f} in',
                                  f'TONE {tone:.1f} HEARD' if tone else ''])
        if g != b.group:
            return self._fit_row([title, BP.group_info(g)])
        if b.channels:
            what = [f'{len(b.channels)} CHANNELS', BP.MODE_TEXT.get(b.mode, '')]
            home = self.home_channels.get(b.key)
            if home is not None:
                what.append(f'HOME CH {BP.channel_at(b, home)}')
            return self._fit_row([title, self._range_text(b)] + what)
        fmt = (lambda f: f'{f / 1e3:g}') if self._in_khz(b) else (lambda f: f'{f / 1e6:.3f}')
        modes = ([BP.MODE_TEXT[b.mode]] if b.mode else []) + [f'{BP.MODE_TEXT[m]} {fmt(lo)}-{fmt(hi)}'
                                                             for lo, hi, m in b.parts]
        head = [title, self._range_text(b)]
        for k in range(len(modes), 0, -1):              # as many of the modes as fit, whole
            tail = '; '.join(modes[:k])
            row = self._fit_row(head + [tail])
            if row.endswith(tail):
                return row
        return self._fit_row(head)


    def _menu_filter_row(self):
        """The third row: the filters on offer, the one in use in brackets; narrow FM's squelch."""
        choices, cur = self._filter_choices()
        if self.band == 'AM':
            lab, unit = (lambda c: 'WIDE' if c == 'WIDE' else f'{c / 1000:g}'), ''
        elif self.band == 'FM':
            lab, unit = (lambda c: c.upper()), ''
        elif self.band == 'NFM':
            lab, unit = (lambda c: '2.5' if c == 'NFM2' else '5'), ' kHz'
        elif max(choices) >= 1000 and min(choices) >= 1000:
            lab, unit = (lambda c: f'{c / 1000:.1f}'), ' kHz'
        else:
            lab, unit = (lambda c: f'{c}'), ' Hz'
        item = lambda c: f'[{lab(c)}]' if c == cur else f' {lab(c)} '
        if self.band == 'AM':                          # the widths in kHz, then Wide
            text = 'FILTER ' + ''.join(item(c) for c in choices[:-1]) + ' kHz ' + item('WIDE') \
                + ('  AUTO' if self._enh('am_auto_width') else '')
        else:
            text = 'FILTER ' + ''.join(item(c) for c in choices) + unit
        if self._squelch() == 'am_squelch':             # (short: the widths fill the row)
            level = self._squelch_now()
            sql = f' SQL {level}' if level else ' SQL OFF'
            text = text[:MENU_COLS - len(sql)].ljust(MENU_COLS - len(sql)) + sql
        if self.band == 'NFM':
            level = self._squelch_now()
            sql = f"SQUELCH {'#' * level}{'-' * (9 - level)} {level}" if level else 'SQUELCH OFF'
            text = text.ljust(MENU_COLS - len(sql)) + sql
        if self.band == 'FM':
            playing, heard = self._sca()
            if playing or heard:
                sca = f'PLAYING SCA {playing}' if playing else 'SCA HERE: ' + ' '.join(str(c) for c in heard)
                text = text.ljust(MENU_COLS - len(sca)) + sca
        return text[:MENU_COLS]


    def _menu_state(self):
        """The Bands & Modes display: where you are, about it, the filter, the soft keys' labels."""
        if not self.power_on:
            return None
        if time.monotonic() < self._lamp_until:
            return {'all': True}
        if self.bandkey != self._menu_band:           # the band changed: its group comes up
            self._menu_band = self.bandkey
            if self.menu_group != 'mode':
                self.menu_group = BP.band(self.bandkey).group
                self.menu_page = self._page_of(self.menu_group)
        b, out = self._plan(), self._out_freq()
        name = BP.display_name(b, out) if BP.in_band(b, out) else 'OUT OF BAND'
        step = self._mode_step()
        step = (f'STEP {step} Hz' if step < 1000 else f'STEP {step // 1000} kHz') if step else ''
        status = self._fit_row([name, self._mode_detail(), step])
        here = self.mode if self.menu_group == 'mode' else self.bandkey
        w = MENU_COLS // N_SOFT                         # the cells over each key
        labels, cursor, sca = '', None, self._sca()[0]
        for lab, _, ident in self._menu_items():
            cell = lab[:w - 1].center(w)
            if ident is not None and ident == (f'sca{sca}' if sca else here):    # underlined: the band,
                # the mode or the subcarrier in use
                cursor = (len(labels) + len(cell) - len(cell.lstrip()), len(lab[:w - 1]))
            labels += cell
        return {'rows': [status, self._menu_info(), self._menu_filter_row(), labels], 'cursor': cursor}


    def _refresh_menu(self, force=False):
        st = self._menu_state()
        key = self._state_key(st)
        if not force and key == self._menu_shown:
            return
        self._menu_shown = key
        self._menu_img = ImageTk.PhotoImage(self.menu.render(st))
        self.bcanvas.itemconfig(self.menu_item, image=self._menu_img)

    # ---- narrow FM: squelch, repeaters, tones
    def _out_freq(self):
        """The channel tuned: with Rev on, the repeater's output (the input is what's heard)."""
        return self.rev_from if self.rev_from is not None else self.freq


    def _nfm_follow(self):
        """After a retune: Rev, tone squelch and a recalled preset's details belong to the channel
        they were set on."""
        if self.rev_from is not None and self.freq != self._rev_input:
            self.rev_from = None
        here = self._out_freq()
        if self.tsq_hz is not None and here != self._tsq_freq:
            self.tsq_hz = None
        if self._here is not None and here != self._here['freq']:
            self._here = None


    def _offset_here(self):
        """The repeater offset for the channel: a recalled preset's, else the band plan's (0 on a
        simplex channel)."""
        out = self._out_freq()
        if self._here is not None and self._here.get('offset') is not None:
            return self._here['offset']
        b = self._plan()
        return BP.repeater_offset(b, out) if BP.in_band(b, out) else 0.0


    @staticmethod
    def _offset_text(off):
        return f'{off / 1e3:+g} kHz' if abs(off) < 1e6 else f'{off / 1e6:+g} MHz'


    def _known_tone(self):
        """The CTCSS tone for the channel: heard now, heard there earlier, or a preset's."""
        tb, out = self.tb, self._out_freq()
        if tb is not None and tb.has('ctcss') and tb.ctcss_hz:
            return tb.ctcss_hz
        if self._heard is not None and self._heard[0] == out:
            return self._heard[1]
        if self._here is not None and self._here.get('tone'):
            return self._here['tone']
        return None


    def _rev_key(self):
        """Rev: listen on the repeater's input (its output plus the offset), and back."""
        if not self.power_on or self._iq_locked():
            return
        self._seek_cancel()
        self._entry_cancel()
        self._memory_until = 0.0
        if self.rev_from is not None:
            out, self.rev_from = self.rev_from, None
            self._tune_to(out, snap=False)
        elif self.band != 'NFM':
            self._message('REV: NARROW FM ONLY')
            return
        else:
            off = self._offset_here()
            if not off:
                self._message('SIMPLEX: NO OFFSET')
                return
            out = self.freq
            self.rev_from, self._rev_input = out, float(round(out + off))
            self._tune_to(out + off, snap=False)
        self._refresh_keys()
        self._save_settings()


    def _tone_key(self):
        """Tone: tone squelch on the CTCSS tone heard (or stored with the preset), or off."""
        if not self.power_on:
            return
        if self.tsq_hz is not None:
            self.tsq_hz = None
            self._message('TONE SQUELCH OFF')
        elif self.band != 'NFM':
            self._message('TONE: NARROW FM ONLY')
            return
        else:
            tone = self._known_tone()
            if tone is None:
                self._message('NO TONE HEARD YET')
                return
            self.tsq_hz, self._tsq_freq = tone, self._out_freq()
            self._message(f'TONE SQUELCH {tone:.1f}')
        self._apply_mode()
        self._refresh_keys()
