# all-mode-receiver

A software radio for an RTL-SDR dongle, built on GNU Radio, with the face of a hi-fi component
tuner: a glowing display, a row of preset keys, and a matching monitor unit underneath full of
meters and scopes.

The aim is a radio that does everything you'd want or wish a radio would do. It should sound as
good as the signal allows, clean up what it can, play at a correct, consistent level, and show
you what's going on. That goes for someone who just wants to listen, for someone who works in
broadcasting, and for a ham or shortwave listener.

Today it receives AM and FM broadcast, shortwave, the amateur bands in SSB and CW,
synchronous AM, and narrowband FM: ham repeaters, marine radio, NOAA weather, FRS/GMRS and the
like. Digital modes are on the way (see [Where it's going](#where-its-going)).

## What it does

### FM

**Listening on weak or difficult stations.** Most SDR programs play FM back exactly as it
arrives. This one handles a weak or difficult signal the way a good car radio does. (To hear what
it's doing for you, press **Enhance**: every enhancement, on any band, goes off at once, and back on
as you had it when you press it again.)

- **Blend and high-cut.** As a station gets noisy it blends toward mono and rolls off the
  treble, smoothly and only as much as needed, then lets go as soon as the signal recovers. It
  judges the signal by how clean the FM wave itself is, not by how loud the station is.
- **Static cut.** When the signal drops out for a moment, FM crackles. This rebuilds the sound
  across the click from what's good on either side, then listens for static that's left, pitch by
  pitch and moment by moment, and turns down only what is mostly static. Stereo gets the most
  help, since that's where FM static is loudest. A clean station passes through untouched.
- **Noise reduction.** Takes the hiss out between words and notes on weak stations. It measures
  the noise in an empty part of the FM signal, so it can't mistake music for hiss, and it stays
  out of the way on strong stations.
- **Echo canceller.** Signals bouncing off hills and buildings make FM sound harsh and
  splattery. The radio works out the reflections afresh 500 times a second and removes them,
  quickly enough to keep up in a moving car, and switches itself in only when it measurably
  helps. It is the hardest work FM asks of the computer (about half of one processor core);
  turning it off in Settings saves that.
- **SCA: the hidden programs.** Some FM stations carry a second program tucked above their
  stereo signal, on a subcarrier at 67 or 92 kHz: often a reading service, with newspapers and
  magazines read aloud for blind listeners, which used to need a special receiver. The radio
  listens for both all the time. When one is there, MAIN, SC67 and SC92 appear at the end of the
  Bands & Modes display, and the key under each plays it. These programs are faint by nature, so
  they need a strong station.
- **Adaptive filter width.** On a weak station the filter narrows to just the station to cut
  noise. It never narrows on loud music, and strong stations always stay wide.
- **Smart gain control.** Sets the dongle's gain by whether more gain actually makes the station
  cleaner, not just louder, and backs off at once if the dongle overloads.
- Channel 87.7 (the audio of TV channel 6, on 87.75 MHz) tunes like any other station.
- **Crosby stereo, as an add-on.** Before today's FM stereo was chosen in 1961, Murray Crosby's
  FM-FM system was on trial: no pilot tone, and L-R on a 50 kHz subcarrier of its own. With the
  add-on in `addons/crosby` installed, the radio plays it on a station with no stereo pilot
  that carries that subcarrier, and shows CROSBY STEREO. Nobody broadcasts it today, so it's for
  a transmitter of your own; the add-on's README explains.
- **TV stereo sound (BTSC), as an add-on.** Analog TV sound was FM, and from 1984 it could be
  stereo, by the BTSC system, with dbx noise reduction on the stereo channel. Channel 6's sound
  sits at 87.75 MHz (tuned as 87.7). With the add-on in `addons/btsc` installed, the radio
  plays it in stereo, as loud as an FM station, and shows BTSC STEREO.

**RDS and RBDS.** Station name, RadioText, program type (North America's list or the
international one, by your region) and program type name, US call letters
worked out from the station's code (even when a station's encoder is set to the international
mode by mistake), traffic flags, music or speech, alternate frequencies and the station's clock.
It also shows how many data groups arrive each second and how many are lost.

### AM

- **AM stereo, both systems:** Motorola C-QUAM and Kahn/Hazeltine ISB. It picks the right
  decoder from the station's pilot tone, as the multi-system radios did, and blends toward mono
  as the signal gets noisy. Mono stations play exactly as they do on any AM radio.
- **Filter width.** Choose 2.5 kHz (to dig a weak station out of a crowded band), 5 kHz (what
  most AM radios do), 8 kHz (AMAX-class wideband) or 10.2 kHz (everything a US station may
  send). With AUTO on, it narrows by itself on weak stations or when the stations next door get
  loud, and on a clear signal it opens only as wide as the station itself transmits. It
  measures that in the first few seconds after you tune in and settles on the nearest of the
  widths stations use (5, 5.5, 6 kHz and so on, up to 10.2), then stays there: a 5 kHz station
  gets a 5 kHz filter, not 10.2 kHz of filter and the hiss that comes with it. With AUTO off
  it stays where you put it. The Filter keys step through them and then
  open it to 12 kHz (WIDE). When there's a station 10 kHz away, the radio finds its carrier and
  notches out the whistle it makes, at that whistle's exact pitch, with a notch only about 60 Hz
  wide, while the filter is open wide enough to let the whistle through. With no neighbour there's
  no notch, and the station's own top end (cymbals, brass) isn't mistaken for one.
  Where stations are 9 kHz apart (medium wave outside the Americas, and long wave), all of this
  moves with them: the widths are 2.5, 4.5 (Europe's classic width), 7 and 9 kHz, WIDE is 11 kHz,
  the neighbours it listens for are 9 kHz away, and a 4.5 kHz station gets a 4.5 kHz filter.
- **Synchronous detection.** At night, where a station's ground wave and sky wave meet (the
  "mush zone"), or when a distant station fades, the carrier can fade on its own while the
  rest of the signal doesn't. An ordinary AM radio then distorts and its volume swells. Locked
  to the carrier instead, the radio plays on cleanly, and a fade only makes it a little quieter.
  Settings > AM detector: AUTO switches to it when the signal starts fading and back once it's
  steady; ENVELOPE is the ordinary way; SYNC keeps it on. AM stereo stations always play the
  ordinary way, which their stereo is built for.
- **Quiet between stations.** Tuned to an empty frequency, or a station lost in the noise, an AM
  radio of this kind would play the hiss at full blast, louder than a station. This one turns it
  well down (by 15 dB when there's nothing there, less as a station comes up out of the noise,
  not at all on a clear one).
- **Quiet while tuning.** Step from station to station (750, 740, 730...) and there's no crash
  of noise or burst of a loud station in between: the sound mutes for the moment it takes the
  new frequency to arrive (the dongle goes on sending the old one for a fraction of a second),
  then the new station fades in.
- **Full bass.** The bass stations send comes through as it does on FM, flat down to 40 Hz,
  while the AM stereo pilot tone stays out of the sound.
- **Hiss reduction** (on unless you turn it off, in Settings > AM clean-up). Takes the background
  hiss down inside the station's own width, where no filter can reach it. The radio knows how
  much hiss to expect from the signal quality, and turns down each band of the sound (narrow in
  the bass, wider in the treble, the way the ear hears) only while the hiss there is louder than
  the program, never by more than 10 dB, so the treble and the music stay as they were. It
  eases off on stronger stations, where the hiss is already out of hearing, and leaves a clean
  local alone. It is
  the same rule FM's noise reduction uses. Pauses and quiet passages gain the most; loud, busy
  music already covers most of the hiss.
- **Hum filter** (on unless you turn it off, in Settings > AM clean-up). A dongle powered from a
  laptop's charger, or sharing a USB port with mains-powered gear, can hum on every station: a
  buzz at 120 Hz and its multiples (100 Hz where the mains is 50 Hz). The radio listens for
  those steady tones, exactly where the mains puts them, and takes each one out with a notch
  only 2 Hz wide, too narrow to hear. It needs about 12 seconds to find them, and keeps them
  from station to station. Running the laptop on its battery, or giving the dongle a powered
  USB hub away from the charger, cures the cause.
- **AM enhancer** (off unless you turn it on, in Settings). On a station that sends the
  full 10.2 kHz of audio, it adds a little more sparkle above that, up to 12.5 kHz, made up
  from the sound just below. With the Wide key on, on a station that sends all 12 kHz the
  Wide filter lets through, it goes on up to 15 kHz. The rhythm and loudness of the made-up treble come from the
  program itself, but the fine detail is invented, so think of it as an effect, like the fake
  stereo of old radios, rather than a repair: some music suits it, some sounds grainy. It only
  works on a clear signal (on a weak one it would just add hiss) and leaves narrower stations
  alone.
- **NRSC-1 de-emphasis**, to undo the treble boost many US AM stations transmit.
- **Station data from add-ons.** With an add-on installed that decodes station data on AM
  (see `docs/ADDONS.md`), the tuner shows it the way it shows RDS on FM: call letters, name,
  scrolling text and program type.
- Carrier lock, carrier-to-noise, adjacent-channel strength and carrier offset readings.

### Narrowband FM

For the two-way radio channels: ham repeaters and simplex, marine radio, NOAA weather radio,
FRS/GMRS, MURS and public safety.

- **Squelch**, like a scanner's: the speaker stays quiet until someone transmits, and the noise
  burst at the end of a transmission never reaches the speaker. It judges a signal by how clean
  it is, not how loud, so it works the same whatever the dongle's gain. Pick how weak a station
  may be and still open it (off, or levels 1 to 9) with its - and + keys. The air band and CB,
  which are AM, have it too, with a level of their own.
- **PL tones (CTCSS).** It names the tone a repeater sends under its audio (PL 100.0, say) and
  keeps that tone out of the speaker. The **Tone** key then plays only the transmissions that
  carry it, so a busy channel shared by several repeaters plays just the one you want.
- **Rev** listens on a repeater's input, at the band's usual offset (600 kHz on 2 m, 5 MHz on
  70 cm, 1.6 MHz on 1.25 m), to hear whether the other station is close enough to reach directly.
- **Both widths:** 5 kHz deviation (25 kHz channels) and 2.5 kHz (12.5 kHz channels), played
  equally loud. The Filter keys step between them.
- **Repeater presets** remember the offset and the tone, and tone squelch if it was on, and
  can carry a name (the repeater's call sign, say) that the display shows while you're there.
- It follows a dongle's frequency error by itself (AFC), and sets the dongle's gain on its own
  so the S-meter always knows it.

### SSB, CW and synchronous AM

For the amateur bands, utility stations and shortwave listening, one receiver does all three,
so switching between them is instant.

- **SSB** (upper and lower sideband) and **CW**, tuned the way a ham rig tunes: the dial reads
  the carrier, the tuning keys and mouse wheel move 100 Hz, Fine tune 10 Hz, and CW plays as a
  600 Hz tone. The opposite sideband stays out (more than 70 dB down).
- **Synchronous AM.** It locks to a shortwave or medium wave station's carrier and lets you
  listen to just one sideband, so a station next door that's splattering over one side
  disappears, and the distortion that fading causes on an ordinary AM radio goes away.
- **Filters** by mode, stepped with the Filter keys: SSB 1.8 to 3 kHz, CW 250 Hz to 2.4 kHz,
  synchronous AM 3 to 8 kHz. Each mode remembers its own.
- **AGC** like a good communications receiver: it comes down before a loud syllable arrives
  (no thump), holds between words, then recovers. An empty frequency plays its noise well
  below a station, not at full volume.

### Noise blankers (AM, shortwave, SSB and CW)

- **Impulse blanker**, on unless you turn it off: it catches static crashes and sparks far
  louder than any station sends and patches them out before the radio's filters can stretch
  them into loud cracks. In AM stereo it also takes out the clicks where the station's carrier
  glitches: the tiny blips where a loud station pinches its carrier off are smoothed over, and
  a longer glitch mutes the stereo channel for a moment.
- **Noise blanker**, off until you need it (LOW, MED or HIGH in Settings): for the steady rattle
  of car ignitions, electric fences, power lines and switching power supplies. It works across
  the dongle's whole bandwidth, where pulses stand out most. It learns what the stations there
  sound like from moment to moment, so it can pick out a pulse even when a powerful local
  station is much louder than the pulse, and it patches over each pulse in a few millionths of
  a second by carrying every station on through the gap. If it ever finds itself patching more
  than 1% of the time, it backs off by itself, so it can't chew up the program.
- The Advanced window shows how many crashes they caught a minute and how much of the time the
  noise blanker is working.

### The tuner

- FM, AM, LW and SW keys, as on a world-band tuner: SW goes back to the shortwave band you were
  last on, and pressed again, to the next one.
- 24 presets on every band, seek, step tuning, direct frequency entry from the keyboard, and
  mouse-wheel tuning.
- With the band-limit override it tunes anywhere the dongle reaches, 100 kHz to 1766 MHz. It
  switches between direct sampling and the normal tuner by itself.
- A frequency display that reads any frequency up to 9.99 GHz, down to 1 Hz: in kHz below
  30 MHz and MHz above, with as many digits as the tuning step needs (1080 kHz, 90.5 MHz,
  14230.50 kHz).
- A signal meter that shows either how clean the signal is (poor, fair, good) or how strong
  it is in S units, the way ham and shortwave radios measure it. Press S units (or S) to switch.
  For true S units, calibrate it once in Settings against a signal of known strength; until
  then it says UNCAL.
- Phone-style signal bars, STEREO / TUNED / RDS indicators, and two dot-matrix rows: the
  station's call letters, programme type (Country, News, Top 40...) and name above, its
  RadioText (song and artist, and the like) across the row below.
- The look is yours to change: the panels' finish (brushed silver, dark gunmetal, champagne,
  walnut woodgrain like an early-80s video recorder, or black), a colour theme for every display
  at once (the classic blue-green, amber, green, blue or white), the colour of any one lit
  element on top of it, the glow of the glass, even hand-drawn digits for the frequency display.
- Easy to read for everyone: every theme and finish meets the contrast that the WCAG
  accessibility guidelines ask for. The COLOUR-SAFE theme (sky blue, with warnings in orange)
  stays clear for every common kind of colour blindness. HIGH CONTRAST is white and orange on
  black, with nothing else on the glass and the panels black.
- It remembers your station, presets and settings.

### Recording and playing back

- **Record what you hear** as MP3 or WAV: press Rec on the tuner, under Power (or R). The recording
  carries on when you change band or station. MP3 needs one small extra package
  (`pip install lameenc`); without it the radio records WAV.
- **Record the raw radio signal** (IQ): everything the dongle hears, about 0.9 MHz of the band
  around the station (2.2 MHz on FM). Play it back later with Play and tune around inside it as
  if it were on the air: a night's DX or a band opening, heard again whenever you like. It takes
  about 7 GB an hour (17 on FM), and the tuning stays put while it records.
- Recording stops by itself before the disk fills up, and Settings > Recorder shows how many
  hours the free space holds. Recordings go into a `recordings` folder beside the program (or
  wherever you choose), named for the date, time, frequency and mode.
- Play also takes recordings made with `rtl_sdr` (it asks the sample rate and frequency the
  first time).

### The monitor

- **Audio meters:** left and right, PPM or VU ballistics, with peak hold.
- **Loudness** to ITU BS.1770 / EBU R128: momentary, short-term, integrated, loudness range and
  true peak, the same numbers broadcasters work to.
- **Modulation:** FM peak deviation, measured on its own wideband path so the receiver's
  filters can't hide or inflate it, and AM peak modulation, measured across the whole channel
  whatever filter you listen through. Both include the FCC's "peaks of frequent recurrence",
  with a chart of how often each level is reached.
- **FM broadcast checks:** stereo pilot and RDS injection, subcarriers (SCA), and the carrier's
  frequency error.
- **Scopes:**
  - a goniometer with phase correlation
  - the radio wave itself (a clean FM signal draws a thin ring; echoes and noise smear it)
  - the channel spectrum before and after the echo canceller
  - the FM baseband (MPX) spectrum
  - an echo profile that shows how far away the reflecting hills or buildings are
  - a 30-second history of signal quality
- Meters and indicators are delayed to match the sound, so what you see is what you hear.
- A **Bands & Modes** unit in the style of 1980s and 90s gear: a dot-matrix display, with a row
  of keys under it that do whatever the display shows above them. A group key (Broadcast,
  Shortwave, Amateur, Public, Personal) puts that group's bands on those keys: the shortwave
  broadcast bands, long wave, medium wave, FM and the sound of analog (NTSC) TV on channels 2 to
  36, the amateur bands from 160 m to 23 cm, air, marine, weather, public safety, CB, FRS/GMRS
  and MURS. (Today's digital TV can't be heard: its sound comes only from decoding the whole
  channel, more than the dongle can take in.) The Mode key puts every mode there
  instead. The display also shows the band's range and modes, the filters on offer (stepped with
  the Filter keys), and narrow FM's squelch and repeater details. Each band remembers where you
  left it and picks its usual mode. On the channelized bands (CB, FRS/GMRS, weather, MURS,
  marine, TV) the radio goes channel to channel and shows the channel number, and you can give
  each a home channel. Hide the unit, and the tuner and monitor make a plain broadcast radio.
- **Band plans for where you are** (Settings > Region): the Americas, Europe & Africa, the UK &
  Ireland, Asia-Pacific, Japan, Australia or New Zealand. Medium wave steps 9 kHz outside the
  Americas, FM uses the local band and de-emphasis (Japan's 76-95 MHz; 50 microseconds almost
  everywhere but the Americas, so it doesn't sound dull), and the amateur bands, repeater offsets,
  airband channels (8.33 kHz in Europe) and marine channel numbers follow the region. Personal
  radio follows too: PMR446 in Europe, the UK's own CB channels, UHF CB in Australia (PRS in New
  Zealand), Japan's eight CB channels. Analog TV uses the region's old channels, PAL or NTSC, for
  listening to an old VCR or game console's RF output; channels since given to mobile phones are
  left off. A band the region doesn't have, like NOAA weather or MURS outside the US, isn't
  offered.
- Panels that size themselves to your screen, so the lettering stays readable on a laptop, a
  big monitor or a 4K screen (or pick a size in Settings).
- An Advanced window with the full diagnostics.

Hover the mouse over almost anything for a plain-words explanation of what it shows.

## What you need

- **An RTL-SDR dongle** with an R820T, R820T2 or R828D tuner (RTL-SDR Blog V3 or V4, Nooelec
  NESDR and similar), and an antenna. For AM, the dongle needs a way down to medium wave: a
  V3-style dongle's direct-sampling mode (the default), a V4's built-in upconverter
  (`--am-source native`), or an external upconverter (`--am-source upconverter`).
- Or, instead of the dongle, a **HackRF One** or an **Airspy HF+** (Discovery): pick it in Settings >
  Device (or `--device hackrf`, `--device airspyhf`). See "Other radios" below.
- **GNU Radio 3.10** with **gr-osmosdr**.
- **Python 3.10 or newer**, with numpy, Pillow (including ImageTk) and Tk.
- Optional: the **lameenc** package, to record MP3. On Windows, `pip install lameenc` in the
  radioconda prompt; on Ubuntu, `pip install --user lameenc` (add `--break-system-packages` on
  Ubuntu 23.04 and newer). Without it, recordings of the sound are WAV.
- **Windows** (radioconda) **or Linux** (Ubuntu 22.04 or newer).

## Other radios

Everything above was built around an RTL-SDR, and it stays the radio the receiver knows best. Two
others can stand in for it (Settings > Device):

- **HackRF One.** It covers far more (to 6 GHz) but has no more bits than the dongle, so strong
  stations overload it the same way. It takes in 2 million samples a second (Settings > Device >
  HackRF rate; 4 or 8 if a strong station's image turns up on a weak one, at more of the
  computer's effort). Its RF amplifier, which adds 14 dB for weak signals, is never switched on
  unless you allow it, and only for the weakest signals then; leave it off if yours has died (a
  common fate), and the HackRF still receives, the signal going around the amp. Below about
  10 MHz the HackRF is weak: medium wave and the lower shortwave bands sound better on a dongle's
  direct sampling.
- **Airspy HF+ (Discovery).** A receiver made for shortwave and medium wave, with far more dynamic
  range than a dongle: 0 to 31 MHz and 64 to 260 MHz (FM broadcast, the airband and 2 m included;
  nothing between 31 and 64 MHz, or above 260). It sets its own gain, always, so there's no gain
  to set and the S-meter can't be calibrated on it.

Either way the receivers work as they do with the dongle: the radio hands them the same 960
thousand samples a second, centred where they tune. A frequency the device can't reach says so
on the tuner instead of tuning. The HackRF support has been tried on pretend signals here; the
Airspy's too, as nobody here has one yet.

## Running it

Windows, from the radioconda prompt (or whichever Python runs your GNU Radio):

    python quartz_tuner_ui.py

Linux: install GNU Radio and the rest once,

    sudo apt install gnuradio gr-osmosdr python3-tk python3-pil.imagetk python3-numpy

then, from this folder,

    ./quartz_tuner_ui.py

(`python3 quartz_tuner_ui.py` does the same thing.)

Some useful options; `./quartz_tuner_ui.py --help` lists them all, with the bench tools that
come with it (checking a receiver without the window, recording AM for a bug report) and the
tests:

| Option | What it does |
|---|---|
| `--freq 1080e3`, `--freq 90.5e6` | Start on this station (Hz) instead of the last one played |
| `--scale 0.8` | A fixed size for this run (1.0 is 1480 pixels wide). Normally the window fits your screen: Settings > Panel > Size has FIT and fixed sizes. |
| `--audio-device pulse` | Which sound output to use. On Linux, `pulse` or an ALSA name such as `plughw:0,0`. Leave it off for the system default. |
| `--device hackrf` | The radio the samples come from: `rtl` (an RTL-SDR), `hackrf` or `airspyhf` (default: Settings > Device) |
| `--am-source native` | How the dongle reaches AM: `direct_q` (default), `native` (V4) or `upconverter` (with `--upconverter-hz`) |
| `--log drive.csv` | FM: write the receiver's measurements to a spreadsheet file |
| `--record-iq drive.cs8` | FM: record the raw radio signal from the start (about 1.9 MB a second). The Rec key records on any band. |

Keyboard: Left and Right tune, Shift+Left and Shift+Right seek, 0 to 9 recall presets, M stores
one, F and A pick FM and medium wave, O is mono, W steps to the next filter, P is power, R starts
and stops recording, and D or Enter starts direct frequency entry.

The window looks best with the Nimbus Sans font (`fonts-urw-base35` on Ubuntu, usually already
installed). Without it, it uses DejaVu or Liberation.

Settings are saved in `quartz_tuner_settings.json` beside the program. Git ignores that file,
so `git pull` won't touch your presets.

## What's in this folder

| File | What it is |
|---|---|
| `quartz_tuner_ui.py` | The tuner and monitor window. This is the one you run. |
| `rx_check.py` | Checks a receiver's signal chain without the window, and says in plain words which part stops |
| `blanker_check.py` | Records a few seconds of a noisy frequency and says what the noise is and what each blanker setting does to it |
| `radio/` | The radio itself (below) |
| `tests/` | Checks that run without GNU Radio or a dongle (see below) |
| `docs/ROADMAP.md` | Where the project is going, phase by phase |
| `docs/ADDONS.md` | How a decoder that isn't part of this program can plug into it |
| `addons/crosby/` | The Crosby FM stereo add-on, installed separately (its README says how) |
| `addons/btsc/` | The BTSC (TV sound) stereo add-on, installed separately (its README says how) |

Inside `radio/`:

| | |
|---|---|
| `receiver.py` | What every receiver shares: opening the dongle and the sound card, noticing a lost dongle, tone controls |
| `am.py` | The AM receiver |
| `fm/` | The FM stereo receiver, with its RDS decoder. `python3 -m radio.fm --freq 90.5e6` runs it without the window. |
| `meters.py` | Audio and signal metering taps for the monitor |
| `addons.py` | Finds and runs add-ons, if any are installed |
| `recorder.py` | Recording the radio signal and the sound, and playing a recording back |
| `devices.py` | The HackRF One and the Airspy HF+, turned into what the receivers take from a dongle |
| `ui/` | The window: the tuner and monitor, the Settings and Advanced windows, the displays and meters |

## Checks

These run without GNU Radio or a dongle, using a stand-in that pretends a dongle is sending
samples:

    python3 tests/test_watchdog.py       # tells a lost dongle from a quiet one, AM and FM
    python3 tests/test_loudness.py       # loudness meter against ITU BS.1770 and EBU Tech 3341/3342
    python3 tests/test_am_width.py       # the AM filter follows the width settings and the Wide key
    python3 tests/test_addons.py         # add-ons plug in; a missing or broken one stays harmless
    python3 tests/test_display.py        # the frequency display reads every band right
    python3 tests/test_themes.py         # the colour themes and finishes: contrast, colour blindness
    python3 tests/test_bandplan.py       # the bands, their usual modes, channels and repeater offsets
    python3 tests/test_agc.py            # the SSB/CW AGC: steady level, no overshoot, hang and decay
    python3 tests/test_nr.py             # AM hiss reduction: hiss down, tones and program kept
    python3 tests/test_hum.py            # AM hum filter: finds mains hum, not music or test tones
    python3 tests/test_window.py         # the whole window runs on AM and FM

With GNU Radio installed (still no dongle needed), these run the real receivers on pretend
test stations:

    python3 tests/test_gnuradio.py
    python3 tests/test_nfm.py              # narrow FM: squelch, PL tones, tone squelch, both widths
    python3 tests/test_hf.py               # SSB, CW, sync AM: sidebands, filters, carrier lock, AGC
    python3 tests/test_devices.py          # the receivers on a pretend HackRF and Airspy HF+
    python3 addons/crosby/test_crosby.py   # the Crosby add-on: plays Crosby stereo, and only that
    python3 addons/btsc/test_btsc.py       # the BTSC add-on: plays TV stereo, and only that

On Linux without a screen, run the window check as `xvfb-run -a python3 tests/test_window.py`.

## If the dongle keeps dropping

The tuner shows "Dongle lost, retrying in 3 s..." when the dongle stops sending samples for
2 seconds (8 seconds right after it connects, since opening it can be slow), and prints the
reason in the terminal. To see what's going on without the window, close the tuner and run

    python3 rx_check.py                  # AM
    python3 rx_check.py --band fm        # FM

It runs the receiver for 10 seconds with sound and 10 seconds without, prints how many samples
each stage moved every second, and says which part stopped. Paste what it prints into the chat.

If the sound drops out or clicks, the terminal says which end it was. "aU" is the sound card
running dry for a moment; the radio hands it a fifth of a second of sound in hand when it
starts, so it only happens when the computer falls well behind. "Samples missing" means the
dongle's samples never reached the radio: the computer couldn't keep up and the dongle dropped
them (an RTL-SDR says nothing itself). Either way the cure is less for the computer to do at
once, a transmit flowgraph running beside it included.

If the noise blanker doesn't seem to help on a noisy frequency, close the tuner and run

    python3 blanker_check.py --freq 1230e3                # the frequency, in Hz
    python3 blanker_check.py --freq 7.185e6 --band hf     # on the SSB and CW receiver

It records 5 seconds from the dongle, then says how strong the stations around it are, what
pulses it finds (and whether they come at the power line's rhythm), and how much crackle each
blanker setting leaves. Paste what it prints into the chat; the recording it saves,
`blanker_check.cs8`, shows the noise itself.

On Linux, if the dongle won't open at all (`usb_claim_interface error -6`) even with nothing
else running, the kernel's TV-tuner driver has it. Unplug the dongle, run
`sudo modprobe -r dvb_usb_rtl28xxu`, and plug it back in.

## Where it's going

- Amateur digital modes, with automatic identification of which digital system a signal is
  using
- A passband shift, a notch and noise reduction for SSB and CW
- DCS (digital-coded squelch), alongside the PL tones narrowband FM decodes now
- Later, possibly DRM and HD Radio

The details, phase by phase, are in [docs/ROADMAP.md](docs/ROADMAP.md).

## License

GNU GPL version 3; see `LICENSE`.
