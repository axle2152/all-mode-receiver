# Roadmap

Where this radio is going, in phases. Each phase leaves the radio working; the order can change.
Tick items off and add notes here as the work lands.

The goal: a software radio that does everything you'd want or wish a radio would do. It should
sound as good as the signal allows, clean up what it can, play at a correct, consistent level,
and have meters and visuals for casual listeners, broadcast people, and hams and shortwave
listeners alike.

**Next up:** Phase 6C is done but for the bench (the HackRF works; the Airspy HF+ once there's
one). Phase 6D, a radio anyone can use, has begun: colour themes, high contrast, colour-blind
themes and the glow fix are in (December 2026). Next there: larger text in the Settings and
Advanced windows, then the radio speaking, then voice commands and captions. Then, in whatever
order the owner picks: the rest of Phases 6 and 6B: noise reduction for
SSB and CW, DCS for narrowband FM, and cancelling AM's neighbours either side. Phases 0 to 5 are
done (regions and tuning steps in December 2026; the split layout for small screens is the one
left), and Phase 6's HF and narrowband FM receivers and blankers.

## Phase 0: Linux and the README (done)

- [x] Runs on Ubuntu 22.04 and newer as well as Windows: executable scripts, Linux fonts,
  Pillow 9.0, no false "Dongle lost"
- [x] `rx_check.py` for diagnosing a receiver without the window
- [x] README describes the radio, its features and what it needs
- [x] AM filter: widths of 2.5, 5, 8 and 10.2 kHz, an AUTO switch (narrow by itself, or stay
  put), the Wide key at 12 kHz, and the 10 kHz whistle notch whenever the filter is open past
  9.5 kHz
- [x] AM receiver takes 960 ksps from the dongle instead of 2.4 Msps: at 2.4 Msps the RTL-SDR
  silently dropped samples on the bench, and about 1 Msps cured it
- [x] AM C/N reads true (it read 4.5 dB high); every threshold tuned against it moved by the
  same amount, so the radio behaves as before

## Phase 1: Safety net

Tests that show a change hasn't altered what the radio does. What's there works well; these
are so the split in Phase 2 can be shown to leave it that way.

- [x] Tests that need neither GNU Radio nor a dongle (`tests/`): the dongle watchdog, the
  loudness meter against ITU BS.1770 and EBU Tech 3341/3342, the AM filter settings, and the
  whole window on AM and FM
- [x] `tests/test_gnuradio.py` runs the real receivers in GNU Radio with a pretend dongle (a test
  station on the tuned frequency) and checks rates, updates and measurements
- [x] In place of recordings (the owner has none usable): `tests/trace_receivers.py` records
  every block, setting, connection and call each receiver makes through a scripted session,
  so old and new code can be compared exactly; screenshots of the window, compared pixel for
  pixel, cover the window
- [x] Play an IQ recording through a receiver in place of the dongle (December 2026):
  `radio/recorder.py`'s PlaybackSource, through each receiver's `_make_source` (the one place
  the dongle is opened, as the tests stand in theirs). The Play key on the Monitor unit; in real
  time, over and over; tuning anywhere inside the recording works as on the air (the station
  shifted where tuning to it puts it), with OUTSIDE THE RECORDING past its edges. Takes .cs8
  (made here, with a .json saying where it was tuned) and rtl_sdr's .cu8; a file at another
  rate (rtl_sdr's 2.048 Msps) is resampled to the receiver's; one without a .json asks its rate
  and centre once and keeps the answers. `tests/test_recorder.py` records the pretend repeater
  and plays it back: squelch, CTCSS, the tone's level and the C/N as they were live.
- [ ] Reference results from recordings, once the bench has some (C/N, filter width, stereo,
  RDS text, loudness, peaks): now that the radio records IQ itself, any listening session can
  make one
- [x] Recording (December 2026): Rec and Stop on the Monitor unit (since moved to the tuner,
  under Power), R on the keyboard, REC and
  PLAY lit under the tuner's digits. Settings > Recorder: AUDIO (what you hear, MP3 with the
  optional lameenc package or WAV; it carries on across a change of band), IQ (what the dongle
  sends: 1.9 MB a second, 4.8 on FM; tuning is held while it records) or BOTH, and the folder
  (recordings/ beside the program). Recording stops before the disk is down to 1 GB plus 30 s
  of the recording, or on a write error; files carry on in a new part before 4 GB (FAT32 and
  WAV's limit). The recorders join the flowgraph only while recording (as gqrx does): nothing
  added to the receivers' traces, no CPU when idle, and the sound pauses about 60 ms as one
  joins or leaves (GNU Radio pauses the flowgraph to rewire it).
  On the owner's bench it works. Fixed after the first try: the Play key stayed down (its file
  dialog took the mouse before the key heard the button come up: it now opens as the key comes
  up); a quick double click on Rec started and at once stopped (a second press within a second
  is now the same press; Stop always stops); and playback took twice the CPU on FM (the throttle
  handed the receiver a steady trickle, so its Python blocks were called many times as often:
  the recording is now handed over in the RTL's own 136 ms lumps, and costs what the dongle
  does).

## Phase 2: Split into parts (no change in behaviour)

The code grew around exactly two bands. Before adding more, split it so new bands and modes
plug in instead of adding another branch everywhere.

- [x] The `radio/` package beside the program:
  - `receiver.py`, the base every receiver shares: dongle and sound-card openers, the
    lost-dongle watchdog, tone controls and headroom
  - `am.py`; `fm/` with the receiver, its RDS decoder and its own blocks
  - `meters.py`
- [x] The window split into 14 modules under `radio/ui/`: the app, the Settings and Advanced
  windows, monitor and loudness logic, the displays, widgets, artwork, fonts, theme,
  constants
- [x] Each receiver states its band and what it can do (`FEATURES`), and the window calls only
  what a receiver has. The probing and the do-nothing stand-ins are gone; the AM blanker
  controls are hidden until the blankers exist (Phase 6).
- [x] The add-on interface: `radio/addons.py`, `docs/ADDONS.md`, `tests/test_addons.py`
- [x] `quartz_tuner_ui.py` stays the program you run, and existing settings files keep working

Checked: the receivers' traces were identical before and after the move (10,268 events), and
the window's screenshots pixel-identical, with and without Nimbus Sans. Found on the way and
fixed: Settings' Static cut checkbox couldn't turn static cut off (its variable was reused by
the blanker row), and clicking Noise reduction switched static cut on.

## Smaller items, any time

- [x] The tuner's text rows rearranged (December 2026, the owner's layout): the station's call
  letters, programme type and name on the top row, RadioText across the whole second row (31
  characters before it scrolls, 17 before); the band, a preset's name, C-QUAM STEREO and
  messages centred on the top row. Rec, Play and Stop moved to the tuner under Power, in the
  place of the nameplate (Settings > Panel > Window title still names the window).
- [x] Panel finishes (December 2026, the owner's idea): Settings > Panel > Finish. Brushed silver
  as before (the default, pixel for pixel), dark gunmetal, champagne (the warm brushed gold of a
  lot of 70s and 80s hi-fi), and walnut woodgrain like an early-80s video recorder's simulated
  wood, drawn by the program (rings wandering along the panel, arches, pores). The printing,
  key wells and their lips take colours that read on each.
- [x] AM on an empty frequency (December 2026): the volume ran away until it clipped. Two causes.
  The envelope over a "carrier" that is only the noise's average plays the noise as loud as 50%
  modulation; and AUTO took the noise's swings for fading and put it through the synchronous
  path, whose level, the narrow-filtered "carrier", is a sliver of the noise: some 30 dB more.
  Now the audio comes down 15 dB at 3 dB C/N or under (an empty frequency reads about -10 dB),
  less up to 12 dB, none above (QUIET_* in radio/am.py); AUTO goes synchronous only with a
  carrier (the C/N held over its recent best at 10 dB or more); and the synchronous level never
  falls under half the envelope's average (radio/sync.py), which only bites with next to no
  carrier. tests/test_gnuradio.py, real GNU Radio: a station at 40 dB C/N at full level; the
  same noise with no station, 13.3 dB under it (it was 31.7 dB over); AUTO stays on the envelope
  there; SYNC chosen, the noise held. test_am_sync.py: the mush zone scores as before.

- [x] AM neighbours found by their carriers, and a narrow notch at each one's whistle (December
  2026). On the owner's 10.2 kHz signal bright music (brass, bells) pulled the filter in: the
  neighbour reading was the loudest spectrum bin within 300 Hz of 10 kHz, and the station's own
  treble put it within 2.5 dB of the -35 dB that narrows the filter to 7 kHz. And the whistle
  notch was a fixed 10 kHz notch, 150 Hz wide, in whenever the filter was open past 9.5 kHz,
  neighbour or not, which took a whistle 12 Hz off frequency only about 16 dB down. Now a
  neighbour is its carrier: a line within 60 Hz of 10 kHz standing 10 dB over the spectrum
  60 to 400 Hz around it, seen in half the snapshots of 2 s (until under a fifth). Each one's
  whistle is notched at its measured pitch (about 60 Hz wide, the same CPU as before), only
  while there is one and the filter passes it; the Neighbours meter in Advanced says 'none'
  without. Simulated on the owner's program at 51 dB C/N: no neighbour ever seen; a carrier 17 Hz
  off at -30 dB always, to 0.2 Hz. tests/test_am_width.py (stand-in: bright treble isn't a
  neighbour, a line for 0.4 s isn't yet, for 2 s is, at its pitch and level; the notch's shape;
  two neighbours, two notches; none when the filter is narrow or the neighbour goes) and
  tests/test_gnuradio.py (real GNU Radio: a 10.2 kHz station alone, no neighbour and no notch;
  a carrier at +10012 Hz, -40 dB, found at 10012.2 Hz and -41.1 dB, its whistle 49 dB down).
  Again in December 2026, from the owner's recordings of a C-QUAM station on 1650 kHz (filter
  on AUTO at 10.2 kHz, narrowed to 6-7 kHz again and again). The C/N held at 36 dB, so it wasn't
  the C/N table; the neighbour reading was. Notes in the station's own program near 10 kHz,
  held a second or two, stood 10 dB over the spectrum around them, and different notes a few Hz
  apart added up to half the snapshots of 2 s: a neighbour at -30 to -37 dB, on both sides at
  once, holding the filter at 7 kHz 65% of the time (bells and brass). Every such line had its
  twin on the other side of our carrier (the other sideband of the same note), the gap between
  them steady to a tenth of a dB as the note died away. A first fix judged the twins by their
  levels' correlation over 2 s; a second recording (Wonderful Christmastime: a synth whose notes
  sit a few Hz apart, glide, and each have their own gap to their twin, C-QUAM making the
  sidebands uneven) still narrowed it 6 to 34% of the time, whether judged step by step or note
  by note. What tells them apart for sure is time: a carrier stays for hours at one pitch, a note
  for a second or three. Simulated on the three recordings' sightings: seen at one pitch (within
  4 Hz) in 60% of the snapshots of 6 s, never a neighbour, where half of 2 s was one up to 49%
  of the time. So now:
  - a neighbour (what narrows the filter): seen at one pitch, within 4 Hz (a real carrier 40 dB
    down read within 1.6 to 1.9 Hz, std), in 60% of the snapshots of 6 s, so 3.6 s at least
    (it was half of 2 s); it goes when that falls under a fifth
  - its whistle notched sooner: at one pitch in half the snapshots of 2 s, as before (a 60 Hz
    notch on a note of the station's own for a moment does no harm)
  - and not the station's own sideband: over each run of sightings at one pitch, the line
    moving 2 dB or more with the gap to its mirror image about our carrier holding within 0.5 dB
    is the station's own, the gap wandering or no twin a carrier, a steady pair nothing; more
    runs saying own than not, and it's no neighbour. Two real neighbours on their exact
    frequencies are each other's mirror image too, but steady, or fading each on its own: still
    found
  On all three recordings: no neighbour, the filter at 10.2 kHz from the moment it has opened
  after tuning (about 3 s). tests/test_am_width.py: the held note, notes one after another, two
  mirrored real neighbours steady and fading, the whistle notched at 2 s and the neighbour found
  at 4; tests/test_gnuradio.py's carriers 10 and 9 kHz away still found and notched. Its cost: a
  real neighbour now narrows the filter about 2.5 s later than it did.

- [ ] The Settings window: it has grown busy. Group and streamline it so the everyday settings
  are easy to find and the rarely touched ones are out of the way (owner, December 2026).

- [x] The dot matrix at Size 100% (owner, December 2026): dark lines run through the characters
  of the tuner's text rows and the Bands & Modes display, and the text looks rough. Wanted:
  every element whole-pixel at 100%, as if drawn for it. Why it happens:
  - The dots are 2.45 px apart at 100% (1.9 px dots, 0.55 px gaps). No screen can draw that
    sharply: each gap lands somewhere different on the pixels, so most dots run together and
    the odd gap that fills a whole pixel column or row shows as a dark line. FIT on a 1080p
    screen (117%, 2.86 px apart) does the same.
  - Pillow fills a rectangle out to its far corner, so every dot comes out one supersample
    wider and taller than meant (2 to 2.5 px at 100%), which swallows most of the gaps.
  - The tube's grid mesh and one of its two filament wires cross the dots: the wire at 72% of
    the tuner's height runs through its first text row, the one at 34% of the Bands & Modes
    display through its second row.

  The dots can only be sharp 2 or 3 px apart at 100%. Mock-ups sent to the owner, at 100%:
  - A. The same size, each dot drawn to its exact area, the mesh and wire evened out over a dot:
    no hard dark lines, but still soft.
  - B. 3 px apart (2 px dots, 1 px gaps), every size after that snapped down to whole pixels:
    sharp, but the dot text is 22% bigger, so both displays need a new layout (fewer characters
    a line, or wider displays: the Bands & Modes display's 60 columns would take 1080 px of its
    914, the tuner's second row 702 of 594).
  - C. 2 px apart (1 px dots): sharp, but small and dim.

  The signal bars (7.5 px wide, 10.5 apart) and the monitor's bar segments (9.1 px wide, 11.5
  apart) land between pixels too, so their edges differ from bar to bar; snap them to whole
  pixels along with whichever is chosen.

  Done as B, the owner's choice (December 2026), keeping today's panels:
  - The dots: 2 px, 3 px apart at 100% (radio/ui/vfd.py dot_grid); at any other size the
    largest whole number of pixels that fits (117% and 125%: still 3 px; 150%: 4; 200%: 6, 4 px
    dots; 4K's 234%: 7, 5 px dots; 75%: 2, 1 px dots). Each character sits on whole pixels where
    the layout puts it, so at sizes between those the spaces between characters grow, not the
    dots, and the soft-key labels stay over their keys. Rectangles now cover exactly the pixels
    meant. A dot sees the mesh and wires evened out (it's too small to show them); the mesh
    itself is whole pixels apart now (3 px at 100%), an even crosshatch on the segments.
  - The tuner: two rows of 31 characters (were 39); call letters 4, station name 8, RadioText
    17 (was 23, so more of it scrolls). The station row is one run of cells now, without the
    gaps between fields, so a message too long for RadioText's field (OUT OF BAND: OVERRIDE
    OFF, TONE SQUELCH 100.0) has the whole row when no station name is shown: those were cut
    at 23 characters before.
  - Bands & Modes: 4 rows of 50 characters (were 60), five over each soft key; the window 6 px
    taller, the keys 82 px wide and 90 apart, under their labels. Labels of four characters at
    most, so neighbours keep a space: MAR (Marine), POL (Police/Fire), SAMU, SAML, NFMN, MORE.
    The band or mode in use is underlined with an eighth row of dots (a VFD's cursor row), not
    bracketed: brackets took two of the five cells. Rows too long for 50 characters leave off
    whole parts from the end instead of being cut (an amateur band's modes: as many as fit; on
    the tuner's second row a cut 'CH 16' read 'CH 1').
  - Whole pixels at 100% elsewhere: the signal bars 8 px wide, 11 apart (were 7.5 and 10.5); the
    monitor's segments 9 px wide, 11 apart (the bars 16 px shorter); the decimal points; the
    tuner's four band keys 60 px wide, 66 apart (were 58.5 and 66.5).

  Checked: test_window.py (AM, FM and both add-on runs; with only Ubuntu's DejaVu fonts too);
  the displays drawn with Pillow 9.0.1 and numpy 1.21 on Python 3.10, the dots identical to
  Pillow 10's; screenshots of both windows on AM and FM at 100%, old against new: outside the
  displays, the Bands & Modes unit and the band keys, pixel for pixel the same; and looked at
  75%, 100%, 117%, 150%, 200% and 234%.

- [x] The Monitor's PEAK MOD on AM came and went on a strong, clean station, and when it
  showed, read 75 to 80% on program whose troughs reached -64% (bench, November 2026: a GNU
  Radio and HackRF test transmitter at 52 dB C/N, Stereo Tool program). Two causes, found by
  playing the bench's recordings through the AM receiver with the dongle's own timing:
  - The dongle delivers in 136 ms transfers against the window's 50 ms ticks, and a tick with
    no new samples (4 in 10 in a real flowgraph) cleared the 10 s of peaks PEAK MOD counts, so
    it rarely got through its first 2 s. It now holds through those, as the audio meters did.
  - It read the envelope behind the listening filter. Below the full 10.2 kHz, the filter
    strips the top of a processed station's limited troughs and they overshoot: -64% read 72
    to 79% through any width from 9 kHz down to 4 kHz, and -95% read 100%. PEAK MOD now has
    its own 10.2 kHz path, and shows NOISY while a carrier 10 kHz away is within 35 dB of the
    station (its whistle would ripple the full-width envelope).

  Now the bench program at -94.8% reads 94.6 to 94.9% at any filter width from the start, and
  the off-air recording 63.9 to 64.1% (its troughs: -64.0%). Still open: sync AM on HF reads
  behind its Width filter, so open the filter as wide as the station for a true reading.
- [x] Crosby FM-FM compatible stereo (1958) as an optional add-on (`addons/crosby`). FM now
  takes add-ons too: they hear the composite, and one can bring a stereo system of its own,
  which plays only on a station with no 19 kHz pilot, and only when the add-on finds its
  subcarrier. Crosby's is a 50 kHz FM subcarrier: enough injection, a constant envelope, and
  centred on 50 kHz (so a 67 kHz SCA on a mono station isn't taken for it). L+R comes up 6 dB to
  make up for its 50% injection; the echo canceller stays out while it plays, but for a real echo.
  Checked in GNU Radio with simulated stations through the real FM receiver: separation 64 dB
  at 1 kHz and 54 dB at 10 kHz (52 and 39 dB with both channels at 90%), the same loudness in
  stereo and mono, ordinary stereo and SCA stations untouched. Without the add-on, the FM receiver's
  trace and the window's screenshots are identical to before. Found on the way:
  `crosby_tx.grc` sends L-R half a sample early (fix in the add-on's README).
- [x] BTSC stereo (analog TV sound, channel 6 at 87.75 MHz and elsewhere) as an optional add-on
  (`addons/btsc`). Pilot at 15.734 kHz, L-R on 2fH with dbx-TV expansion written from FCC
  OET-60, as the reference transmitter in gr-flowgraphs/ntsc-btsc-tx compresses it; L+R raised
  9.5 dB; the pilot is the level reference. The FM receiver now takes several stereo add-ons at
  once (Crosby and BTSC), each with its own reports; BTSC's pilot vetoes the 19 kHz detector,
  which its L-R can fool; noise reduction stands down while an add-on's stereo fills the
  stretches it measures the noise in (BTSC's does, Crosby's doesn't). Checked in GNU Radio
  through the real FM receiver: separation 57 dB (loud) and 62 dB (quiet, -30 dB) at 60 dB C/N,
  41 and 38 dB at 30 dB C/N, 44 dB at 10 kHz; as loud as FM broadcast; a station at 80%
  deviation still balanced; TV mono and FM stereo not taken for BTSC. Found on the way: the
  expander's detectors must not hear the pilot (band-limited like the compressor's), its noise
  must be allowed for (measured on the carrier's other phase), and the pilot PLL must not see
  the pilot's mirror (a complex band-pass): each cost 10 to 30 dB of separation.
- [x] BTSC on the bench: the NTSC transmitter, a dongle receiving it (channel 24, 535.75 MHz, since
  channel 6 is in use locally).
  First try (channel 24, 535.75 MHz with the band limits overridden, on the Ubuntu 22.04
  laptop): no BTSC, and now and then a segfault on start. Both found and fixed. GNU Radio
  3.10.1 offers no `get_frequency()` on its PLL block in Python, so the add-on never saw its
  PLL as locked (it now measures the PLL's frequency from its output, on every version). The
  segfault: the window's timer asked the new receiver for its audio lag while the backend
  thread was still inside `start()`, and reading GNU Radio's sample counters then crashes it
  (15 times in 15 on 3.10.1 and on 3.10.9 when forced); they're read only after `start()`
  now, and `test_gnuradio.py` forces the race. The reference transmitter's own output (15
  Msps, 8-bit, as sent to the HackRF) plays BTSC through the receiver at 535.75 MHz, up to
  25 kHz off-centre. Second try, after those fixes: BTSC STEREO, and it plays well. The
  off-centre clipping (an off-centre carrier puts a steady offset on L+R that BTSC's 9.5 dB
  raises into the final clipper: 2 dB lost at 25 kHz off, silence at 50) is on the back burner:
  nothing audible on the bench.
- [x] Crosby on the bench: the HackRF sending the fixed `crosby_tx.grc`, a dongle receiving.
  First try: no Crosby. `addons/crosby/crosby_check.py` found the add-on working (CROSBY STEREO
  from the first second, subcarrier steady at 50.0 kHz) but not installed: Ubuntu 22.04's pip had
  installed it as "UNKNOWN" (now described in `setup.py`, which every pip reads). It also showed
  the station at about half its deviation (subcarrier 26%, peaks 40 kHz); L+R is now balanced to
  the measured subcarrier, which still helps on any station off its deviation. The half deviation
  was the transmitter: the HackRF sink had been set to 2 Msps (the Soapy HackRF sink runs only
  whole-MHz rates, 2 to 20 Msps; 2.4 and 3.84 don't work) while the flowgraph's `rf_rate` was
  still 3.84 Msps, so its FM was worked out for 3.84 and sent at 2: 52% of the deviation, which
  fits the 40 kHz and 26% measured. With `rf_rate` matching, everything came out where it should.
  The bench separation, and the signal quality a dongle shows on a Crosby station (the
  simulation tops out at 23 to 24 dB), are still to be written down.
- [x] A gentle start on AM. It started loud and at its widest IF, a jump scare: the audio level
  is the envelope divided by a carrier estimate that started from zero (the first 100 ms played
  56 dB over the station's level in GNU Radio), and the IF opened to the chosen width at once.
  Now the estimate runs fast (10 ms) until it has the station's level, then at its usual pace
  (250 ms); the sound fades in over a second at start; and AUTO starts at 2.5 kHz and opens as
  the C/N allows (to 8 kHz in about two seconds on a clean station). The fast estimate also
  runs after each retune: tuning to a station 20 dB stronger played +16.5 dB for 0.7 s, now one
  50 ms tick at +8 dB. `tests/test_gnuradio.py` checks the start. Still to hear on the bench:
  retunes on a real dongle, whose buffers delay the new station.
- [x] AM stereo pilots: an add-on can't lock them out, and data can't pass for one. An add-on
  that reported a station as mono held stereo off, and on the bench a false report on a real
  C-QUAM station cost it its stereo. Now a pilot the receiver hears always wins, and the pilot
  test is stricter: the strongest line within 2.5 Hz of 25 Hz (15 Hz for Kahn) must sit within
  0.5 Hz of it and stand 10 dB over the spectrum 3 to 4.5 Hz either side. Before, the
  strongest energy anywhere from 23 to 27.5 Hz counted. `tests/test_gnuradio.py` checks real
  pilots (found as before, down to 12 dB C/N), one with an add-on saying mono, a strong tone
  1.5 Hz off, and broad energy around 25 Hz; the old test failed the last three.
- [x] FM at 960 ksps, like AM (decided December 2026, the first of the code review's CPU steps:
  docs/CODE_REVIEW.md). The RTL-SDR can drop samples at 2.4 Msps; the owner
  suspects it costs RDS more than is noticed: the RDS error rate in the Advanced window is the
  measure, before and after). Its gain
  control and quality thresholds were tuned at 2.4 Msps, so check them on the bench, or with
  `tests/test_gnuradio.py` and the trace tool, before and after.
  Done (December 2026): the channel filter decimates by 4 instead of 10 (the same 100 kHz
  passband), the modulation meter's wide path by 2 to the same 480 ksps; everything from the 240
  kHz MPX on is as it was. 128 to 136% of a core down to 74 to 86%, mostly 78
  (`tests/cpu_receivers.py` with its station on frequency, the same machine). The trace: every
  block and connection the same, only the rate-dependent arguments changed. In
  `tests/test_gnuradio.py` the level and quality readings agree within 0.1 dB; Crosby's and BTSC's
  stereo separation as good or better. For the bench: the RDS error rate, the Signal strength
  reading (its noise floor now comes from the 960 kHz around the station rather than 2.4 MHz) and
  the AGC. FM recordings from before play, resampled, and playback now shifts a recording before
  resampling it, so a recording wider than the receiver's rate (FM's old 2.4 Msps ones, rtl_sdr's
  2.048) can be tuned to its edges.

## Phase 3: PMDS as an optional add-on

PMDS is the owner's own work, in its own repository (public since November 2026:
github.com/axle2152/pmds). None of its code goes in this repository.

- [x] When the AM receiver starts, it looks for installed add-ons. If there are none, this is
  a regular AM radio: no message, no empty controls.
- [x] An add-on gets the AM receiver's channel signal and reports station data (station name,
  text, program type and the other RDS fields), plus its own lines for the Advanced window.
- [x] The window shows that station data on AM the way it shows RDS on FM: the dot matrix and
  RDS legend, the Advanced window's station panel, a lamp and meters for the add-on, an
  alert blinking over the station name, and the add-on's own window on key I
- [x] An add-on can say the station is mono, and the AM receiver then ignores anything that
  looks like a stereo pilot
- [x] The add-on itself, in the PMDS repository, registered through the
  `all_mode_receiver.addons` entry point; installing that folder is all it takes
- [x] The PMDS repository keeps only PMDS and its add-on. Its copies of this repository's
  tuner and receivers are retired, which ends the drift between the copies.
- [x] Station text that stayed (December 2026): on tuning to another preset, PMDS's name and
  text stayed until the next retune. The receiver reset the add-on and cleared the fields at
  once, but PMDS's decoder starts over only when its next samples arrive, and the report in
  between (the old station's) filled them again. A retune now resets add-ons twice, as the FM
  receiver does its RDS decoder: at once, and again when the tuning blank is over. And station
  data out of sync for 30 seconds (an add-on's or RDS) leaves the dot matrix until sync is back.

Checked end to end in GNU Radio: a simulated station through this repository's real AM
receiver, with the add-on attached the way the tuner attaches it, decodes call letters, name
and text at several data rates, with and without an alert.

## Phase 4: Frequency display and S-meter

- [x] A frequency display with enough digits for any frequency up to 9.99 GHz, down to 1 Hz
  (9999.999.999 MHz), so SDRs that reach further than the RTL-SDR fit too. Ten digits don't
  fit beside today's signal ladder, so the ladder moves right, where the S-meter goes. How
  many digits it shows follows the tuning step (and the exact frequency, when it's off the
  step): broadcast bands keep their familiar look (90.5 MHz, 1080 kHz), AM and narrowband FM
  on the shortwave and amateur bands show kHz, SSB and CW show down to 10 Hz or 1 Hz.
  Off-band frequencies no longer spill into the dot matrix, which stays free for station
  data text.
  Done as layout A (below), with kHz up to 30 MHz: seven big digits down to 1 kHz, three
  small ones below that, the number against its unit (1080 kHz, 90.5 MHz, 9580 kHz,
  14230.50 kHz, 146.520 MHz, 9999.999.999 MHz). The rules are in `radio/ui/frequency.py`,
  checked by `tests/test_display.py`. The signal bar moved right into the S-meter's place,
  15 bars long; it still shows signal quality, labelled SIGNAL, until the S-meter lands.
- [x] An S-meter in place of the generic signal ladder: a longer bar with an S scale under it,
  S1 to S9 and then decibels over S9, to the IARU convention (S9 = -73 dBm below 30 MHz,
  -93 dBm above, 6 dB per S unit).
  The dongle reports levels relative to its own full scale, not in dBm, so this needs a
  calibration per dongle (from a known signal) that allows for the tuner gain and for direct
  sampling. It reads "uncalibrated" until then.
  Done: the receivers report the station's level (dBFS) and the tuner gain ahead of the
  converter (`signal_level()`), and the window turns that into dBm: dBFS - gain + a
  calibration, one per input path (direct sampling, the tuner below 30 MHz, the tuner from
  30 MHz up), set in Settings > Reception > S-meter from a signal of known strength. UNCAL
  lights until then, and while the tuner's own AGC hides the gain (AM through the tuner). The
  arithmetic is in `radio/ui/smeter.py`; real GNU Radio reads the test stations' levels to
  0.1 dB. Still to check on the bench: how close a calibration made at one frequency and gain
  holds at others (the RTL-SDR's gain steps and frequency response aren't exact).
- [x] Signal quality (C/N) stays alongside it, since a strong signal isn't always a clean one.
  Done as the owner's option 2: one bar, S units or signal quality (POOR / FAIR / GOOD),
  switched with S, the METER button or a click on the bar, remembered per band. MEMORY moved
  over the channel number. Phase 5's band plan can give each band its starting view
  (broadcast on quality, shortwave and amateur on S units).

Mock-ups first, for the owner to pick from. Two layouts were drawn, both with the S-meter as a
longer bar to the right of the frequency and an S scale under it. The owner picked A, with
kHz up to 30 MHz, and the S-meter where the mock-ups put it:
- A, hi-fi: big digits down to 1 kHz and small digits below that, the number against its
  unit (drawn with kHz below 2 MHz; built with kHz below 30 MHz).
- B, communications receiver: ten equal digits in fixed groups, always in MHz (1.080 for
  AM 1080).

## Phase 5: Bands, modes and presets

The face the owner chose (version 2 of the mock-ups): a third panel, Bands, between the tuner and
the monitor, and modes on the tuner.

- [x] Bigger text: nothing on the tuner or the monitor under 7-8 pt. At full size (pixels):
  display legends 13 (were 9.5), the signal scale 11 (8), the monitor's meter labels and scales
  11-12 (7-8), the scope's lettering 9.5-10.5 (6-7), printed labels 11.5-13 (9.5-11), key
  legends 13 (11-12). The tuner's and the monitor's displays grow taller (about 154 px, from
  122) to fit it, the monitor's rows spread out. Done: both units are 200 px tall (were 168),
  the scope too, its graticules laid out from its boxes; +20 +40 +60 on the S scale at 10 px,
  three wide labels only 21 px apart. The tuner display keeps one dot-matrix row, centred,
  until Band info brings the second.
- [x] The window grows to fit the screen. Today it never goes past full size (1480 px wide),
  which leaves room on a 1080p screen and draws it at about half the size you'd expect on a 4K
  screen with the desktop scaled 200%. A size choice in Settings too. Must look right on the
  owner's 4K laptop and on 1080p machines. Done: FIT draws the panels 90% of the screen's
  width (1080p: 1728 px, scale 1.17; 4K: 3456 px, scale 2.34; 720p: 0.78), within its height;
  fixed sizes 75 to 200%; a change redraws the panels in place. --scale still wins for a run.
- [ ] Later: a split layout for 720p and narrow screens, each panel cut in half and the halves
  stacked, so nothing shrinks below readable.
- [x] The hint buttons become real keys: Power and Monitor (show the monitor), Advanced and
  Settings on the tuner's left; METER becomes "S units" (the signal bar in S units, or signal
  quality) beside Band info under the presets; FREQ moves to the Bands panel as Direct.
  Done, until the Bands panel exists: Direct sits on the tuner's third row (with the FM/AM
  band keys and the AM filter's Wide key on the second), and Band info comes with the second
  dot-matrix line. Monitor, Advanced, Settings, Direct and S units stay down while what they
  turn on is on.
- [x] The Bands panel, a key for every band, grouped under printed headings:
  - Shortwave (metres): 120, 90, 75, 60, 49, 41, 31, 25, 22, 19, 16, 15, 13, 11; with
    Broadcast (LW, MW, FM) at the right of that row
  - Amateur (metres): 160, 80, 60, 40, 30, 20, 17, 15, 12, 10, 6, 2, 1.25, 70 cm, 33 cm,
    23 cm, its keys the same width as the shortwave keys so the columns line up; with
    Frequency (Direct: type it on the preset keys) at the right
  - Public service: Air, Marine, Weather, Police/Fire; Personal: CB, FRS/GMRS, MURS;
    Narrow FM: Squelch, Rev and Tone
  Done: a third unit between the tuner and the monitor. Each band key tunes to its band in its
  usual receiver and remembers where it was left; Police/Fire steps through VHF, UHF and
  800 MHz; Direct finds the band a typed frequency is in and tunes it exactly as typed (not
  onto the nearest channel); presets find theirs. FM/AM left the
  tuner; Direct sits under the Tuning keys (the owner's choice), beside Wide. A Bands key (and
  Settings > Panel) shows or hides the panel. A band change across 28.8 MHz reopens the dongle
  (direct sampling below, the tuner above), and says so. Bands that need SSB or CW say NOT YET
  until that receiver exists. Narrow FM's bands play (2 m, 70 cm, marine, weather, FRS/GMRS,
  MURS, public safety), and Squelch joined Rev and Tone on the panel (no room on the tuner).
  Since replaced by the Bands & Modes unit (next).
- [x] Bands & Modes (the owner's redesign: the Bands panel was busy, and the FM mode key was
  easily pressed for the FM band). Version 2 of two mock-ups: the middle unit is a dot-matrix
  display, 4 lines of 60 characters (radio/ui/vfd.py MenuVfd: the tuner's dots, each character
  drawn and cached the first time it's shown, so a page takes a third of a second at 4K), with
  ten soft keys under it that do what its bottom line shows. Group keys (Broadcast, Shortwave,
  Amateur, Public, Personal, Mode) put a group's bands, or every mode, on the soft keys; a long
  group pages (MORE>, or its key again), and the group follows the band in use. The display:
  the band, mode and filter (narrow FM's offset and tone, SSB and CW's step); the band's range
  and the modes of its parts, or a repeater's input and the tone heard; the filters on offer
  with the one in use, and narrow FM's squelch; the soft keys' labels. Filter narrower / wider
  and Squelch - / + at the right (off, then 1 to 9), Rev and Tone at the left. The tuner: band
  keys FM, AM, LW and SW (the last shortwave band, again the next) where the mode keys were;
  Width and Band info gone; the tuner's text is the station's own, or the band, and with the
  unit hidden its second row carries the mode and filter.
- [x] A band plan behind those keys: each band's edges, default mode, tuning step and filter
  widths, and the parts of a band with a mode of their own. Done (radio/ui/bandplan.py,
  tests/test_bandplan.py), for the Americas; filter widths come with the receivers.
- [x] Mode keys on the tuner: AM, FM, SSB, CW. Pressing one again steps to its next kind: AM,
  synchronous AM on USB or LSB; FM broadcast, narrow (+/-5 kHz), narrow (+/-2.5 kHz); SSB on
  USB or LSB. Width steps the mode's filters (the CW filters too, taking over from the AM width
  and FM bandwidth rows in Settings); Squelch for narrow FM; Fine tune (two small keys) nudges
  by less than the band's step (10 Hz on SSB and CW, 100 Hz or so on AM). Done: the keys, the
  kinds, a mode on any frequency (changing receiver if it must), presets remembering their mode,
  Fine tune (AM 100 Hz, FM 5 kHz, SSB/CW 10 Hz, narrow FM 500 Hz). Every kind plays now.
  Width (where Wide was) steps the mode's filters: AM 2.5, 5, 8, 10.2 kHz then WIDE; FM auto,
  wide, narrow; narrow FM 5 or 2.5 kHz; SSB, CW and sync AM their own (each remembered), shown
  on the second text row. Narrow FM's two kinds, and SSB, CW and sync AM, change without a
  restart; Squelch is on the Bands panel, its level in Settings. Since then the modes are soft
  keys on Bands & Modes, every kind its own key, and Width its Filter keys.
- [x] Each band picks its usual mode, and so does tuning into a part of a band with its own: AM
  on medium wave, shortwave and the airband; narrow FM on 2 m, marine and weather; on the
  amateur HF bands LSB below 10 MHz and USB above (20 m is USB), and CW in their CW parts.
  Where there's no usual mode, the radio stays on the one it's on. Done, SSB and CW included
  (crossing into a part whose receiver isn't built would leave the mode as it is).
- [x] The tuner display: legends AM, FM, USB, LSB, CW; AUTO, STEREO, MONO, RDS, TONE; TUNED,
  MEMORY. A second dot-matrix line. Band info (a latching key) switches the text between the
  band information (band, kind of mode, filter, repeater offset, tone) and the station's own
  data (RDS, RBDS, PMDS: a shortwave station could carry PMDS); on modes that can carry no data
  (SSB, CW) it stays on band information. Done: with no station data the text shows the band
  anyway; in the station view the second row has the RDS programme type, else the mode. WIDE
  left the legends for the text (AM's filter: WIDE, AUTO or its width). Since then Band info is
  gone: the band information is on the Bands & Modes display.
- [x] Repeaters: Rev listens on the input, at the band's usual offset (2 m +/-600 kHz, 1.25 m
  -1.6 MHz, 70 cm +/-5 MHz); CTCSS (PL) and DCS decoded and shown, and tone squelch. Done for
  CTCSS: the tone named (any of the 50 standard ones, to a fraction of a hertz, so 67.0 and
  69.3 stay apart), shown in the second text row (PL 100.0, or TSQ 100.0 with tone squelch),
  and kept out of the speaker; Tone squelches on the tone heard or a preset's; Rev at the band
  plan's offset or a preset's (GMRS +5 MHz on 15-22). DCS still to come.
- [x] Regions, chosen in Settings, because band edges and channel spacing depend on where you
  are:
  - AM: 530 to 1700 kHz in 10 kHz steps in the Americas; 531 to 1602 kHz in 9 kHz steps in
    Europe, Africa and most of Asia (to 1701 kHz in Australia); long wave, 153 to 279 kHz in
    9 kHz steps, where it's still used.
  - FM: 87.5 to 108 MHz in 100 kHz steps in most of the world; odd tenths in 200 kHz steps in
    North America; 76 to 95 MHz in Japan; the old OIRT band, 65.8 to 74 MHz, in a few places
    in Eastern Europe.
  - Amateur bands differ by ITU region (40 m is 7.0 to 7.3 MHz in Region 2 and 7.0 to
    7.2 MHz in Regions 1 and 3; 80 m is 3.5 to 4.0, 3.5 to 3.8 and 3.5 to 3.9 MHz in Regions
    2, 1 and 3), and a few by country (60 m).
  - Public service and utility bands differ by country too (airband channels 8.33 kHz apart
    in much of Europe and 25 kHz in the US; CB on AM in the US and mostly FM in Europe).

  Done (December 2026), Settings > Region, seven of them (radio/ui/bandplan.py set_region; the
  Americas exactly as before, band for band): the Americas; Europe & Africa and the UK & Ireland
  (ITU Region 1: MW 531-1602 kHz in 9 kHz, FM 87.5-108 in 100 kHz, IARU Region 1's bands with 40 m
  to 7.2 and 80 m to 3.8, a 4 m band, 2 m repeaters -600 kHz on 145.6-145.8, 70 cm -7.6 MHz, or
  the UK's reversed pairs, +1.6 MHz on 433.0-433.375; airband 8.33 kHz; CB on its 40 CEPT
  channels in FM, the UK's 27/81 channels too, PMR446's 16); Asia-Pacific (Region 3: MW 9 kHz,
  40 m to 7.2, 2 m 144-148, no repeater offsets built in, as they vary by country; CB on AM);
  Japan (FM 76-95 MHz since the wide-FM extension, no 60 m, 2 m 144-146, repeaters only on 70 cm
  (outputs 439-440, -5 MHz) and 23 cm; its eight 27 MHz CB channels); Australia (MW to 1701 kHz,
  40 m to 7.3, 70 cm 420-450 with the WIA's -7 MHz pairs (2015), 2 m -600 kHz under 147.0 and
  +600 above, UHF CB's 80 channels with repeaters 750 kHz up on 1-8 and 41-48, 22-23 and 61-63
  left off); New Zealand (the same UHF CB as PRS, 70 cm -5 MHz). Outside the Americas marine VHF
  takes the international channel table (the coast's side of the duplex ones, 87 and 88 as
  ship-to-ship) and there are no NOAA weather, MURS, FRS/GMRS or police and fire bands (public
  safety is digital nearly everywhere else). FM's de-emphasis follows too: 50 us outside the
  Americas (the FM receiver's new set_deemphasis; 75 us still everywhere in the Americas, where
  the receiver's trace is identical to before). Settings keep every region's bands, presets and
  home channels, so going back finds them; a band the new region lacks moves to FM.

  Analog TV by region too (the owner's: for an old VCR or game console's RF modulator), each
  channel on its sound carrier, and without the channels since given to mobile phones: Europe,
  Africa and Asia-Pacific the CCIR plan (E2-E12 at 7 MHz, UHF 21-48 at 8 MHz, sound 5.5 MHz over
  the picture, PAL's 50 us); the UK & Ireland System I (UHF 21-48, sound 6.0 MHz over: a
  modulator's channel 36 is 597.25 MHz); Japan NTSC-J (J1-J12, 7 and 8 overlapping, UHF 13-52,
  75 us); Australia (0-12 with 10 and 11 where they've been since 2001, UHF 28-51 at 7 MHz;
  channel 0 typed as 0 alone); New Zealand (1-11, UHF 21-48). BTSC was never used with PAL or
  SECAM (only Brazil's PAL-M): PAL's stereo was A2 (Zweikanalton: Germany, Australia...) or
  NICAM (the UK, Scandinavia, New Zealand...), and Japan's was EIAJ; the radio plays each one's
  mono sound, and their stereo could come as add-ons like BTSC.

  Tests: test_bandplan.py (every band in every region sane, homes in their bands, the groups'
  lines fit; each region's TV, CB, PMR446, UHF CB and marine tables; edges, offsets and steps
  that differ), test_window.py (Settings > Region: Europe's 9 kHz MW, PMR446 and PAL TV, Japan's
  FM, Australia's channel 0 and UHF CB, back to the Americas from a band it lacks; saved),
  test_gnuradio.py (real GNU Radio: a 9.1 kHz tone 3.25 dB louder at 50 us than 75, 1.1 kHz
  0.54 dB, as calculated). Not done: Eastern Europe's OIRT band and TV channels, China's TV
  channels (System D), and the NTSC countries of Asia-Pacific (South Korea, Taiwan, the
  Philippines: their TV channels are the Americas' table).
- [x] AM at 9 kHz channel spacing. The AM receiver is built round neighbours 10 kHz away: it
  finds a neighbour by its carrier at 10 kHz, notches the whistle near 10 kHz, opens to 10.2 kHz
  (NRSC-1, a US rule) and reads the station's width against the noise at 11-12 kHz. In a 9 kHz
  region neighbours sit 9 kHz away: their whistles aren't notched and don't narrow the filter,
  and the width reading waits while a neighbour fills 11-12 kHz. Tuning in 9 kHz steps works
  already (Settings > Region); the receiver's neighbour handling wants the channel spacing as a
  setting, tested in GNU Radio as the 10 kHz case is.

  Done (December 2026): the AM receiver's set_channel_spacing (feature am_spacing), sent by the
  window with the mode's settings: 9 kHz wherever the band steps 9 kHz (medium wave outside the
  Americas, long wave everywhere), else 10 kHz, which stays exactly as it was (the receivers'
  traces identical but for the new attributes). At 9 kHz: neighbours searched for 9 kHz away; their
  whistles notched once the filter opens past 8.5 kHz; the widest regular width 9 kHz (past it,
  the neighbour), the Wide key 11; the neighbour table a kHz lower all through (the neighbour is a
  kHz closer: -25 dB narrows to 4 kHz, not 5); the width reading's noise reference at 10-11 kHz;
  4.5 kHz allowed as a broadcast width (Region 1's classic audio width; 5 at 10 kHz), 9 on top;
  PEAK MOD's path 9 kHz wide; no restore highs (that's for full 10.2 kHz stations). The window's
  widths there are 2.5, 4.5, 7 and 9 kHz (the Filter keys, Settings > AM width, the Bands & Modes
  row), the chosen width keeping its place (8 kHz is 7). C/N stays a reading in 10 kHz, as every
  threshold was tuned to it. Tests: test_am_width.py (stand-in: the widths, the table, Wide, a
  neighbour at -25 dB, a carrier 9 kHz away found and notched, one 10 kHz away not, the width
  reading and snapping, no restore, back to 10 kHz as before), test_gnuradio.py (real GNU Radio:
  a 4.5 kHz station set to 4.5, a 9 kHz one to 9; a carrier at +9012 Hz, -40 dB, found at 9012.0
  Hz and -40.1 dB, its whistle 53.6 dB down; Wide 11 kHz), test_window.py (Europe's MW offers the
  9 kHz widths and tells the receiver; back in the Americas, 10.2 again).
- [x] Tuning steps by mode, with a setting to change them: 5 kHz for AM and narrowband FM on
  the shortwave and amateur bands, 10 Hz or 1 Hz for SSB and CW. Done so far: SSB and CW step
  100 Hz (Fine tune 10 Hz), and a band key brings back exactly where the band was left. The
  setting is still to come.
  Done (December 2026): Settings > SSB / CW step (10, 50, 100, 500 Hz or 1 kHz) and fine tune (1 or
  10 Hz); the Bands & Modes display shows the step. AM and narrow FM keep their band's steps (5 kHz
  on shortwave, the band plan's on the amateur bands). Test: test_window.py (500 Hz and 1 Hz on 20 m).
- [x] Channelized bands (the owner's idea): CB (40), FRS/GMRS (22; GMRS repeater pairs on
  15-22), weather (WX1-7), MURS (1-5) and marine VHF (US numbering; 18A shows as 18) tune
  channel to channel, in channel order (CB's 23 between 22 and 24), the number keys pick a
  channel, and the CH digits show it (both CH digits are now whole 7-segment digits: CB runs
  to 40, marine to 88). No presets there: Memory pressed twice sets the band's home channel,
  and Settings > Reception chooses whether the band key goes to it or to where it was left,
  and whether these bands step by channel or by their ordinary spacing.
- [x] TV sound (the owner's, December 2026): a TV key in the Broadcast group, channels 2 to 36,
  each tuned to its sound carrier, 5.75 MHz above the channel's lower edge (channel 2 59.75 MHz,
  6 87.75, 7 179.75, 13 215.75, 14 475.75, 24 535.75, 36 607.75), on the FM receiver, so the
  BTSC add-on plays its stereo. Analog TV is off the air, and channels 38 up are mobile phone
  spectrum since the 600 MHz auction (37 is radio astronomy's): 36 is the last. A channelized
  band like CB: the CH digits show the channel, the number keys pick one, the tuning keys step
  over the gaps (6 to 7, 13 to 14), Memory twice sets a home channel; off a channel, 10 kHz steps
  (stations sat 10 kHz off their channel against co-channel beats). TV pressed again goes to its
  next range, as Police/Fire does: VHF low (2-6), VHF high (7-13), UHF (14-36), each where it
  was left; frequencies between them aren't TV. 87.75 MHz typed on FM stays FM. Tests:
  test_bandplan.py (the channel table, the steps over the gaps, the ranges, which band a
  frequency is in) and test_window.py (the key, 2 then 4, a step from 6, TV again and again).
  Named NTSC TV on the displays (NTSC TV VHF LOW, VHF HIGH, UHF): analog only. Digital TV (ATSC)
  carries its sound in the data of the whole 6 MHz channel, more than an RTL-SDR takes in.
  Left as it is (the owner's call, December 2026): a mono TV station plays about 9.5 dB quieter
  than an FM station (25 kHz of deviation is TV sound's 100%, against FM's 75). TV sets are built
  for 25 kHz, but radios with a TV band played it through their FM detector, quieter, and the
  TV sound still on the air in the US (the FM6 stations on 87.75 MHz, grandfathered in 2023 beside
  their digital picture) mostly runs FM radio's 75 kHz with a 19 kHz pilot: a fixed boost would
  overload it. BTSC stereo is raised to FM's level by its add-on, from its pilot.
- [ ] The other analog TV stereo systems, as add-ons like BTSC (the owner's, December 2026), for the
  regions' TV channels (an old VCR, game console or set-top box's RF modulator):
  - EIAJ (Japan, 1978): L+R on the main carrier, L-R (or a second language) on an FM subcarrier at
    twice the line rate (31.47 kHz), and a control tone at 3.5 times it (55.07 kHz) saying stereo
    or dual language. It's all in the composite, so it fits the FM add-on interface as it is.
  - A2, Zweikanalton (Germany, 1981; Austria, Switzerland, the Netherlands, Australia, South Korea
    on NTSC): a second FM sound carrier 242.1875 kHz above the first, which carries (L+R)/2 as
    ever; the second carries R in stereo or the second language, and a pilot at 54.6875 kHz on it,
    tone-modulated, says which. The second carrier is outside the composite: FM add-ons need the
    IQ around the station too (an addition to docs/ADDONS.md).
  - NICAM-728 (the UK 1986, Scandinavia, Spain, New Zealand, Hong Kong...): digital stereo, 728
    kbit/s DQPSK about 700 kHz wide, 350 kHz above the FM sound carrier on System B/G and 552 kHz
    on the UK's System I; within the dongle's 2.4 Msps, but it needs the IQ as A2 does, and a
    digital decoder (de-interleaving, 10-bit companded audio with scale factors, parity).
  SECAM L in France carried its sound in AM (at 6.5 MHz), so France's channels would want the AM
  receiver. Bench check: the owner's HackRF can send each, as it sends BTSC.
- [x] Squelch on the air band, and CB (the owner's, January 2027): AM above 26.5 MHz but for
  broadcast, on at level 3 unless changed, its own setting beside narrow FM's. `radio/squelch.py`
  looks for a carrier's line against the noise beside it every 10 ms, so the gain can't fool it and
  a carrier up to 4 kHz off still opens it. It opens about 60 ms after the key, once the level has
  settled, and shuts within 20 ms of its going. Built on simulated transmissions; for the bench:
  level 3 against real aircraft, whose signals flutter and fade.
- [x] Narrow FM's squelch tail (the owner's, January 2027: long on 2 m, at any level). Its gate was set
  from the window's clock, between the dongle's lumps of samples: 20 to 200 ms of noise after each
  transmission. Now it's in the signal path, sharing the air band's: no tail, open within 10 ms.
- [x] RDS programme types by region (the owner's, January 2027: 26 showed as a number). Both lists
  whole: North America's (RBDS: NRSC-4-B, where 24 Spanish Talk, 25 Spanish Music and 26 Hip-Hop
  came in 2011) for the Americas, the international one everywhere else. Not told apart: a Latin
  American station using the international list.
- [ ] The military airband (the owner's, December 2026): 225 to 400 MHz, AM, 25 kHz channels, the
  UHF band air forces use worldwide (NATO's, and also the US, Japanese, Australian and New
  Zealand forces'), a classic scanner band. A Public group key (MIL) in every region where it
  applies, which is all seven today; the air traffic at military airfields is plain AM, though
  some traffic is encrypted or frequency-hopping (HAVE QUICK) and some of the band is satellite
  links. The airband's 8.33 kHz channels in Europe are civil VHF only; the military band stays at
  25 kHz.
- [x] Presets by band (the owner's choice over pages): 24 for each band, except the
  channelized ones; a preset stores band, mode, frequency and filter, and on narrow FM the
  repeater offset (or Rev) and the PL tone. Existing presets carry over (FM to FM, AM to the
  band each is in). Done so far: 24 per band (the CH digits show the band's own), the first
  run's seeds on FM 1-4 and MW 1-4, an older single list carried over slot for slot; the mode;
  on narrow FM the offset, the tone and tone squelch (in the settings file as
  'NFM 146.94 OFS-600 PL100.0 TSQ'); on SSB, CW and sync AM the filter ('HF 14.0525 CW W500').
  AM's width stays a setting of its own, as before.
- [x] Preset names (December 2026): Settings > Presets names the band's presets (a repeater's
  call sign, a club's name), shown on the tuner's text row while you're on one (station data
  from the station itself comes first). Kept in quotes at the end of the preset in the
  settings file ('NFM 146.94 OFS-600 PL100.0 "W4DOC"'); storing the same frequency again keeps
  its name.

## Phase 6: Shortwave, VHF/UHF and more analog modes

- [x] One HF front end (direct sampling, a V4, or an upconverter) at about 1 Msps like the AM
  receiver, with switchable demodulators, so changing mode doesn't reopen the dongle:
  - AM
  - synchronous AM, with either sideband selectable to dodge interference
  - SSB (upper and lower), DSB, CW

  Done (radio/hf.py, tests/test_hf.py in real GNU Radio 3.10.1 and 3.10.9): SSB, CW (dial on
  the carrier, a 600 Hz tone) and sync AM on either sideband, switching without a restart; the
  AM receiver's sources (direct sampling below 28.8 MHz, the tuner above, so 6 m, 2 m and 70 cm
  SSB too); a complex sideband filter about 150 Hz from pass to stop (the other sideband 78 dB
  down in the test); sync AM's PLL hears the carrier alone (+/-150 Hz) and turns the whole
  channel by its phase, so a strong neighbour can't wobble it (an interferer on the other side
  68 dB down). Plain AM stays on the AM receiver (C-QUAM, the add-ons), so AM to sync AM reopens
  the dongle for a moment. DSB is still to come.
- [ ] Filter width and passband shift, a notch, AGC with selectable speed for SSB and CW. Done
  so far: the filter widths (the Width key), and the AGC (radio/agc.py, tests/test_agc.py):
  look-ahead attack (no overshoot), hang and decay by mode, its ceiling set from the band's
  noise so an empty frequency plays 20 dB under a station. Still to come: a speed setting,
  passband shift, a notch.
- [x] Impulse and noise blankers, written once (radio/blanker.py) for the AM receiver (medium
  wave and shortwave broadcasts) and the HF receiver (SSB, CW, sync AM).
  - First version: a pulse was a sample K times over the band's median magnitude, patched with
    a straight line. On the bench (November 2026) it patched 0.25% of the time and made no
    audible difference. Modelled on a medium-wave band with locals 30 dB over the station
    listened to, it couldn't win: pulses loud in a weak station's channel are smaller than the
    locals at full bandwidth, so it couldn't see them, and its straight lines chopped the locals,
    whose splatter made clicks of its own (with locals 10 dB up, HIGH patched a band with no
    pulses 450 times a second and damaged it). Its tests had used one station in plain noise.
  - Now the noise blanker predicts the band (linear prediction, 24 samples back, fitted every
    40 ms by Levinson's recursion to what it gave out). A pulse is where the prediction misses
    by K times its median miss: it starts where the forward miss (clean before a pulse) first
    crosses and ends where the backward miss (clean after it) last does, no longer than 50 us
    and not inside a long stretch over half the line (a signal arriving). The patch carries the
    prediction across the gap from both sides, faded, so every station carries on; and only if
    the pulse outweighs the error such a patch makes. LOW, MED and HIGH: 18, 15, 12 dB over the
    median miss; patching over 1% of the time raises the line (up to 12 dB). 123 us late.
    Modelled bands (noise-like program, 45 stations, locals 0 to 30 dB up, power-line bursts
    120 a second): from 7 to 25 dB of crackle over the program down to 12 or 13.5 dB under
    it, the same at MED and HIGH; small pulses on a crowded band neither helped nor harmed; a
    band without pulses never touched. About 7% of a core while on, nothing while off.
  - Impulse blanker, on by default: AM, on the 48 kHz channel ahead of the carrier lock, the
    envelope over +300% (3.3 ms late), patched by prediction too (16 back, for the stations
    10 kHz either side); HF, the same blanker as the noise blanker, pulses 24 dB over the
    median miss. AM stereo: the difference signal muted for about 3 ms around a carrier glitch
    (the envelope under a tenth of the carrier, or the phase past 75 degrees, beyond anything
    C-QUAM sends), counted while the stereo plays.
    Fixed December 2026, from the owner's recording of a C-QUAM station on 1650 kHz ("excessive
    distortion in the L-R channel" with the impulse blanker on). The blanker itself never fired
    (nothing over +300%); the glitch gate muted L-R 41 times a second and took 44% of its energy,
    28% of the time changed. Those rules were wrong for a real, heavily processed station: its
    troughs reach the last few percent of the carrier, and C-QUAM's phase rises toward 90 degrees
    there as it should (L - R the envelope times tan(phase)). The gate now asks what C-QUAM can
    send: L - R no bigger than 2 - |envelope - 1| (1.25 times that, with margin), and never the
    phase past 90 degrees (the carrier turned over). The station pinches its carrier off about
    90 times a second, and through the IF filter the phase swings round for a sample to three:
    a blip that short is patched across (L - R drawn straight from 2 samples before to 2 after;
    the gate hands L - R on 32 samples, 0.67 ms, later and L + R waits as long), and only a
    glitch longer than 0.5 ms is muted as before. Kahn ISB: only the carrier turning over
    counts. On the recording: L - R changed 1.2% of the time (it was 28%), its level within 6% of
    the gate off (the old gate cut it 31%), its clicks smaller than with the gate off; nothing
    muted. The AM readout's Stereo line shows how often the carrier pinches off ("carrier pinched
    off 90 a second, patched"); the Advanced window's blanker meter still counts only the
    glitches muted. PMDS was never touched: it hears the channel after the impulse blanker,
    which patched nothing, and the gate is in the stereo difference alone. The decoder's own
    limit on the phase (1.2 radians before the tangent) flattens real L - R in the deepest
    troughs 0.3% of the time on this station: left as it is for now.
  - Advanced: the BLANKER lamp, impulses (and stereo glitches) a minute, the share of the time
    the noise blanker patches; on SSB and CW too now. Settings > Blankers serves both receivers.
  - blanker_check.py, the bench check: records 5 s of a noisy frequency, reports the stations,
    the pulses (height, length, spacing, power-line rhythm) and the crackle each setting
    leaves; `--replay` runs a recording here.
  - Tests: tests/test_blanker.py (no GNU Radio: untouched when off or clean; pulses on one
    station patched 30 dB down and counted; a crowded band with locals 30 dB up, pulses hidden
    under them (11 dB over the band's median), the channel 40 dB cleaner at MED and HIGH and
    the band without pulses untouched; chunking; bursts and keyed signals spared; the back-off;
    the glitch gate) and tests/test_blanker_rx.py (the real receivers in GNU Radio: on a weak AM
    station the noise blanker takes 100 pulses a second down to the station's own noise, the
    impulse blanker 10 dB; the same with a local 30 dB stronger 200 kHz away; on USB the
    impulse blanker takes big pulses to the noise and leaves smaller ones to the noise blanker;
    a clean station, +125% peaks and a strong signal keyed on are untouched; over-modulation
    glitches in AM stereo caught, the loudest click 11 dB down; a C-QUAM station with troughs to
    -98% through the gate as it comes, within 0.03 dB, where the first gate cut its L-R by 13 to
    17 dB). The trace tool's --lift shows
    the three blocks are all that changed in the AM and HF receivers. On the bench: to be heard
    again.
- [x] Noise reduction for AM (December 2026): radio/nr.py, the hiss inside the station's width.
  AM's noise is known, not measured as FM's is in the MPX gap: the C/N reading's floor (or the
  floor right beside the station, up to 3 dB over it: about 2 dB on the owner's recording),
  shaped by the channel and IF filters, half of it in each detected part. In 1024-sample
  frames, a quarter frame apart: the plain Wiener gain from the decision-directed estimate
  (Ephraim and Malah), at most 10 dB of cut, opening within about 5 ms and closing over 100 ms,
  starting closed. Five WAVs of the owner's own station (33 dB C/N) went to him: FM's rule (the
  gains per critical band, spread back over the bins by straight lines) "very good" but light,
  twice the noise "too much, can tell it's there", the same rule bin by bin in between. The bin
  rule went in first (smoothed over three bins where the program was under 15 dB over the
  noise; smoothing every bin had cost a tone between two bins 2.4 dB); after living with it
  "a tad stronger than I had guessed", FM's rule took its place, with one change: a bin never
  gets less than its own band's gain (straight lines alone took 0.7 dB off a lone 1 kHz tone
  with only hiss in the bands beside it; the hiss taken stays the same to 0.1 dB). Scored on
  the owner's Stereo Tool program ("heard hiss": noise over the program less 12 dB, per 21 ms
  and critical band, A-weighted): -1.1 dB at 30 dB C/N, -1.3 in the quietest moments, 0.3 dB off
  4 to 10 kHz (the bin rule: -2.0, -2.3, 0.3); -1.7 at 25 dB C/N, -0.8 at 35. Dense music covers
  the hiss in most bands, so pauses and quiet passages gain most. L-R gets its own gains in
  stereo. One frame (21 ms) of delay, 10 ms a call. Settings > AM clean-up > HISS REDUCTION (on);
  the Advanced window's "Hiss taken off" meter. Tests: tests/test_nr.py (no GNU Radio) and
  test_gnuradio.py (a tone kept to 0.1 dB, the hiss between its harmonics -10 dB; a program kept
  to 0.2 dB, the hiss above it -10 dB). On the bench: the bin rule heard, FM's rule to be.
  Eased off on stronger signals (December 2026: the owner found it "a tad strong" there): the
  full 10 dB at or below 35 dB C/N (it was tuned at 33), less in dB as the C/N rises, none at
  50 dB and up (NR_EASE_CNR_DB). In GNU Radio: 9.4 dB taken at 30 dB C/N as before, 3.0 at 45,
  nothing at 56; the meter falls back to nothing once it stops.
- [ ] Noise reduction for SSB and CW: radio/nr.py told the band's floor, as AM's is (no carrier
  to measure against: the AGC's gain and the floor in the filter's width instead).
- [x] Narrowband FM as a mode of its own (not broadcast FM narrowed). Two channel plans cover
  most of what's on the air:
  - 25 kHz channels, about +/-5 kHz deviation: most amateur FM (2 m, 70 cm, 10 m), NOAA
    Weather Radio, marine VHF. Filter about 15 kHz.
  - 12.5 kHz channels, about +/-2.5 kHz deviation: US land mobile since narrowbanding, some
    amateur areas. Filter about 11 kHz.

  Plus an AUTO that picks from the measured deviation, and a level reference per plan so a
  +/-2.5 kHz station doesn't play 6 dB quieter. Squelch, de-emphasis, and CTCSS and DCS tone
  decoding. Done (radio/nfm.py, tests/test_nfm.py in real GNU Radio, 3.10.1 and 3.10.9): its
  own receiver at 960 ksps, +/-8 and +/-5.5 kHz filters (the FM key picks; both play equally
  loud), 750 us de-emphasis with 300 Hz to 3 kHz audio (the CTCSS tone 70 dB down), a noise
  squelch whose levels are dB of C/N (the discriminator's noise just above the voice band
  against its no-signal level: it tracks C/N in 12.5 kHz dB for dB, at any gain, and doubles as
  the signal quality), no noise burst at the end of a transmission, AFC for the dongle's crystal
  error, its own tuner AGC (the S-meter always knows the gain), meters (deviation against 5 or
  2.5 kHz) and an Advanced dashboard. Still to come: AUTO width, DCS. To try on the bench:
  squelch levels against real stations, the AGC's targets, and 750 us against what local
  repeaters send.
- [x] SCA: the subcarriers some FM stations send above their stereo signal, at 67 and 92 kHz
  (asked for in December 2026). Two NPR stations near the owner send them, to test on. On public
  stations an SCA is often a radio reading service: newspapers and magazines read aloud for
  blind and print-impaired listeners, who used to need a special receiver to hear it. So this
  belongs with the accessibility work below as much as with FM. Each SCA is a small FM signal
  of its own inside the composite: about +/-6 kHz deviation (the 67 kHz one from 61 to 73 kHz),
  audio to about 5 kHz, at about 10% injection. The FCC's rules (47 CFR 73.319) keep
  subcarriers between 53 and 99 kHz on a stereo station (20 to 99 on a mono one), at most 20% of
  the modulation all told on a stereo station, and 10% for any above 75 kHz. What the radio has
  already: the composite at 240 ksps (to 120 kHz: room for 92 kHz and its sidebands), RDS at
  57 kHz, and add-ons that hear the composite (Crosby's detector already ignores a 67 kHz SCA).
  - How: take the subcarrier out of the composite with a band-pass, wide enough for its
    deviation and steep enough to keep RDS (57 kHz +/-2.4) out of the 67 kHz one and the two
    SCAs out of each other. Then shift it to zero, decimate, and demodulate it as FM, with
    de-emphasis, a 5 kHz low-pass, a squelch (a subcarrier switched off is only noise) and a
    level reference so it plays as loud as the main audio. It plays in place of the main audio:
    MAIN / SCA 67 / SCA 92 on the Bands & Modes unit's FM page, with a lamp when a subcarrier is
    there (a steady carrier at 67 or 92 kHz in the composite, found the way Crosby finds its
    own). De-emphasis differs between services: settle it on the owner's two stations, and make
    it a setting if they differ.
  - Why SDR#'s plugin sounds noisy and finicky: three reasons that apply here too.
    1. FM's noise rises with frequency in the composite, so at 67 and 92 kHz there's far more
       noise than in the main audio, while the subcarrier carries a tenth of the modulation. An
       SCA needs a much stronger signal than stereo does. That's physics: a squelch and the hiss
       reduction (`radio/nr.py`) make the most of it.
    2. Multipath turns the main programme into crosstalk on the subcarrier. The echo canceller
       (FM's equalizer) is the cure here, so it stays on while an SCA plays.
    3. Anything that narrows the IF damages the subcarrier's sidebands. The adaptive IF filter
       narrows on weak stations (to 30 kHz), so it must stay wide while an SCA plays. The
       channel filter (+/-100 kHz) trims the outer sidebands of the 92 kHz one: measure that,
       and widen it for SCA if it helps.
  - Some subcarriers carry data, not audio: the radio should say so rather than play the noise.
  - Done December 2026 (radio/fm/sca.py, tests/test_sca.py), on simulated stations; on the air the
    owner finds it works well (January 2027). MAIN, SC67 and SC92 on the Bands & Modes unit when one is there (C steps
    through them), an SCA lamp and meters in Advanced, de-emphasis 150 or 75 us in Settings. At 40 dB
    C/N the 67 kHz program is about 34 dB over its noise and the 92 kHz one 27; at 24 dB, 26 and 14. The
    channel filter opens from +/-100 to 110 kHz while one plays (1 to 2 dB better). An echo that
    loses the 67 kHz one altogether is put right by the canceller, on AUTO. No false finds in the
    owner's five recordings, none of which carries an SCA. The hiss reduction (radio/nr.py) is told
    the noise from the composite's empty stretches.
  - The owner's first SCA recording (90.1, January 2027: about 17 dB C/N across the channel, a faint
    echo): found only 29% of the time, and never with the echo canceller on AUTO, which took it from
    6.5% to under 1%. Now it listens without a break and measures steadiness better: found in the first
    second and held, either way, and played from the composite as received when the canceller has hurt
    it. That recording has no 92 kHz one.
  - His second (92.9, January 2027) has both, and its 92 kHz one sounded very bad. Partly ours: its outer
    sidebands were cut (+/-110 kHz, demodulated at 240 ksps). Now the SCA decoder has a composite of its
    own at 480 ksps, +/-125 kHz while 92 plays, and a tighter filter on the subcarrier itself: a third of
    the clicks (1,050 a second to about 300). And the noise reduction is told of the clicks, not the
    hiss alone. On a simulated 20 dB station the 92 kHz program is 6 dB cleaner. The rest is in the
    signal. Tried and worse: weighting by the envelope, bridging the clicks, a sharper channel filter.
  - Still to do: say so when a subcarrier carries data, not audio (it needs a real one to learn
    from; today it would play as noise), and an SCA transmitter for the HackRF.
  - Tested as Crosby and BTSC are: a pretend station with both SCAs through the real FM
    receiver. Measure each SCA's separation from the main audio, from RDS and from the other
    SCA, and its noise against C/N. Then the owner's two stations, and an SCA transmitter for the
    HackRF beside the others in gr-flowgraphs.

## Phase 6B: AM at its best, whatever the band is doing

The direction from December 2026: show what modern DSP can do for AM with the CPU the radio has
left, without starving the sound card or adding a long delay. Each item below was first tried
in simulation on real processed program (a minute of Stereo Tool output), scored by the
distortion and noise left on the program once the comb filtering an echo itself causes is
allowed for (a short filter fitted to each 85 ms), since no detector can remove that. Each
item's GNU Radio test should score the same way.

- [x] Synchronous detection for AM, with a carrier that coasts through fades and a level that
  can only fall in a fade. In the mush zone (a station's groundwave and skywave about as strong,
  the skywave about 1 ms later and fading) the carrier fades on its own while the sidebands
  don't. Measured against the carrier, the station is suddenly over-modulated: the envelope
  detector folds the troughs back (the harsh distortion), and the gain, which divides by the
  carrier averaged over 0.25 s, rises as the carrier sinks (the level climbs). In simulation,
  with the skywave as strong as the groundwave / 6 dB stronger, at 40 dB C/N, the distortion
  and noise on the program:
  - today, the envelope divided by the carrier: -9.7 / -9.8 dB
  - today's SAM U or SAM L (the HF receiver: synchronous, one sideband): about -23 / -24 dB
  - synchronous on both sidebands, the same carrier divide: -24.5 / -24.6 dB
  - synchronous, the level held from the carrier's recent peak (falling over 2 s):
    -26.8 / -28.4 dB
  - a perfect receiver that knows the true carrier: -29.9 / -31.7 dB

  So SAM U or L already rides out most of the mush; both sidebands add about 4 dB (a fade notch
  in one sideband is covered by the other), and doing it in the AM receiver keeps what SAM
  doesn't have there: C-QUAM, the add-ons, the full-width PEAK MOD and widths up to 10.2 kHz.
  Plan: synchronous detection on the AM receiver's existing carrier lock; a carrier that holds
  its frequency and phase through a fade (the lock detector says when); the level from the
  carrier's recent peak. Automatic: the envelope while the carrier is steady, synchronous while
  it fades. The envelope stays for C-QUAM stereo, which is built for envelope detectors, and
  for clean signals carrying data on the carrier's phase (PMDS), which a synchronous detector
  hears as a faint tone. No extra delay, next to no CPU. Test: a pretend mush-zone station in
  real GNU Radio.

  Done (December 2026), radio/sync.py and radio/am.py: the channel (ahead of the PLL) turned
  to the carrier alone, its phase and level from the channel through two poles at 4 Hz (the
  PLL sees the whole channel, and a fade that leaves the sidebands on top jostles it: taking
  the phase from the carrier alone did as well here, and doesn't depend on the PLL), its real
  part over the carrier's held peak (up at once, down over 2 s), crossfaded with the envelope
  path in 200 ms. Settings > AM detector: AUTO, ENVELOPE, SYNC; the SYNC lamp in Advanced.
  AUTO calls it fading when the carrier swings 3 dB or more within 2 s (a steady station
  varies a fraction of a dB; a first try, 6 dB under a peak falling over 3 s, missed the slow
  beating of a mush zone) and stays synchronous until 10 s after. Never synchronous with an AM
  stereo pilot, even with SYNC chosen. tests/test_am_sync.py, real GNU Radio, a pretend station
  with program from 300 Hz to 5 kHz at 40 dB C/N: steady, -27.3 dB (the noise floor); in its
  mush zone, the envelope -15.7 dB, sync -26.0 dB; AUTO synchronous all the time on the fading
  station and never on the steady one; the pilot keeps the envelope; the audio flows. Still to
  try: whether a synchronous detector's faint tone on a station with data on its phase is worth
  undoing (the data's phase is known); on the bench: SYNC against ENVELOPE at night.
- [x] The IF width the station actually sends. Stations send anything from about 4.5 kHz to
  the full 10.2 kHz, and a filter wider than the station only lets in noise and splatter.
  Measure where the station meets the noise in the channel snapshot the AM receiver already
  takes (4096 points at 48 kHz, smoothed as now):
  - the two sidebands folded, taking the weaker at each frequency, so a neighbour's splatter
    on one side doesn't widen it;
  - the median over each small step, so a neighbour's carrier (the 10 kHz whistle) doesn't
    count;
  - contiguous from the carrier (a first version held the edge from loud moments and let it go
    slowly, as FM's occupied bandwidth does; now it's settled, snapped and held, below).

  In simulation, real program sent through steep transmitter filters: from 25 dB C/N it finds
  4.5, 6, 8 and 10.2 kHz within 250 Hz, mostly within 2 s; at 20 dB it sometimes reads up to
  about 1 kHz narrow; a steady neighbour 10 kHz away at -10 dB doesn't fool it. On the owner's
  off-air bench recording (10.2 kHz sent, about 48 dB C/N) it reads 10.25 kHz. Below about
  25 dB the C/N table narrows the filter anyway, so auto takes the narrowest of the C/N table,
  the neighbours table and the station's width, never wider than the width chosen. It fills the AM receiver's `occupied_khz`, unused so far. Watch for: HD hybrid
  stations (digital carriers from 5 kHz out, analog audio only to 5 kHz: recognise them and
  stop at 5 kHz); talk with little treble reads narrower, which costs nothing, and the filter
  opens as soon as treble comes.

  Done (December 2026), then snapped and held at the owner's request: stations use common
  widths (5, 6, 7.5, 8 kHz are the usual), and once tuned the width shouldn't wander. Now:
  125 Hz steps; the widest reading in the first 3 s after the first one, snapped to a 500 Hz
  grid from 5 kHz (a station measuring under 4 kHz, airband or CB, goes on down to 2.5 kHz),
  10.2 kHz on top; then set, and after that it only widens, on six readings a step wider
  within 3 s (a talk stretch without treble isn't a reason to narrow). A snapshot isn't read
  at all while the spectrum past any station (11 to 12 kHz) is above the noise: a static crash
  or neighbours on both sides would read as a wide station. Only the C/N and neighbour tables
  change the filter after that, as before. In simulation, settling at eight moments of real
  program: steep transmitter filters (today's processors) snapped right every time at 25, 30,
  40 and 50 dB C/N, for 4.5 (to 5), 5, 6, 7.5, 8 and 10.2 kHz; a gentle filter (about 1.5 kHz
  of roll-off) at 40 dB or more set one step wider, keeping the station's own roll-off. The
  owner's off-air recording through the real receiver: set to 10.2 kHz. Advanced shows the
  width as the faint mark on the AM Bandwidth meter. Tests: test_am_width.py (no GNU Radio:
  folding, gaps, crashes and neighbours both sides skipped, the snapping, settling, holding and
  widening) and test_gnuradio.py (real GNU Radio: stations sending to 4.5, 7.5 and 10.2 kHz set
  to 5, 7.5 and 10.2, the filter following). A station sending only a tone at first reads as
  narrow; it widens when the program comes. To hear on the bench: stations of different
  widths, talk, and night-time crashes.
- [ ] Cancelling the stations 10 kHz either side. A neighbour's inner sideband overlaps ours,
  but its outer sideband is clear, and on plain AM the two are mirror images: rebuild the inner
  one from the outer and the neighbour's own carrier, and subtract it. In simulation at 40 dB
  C/N (our station alone scores 30.1 dB, program against everything else; both sidebands /
  the better single sideband / cancelled):
  - neighbours both sides, steady, 6 dB below ours: 8.2 / 5.9 / 25.3 dB
  - both sides, steady, as strong as ours: 3.8 / 2.4 / 25.3 dB
  - both sides, through a fading skywave: 5.8 / 4.0 / 6.4 dB
  - upper side only, steady: 11.0 / 26.8 / 27.7 dB

  So it's for steady (groundwave) neighbours on both sides: fading breaks the mirror, since
  each sideband fades differently, and with one neighbour the clean sideband does nearly as
  well. It can't rebuild a C-QUAM or HD hybrid neighbour, whose sidebands aren't mirror images:
  recognise those (identifying them is fine) and leave them alone. It runs ahead of the 48 kHz
  channel filter, which cuts at 14 kHz and would hide the outer sidebands, in GNU Radio's own
  blocks, for a few ms of delay. Perhaps later: following a slowly fading neighbour by learning
  how its two sidebands differ (our program is unrelated to theirs, so it averages out).
- [x] Perhaps: a "restore highs" switch, off by default, for stations narrower than 10.2 kHz
  (what Creative's X-Fi Crystalizer and studio exciters were after). Nothing can restore what
  the station's filter took out, but the top octave can be made up so it rises and falls with
  the program. Measured on real processed program cut at 8 kHz: 8 to 10 kHz held 13.5 dB less
  power than the whole program (the NRSC treble boost keeps it high), and its level, in 20 ms
  steps, follows the 6 to 8 kHz band closely (correlation 0.88), while the waveform itself
  can't be guessed (0.00). So copying the octave below the station's edge up above it (the
  idea behind HE-AAC's spectral band replication, here without the side information the
  encoder sends) gets the timing and level right; harmonics from a rectifier, as an exciter
  makes them, followed far less well (0.30). Copied bands can sound metallic on tonal music,
  and on a noisy station it would only copy noise up, so: clear signals only, starting at the
  measured station width, at a modest level, in plain FIR filters (a few ms). It needs a
  listening test more than a number.

  Done (December 2026) after a listening test on the owner's program (WAVs made offline: the
  octave below the edge shifted up, each slot's gain learned from real program on the first
  half of the minute, scored on the second): from 8 kHz to 10.2 the made-up band came within
  1 dB of the real one, its level following it (0.84); from 5 kHz to 10.2, two steps, it
  sounded rough, and one step, 5 to 7.5 kHz, "better by far"; 10.2 to 12.5 sounded good, 10.2 to
  15 (two steps) "a little chincy". So: one step, at most 2.5 kHz above the filter in use and
  never past 12.5 kHz, at -4 dB (learned: -3.6 and -3.7), never from under 5 kHz ("it would
  sound like a toy"), only once the width has settled, faded in from 25 to 35 dB C/N.
  radio/am.py: per channel, a 513-tap complex band-pass (the band under the edge, analytic), a
  frequency shift up a step and the program delayed 5.3 ms to match, before de-emphasis
  (stations send it pre-emphasized). Settings > AM restore. Tests: test_am_width.py (when and
  where) and test_gnuradio.py (real GNU Radio, an 8 kHz station: 8 to 10.5 kHz at -4.0 dB re
  4 to 6.5, where there was next to nothing; the program below unchanged; the audio flowing).
  Perhaps later: the level following the station's own top end, not a fixed -4 dB (learned on
  Stereo Tool's processing; other processors may want more or less).

  Narrowed (December 2026) after living with it: grainy at times, kinder to some music than
  others, and in the owner's words "a gimmick and not really improving anything", like fake
  stereo's delayed channel. It stays, off unless chosen, but only on a station that sends the
  full 10.2 kHz, measured, heard through the full filter (in AUTO or WIDE; not the Wide key):
  10.2 to 12.5 kHz, made up from 5.1 to 7.4. Tests: test_am_width.py (8 and 5 kHz stations, a
  width not yet measured, NARROW: off) and test_gnuradio.py (a 10.2 kHz station: 10.2 to 12.5
  kHz at about -4 dB re 5.1 to 7.4; nothing on an 8 kHz station).

  Renamed the AM enhancer (December 2026, the owner: it fits better than "restore"), and with
  the Wide key on, on a station that sends all of the Wide filter's 12 kHz (plenty in North
  America do), it goes on from 12 to 15 kHz, made from 6 to 9 kHz the same way: one step of 3
  kHz, the owner's call (two steps, 10.2 to 15, had sounded "a little chincy"). A station counts
  as 12 kHz wide when the weaker of its two sides still stands 3 dB over the noise past it in the
  Wide filter's outer kilohertz (11 to 12 kHz against 12.5 to 13.5, the channel filter's droop
  there taken out), in 60% of the readings of 3 s, read only with the Wide key on, the station's
  width set at 10.2 kHz and no neighbour 10 kHz away (its sidebands would fill both). The
  settings file keeps its old key (am_restore). Tests: test_am_width.py (12 to 15 kHz with the
  Wide key on a 12 kHz station, faded at 30 dB as before, 10.2 to 12.5 with it off; the 12 kHz
  reading on a 10.2 and a 12 kHz station, with the Wide key off, and beside a neighbour).
- [x] Bass as FM plays it (December 2026). Two first-order high-passes at 60 Hz (one against the
  carrier's DC, one for the stereo pilot) cut 40 Hz by 10 dB and 60 Hz by 6 dB, where the owner's
  Stereo Tool program runs 14 dB over the mids ("bass on AM is a bit weaker than FM"). Now one
  Butterworth high-pass at 30 Hz and a notch at each stereo pilot (25 Hz C-QUAM, 15 Hz Kahn,
  4 Hz wide), the same on L+R and both L-R decoders so the separation holds: -1.4 dB at 40 Hz,
  -0.3 at 60, the pilot over 40 dB under a 30% tone (17 dB before). No bass boost: AM's bass was
  all there, only filtered off. Test: test_gnuradio.py (40, 60, 100 Hz within 2 dB of 1 kHz).
- [x] A tuning mute (December 2026). Stepping 750, 740, 730 kHz played "a loud crash in between
  stations": an RTL goes on sending the old frequency for a while after a retune, and the new
  station arrived as a step the carrier estimate took time to follow (from a weak station to
  one 40 dB stronger, a burst 23 dB over the new station), and an empty channel's noise played
  at full until its C/N was read. Now the sound mutes at the retune and comes back once the
  new frequency is really there: the band in the wideband snapshot has moved by the tuning
  step (or, with a step too big or a band too empty to see, the carrier's level jumping 6 dB;
  1.5 s at most), then 0.1 s for the carrier estimate and a first C/N reading, then a fade in
  over 0.15 s; the measurements start then too. Test: test_gnuradio.py, a band with an RTL's
  0.3 s lag (weak to strong, strong to weak, onto an empty channel: the loudest 20 ms within
  2 dB of where it settles; the old code +33, +31 and +68 dB).
- [x] A hum filter (December 2026): radio/hum.py. The owner's recording carried 120 Hz at 2.6% of
  full modulation, 240 Hz 1.9%, 360 Hz 0.9% (60 and 180 Hz weaker), on all four stations in it,
  on the envelope and the phase alike: the dongle's supply (a laptop charger), not the stations.
  The finder watches L+R at 4 kHz (8 s windows, 0.125 Hz bins, every 2 s) for steady lines at
  the harmonics of 50 or 60 Hz, each within 0.1 Hz x its harmonic number of where the mains
  puts it (a bass note held at 49.7 Hz fooled a looser search), needing the line at twice the
  mains and another, none over 15% modulation (so a 1 kHz test tone, 20 x 50 Hz, isn't hum);
  then six notches 2 Hz wide on the strongest, the same on L+R and L-R. On the owner's audio it
  finds 120, 240, 480, 720, 840 and 900 Hz at 59.98 Hz after 12 s; the notches stay from station
  to station. Now and then one lands on a harmonic with no hum on it (the noise there passing
  for a line): 2 Hz wide, it takes nothing audible. Settings > AM clean-up > HUM FILTER (on);
  a HUM lamp in the Advanced window. Tests: tests/test_hum.py (no GNU Radio) and test_gnuradio.py
  (60.000 Hz found in 12 s, the hum 64 to 75 dB down, the tone untouched). Better still, on the
  bench: the laptop on battery, or the dongle on a powered USB hub away from the charger.
- Tried and set aside: combining the two sidebands frequency by frequency by their quality,
  the AM counterpart of FM's CMA equalizer. Synchronous detection already averages both
  sidebands, so a fade notch in one only halves that frequency, and the combiner came out
  worse (-16.6 and -21.2 dB), or no better at 20 dB C/N. It could still pay where one sideband
  is much noisier than the other.
- Wanted from the bench: 20 s recordings with `blanker_check.py --secs 20` (about 38 MB) of a
  station in its mush zone at night, and of a station with neighbours 10 kHz away on both
  sides, to replay here through the real receiver, before and after.

## Phase 6C: A code review, less CPU, and other SDRs

Asked for in December 2026, after a long run of features: a step back to tidy up, then more
hardware. They go together: the review decides how the receivers open their hardware and at
what rates, which is most of what another SDR needs.

- [ ] A full code review: every module read through for what's grown tangled as features were
  added. Survey done (December 2026): the measurements, findings and the plan are in
  docs/CODE_REVIEW.md, where its steps are ticked off as they land. The original brief, what to
  look for: long functions in `radio/ui/app.py` (about 3,100 lines: the tuning,
  presets, recorder and display logic could be modules of their own, as the Settings and
  Advanced windows already are), settings reading and writing in one place with one table of
  keys, repeated code between the AM, HF and narrow FM receivers (their front ends are much
  alike), names and comments that no longer match, dead code. No change in behaviour: proved
  with the trace tool and pixel-for-pixel screenshots, as the Phase 2 split was.
- [x] Less CPU. Measure first (per block: GNU Radio's performance counters, or timing the
  Python blocks), then the cheap wins before any porting. Done December 2026 as the code review's
  step 6 (docs/CODE_REVIEW.md, with the figures): FM at 960 ksps, its echo canceller resting while
  OFF, AM's and HF's blocks called in bigger pieces, the scope screen a third cheaper and idle
  when it can't change; no C++ needed so far. The plan as written:
  - the Python blocks (blankers, sync AM, hiss reduction, hum, the meters) are numpy, but a call
    costs per call and per copy: bigger pieces, fewer copies, float32 throughout
  - decimate earlier and run filters at the lowest rate that holds the signal (FM at a lower
    sample rate was the big one: 2.4 Msps was 2.5 times the others; done December 2026, as the
    code review's step 6)
  - the window: the displays already redraw only when what they show changes; measure the
    meters, the scope and the Advanced window's readings, and take no readings for a unit
    that's hidden
  - what's left hot after that can move into C++: an out-of-tree GNU Radio module (gr-modtool)
    for the blocks now in Python. That means a compiled package for Windows and Linux to
    build and ship, so only for what measuring shows is worth it.
- [x] Other SDRs: the HackRF One and the Airspy HF+ Discovery (December 2026; the owner's call to
  do both at once, the HackRF being on the bench and the HF+ still to come). `radio/devices.py`:
  a device setting (Settings > Device, `--device` on the command line, `rx_check.py --device`,
  `tests/cpu_receivers.py --device`) that the receivers' one source opener uses. Another device
  stands in through a front end that hands the receivers exactly what an RTL-SDR would (960 ksps
  centred where they tune) and answers the same ten calls, so the receivers are unchanged and an
  RTL-SDR's path is too (the trace identical). Each device's coverage is checked before tuning
  ("NOT ON THE AIRSPY HF+"), AM and HF tune HF directly on it (no direct sampling, no
  upconverter), the S-meter has two calibrations per device, and each starts from a gain of its
  own. `tests/test_devices.py` runs FM, AM and SSB on a pretend HackRF and a pretend HF+: the
  stations heard as cleanly as through an RTL path.
  - HackRF One: 1 MHz to 6 GHz, 8 bits like the RTL-SDR and no preselector, so strong stations
    overload it as they do the RTL, and it's weak below about 10 MHz. It runs at 2 Msps by
    default (the owner's rate; its makers advise 8 and up, since its narrowest analog filter is
    1.75 MHz and lower rates let a strong station 1.5 MHz away fold back: Settings > Device >
    HackRF rate, 2, 4 or 8). Its centre spike: tuned 640 kHz above where the receiver asks and
    shifted back, the spike lands outside the band kept, 78 dB down; 4 and 8 Msps come down to
    2 in one cheap step, then 12/25 to 960 ksps, flat to +/-350 kHz. Its two gain stages from
    one table of totals (the LNA, 0 to 40 dB in 8s, about two fifths; the VGA, 0 to 62 in 2s).
    The RF amp (+14 dB) is never switched on unless Settings allows it, and then only at the
    top of the table: the owner's amps have died, and with the amp off the signal goes around
    it. (osmosdr's plain set_gain() is the amp, and the receivers used to call it with the
    R82xx's values: never now.) No hardware AGC: the AM receiver's tuner AGC holds 56 dB. FM
    through it: about 87% of a core at 2 Msps against 70% on an RTL, 115% at 8 Msps (the front
    end hands on 34 ms lumps, as a dongle would; left to itself it passed on small pieces and
    every block after it ran that much more often). It's half-duplex: while it receives, the
    bench's test signals come from another device.
  - Airspy HF+ Discovery: 0.5 kHz to 31 MHz and 64 to 260 MHz (some sources give 60; the safer
    edge), its own AGC always: gr-osmosdr gives it no gain controls at all (no attenuator, no
    LNA, no AGC switch, in any version), so its gain is never known and the S-meter can't be
    calibrated on it. 912 ksps (or its highest rate under 960), resampled up to 960 ksps.
  - For the bench: the HackRF on FM, shortwave and 2 m, its rates and the amp left off; the
    tuner AGC's ceilings on it (`devices.AGC_MAX`, a first guess: FM 64 dB, the others 80); the
    Clip reading through the front end (its filters soften the rails). The HF+ once there's one.
    On the bench (December 2026): the HackRF works fine, and on medium wave it's as weak as
    expected (no preselector, 8 bits, poor below about 10 MHz), worse than the owner hoped. An
    Airspy HF+ Discovery is on his list, and maybe Airspy's passive loop antenna (the YouLoop).
  - [ ] The HF+'s attenuator, LNA and AGC switch: SoapySDR (driver=airspyhf) has them where
    osmosdr hasn't. Its preselector and dynamic range are why to have one, so worth it once one
    is on the bench.
  - [ ] Others as asked: Airspy R2 and Mini, SDRplay (through SoapySDR).
- [x] The sound card's cushion, and samples the dongle drops said out loud (December 2026). The
  owner heard more "aU" (the sound card running dry), loud pops now and then, and dropouts with
  nothing in the terminal, on AM, with a transmit flowgraph running beside it. Measured here,
  the owner's recordings through the real AM receiver and the real window (a sound card that
  only timed what it was given): from before the code review to now the receiver's own
  lumpiness was the same (about 80 ms with a steady feed; 160 to 200 ms with the dongle's own
  136 ms lumps), its CPU lower, and no setting of a filter made a click (re-tuning GNU Radio's
  narrow IIR notches leaves nothing to hear). But a sound card that starts with nothing in hand
  fell 46 ms behind without the window and 65 to 89 ms behind with it, before the review as
  now: runs dry, a click, and on a busier computer more often. So now every receiver hands the
  sound card 0.2 s of silence the moment it starts (AUDIO_CUSHION_S: GNU Radio's delay block,
  raised once running, hands on that many zeros at once and then keeps that far ahead), and the
  sound card stayed 100 to 144 ms ahead with the window running, 125 ms without, where it
  had run dry; it costs 0.2 s more delay, which the meters' sync to audio counts. And samples
  the dongle drops (an RTL-SDR does so silently when the computer falls behind) are counted
  against the clock and said in the terminal, each time 0.3 s more have gone missing, so a
  dropout with nothing logged says so now. Tests: test_gnuradio.py (each receiver's sound card
  0.2 s ahead, the meters waiting for it), test_watchdog.py (all samples arriving: nothing
  said; 90%: said every 3 s or so; a recording playing behind: nothing said).

## FM on the road (December 2026)

Three IQ recordings the owner made in a moving car (the first usable ones) showed what FM's
helpers were missing. None of the three clips.

- [x] Echoes 20 and 57 us late, changing within milliseconds (98.1, near Clayton GA): the old
  sample-by-sample equalizer never engaged. Now `radio/fm/echo.py` solves for its filter outright
  every 2 ms, and is judged by the noise in the composite's empty stretches.
- [x] Static cut never fired on that recording: it compared the noise with its own recent average,
  so steady static was normal to it. Now `radio/fm/static.py` repairs the clicks and turns down
  what is mostly noise, band by band, in L+R and L-R.
- [x] Both run in processes of their own (`radio/fm/helper.py`): in the receiver's, Python's one
  thread at a time couldn't keep up.
- [ ] Bench and road: how it sounds, and whether the Linux laptop and Windows keep up. On the
  owner's Windows 11 laptop FM dropped out on battery with the window in the background. Windows
  spares processes that play sound, but the two helpers play none, so it probably slowed them;
  now every process of the radio's asks for full speed (`radio/winpower.py`). To confirm there.
- [x] Static cut a shade gentler: the owner found it worked well but took some of the level with
  the static. On weak signals it did (up to 3 dB off the stereo, 2 off the treble, in the worst
  moments): its gain went for the least error, which turns program down with noise. Now it keeps a
  band as loud as its program was, and only falls away where there's hardly any program. On his
  recording of it (104.9), the stereo's loss went from 0.8 dB (1.7 at worst) to 0.3 (0.7).
- [x] The echo canceller, switched off while it was working, stayed in on its last taps (the owner
  saw its response in the Advanced window): AUTO's judge put it back each time. Now OFF fades it
  out in 20 ms, and the response reads flat whenever it's out.
- [x] Crosby and the echo canceller. On the owner's recording of his Crosby transmitter (90.5, December
  2026) the canceller, switched ON, took the subcarrier from 49% to about 37%; AUTO stayed out. With
  an echo added to the recording (20 us, 6 dB down) it's worth it: without the canceller the radio
  blends to mono. So AUTO now comes in on Crosby too, but only when it takes 3 dB off the noise.
- [x] The Enhance key (the owner's): every enhancement off at once, on any band, and back as set.
- [x] FM's CPU: the blocks after the echo canceller, static cut and noise reduction are woken every
  20 ms, not every 5 to 10. Most of FM's CPU was GNU Radio's waking of a hundred blocks: 80% of a
  core became about 54 (the helpers aside), the sound card still about 150 ms ahead. Putting Crosby's
  and BTSC's decoders to sleep on pilot stereo was the idea first; it would have saved about 6.
- [ ] FM's AGC stops at 19.7 dB of gain, too little for a weak station: 97.1 came in at -24 to
  -37 dBFS, and 104.9 in a second recording at -41 to -48, with the noise floor set by the dongle's
  8 bits, not the air (both at that limit)

## Phase 6D: A radio anyone can use (accessibility)

Asked for in December 2026: a radio that's easy to use with impaired sight or hearing. Nearly
every radio, and almost every software radio, overlooks this. The pieces fall into three groups:
seeing the window, using the radio without seeing it, and following it without hearing it. Every
one is optional: with none of it switched on, the radio stays as it was.

What the standards say. No accessibility law requires anything of a hobby radio program:
- The ADA is about public services and places of business, not products.
- Section 508 binds what the US government buys.
- Europe's EN 301 549 does the same there.
- The European Accessibility Act (from June 2025) lists computers, phones, e-readers and the
  like, not radios.

They all point at the same yardstick, though: WCAG 2 (the Web Content Accessibility
Guidelines), applied to desktop software through the W3C's WCAG2ICT notes. Level AA is the
target worth taking:
- text at least 4.5 times as bright as its background, or the reverse (3 times for large text,
  meter bars and controls)
- nothing told by colour alone
- everything usable without a mouse
- text that can be enlarged
- nothing that flashes more than 3 times a second

Tests can check most of this on every theme. The owner's aim (December 2026): meet or exceed the
standards wherever it's possible, though nothing requires it.

**Seeing the window** (low vision, colour blindness)

- [x] Colour themes in place of 49 swatches. Settings > Colours had a swatch for every lit
  element of the three displays (25 on the tuner, 21 on the monitor, 3 on the scope screen):
  too many to set by hand. Done (December 2026): a THEME row sets them all at once, CLASSIC (the
  blue-green of before), AMBER, GREEN, BLUE, WHITE, COLOUR-SAFE and HIGH CONTRAST (`theme.THEMES`,
  each from a few colours: lit, hot and the scope's three). The swatches stay under the themes
  for anyone who wants to change one colour, and a colour changed on top of a theme is kept for
  that theme alone, so trying another loses nothing (THEME'S under a display puts it back). The
  settings file's `colors` stays CLASSIC's, as before themes, so an older copy still reads it.
- [x] High contrast. Done (December 2026) as the HIGH CONTRAST theme: white, with warnings in
  orange (white and yellow came too close for blue-yellow colour blindness), on dark glass with
  nothing else on it. No unlit segments showing through, no reflections, no glow, and no mesh or
  filament wires: the lit elements are flat, the meters solid bars. The panels go black with
  white printing (a BLACK finish, chosen for you while the theme is, the Finish and Glass glow
  settings set aside until another theme). Lit elements at 8.2 to 1 or better on the glass
  (AAA asks 7), 15 to 1 as drawn. Still its own dark grey: the Settings and Advanced windows
  (with the larger text below).
- [x] Colour-blind friendly themes. The window's one meaning-by-colour is the "hot" colour (REC,
  OVER, L/R above 0 dBFS, MOD above 100%) against the display's own. Done (December 2026):
  `tests/test_themes.py` simulates the three kinds of colour blindness (Machado 2009, full
  severity: protanopia, deuteranopia, tritanopia) and measures how far apart hot and lit stay
  (CIELAB dE). Every theme keeps them apart by 20 or more for every kind (CLASSIC: 39 at its
  closest), COLOUR-SAFE (sky blue and orange) by 92 or more, HIGH CONTRAST by 59. And nothing is
  told by colour alone already: REC and OVER are words, and the bars' hot zones start at the
  scale's 0 and 100.
- [x] Contrast throughout (WCAG AA), done December 2026, checked by `tests/test_themes.py` for
  every theme and finish where the window's reflection on the glass is brightest. Lit elements
  4.5 to 1 or better on the glass, and 3 to 1 against their own unlit segments. The scope's
  scale lines at 3 to 1 (CLASSIC's were 2.0: a little brighter now). The panels' printing at 4.5
  to 1 where each plate is brightest, the softer notes included: they were 3.0 to 4.4, now a
  little darker on silver and champagne and lighter on gunmetal and woodgrain.
- [x] The glass glow washed colour out (the owner, December 2026: it blew out the colour and
  made things too bright). The cause: every display clipped red, green and blue at full each on
  its own, after adding the glow on top of the lit elements themselves (and each element's own
  near glow took it past full even with the glow at 0). A bright element's strongest colour
  stopped at the ceiling while the others kept rising, so teal went white, amber yellow and red
  pink. Done: `art.light_image` eases a pixel past 200 toward full with its three colours
  scaled together, so a colour keeps its hue at any glow; the tuner, monitor and Bands & Modes
  displays and the scope screen all draw through it. On the lit elements at the default glow
  (0.8): the colour's drift (of 1) teal 0.22 to 0.006, amber 0.28 to 0.05; pixels washed to two
  colours at full, 74% to none. The halo around the elements is as it was. About 1 ms a frame.
- [ ] Larger text everywhere. Settings > Panel > Size already scales the main window, but the
  Settings and Advanced windows' lettering is fixed at 8 and 9 points (31 places). It should
  follow the size, so those windows grow with it.

**Using the radio without seeing it** (blind and low-vision listeners)

- [ ] The radio speaks. It tells you:
  - what's tuned: frequency, band, mode, and the station's name from RDS or a preset
  - RDS text on request
  - the signal in words ("strong and clean", "weak, some noise") and in S units
  - settings as they change, and messages ("not on the Airspy HF+")

  The radio's own audio dips under speech. Speech is short, and a new announcement cuts off
  the old one. While tuning, the frequency is spoken once tuning stops, not at every step.
  - Whose voice: the listener's own screen reader when one is running (NVDA, JAWS, or Orca
    through speech-dispatcher on Linux), with its own voice and speed. Most blind computer
    users have theirs set just so. Without one: the system's voice (SAPI on Windows,
    speech-dispatcher or espeak-ng on Linux), or Piper (natural-sounding voices, offline; its
    maintained version is GPL-3.0, as this radio is).
  - Screen readers can't see this window today. Tk 8.6 (Ubuntu 22.04's, and radioconda's) shows
    them none of its buttons or displays, so the radio has to speak for itself. Tk 9.1 adds
    screen-reader support (`tk accessible`). Once Python and radioconda ship it, label every
    control and display for it, so a screen reader can also find its way around the window.
- [ ] Voice commands, at the level of Alexa, not an LLM. Things like "tune to 96.1 FM", "set
  the mode to AM", "set the filter to 5 kHz", "what station is this", "read the RDS", "how's
  the signal", "volume up", "store this as preset 3".
  - Recognition: offline, held to the radio's own vocabulary. Vosk fits: Apache 2.0, small
    models of about 50 MB, Windows and Linux, and it can be limited to a list of words and
    phrases. That makes it far more accurate on commands than open dictation.
  - Understanding: a small grammar that turns the words into an action. It has to handle:
    - numbers as people say them: "ninety-six point one", "nine six one", "fifteen forty" on
      AM, "one forty-six point nine four" on 2 m, "seven two hundred" on shortwave
    - units, bands and modes, with their other names ("medium wave", "broadcast band")
    - presets by number or by name

    The commands come from the same table the keys use, so nothing exists only by voice.
  - Listening: a push-to-talk key, not always listening. The owner's idea (December 2026): the
    spacebar, then a short chime, then the command. A USB foot switch or a remote's button
    could do the same. The microphone would hear the radio's own audio, so the radio mutes while
    the key is held. It answers in speech ("96.1 FM, stereo, strong signal"). A wake word
    ("Radio, ...") can come later.
  - A real tuning knob: a USB knob (the inexpensive volume knobs that act as a keyboard, or a
    MIDI controller) turns the dial as on a radio, and the frequency is spoken when it stops.
    For a radio, a knob may be the most natural control of all.
  - The keys there are now stay, and say what they did.

**Following the radio without hearing it** (deaf and hard-of-hearing listeners)

- [ ] Captions. Speech-to-text on the demodulated audio, shown large in a captions window or
  on the tuner's dot matrix (RadioText's row), a second or two behind. Talk radio, news, sports
  and amateur contacts caption; music doesn't.
  - Engines: Whisper-type models (faster-whisper, whisper.cpp: MIT licence, offline) are
    accurate on broadcast speech but heavy, a small model beside FM's 78% of a core. Vosk's
    larger models are lighter and less accurate. Measure both.
- [ ] Music or speech. A detector (on the audio's rhythm and spectrum) so music isn't captioned
  as nonsense. While music plays, show what it is instead:
  - RDS RadioText already shows what many FM stations send, often the title and artist.
    RadioText Plus (RT+) tags tell which is which: decode them and show them so.
  - RadioDNS (ETSI TS 103 270) looks a station up from its RDS PI code and frequency, and
    gives its logo, schedule and services from the station's own servers. It needs the
    internet, and in North America it's patchy (some group owners, some NPR stations, 250-odd
    stations through one provider in 2017). Use it where it works.
  - Fingerprinting the audio, as music-recognition apps do, needs a commercial service with an
    account, and sends clips of audio away. The open one (AcoustID) is for whole recordings,
    not a snippet off the air. A last resort, if at all.
- [ ] Alerts as text. NOAA Weather Radio's SAME header gives the alert's type, area and times
  (a short data burst, the same header broadcast stations send in an Emergency Alert System
  alert). Decode it and show it, with the 1050 Hz alert tone shown too, and speak it for blind
  listeners. The display flashes for an alert no faster than WCAG allows. The narrowband FM
  receiver already plays weather radio. This is header data only: nothing to license.
- [ ] Listening with hearing loss: a speech lift (1 to 4 kHz) beside the tone controls, mono
  on request, and a steady level (the loudness work already helps).

**Done means used.** Tried by people who would use it (blind and deaf listeners, hams and
shortwave listeners among them) before it's called finished.

## Phase 7: Amateur digital modes

- [ ] Automatic identification of digital signals. Each system has its own modulation, symbol
  rate and fixed frame-sync pattern (D-STAR, DMR, System Fusion, P25, NXDN, M17 and others),
  so the radio can say which one it's hearing. It can also show the callsign or IDs from the
  frame headers even where the voice can't be decoded.
- [ ] Open modes first: M17 and FreeDV (both use the open Codec 2 voice codec), APRS / AX.25
  packet, POCSAG paging; FT8, FT4, WSPR, RTTY and PSK31, using existing open decoders where
  they fit
- [ ] Voice on D-STAR, DMR, System Fusion and NXDN uses DVSI's proprietary AMBE codecs (P25
  uses IMBE). Decoding it raises the same kind of patent and licensing question as HD Radio,
  so identification and header data only until that's settled. Talked over in December 2026:
  the way that keeps this repository clear is to leave codecs out of it altogether. The radio
  can hand the demodulated bits to a decoder the listener installs themselves (an add-on, as
  PMDS is, or an outside program such as DSD-FME), or to a licensed DVSI hardware vocoder
  (ThumbDV and similar, AMBE-3000 chips): that route is licensed, and the radio would only
  carry the serial protocol.

## Back burner: DRM and HD Radio

- DRM: decode with an existing open decoder (Dream) fed from the HF front end. Its audio
  codecs (AAC, xHE-AAC) have their own licensing questions to check.
- HD Radio (NRSC-5): an open decoder exists (nrsc5), but there are IP and licensing concerns to
  settle first. The hard part is blending: lining up the analog and digital audio, which no
  software radio does well.
- So these fit later, the work from Phase 2 on should keep to these rules:
  - the audio output can take audio from an outside decoder
  - the analog path gets an adjustable, measurable delay
  - wide enough IQ stays available (HD Radio needs about 400 kHz around the FM carrier)

No waterfall is planned: this stays a traditional-looking radio, so the receivers only need as
much bandwidth as the station and the measurements take.

## Open questions for the owner

None at the moment.
