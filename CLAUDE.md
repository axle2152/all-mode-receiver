# all-mode-receiver project notes

A software radio for an RTL-SDR dongle on GNU Radio, with a hi-fi tuner face (Tk + Pillow)
and a monitor unit of broadcast-grade meters. Today AM and FM broadcast, shortwave, SSB, CW,
synchronous AM and narrowband FM; headed for SCA, accessibility (a radio that
speaks, takes spoken commands and captions what it hears) and amateur digital modes (see
`docs/ROADMAP.md`).
Owner: Michael Foley, KK4EKN (GitHub axle2152).

## Where things are

- `quartz_tuner_ui.py`: the launcher people run (its docstring is the user's guide to the
  keys). It only calls `radio.ui.app.main()`, after answering `--help` from `radio/ui/cli.py`
  (the options, the bench tools and the tests) without loading GNU Radio.
- `radio/`: the package. `receiver.py` is the base every receiver derives from (dongle and
  sound-card openers, lost-dongle watchdog, tone controls, add-on hook, the tuner AGC narrow FM
  and HF share, and `ChannelReceiver`, what AM, HF and narrow FM share: 960 ksps in, a 48 kHz
  channel, volume and mute, snapshots, the sound card's lag; the attributes the window reads
  from any receiver, at "none" for one without them); `am.py`, `fm/`, `nfm.py` (narrowband FM: squelch, CTCSS, tone squelch) and
  `hf.py` (SSB, CW, synchronous AM, switched without a restart; its AGC in `agc.py`) are the
  receivers (GNU Radio top blocks); `sync.py` the AM receiver's synchronous detection (its level,
  numpy, tested without GNU Radio, in a Python block); `blanker.py` the impulse and noise blankers AM and HF share
  (a numpy core, tested without GNU Radio, in a Python block; the noise blanker predicts the
  band, so test it on a band with strong stations, not one station in noise; its glitch gate for
  AM stereo asks what C-QUAM can send, |L-R| no more than 2 - |envelope - 1|, so test it on a
  heavily processed station too, whose troughs reach a few percent of the carrier with the
  phase near 90 degrees, as is legitimate); `nr.py` the AM
  receiver's hiss reduction (told its noise from the C/N reading, numpy, tested without GNU
  Radio) and `hum.py` its hum filter (finds mains hum lines in L+R; the notches are GNU Radio
  biquads in `am.py`); `ui/bandplan.py` the bands, modes and filters behind the
  Bands & Modes unit (a dot-matrix menu display, `vfd.MenuVfd`, with soft keys), for seven
  regions (Settings > Region: `set_region` swaps `BANDS`, `BY_KEY` and `HOME`, so read them
  through the module; settings keep any region's band keys, `ALL_KEYS`); `meters.py` the read-only metering taps; `addons.py` finds installed add-ons;
  `recorder.py` recordings: IQ playback in place of the dongle (`played(cls, path, meta)`
  overrides `_make_source`), the audio writer (MP3 with the optional `lameenc` package, else
  WAV, on a thread of its own) and the disk reserve. The receivers' recorders
  (`start_iq_recording`, `start_audio_recording` in `receiver.py`) join the flowgraph only while
  recording, through `lock()`/`unlock()`: traces unchanged, but GNU Radio's sample counters
  start again from zero each time (the watchdog takes any change as samples arriving).
  Playback hands the receiver the RTL's own 136 ms lumps (`RTL_LUMP`): a throttle's steady
  trickle had the Python blocks called many times as often (FM playback took twice the CPU);
  `devices.py` the radios the samples can come from (Settings > Device, `--device`): an RTL-SDR
  through osmosdr as ever, a HackRF One or an Airspy HF+ through `DeviceSource`, a front end
  that hands the receivers what an RTL would (960 ksps centred where they tune, answering the
  same ten calls); which device is in the osmosdr arguments (`hackrf=0`, with our own `x_rate`
  and `x_amp` keys taken out before osmosdr sees them). Its facts (coverage, gain tables)
  import without GNU Radio; the receivers keep `device` and `own_gain` as class defaults and set
  them only for another device, so an RTL's trace is unchanged;
  `ui/` is the window: `app.py` builds it, runs the receiver and ticks the displays; what it does
  is in mixins of `TunerApp`, a module each (the settings file `persist.py`, every setting one
  entry of its `SETTINGS`: key, attribute, default, check; tuning, bands and
  presets `tuning.py`; the tuner's display `display.py`; the Bands & Modes unit `bands_unit.py`;
  the Monitor unit `monitor_unit.py`; the recorder `recording.py`; the Settings and Advanced
  windows `settings.py`, `advanced.py`), sharing state as attributes of self; the window's
  tables in `tables.py`; displays, widgets, artwork, fonts, theme, constants in their own
  modules.
- `radio/squelch.py`: the squelch gates, in the signal path (a Python block): narrow FM's, on the
  discriminator's noise, and the AM receiver's (feature `am_squelch`, the air band and CB), on a
  carrier's line against the noise beside it. Each hears its channel `lag` samples before the audio
  reaches it (worked out from the chain's delays in `nfm.py`, `am.py`: keep it right). Never gate
  audio from `update_blend`: the dongle's lumps (136 ms) made a tail of up to 200 ms. With AM's on, `am.py` runs the carrier average fast and keeps the last transmission's C/N.
- `radio/fm/echo.py` (echo canceller) and `radio/fm/static.py` (static cut): numpy only, tested
  without GNU Radio, each run by `radio/fm/helper.py` in a process of its own (in the receiver's
  process Python's lock made FM fall behind real time). A helper that fails says so once and the
  signal passes on unchanged, equally late. `tb.close()` ends them. Windows slows background
  processes on battery unless they play sound, and the helpers play none: each process asks for
  full speed itself (`radio/winpower.py`). RDS, snapshots and add-ons get
  the composite without static cut.
- `radio/fm/sca.py`: SCA, the programs on 67 and 92 kHz subcarriers (numpy, in a Python block;
  `tests/test_sca.py`): listens for both always, plays one in place of the main program (feature
  `sca`; the window's `_sca*` in `bands_unit.py`). Built on simulated stations; works well on the
  owner's (January 2027).
  It hears the composite as received and as the echo canceller made it, and plays the better: in
  noise the canceller trims the channel's edges, subcarriers with them. As
  received is its own path in `receiver.py` (480 ksps, `_sca_taps`), not the main channel's.
- `rx_check.py`: runs a receiver without the window and reports per-stage sample counts and a
  verdict. First thing to ask for when a receiver misbehaves on a machine you can't see.
- `blanker_check.py`: records a few seconds of a noisy frequency from the dongle and reports the
  stations, the pulses (height, length, spacing: power-line rhythm) and the crackle each blanker
  setting leaves; `--replay blanker_check.cs8` runs a recording here. Ask for it when the
  blankers don't help on the bench.
- `tests/`: tests that need neither GNU Radio nor a dongle. `tests/standin/` is a stand-in
  for GNU Radio and osmosdr that the tests put first on the path; it pretends a dongle is
  sending samples, and with `STANDIN_TRACE=1` it logs every block, connection and call.
- `docs/ROADMAP.md`: the phased plan. Tick items off and add notes as work lands.
- `docs/CODE_REVIEW.md`: the December 2026 review (sizes, where the CPU goes, findings) and its
  step-by-step plan, ticked off there as steps land. `tests/cpu_receivers.py` measures a
  receiver's CPU (the process, each Python block, GNU Radio's counters): before and after any
  CPU work, on the same machine.
- `docs/ADDONS.md`: the add-on interface. Add-on packages declare themselves in `setup.py`:
  Ubuntu 22.04's pip builds with setuptools 59.6, which can't read `pyproject.toml`'s
  `[project]`. That pip needs `--user --no-build-isolation -e`; a newer pip `--user -e` (plus
  `--break-system-packages` on Ubuntu 23.04+). `crosby_check.py` prints the right one.
- `addons/crosby/`: the Crosby FM-FM stereo add-on (1958), a package of its own (installed with
  `pip install -e addons/crosby`), public, and the worked example of an FM stereo add-on. Its
  `test_crosby.py` runs it through the real FM receiver in GNU Radio; `crosby_check.py` is
  the bench check to ask for when it doesn't play Crosby (verdict in plain words; `--record`
  saves raw IQ that `--replay` plays back here through the real receiver).
- `addons/btsc/`: the BTSC (analog TV sound) stereo add-on, built the same way, with
  `btsc_check.py` and `test_btsc.py`. Its dbx-TV expander (`btsc_stereo/dbx.py`, numpy and
  scipy only) is the inverse of the reference transmitter in gr-flowgraphs/ntsc-btsc-tx.
  Needs scipy (GNU Radio recommends it on Ubuntu; radioconda has it).

## How the pieces talk

- Add-ons: a retune resets them twice (at once, and when the receiver's tuning blank,
  `_blank_until`, is over): PMDS's decoder starts over only at its next samples, and its report
  in between is the old station's. The window shows station data (RDS or an add-on's) through a
  dropout and drops it after `STATION_HOLD_S` out of sync.
- Add-ons: AM's hear the channel, FM's hear the composite. An FM add-on with
  `stereo_decoder()` joins the stereo matrix; its L-R plays only with no 19 kHz pilot and while
  it reports `stereo`. Without add-ons the FM receiver builds and calls exactly what it did
  before (prove it with the trace tool).
- A receiver declares `BAND` and `FEATURES` (listed in `radio/receiver.py`). The window calls
  the common interface on any receiver, and a feature's methods only when the receiver has
  that feature (`tb.has('am_width')`); building windows before a receiver runs, it asks
  `radio.ui.backend.band_has()`. No `hasattr` probing and no do-nothing stand-ins: a new
  mode is a new `Receiver` subclass that declares what it can do.
- Settings files live beside `quartz_tuner_ui.py` (`radio.TOP_DIR`), never inside the package;
  recordings in `recordings/` there by default (Settings > Recorder), ignored by git.
- The window's recorder (`app.py`, `_rec_*`): a recording attaches to `_live_tb`, set by the
  backend thread once a receiver has started and cleared before it stops, both under
  `_rec_lock`; `_rec_attach` carries a recording into the next receiver. While IQ records,
  `_iq_locked()` refuses anything that would retune the dongle.
- The Enhance key: the window sends an enhancement's setting through `self._enh(name)`, never the
  attribute itself, so the key can bypass it. A new enhancement joins `BYPASSED` and
  `_apply_enhancements` in `app.py`. Test that it switches off while it's working, not only from the
  start: the echo canceller once stayed in after OFF, its AUTO judge putting it back.
- `fonts.UI_FAMILY` and `fonts.FACE_FONT` are reassigned at start-up (Nimbus Sans): read them
  through the module, never `from .fonts import UI_FAMILY`.

## Must run on

- Windows (radioconda) and Ubuntu 22.04 or newer. On 22.04 that means Python 3.10, Pillow
  9.0 (no `getlength` on the bitmap font, no `Image.Resampling`), Tk 8.6, numpy 1.21 and
  GNU Radio 3.10.1. Fonts: Windows fonts first, then Nimbus Sans, Liberation or DejaVu.
  GNU Radio 3.10.1 lacks some Python methods 3.10.9 has (a PLL's `get_frequency()`), and its
  `hier_block2` reaches its own methods through `__getattr__`: a stand-in block with a
  catch-all `__getattr__` must ask `self._impl` first.
- The runnable scripts stay executable (mode 100755) with Unix line endings
  (`.gitattributes`), so `./quartz_tuner_ui.py` works on Linux.

## Tests

Run before every commit:

    python3 tests/test_watchdog.py
    python3 tests/test_loudness.py
    python3 tests/test_am_width.py
    python3 tests/test_addons.py
    python3 tests/test_display.py
    python3 tests/test_themes.py          # colour themes and finishes: WCAG contrast, colour blindness, glow
    python3 tests/test_bandplan.py
    python3 tests/test_agc.py
    python3 tests/test_blanker.py
    python3 tests/test_nr.py
    python3 tests/test_hum.py
    python3 tests/test_fm_dsp.py          # FM echo canceller, static cut and their helper processes
    python3 tests/test_squelch.py         # the squelches; its second half needs GNU Radio
    python3 tests/test_sca.py             # SCA; its second half needs GNU Radio
    python3 tests/test_code.py            # the source itself: no undefined name, unused import, method twice
    python3 tests/test_window.py          # needs a screen; headless Linux: xvfb-run -a ...
    python3 tests/test_gnuradio.py        # needs GNU Radio (apt install gnuradio gr-osmosdr)
    python3 tests/test_nfm.py             # needs GNU Radio; narrow FM on a pretend repeater
    python3 tests/test_hf.py              # needs GNU Radio; SSB, CW, sync AM on pretend signals
    python3 tests/test_devices.py         # needs GNU Radio; the receivers on a pretend HackRF and Airspy HF+
    python3 tests/test_blanker_rx.py      # needs GNU Radio; the blankers in the AM and HF receivers
    python3 tests/test_am_sync.py         # needs GNU Radio; AM synchronous detection in a mush zone
    python3 tests/test_recorder.py        # needs GNU Radio; IQ and audio recording, playback
    python3 addons/crosby/test_crosby.py  # needs GNU Radio; after changing radio/fm/ or add-ons
    python3 addons/btsc/test_btsc.py      # needs GNU Radio and scipy; the same

`test_window.py --fonts <folder>` limits the window to one folder of fonts (Ubuntu's basic
DejaVu set, or an empty folder). The stand-in tests and the trace tool ignore installed add-ons
(PMDS, Crosby): they test the radio alone and bring pretend add-ons of their own.

The owner's first usable IQ recordings (December 2026: 98.1, 97.1 and two of 104.9 from a moving car) are
in no repository: ask for them again for FM reception work. A refactor is proven with
`tests/trace_receivers.py`: record a trace of the old code (check it out with
`git worktree add`) and of the new, and `--compare` them. Identical means every block,
setting and connection is unchanged (against code from before a receiver was added, it
compares the sessions both have). A change that inserts blocks into a path: `--compare old new
--lift <block kinds>` takes them out and compares the rest. For the window, compare screenshots of the old and new
(both windows, AM and FM) pixel for pixel. Say what was compared in the commit message.

## PMDS: a separate add-on

- PMDS is the owner's own work, in its own repository, public since November 2026
  (github.com/axle2152/pmds). It stays a project of its own: no PMDS code here, and its design
  is documented there; here it's an optional add-on for the AM receiver, described only as far
  as the tuner needs.
- The AM receiver uses the PMDS add-on if it's installed and stays a plain AM radio, silently,
  if it isn't. The add-on interface (`radio/addons.py`, `docs/ADDONS.md`) is generic and names
  no add-on; the add-on lives in the PMDS repository (`pmds_addon.py`, installed with
  `pip install -e` of that folder) and registers itself through the `all_mode_receiver.addons`
  entry point. The PMDS repository keeps no copies of this one's tuner or receivers.
- The PMDS repository's `tests/test_addon.py` runs PMDS through this repository's real AM
  receiver in GNU Radio. Run it after changing `radio/am.py`, `radio/receiver.py`,
  `radio/addons.py` or the window's station display; keep the add-on interface stable.
- Sample rates: every receiver takes 960 ksps from the dongle (the RTL-SDR silently dropped
  samples at 2.4 Msps on the owner's bench); FM since December 2026, and its recordings from
  before (2.4 Msps) play resampled.

## Careful with

- The panels come in finishes (Settings > Panel > Finish: `theme.FINISHES`, the plates from
  `art.panel_plate`): draw printing, lips and wells in the finish's colours (`self._ink` in
  `app.py`), never in fixed ones, so they read on dark metal and woodgrain as on silver.
  The HIGH CONTRAST theme puts the panels in black while it's chosen (`_finish_now()`).
- The displays' colours come from a theme (Settings > Colours: `theme.THEMES`, expanded by
  `theme_colors`), with any swatch changed on top of it kept per theme (`theme_tweaks`; the
  `colors` property is the theme in use's; the settings file's `colors` stays CLASSIC's, as
  before themes). The owner's aim is to meet or exceed the accessibility standards (WCAG 2 AA,
  AAA for HIGH CONTRAST): a new colour, finish or printing has to pass `tests/test_themes.py`.
  A display turns its light into pixels through `art.light_image`, which eases a bright pixel
  toward full with its colour kept: never clip red, green and blue at 255 each on its own
  (that washed every colour toward white under the glow).
- The displays are drawn on whole pixels at 100% (the owner's wish: nothing soft at 1:1). The dot
  matrix's dots are 2 px, 3 px apart (`vfd.dot_grid`; other sizes snap down to whole pixels), a
  character 18 px: the tuner holds 31 a row, Bands & Modes 50 (five over each soft key, labels of
  four characters at most). Draw rectangles with `VfdBase._px_rect` (Pillow's own fills a pixel
  past the far corner), and give new layout values in whole pixels.
- The audio path must flow steadily. An FFT filter passes samples on in lumps of its FFT size
  less its taps (4501 taps at 48 kHz: a quarter of a second), and the RTL already delivers in
  136 ms transfers at 960 ksps; lumps much over AM's 64 ms leave the sound card short ("aU"
  under the window). Use plain FIR filters at a decimated rate in audio paths, and give a
  Python block 10 ms a call (`set_output_multiple`), or a plain FIR upstream has it called
  hundreds of times a second. `test_nfm.py` and `test_hf.py` check the flow. Every receiver
  hands the sound card `AUDIO_CUSHION_S` (0.2 s) of silence the moment it starts (`cushion_l`,
  `cushion_r`: GNU Radio delays raised once running; raised before `start()` they hand on twice
  as much), so the dongle's lumps don't run it dry; `audio_lag` counts it. Samples the dongle
  drops are said in the terminal (`_count_drops`; a recording's `live` is False).
- The HackRF's RF amp: osmosdr's plain `set_gain(g)` on a HackRF *is* the amp (on at 14 dB or
  more). `DeviceSource` sets gain by stage name ('IF', 'BB') and the amp ('RF') only when
  Settings allows it; never call the plain one on a HackRF. The owner's amps are dead.
- FM's CPU is mostly GNU Radio waking a hundred blocks, not their work: every block after a Python
  block is woken as often as it hands samples on. `ECHO_HOPS`, `STATIC_HOPS`, `NR_HOPS`
  (`radio/fm/blocks.py`) keep that at about 20 ms; larger saves more and runs the sound card's
  samples in hand down.
- FM: a rounder circle is no proof of better sound (any filter rounds noise, and trimming a weak
  subcarrier leaves a perfect circle too). Judge by the composite's empty stretches, both of them:
  a Crosby subcarrier reaches into the upper one. On Crosby the canceller costs the subcarrier a
  quarter of its level, so AUTO asks for 3 dB there (`WIDE_ON_DB`), not 0.7.
- A GNU Radio 3.10 top block has no `close()`: stop() and wait(), then drop the last reference
  (the window's backend does, with gc.collect()) to release the device.
- HD Radio (NRSC-5) and AMBE/IMBE voice (D-STAR, DMR, System Fusion, NXDN, P25): the owner has
  patent and licensing concerns. Don't add decoders for them without the owner's go-ahead;
  identifying the system and reading header data is fine.

## How the owner works

- New to git and GitHub. Explain git steps plainly and give exact commands.
- Machines: Windows (radioconda) and a Linux laptop (Ubuntu). Both update with `git pull`.
- Hardware is on the owner's bench, not in the cloud session: RTL-SDR receivers (a Nooelec
  NESDR among them), a HackRF transmitter. Bench and listening results come from there. IQ
  recordings so far: four from the car (December 2026). The Soapy HackRF sink runs only whole-MHz rates (2 to 20 Msps);
  a transmit flowgraph's rate variables must match the sink's (a stale 3.84 Msps once halved
  Crosby's deviation). The RTL-SDR clips often on medium wave (Clip % in the Advanced window).
- Merges pull requests on GitHub. After each merge, give the update commands for both
  machines (`git checkout main`, `git pull`; and in the pmds folder, the `pip install -e`
  again when its add-on changed).
- Wants a traditional-looking radio (no waterfall), with meters and visuals for casual
  listeners, broadcast people, and hams and shortwave listeners.
- README is written in plain language for a general reader; keep that tone.

## Testing in a cloud session

The cloud container is Ubuntu 24.04. What worked:
- Real GNU Radio for `tests/test_gnuradio.py` and the PMDS repository's
  `tests/test_addon.py`: `apt-get install -y --no-install-recommends gnuradio gr-osmosdr`
  (GNU Radio 3.10.9, system Python 3.12). `python3` may be another Python: run GNU Radio
  things with `/usr/bin/python3.12`. Python blocks in a hier block must stay referenced
  from Python, or the flowgraph segfaults on start.
- Test signals for FM: the receiver tunes 2 kHz off the station, and its DC canceller eats FM
  spectral lines that land within a few tens of Hz of 2 kHz: a whole-kHz tone (exactly), 997 Hz
  (its 2nd line 6 Hz away) or 1033 Hz on a loud enough tone. It looked like broken decoders
  twice. Use a tone whose multiples land at least 100 Hz from 2 kHz (1100 Hz: 2200), and tones
  that aren't harmonics of each other.
- The window: `apt-get install -y python3-tk python3-pil python3-pil.imagetk xvfb` and run under
  `xvfb-run -a`; `fonts-urw-base35` adds Nimbus Sans.
- Ubuntu 22.04's versions: `uv venv -p 3.10.12` with `pillow==9.0.1` and `numpy==1.21.5` for
  the tests that need no window (that Python's built-in Tk crashes under Xvfb). For the window
  with Pillow 9.0.1: a venv on the system Python 3.12 with Pillow 9.0.1 built from source
  (`uv pip install --no-build-isolation --no-binary pillow pillow==9.0.1`, after
  `apt-get install libjpeg-dev zlib1g-dev libfreetype-dev`). Limit fonts to Ubuntu's basic set
  with `tests/test_window.py --fonts /usr/share/fonts/truetype/dejavu`.
- Screenshots for before/after comparisons: Pillow's `ImageGrab.grab(bbox=..., xdisplay=...)`
  on the system Python under Xvfb.
- GNU Radio 3.10.1 itself (Ubuntu 22.04's): in the 22.04 chroot described next, with
  `https://archive.ubuntu.com` in its sources.list (the proxy refuses plain HTTP),
  `apt-get install --no-install-recommends gnuradio gr-osmosdr python3-scipy` with
  https_proxy set, `/dev/shm` bind-mounted as well as `/dev` (or GNU Radio runs out of
  buffers), and the repository bind-mounted inside.
- Installs on Ubuntu 22.04 (pip quirks a venv can't show): a real 22.04 in a chroot.
  `debootstrap --variant=minbase jammy <dir>` (about 15 minutes), jammy-updates and
  jammy-security in its sources.list, `apt-get install python3-pip ca-certificates sudo`,
  bind-mount /proc and /dev, copy in /root/.ccr/ca-bundle.crt and run update-ca-certificates,
  then test as a normal user (`useradd`; root can write the system folders and hides the
  problems), passing HTTPS_PROXY and PIP_CERT=/etc/ssl/certs/ca-certificates.crt.
