# Code review (December 2026)

The roadmap's Phase 6C asked for a full review after a long run of features: what has grown
tangled, and where the CPU and memory go. This is what was found, measured in a cloud session
with real GNU Radio (3.10.9) and the stand-in for the window, and the plan that follows from
it. Each step leaves the radio doing exactly what it did, proved the way the Phase 2 split was:
`tests/trace_receivers.py` identical before and after, the window's screenshots identical pixel
for pixel, and every test passing. Steps that change what the radio does on purpose (the CPU
work) say what changes and how it was measured.

## Size

About 24,000 lines of Python, 13,000 of them the radio itself (`radio/`).

| | Lines | |
|---|---|---|
| `radio/ui/app.py` | 3,131 | the window: one class, 180 methods (plus the Settings and Advanced windows as mixins) |
| `radio/fm/receiver.py` | 1,923 | the FM receiver: 74 methods |
| `radio/am.py` | 1,445 | the AM receiver: 61 methods |
| `radio/ui/advanced.py` | 932 | the Advanced window |
| `radio/ui/settings.py` | 798 | the Settings window |

25 of the 797 functions run over 60 lines. The longest: building the Settings window (395 lines),
the FM receiver's constructor (329) and its update (328), the AM receiver's constructor (320).

The window's methods by what they do:

| Lines | Methods | |
|---|---|---|
| 652 | 52 | the tuner display (its state, the text rows, messages, the Bands & Modes display) |
| 338 | 10 | settings: reading and writing the settings file |
| 332 | 19 | the Monitor unit |
| 248 | 18 | the recorder |
| 247 | 14 | building the window |
| 237 | 19 | power, bands, mono |
| 216 | 23 | tuning |
| 116 | 9 | presets |

## CPU

Each receiver fed the way the RTL feeds it (131,072 samples at a time, in real time), with a
station on frequency; percent of one core, this cloud machine:

| Receiver | All of it | Its Python blocks | GNU Radio's blocks at work | the rest |
|---|---|---|---|---|
| AM (960 ksps) | 74% | 27%: blankers 12, hiss reduction 7, meters 6, glitch gate 3, sync level 3 | 14% | about 30% |
| SSB/CW (960 ksps) | 64% | 28%: blankers 15, meters 9, AGC 3 | | |
| Narrow FM (960 ksps) | 11% | 2% | | |
| FM (2.4 Msps) | 135 to 155% | 23%: hiss reduction 10, meters 10, static cut 2, RDS 1 | 40%: the echo canceller 15 | about 70% |

**Corrected in step 6:** the measuring tool's stations were off frequency. Each receiver tunes the
dongle a little above the station and listens there; the tool put every station 20 kHz above the
dongle's centre (and FM's at 471 kHz deviation), so the table above measured empty channels, FM's
noise reduction working at full depth. With each station where its receiver listens, before step 6:
AM 59 to 63%, SSB/CW 53 to 54%, narrow FM 10 to 11%, FM 128 to 136% of a core. The tool now prints
the C/N the receiver hears, so a station off frequency shows at once. Runs on this machine vary by
about 6 points either way. What the table says of where the time goes still holds.

- **FM costs most, and most of it isn't the Python.** GNU Radio's own counters see 40% of a
  core in its blocks' work, 15% of it the echo canceller. About 70% of a core goes to running
  many small blocks, each in a thread of its own, at 2.4 Msps: handing buffers along, waking
  threads. Fewer blocks at the full rate, and FM at a lower rate (already on the roadmap), are
  the big levers.
- **The echo canceller runs even when it's off.** It keeps adapting in every mode (AUTO has to,
  to judge whether it would help); with Settings > Echo canceller OFF it could stop: 15% of a
  core.
- **The Python blocks cost per call** (numpy's set-up each time), and some are called often:
  the AM blankers 156 times a second between them, the SSB/CW meters and AGC over 90 each.
- **The update the window calls 50 times a second** (`update_blend`) is cheap: 3 to 8% of a core.
- **The window** (the stand-in receiver behind it, Size 100%) uses about 17% of a core. Half of
  that is the Monitor unit's scope screen: 17 frames a second at 5.5 ms each, much of it the
  phosphor glow's blur. The dot-matrix displays redraw only when what they show changes, and
  cost little.

Measured with `tests/cpu_receivers.py` (needs GNU Radio): it times each Python block's calls
(`time.thread_time`: the wall clock also counts the time a block waits for Python's lock, and
overstated them twice over) and reads GNU Radio's performance counters
(`GR_CONF_PERFCOUNTERS_ON=True`, `pc_work_time_total()`). The window was profiled with cProfile
under the stand-in.

## Memory

About 210 to 225 MB for a receiver's process, most of it GNU Radio, numpy and their buffers
(Python and GNU Radio alone, before a receiver: 40 MB). Nothing grows over a long session:
every history the receivers and the window keep is bounded (a fixed length, a time window, or
trimmed), checked one by one.

## Findings

1. **The window is one 3,100-line class.** Its parts (the display, the Monitor unit, the
   recorder, tuning and presets, the settings file) are separate concerns that only meet through
   a few attributes. The Settings and Advanced windows already live in modules of their own as
   mixins; the rest can follow.
2. **A setting lives in three places.** Its default and validation in `_load_settings` (138
   lines), its writing in `_save_settings` (80), its start-up value in `__init__` (159); adding a
   setting touched all three, and they can drift. One table (key, default, check) would serve
   all three.
3. **The receivers repeat each other.** 26 methods are written in two or more receivers; six are
   identical in all four (`set_mute`, `set_output_gain`, `cnr_since_tune`, `addon_tap`,
   `_dongle_block`, `source_freq`) and more nearly so (`audio_lag` 92% alike, `snapshot` 88%,
   `monitor` 80%, the C/N bookkeeping kept the same way four times). They belong in the base
   `Receiver`.
4. **The window probes receivers.** 35 places read an attribute only "if the receiver has one"
   (`getattr(tb, 'rds_pi', None)`, `getattr(tb, 'stereo_indicator', False)`), the probing
   CLAUDE.md rules out. With those attributes given their empty values in the base `Receiver`,
   the window reads them plainly.
5. **Long functions.** Building the Settings window is one 395-line function (one per tab would
   do); the FM receiver's update is 328 lines of stages (wideband level, quality, pilot, RDS,
   equalizer, AGC...) that read better as named steps; the receivers' constructors (AM 320 lines,
   FM 329) build the front end, detector, audio path and meters in one go.
6. **Errors swallowed.** Six `except Exception: pass` (four in the window) hide a failure
   completely; the window's own `_report` (once per kind, with the traceback) is the pattern to
   use.
7. **A little dead code.** Five FM receiver methods nothing calls (`is_stereo`, `pilot_snr`,
   `raw_snr`, `sig_quality_db`, `set_phase_trim`), `bandplan.region_name`, `theme.hex_of`;
   checked against the tests, the add-ons and the PMDS repository.

None of these is a bug today. They're what makes the next change slower and riskier than it
needs to be.

## Plan

Structure first, then CPU: the structure steps make the CPU work smaller and safer. Each step is
a commit of its own.

1. [x] **Split the window** into modules by what they do, mixins like `settings.py` and
   `advanced.py`: the tuner display, the Monitor unit, the recorder, tuning and presets, the
   settings file. Methods move unchanged. Proof: screenshots and traces identical, all tests.
   Done (December 2026): `app.py` from 3,131 lines to 773 (building the window, the receiver's
   thread, the tick); `persist.py` 381, `tuning.py` 691, `display.py` 406, `bands_unit.py` 392,
   `monitor_unit.py` 392, `recording.py` 301, the shared tables `tables.py` 23. Every method moved
   byte for byte by a script working from the parsed source, with the comments above it; each
   module imports what its methods use (checked with Python's symtable: no name undefined, no
   import unused). Screenshots of the window and the Settings window, AM and FM, pixel-identical;
   the receivers' traces identical; all the tests.
2. [x] **The receivers' shared code into the base `Receiver`**, and the attributes the window reads
   given their empty values there, so the 35 probes become plain reads. Proof: traces identical
   (the stand-in records every call), the PMDS add-on test.
   Done (December 2026). `cnr_since_tune` and `monitor` (the same in all four) are the base
   `Receiver`'s. AM, HF and narrow FM, which take 960 ksps and work on a 48 kHz channel, share a
   class between them and the base, `ChannelReceiver`: the volume and mute, `_dongle_block`,
   `audio_lag` and `snapshot` (each naming its own blocks in `LAG_TAP` and `SNAP_DETAIL`), and the
   C/N kept for seek (`_note_cnr`). HF and narrow FM's identical `signal_level` is `TunerGain`'s,
   and their `addon_tap` copies of the base's are gone. The window reads every receiver
   attribute plainly: the few not every receiver has (`locked`, `stereo_system`, `pilot_on`,
   `ch_rate`, the meters) are the base's at "none" as class attributes, FM's helpers are read
   behind `tb.has('fm_helpers')`, and FM states its own `SEEK_MIN_DB` (the window's
   `SEEK_MIN_CNR_DB` is gone). The trace caught one slip on the way: the base already had a
   do-nothing `monitor`, later in the class, which silently replaced the shared one, and the HF
   receiver's meter readings came back empty. `tests/test_code.py` (no GNU Radio) now checks
   every module for a method defined twice, a name defined nowhere and an import unused.
   Traces identical, screenshots pixel-identical (AM and FM), all the tests.
3. [x] **The settings in one table.** Proof: a settings file read and written back identical, old
   files (the head unit's included) read as before.
   Done (December 2026). Every setting is one entry of `SETTINGS` in `persist.py`, in the order
   the file keeps them: its key, the window's attribute, its default, its check, how it's written,
   and whether the head unit's file has it too. `_load_settings` checks the file against it,
   `_apply_settings` gives the window its values (the file's, else the head unit's, else the
   default), `_save_settings` writes it back; a new setting is a new line. The start-up code keeps
   only what depends on more than one setting (the band and mode to start in, the Bands & Modes
   group) and the command line's overrides. The window's start-up code is 65 lines shorter and
   `_load_settings` went from 138 lines to 13. Proof: nine settings files (every setting set,
   every setting wrong, none, the head unit's alone and with ours, an older file's single preset
   list, another region's bands, the command line's gain, AGC and frequency) read, written back
   and the window's state dumped by the old code and the new: all byte for byte the same.
   Screenshots pixel-identical (AM and FM, the window and the Settings window), traces identical,
   all the tests.
4. [x] **The long functions broken into named steps** (the Settings window by tab, the FM update by
   stage, the constructors by part). Proof: traces and screenshots identical.
   Done (December 2026). Every statement moved as it was (a script took each section by its lines,
   checked against the text), each step a method named for what it does, called in the order the
   code ran; what one step hands the next is passed and returned, never left on self. The
   Settings window: a method a tab (`_settings_reception` ... `_settings_colors`; Reception in four
   parts), their shared styles and `row()` in `_settings_kit`. The FM receiver's update: 17 stages
   (`_ctl_wideband`, `_ctl_dc`, `_ctl_circle`, `_ctl_multipath`, the equalizer's four, `_ctl_pilot`,
   `_ctl_quality`, `_ctl_targets`, `_ctl_indicator` ...), `update_blend` now about 40 lines that
   call them in turn.
   The four receivers' constructors by part, the same names in each (`_build_source`,
   `_build_channel`, the detectors, `_build_audio`, `_build_measurements`, `_build_meters`,
   `_init_state`); FM's filter window `W` is module-level, as AM's was. The Advanced window too:
   built by panel (`_adv_station`, `_adv_scopes`, `_adv_spectrum`, `_adv_equalizer`), updated by
   receiver (`_dash_am` and `_dash_fm` beside the `_dash_nfm` and `_dash_hf` it had). Functions over
   100 lines: 12 to 4; the longest, 395 lines to 143. Checked: every old statement is in the new
   methods (a script counted them, comments aside; it caught the stereo lamp's first line left
   behind on the way), and no method reads a name it wasn't given (each one's outside names are
   modules, classes and builtins). Traces identical (12,090 events); screenshots pixel-identical:
   every Settings tab, the window, and the Advanced window (two columns, and one on a narrow
   screen), AM and FM; all the tests. Left over 100 lines, for when they're next worked on: FM's
   `_connect_flowgraph` (143, its wiring), the window's `_build_ui` (120), FM's `_init_control`
   (117) and AM's `_measure` (117, the AM side of the FM update).
5. [x] **Errors reported, dead code gone.**
   Done (December 2026). The six `except Exception: pass` now say what went wrong. The window's
   three (stopping a receiver between runs and when the window closes, the recorder undoing a
   start that failed) go through `_report`: the traceback, once per kind. The title update from
   the receiver's thread stays quiet only for what closing the window raises (Tk's error, or the
   main loop gone) and reports anything else. The font loader says once per font when a
   variable font hasn't the style asked for (Pillow raises `OSError` for a font with no styles,
   `ValueError` for a style it lacks: checked on Pillow 9.0.1 and 10.2), and the FM receiver says
   once when it can't fall back to its wide filter after an IF failure. One more swallowed failure
   turned up: if Python can't list the installed add-ons, the radio ran without them in silence;
   now it says why. The handlers that return "nothing yet" on purpose (GNU Radio's sample counters
   before the flowgraph runs, a dongle that doesn't report its gains) are documented as such and
   stay. The seven unused names are gone; a scan for any function whose name appears nowhere but
   its own definition (this repository, the add-ons, the PMDS repository) found only the playback
   source's `get_center_freq`, which stands in for the dongle's own and stays. Each new error
   path was run once on the stand-in: it says so and the radio carries on. Traces identical; all
   the tests.
6. [x] **CPU**, each measured before and after with `tests/cpu_receivers.py`. Before (December
   2026, this machine, each station on frequency): AM 59 to 63%, SSB/CW 53 to 54%, narrow FM 10
   to 11%, FM 128 to 136% of a core.

   | | Before | After |
   |---|---|---|
   | AM | 59 to 63% | 53 to 62% |
   | SSB/CW | 53 to 57% | 33 to 39% |
   | Narrow FM | 10 to 11% | 10% |
   | FM | 128 to 136% | 74 to 86% (mostly 78); 54 to 62% with the echo canceller OFF |
   | The window (Size: fit, 1080p) | 15 to 17% | 12%; 3.3% with the scope frozen, 3.7% minimised |

   - [x] FM: count what runs at 2.4 Msps and take the measurements that don't need it to a lower
     rate. Measured after FM went to 960 ksps: the overload and level readings and the DC
     estimate (ten blocks on every sample) cost about 2% of a core, inside the measurement's
     spread (FM left without them, three runs each way: 71 to 75% against 71 to 77%). Nothing
     to gain, so they stay as they are
   - [x] stop the echo canceller while it's OFF. Done: a `copy` block feeds its learner and is
     shut while Settings > Echo canceller is OFF (switched back on, it starts clean). FM with
     it OFF: 54 to 62% of a core; AUTO 74 to 86%
   - [x] FM at 960 ksps, like AM (its own roadmap item, and the biggest single saving; the owner's
     call, December 2026: the RTL, and likely the HackRF, drops samples at 2.4 Msps without a
     word in the console). 960 ksps holds the station whole: about +/-100 kHz with stereo, RDS
     and the subcarriers, of +/-480 kHz. Done: FM 128 to 136% of a core down to 74 to 86%,
     mostly 78 (details in the roadmap's item)
   - [x] the Python blocks called less often where their latency allows (the meters can take bigger
     pieces than the audio path). Done: in AM and HF the first block after the dongle is a Python
     one (the noise blanker), and the pieces it hands on are the pieces every block after it gets,
     filters and Python blocks alike. It took 10 ms a call, so the impulse blanker, sync
     detection, the AGC and the meters were called up to 100 times a second each. Now 20 ms, and
     the blanker block feeds its core 10 ms at a time as before: the core's prediction is
     refitted every few calls and its reference eased each call, counts in calls that were tuned
     at 10 ms. (First tried: a quarter of the dongle's lump, 34 ms, straight to the core. It
     saved more, but the noise blanker blanked a few samples of a clean HF signal and, under the
     tests' steady pretend dongle, HF's sound came in 45 ms lumps against 14 before:
     `tests/test_blanker_rx.py` caught both. Counting the core's timing in samples instead broke
     its own test of a 1 ms burst, so its arithmetic stays as tuned.) The other Python blocks
     carry their state between calls and don't mind the piece size (the AGC works in 1 ms steps;
     sync detection's held peak is sample by sample; the meters add up between reads). HF 53 to
     57% of a core down to 33 to 39%; AM 59 to 63% to 53 to 62%, inside the spread (its two
     blankers, most of its Python, still work in 10 ms slices). In `tests/test_blanker_rx.py`
     the sound's lumps: AM 68 to 80 ms (82 before, under 100), HF 22 ms (14 before, under 45).
     The trace: only the front blanker's piece size differs. The meters at 20 to 50 calls a
     second cost a point or two each: left as they are
   - [x] the scope screen: fewer frames a second and a cheaper glow, nothing drawn while hidden.
     Done, without touching what it looks like (the frame rate and the glow as they were): a frame
     was five sums over the whole picture, and the tube's face, its printed scale and the glass in
     front change only with the mode, the band or the colours, so they're worked out once and a
     frame is one sum (4.4 ms a frame at 100% down to 3.0; 5.9 to 4.0 at the 117% a 1080p screen
     fits). Frozen, or off once the phosphor has faded, the frame can't change: the same image is
     handed back and the screen isn't touched. The Monitor unit was already skipped while hidden;
     now it's skipped while the window is minimised too (its readings go on, loudness and all).
     The window: 15 to 17% of a core down to 12%; frozen 13 to 14% down to 3.3%; minimised (as a
     window manager reports it) 16.6% down to 3.7%. The frames, old and new, over a scripted run
     (live, frozen, fading): 7 pixel values in 22 million differ, by one level in 255 (the sums
     rounded in another order); screenshots of the window, AM and FM, pixel-identical
   - [x] C++ only for what's still hot after that. Not needed now: the dearest Python block left is
     HF's noise blanker at about 10% of a core, and a compiled module means a build to ship for
     Windows and Linux. GNU Radio's own blocks (the echo canceller's learner, 14% on FM) are C++
     already
