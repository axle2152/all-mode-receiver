"""
radio/ui/tips.py - Words the window shows: tooltips and RDS program type names.
"""



from . import bandplan as BP

# RDS programme types, by number. North America has a list of its own (RBDS: NRSC-4-B, table F.2;
# 24 to 26 came in 2011); everywhere else uses the international one (IEC 62106). Only 0, 1 and the
# emergency pair mean the same in both. 17 characters at most: the tuner's row (theme.DOT_FIELDS).
PTY_RBDS = ('None', 'News', 'Information', 'Sports', 'Talk', 'Rock', 'Classic Rock', 'Adult Hits',
            'Soft Rock', 'Top 40', 'Country', 'Oldies', 'Soft', 'Nostalgia', 'Jazz', 'Classical',
            'R&B', 'Soft R&B', 'Foreign Language', 'Religious Music', 'Religious Talk', 'Personality', 'Public', 'College',
            'Spanish Talk', 'Spanish Music', 'Hip-Hop', None, None, 'Weather', 'Emergency Test', 'Emergency')
PTY_RDS = ('None', 'News', 'Current Affairs', 'Information', 'Sport', 'Education', 'Drama', 'Culture',
           'Science', 'Varied', 'Pop Music', 'Rock Music', 'Easy Listening', 'Light Classical',
           'Serious Classical', 'Other Music', 'Weather', 'Finance', "Children's", 'Social Affairs', 'Religion', 'Phone In',
           'Travel', 'Leisure', 'Jazz', 'Country', 'National Music', 'Oldies', 'Folk Music',
           'Documentary', 'Alarm Test', 'Alarm')


def _pty_name(pty, rbds=None):
    """A programme type's name in the region's list (Settings > Region); rbds True: the North
    American one wherever you are (an AM add-on's: docs/ADDONS.md)."""
    if pty is None:
        return '--'
    names = PTY_RBDS if (BP.REGION == 'americas' if rbds is None else rbds) else PTY_RDS
    name = names[pty] if 0 <= pty < len(names) else None
    return name or f'PTY {pty}'                          # (27 and 28 mean nothing yet in RBDS)


TIPS = dict(
    squelch="Squelch keeps the speaker quiet between transmissions: on narrow FM, and on AM for the air "
            "band and CB, each with its own level. Level 1 opens on a "
            "weak station (4 dB above the noise), 9 only on a strong one (25 dB); 3 suits most "
            "listening. Squelch - and + on the Bands & Modes unit set it too (- from 1: off).",
    nfm_quality="How clean the narrow FM station is: how far it quiets the receiver's noise, which "
                "follows its carrier-to-noise ratio in 12.5 kHz. Above 20 dB is clean.",
    nfm_level="The station's level at the receiver, in dB below full scale.",
    nfm_bw="The filter: +/-8 kHz for 5 kHz deviation (25 kHz channels), +/-5.5 kHz for 2.5 kHz "
           "(12.5 kHz channels). The FM key steps between them.",
    nfm_dev="The station's peak deviation, against its channel's limit (5 or 2.5 kHz).",
    nfm_tone="The CTCSS (PL) tone the station sends under its audio, and how much it deviates. "
             "Repeaters use it to know who to repeat; the Tone key listens only while it's there.",
    hf_quality="How far the signal stands above the band's noise, inside the filter. Above 20 dB is "
               "comfortable copy; under 6 dB it's in the noise.",
    hf_level="The signal's level inside the filter, in dB below full scale.",
    hf_bw="The filter: the Width key steps it. SSB 1.8 to 3 kHz, CW 250 Hz to 2.4 kHz, synchronous "
          "AM 3 to 8 kHz (on the sideband chosen).",
    hf_agc="How much the AGC is lifting the signal. It comes down at once on a loud signal, holds "
           "between words, then recovers; an empty frequency stops it short of full gain.",
    lamp_sync="Synchronous AM: the receiver has locked onto the station's carrier.",
    lamp_sql="A station is opening the squelch.",
    lamp_tone="A CTCSS (PL) tone is heard.",
    lamp_tsq="Tone squelch is on: the speaker plays only while its tone is heard.",
    device="The radio the samples come from: an RTL-SDR, a HackRF One or an Airspy HF+. Changing it "
           "restarts the radio, from a gain that suits the device.",
    hackrf_rate="How fast the HackRF samples. 2 Msps is plenty for anything this radio plays and costs "
                "least; 4 or 8 if a strong station's image turns up on a weak one (the HackRF's "
                "narrowest filter is 1.75 MHz, so close to 2 Msps that a station 1.5 MHz away can fold "
                "back). Higher rates take more of the computer's effort.",
    hackrf_amp="The HackRF's RF amplifier (+14 dB). OFF: never switched on (the signal goes around it, "
               "so a HackRF whose amp has died still receives). ALLOWED: the gain control may use it for "
               "weak signals, at the very top of its range. Strong signals overload it.",
    region="Where you listen. The bands follow its plans: medium wave in 10 kHz steps in the Americas, "
           "9 kHz elsewhere; FM's band, steps and de-emphasis (Japan's 76-95 MHz); the amateur bands and "
           "repeater offsets; the airband's channels (8.33 kHz in Europe); marine channel numbers; CB, "
           "PMR446, UHF CB and the rest of personal radio; analog TV's channels (NTSC or PAL); RDS "
           "programme types (North America has its own list). A band "
           "the region doesn't have isn't offered.",
    ssbstep="How far the tuning keys move on SSB and CW (and the raster they keep to): 10 Hz to creep "
            "onto a voice, 1 kHz to cross a band quickly. Held, they search as ever.",
    ssbfine="How far Fine tune nudges on SSB and CW: 10 Hz, or 1 Hz to put a CW note or a voice exactly "
            "where you want it.",
    chsteps="CB, FRS/GMRS, weather, MURS, marine radio and TV come in numbered channels (and PMR446, the UK's "
            "CB and UHF CB in their regions). BY CHANNEL: the "
            "tuning keys step channel to channel, the number keys pick a channel, and CH shows its number. "
            "ORDINARY STEPS: their usual spacing, like any other band.",
    homech="On a channelized band, press Memory twice to make the channel you're on its home channel. "
           "HOME CHANNEL: its band key always goes there (weather on your local station, say); "
           "WHERE I LEFT IT: to the channel you were last on.",
    ui_size="How big the tuner and the monitor are drawn. FIT fills most of the screen's width, so "
            "the lettering stays readable on any screen, 4K included; 100% is 1480 pixels wide.",
    quality="How clean the station sounds after all the processing, measured from the FM signal "
            "itself. The white tick shows where it was before the echo canceller. Above 20 dB is clean; "
            "below 10 dB you will hear noise.",
    strength="How far the station stands above the background noise of the band. Strong stations "
             "read 30 dB or more.",
    echo="Distortion from the signal arriving by more than one path, bouncing off buildings and hills. "
         "It makes FM sound harsh and splattery, and a plain SDR can only play it back as-is.",
    eqfix="The echo canceller works out the reflections 500 times a second and takes them back out, "
          "quickly enough for a moving car. This is how much noise it removes from the sound. It "
          "switches itself in only when that helps.",
    nr="Removes hiss between words and notes on weak stations, using the empty parts of the FM "
       "signal to measure the noise. It stays out of the way on strong stations.",
    static="Rebuilds the sound where a brief dropout made it click, then turns down whatever is "
           "mostly static, pitch by pitch, moment by moment, in the stereo first, where it's loudest. "
           "This is how much it's taking off the top end.",
    stereo="How much stereo separation is let through. Weak signals blend toward mono to stay quiet, "
           "like a car radio. 100% is full stereo.",
    treble="On noisy signals the highs roll off gently, where most of the hiss lives. 100% is full treble.",
    bw="Width of the receiver's filter. On a weak station it narrows to just the station to cut noise; "
       "it never narrows on loud music. The white tick is how wide the station really is.",
    mod="How hard the station is modulating. 75 kHz (the tick) is 100%, the legal limit in the US.",
    am_quality="Carrier-to-noise ratio of the AM station in a 10 kHz channel. Above 20 dB is clean.",
    am_adj="How strong the stations either side are (10 kHz away, or 9 kHz where stations are 9 kHz "
           "apart), measured by their carriers (the station's "
           "own treble doesn't count). Each one's whistle is notched out at its own pitch while the "
           "filter is open wide enough to hear it; a strong one also narrows the filter, against its "
           "splatter. 'none': no carrier there.",
    amrestore="AM enhancer: on a station that sends the full 10.2 kHz, makes up treble above it, to "
              "12.5 kHz, from the program just below (5.1 to 7.4 kHz). With the Wide key on, on a station "
              "that sends all of the Wide filter's 12 kHz, from 12 to 15 kHz, made from 6 to 9 kHz. The "
              "timing and loudness are the program's own; the fine detail is invented, so it's an effect, "
              "not a repair: some music suits it, some sounds grainy. Narrower stations are left alone. "
              "Only once the radio has measured the station's width, through the full filter, and only on "
              "a clear signal (it would copy hiss up too): it fades in between 25 and 35 dB of signal "
              "quality.",
    amhum="Hum filter: a dongle powered from a laptop's charger, or sharing a USB port with mains "
          "gear, can hum on every station (120, 240, 360 Hz in North America; 100, 200, 300 Hz where "
          "the mains is 50 Hz). The radio listens for those steady lines, exactly where the mains puts "
          "them, and takes each out with a notch 2 Hz wide, too narrow to hear. It needs about 12 "
          "seconds to find them, and keeps them from station to station. Better still: run the laptop "
          "on its battery, or move the dongle off the charger's USB port.",
    amnr="Hiss reduction: takes the background hiss down inside the station's own width, where no "
         "filter can reach it. The radio knows how much hiss to expect from the signal quality, and "
         "turns down each band of the sound (narrow in the bass, wider in the treble, as the ear "
         "hears) only while the hiss there is louder than the program: never more than 10 dB, so the "
         "treble and the music stay as they were. The same rule as FM's noise reduction. Speech "
         "pauses and quiet passages gain the most; loud, busy music already covers the hiss.",
    amdet="How AM is detected. ENVELOPE: as every ordinary AM radio does. SYNC: locked to the carrier, "
          "so when the carrier fades on its own (the mush zone at night, selective fading) the sound "
          "doesn't distort or swell. AUTO: the envelope while the carrier is steady, synchronous from "
          "the first fade until 10 s after the last. AM stereo stations always get the envelope, "
          "which their stereo is built for.",
    am_bw="Width of the AM filter: the width chosen in Settings, narrower on weak stations or with "
          "loud neighbours when AUTO is on, 12 kHz with the Wide key (11 where stations are 9 kHz "
          "apart). The faint mark is how wide the station itself sends: measured from its sidebands "
          "in the first seconds after tuning (from about 25 dB of signal quality), set to the nearest "
          "width stations use (5, 5.5, 6 ... 10.2 kHz; 4.5 ... 9 kHz where stations are 9 kHz "
          "apart) and then held. AUTO opens no wider than that.",
    am_pilot="Strength of the stereo pilot tone that tells the receiver a station is in AM stereo: "
             "25 Hz for C-QUAM, 15 Hz for Kahn ISB.",
    am_ib="Impulse blanker: spikes per minute it patched (envelope spikes beyond +300%, which no legal "
          "program reaches) plus carrier glitches it muted in the stereo difference while in stereo. "
          "The tiny blips where a station pinches its carrier off are smoothed over, not counted here: "
          "the readout's Stereo line says how often.",
    am_nb="Noise blanker: share of the time it's patching pulses. It raises its own threshold if this "
          "passes 1%, so it never eats the program.",
    hf_ib="Impulse blanker: pulses per minute it patched that stood far out of the band: static "
          "crashes, sparks.",
    hf_nb="Noise blanker: share of the time it's patching pulses. It raises its own threshold if this "
          "passes 1%, so it never eats the signal.",
    lamp_hum="The hum filter has found mains hum and is notching it out (the Advanced text says where).",
    am_nr="How much the hiss reduction is taking off just now, averaged across the station's width: "
          "a dB or two on a strong station's music, more in pauses and on weaker stations (at most 10).",
    lamp_blank="A blanker is catching noise pulses or glitches.",
    am_stereo="How much stereo is let through. Weak signals blend toward mono.",
    am_level="Carrier level at the receiver, in dB below full scale.",
    scope_fm="Each dot is a sample of the radio wave. A clean FM signal draws a thin ring; echoes and noise "
             "smear it into a fuzzy donut. Left: as received. Right: after the echo canceller.",
    scope_am="Left: the carrier as received, spinning around the circle. Right: after the receiver "
             "locks onto it, mono AM collapses to a line and C-QUAM stereo opens into an arc.",
    hist_fm="Signal quality over the last 30 seconds: amber as received, cyan after cleanup. Shading "
            "marks the time the echo canceller was working.",
    hist_am="AM signal quality over the last 30 seconds. Shading marks AM stereo.",
    spec="MPX shows the FM baseband: mono audio to 15 kHz, the 19 kHz stereo pilot, stereo audio at "
         "23 to 53 kHz, RDS data at 57 kHz and subcarriers (SCA) at 67 and 92 kHz. RF shows the "
         "radio channel itself.",
    ifeq="The channel spectrum as received (amber) and after the echo canceller (cyan). Multipath "
         "carves notches and ripple into a station; the equalizer flattens them. Grey is the "
         "equalizer's own response, on the scale at the right: the correction it is applying.",
    echoprof="The reflections the equalizer is undoing, worked out from its taps: each spike is an "
             "echo, plotted by how late it arrives. Every microsecond of delay is about 1,000 feet "
             "(0.19 mile) of extra path, so this shows how far away the reflecting hills or "
             "buildings are.",
    monline="From the monitor taps: peak deviation from its own measuring path (main channel, pilot and "
            "RDS; SCAs not included), how often it went past "
            "100%, the pilot and RDS injection, subcarriers, the carrier's frequency error (on a "
            "station that's on frequency, this is the dongle's own error), and loudness per BS.1770.",
    moddist="How many times a second the deviation reaches each level, measured from the carrier's "
            "centre over the last 10 seconds. A processed station shows a cliff at its ceiling. A thin "
            "tail beyond the cliff is rare overshoots or stray spikes; a cliff past 75 kHz is a station "
            "running hot. Amber: peaks of frequent recurrence (reached at least once a second). Red: the "
            "highest peak seen.",
    smeter="Calibrates the S-meter (S on the keyboard, or METER, switches the tuner's bar between S "
           "units and signal quality). Feed the dongle a signal of known strength, from a signal "
           "generator or a transmitter through known attenuators, tune to it, type its level in dBm "
           "and press CALIBRATE. Direct sampling, the tuner below 30 MHz and the tuner from 30 MHz up "
           "each keep their own calibration; CLEAR forgets the one in use. Until then the meter "
           "guesses and lights UNCAL. On AM through the tuner, the tuner's own AGC hides the gain, "
           "so turn AGC off there for real S units.",
    override="Tune anywhere the dongle can reach instead of stopping at the band edges, 100 kHz to "
             "1766 MHz. With direct sampling (AM source direct_q), both bands cross over at 28.8 MHz: "
             "direct sampling below, the quadrature tuner above, and crossing restarts the receiver for "
             "a moment. AM above 28.8 MHz covers the aircraft band; FM is still wideband FM anywhere. "
             "Up/Down steps past the band edge, FREQ entry accepts any of it, and the frequency "
             "display reads the exact frequency there too.",
    amstereo="Which AM stereo decoder. AUTO picks by the pilot, like the multi-system radios did: 25 Hz is "
             "Motorola C-QUAM, 15 Hz is Kahn/Hazeltine ISB (left on the lower sideband, right on the upper). "
             "Forcing one decodes with it whatever the station sends.",
    ib="Catches the huge peaks: static crashes and sparks far beyond anything a station sends. On AM "
       "and shortwave broadcasts that's the envelope over +300%, which no legal program reaches, "
       "patched before the carrier lock sees it; with AM stereo it also smooths over the blips where "
       "a station pinches its carrier off, and mutes the stereo difference for a moment when the "
       "carrier glitches for longer. On SSB and CW it takes only pulses standing far out "
       "of the band's noise. It never touches normal program, so it's on by default.",
    nb="For frequent smaller pulses: ignition, electric fences, power-line and switching-supply buzz. "
       "It finds them at the dongle's full bandwidth, where they're tallest, and patches them before "
       "the channel filter can stretch them into ticks. It learns the stations there, so it finds "
       "pulses even under a much stronger local, and its patches carry the stations through. LOW, "
       "MED and HIGH set how small a pulse it goes after. If it ever starts patching too much, it "
       "backs itself off. Off by default; turn it up when there's noise to fight. Works on AM, "
       "shortwave, SSB and CW.",
    amwidth="How wide the AM filter opens when the Wide key is off. 2.5 kHz digs a weak station out "
            "of a crowded band; 5 kHz is what most AM radios do; 8 kHz is AMAX-class wideband; "
            "10.2 kHz is everything a US station may send (NRSC-1), with the whistle of a station "
            "10 kHz away notched out when there is one. The Wide key opens it to 12 kHz. Where "
            "stations are 9 kHz apart (medium wave outside the Americas, long wave) the keys are "
            "2.5, 4.5 (Europe's classic width), 7 and 9 kHz, with the Wide key at 11.",
    amauto="AUTO: the AM filter starts at its narrowest when the radio comes on and opens up as the "
           "signal allows, narrows by itself on noisy stations or when the stations next door are "
           "loud, and never opens wider than the width chosen here. Off: it stays at that width.",
    nrsc="Undo the treble boost that AM stations following NRSC-1 transmit (a modified 75 \u00b5s "
         "curve, +10 dB at 10 kHz), so the full-width AM filter sounds natural instead of bright. "
         "Not every station uses it: if a station sounds dull with this on, it probably doesn't. "
         "AM only; the meters follow it, so they measure what you hear.",
    sync="Meters and the tuner's received indicators (STEREO, TUNED, RDS, the signal ladder and the "
         "RDS text) are held back by however much audio GNU Radio has queued on its way to the sound "
         "card, measured as it plays, so what you see matches what you hear. The sound card's own "
         "buffer, or Bluetooth, isn't counted.",
    glow="How much the tube's light scatters in the glass: a halo around everything lit, and a wider "
         "haze. 0 turns it off.",
    pkmode="What PEAK MOD on the monitor shows. FREQUENT: peaks of frequent recurrence, the FCC's "
           "wording for the 100% limit (the highest level reached at least once a second over 10 s). "
           "HIGHEST: the single highest peak in the last 2 s.",
    swatch="Click to choose this element's colour; right-click for the theme's. Unlit segments take a "
           "faint tint of the same colour, like a coloured filter over a real VFD. A colour you change "
           "is kept for this theme: another theme has its own.",
    theme="Every display's colours at once. CLASSIC: the blue-green of a vacuum fluorescent display. "
          "AMBER, GREEN, BLUE and WHITE: other displays of the kind. COLOUR-SAFE: sky blue, with "
          "warnings (REC, OVER, past 0 dB) in orange, apart for every common kind of colour "
          "blindness. HIGH CONTRAST: white and orange on black, nothing else on the glass (no unlit "
          "segments, reflections or glow), and the panels black with white printing. Every theme "
          "meets the WCAG contrast guidelines.",
    theme_reset="This display's colours back to the theme's.",
    rdsscale="How RDS injection is scaled. IEC 62106: the peak of the standard RDS waveform. "
             "STEREO TOOL: about 1.24 times that, which matches Stereo Tool's RDS level setting.",
    enhance="Every enhancement at once, on every band: stereo blend, treble cut, noise reduction, static "
            "cut, the echo canceller, the filters that narrow by themselves, synchronous detection on "
            "AM broadcasts, the AM enhancer, hiss reduction, the hum filter and the blankers. Off, you "
            "hear the station as it arrives; each setting is kept for when it's on again. The Enhance "
            "key and E do the same. The tuner's gain, squelch, Mono and a filter width you choose "
            "yourself aren't touched.",
    sw_blend="Blend toward mono when the signal gets noisy, like a car radio.",
    sw_hicut="Roll off the treble when the signal gets noisy.",
    sw_nr="Spectral noise reduction on weak stations.",
    sw_static="Repair the clicks of brief dropouts and turn static down wherever it outweighs the sound.",
    sw_eq="Echo canceller (adaptive equalizer). AUTO uses it only when it measurably helps. OFF also "
          "stops it learning, which saves a good share of the computer's effort on FM.",
    sw_bw="Broadcast FM's filter. AUTO narrows it only on weak stations, and never on loud music; "
          "WIDE leaves the whole channel open; NARROW holds it at \u00b135 kHz, for a weak station "
          "beside a strong one. This isn't narrowband FM (ham, NOAA weather), which will be a mode of "
          "its own. AM has its own width setting below.",
    sca_deemph="The programs some FM stations send on subcarriers (SCA: reading services, second "
               "languages, background music). 150 \u00b5s is the usual treble boost to undo; if one sounds "
               "muffled, try 75. MAIN, SC67 and SC92 under the Bands & Modes display choose what plays, "
               "on a station that has one; C steps through them.",
    lamp_sca="A program on a subcarrier (SCA) is there: MAIN, SC67 and SC92 under the Bands & Modes "
             "display choose what plays.",
    sca="How much of the station's modulation the subcarrier takes (about 10% is usual), and how far "
        "it stands over the noise up there. An SCA needs a much stronger station than stereo does: "
        "under about 10 dB it's noisy.",
    bars="Overall reception, strength and quality together, like the bars on a phone. "
         "Five bars is a clean, strong station; one bar is barely there.",
    rds_ps="The station's name as it sends it over RDS (some stations scroll it), with the call "
           "letters, frequency and program type.",
    rds_rt="RadioText: what's playing, or whatever message the station is sending.",
    rds_detail="PI: the station's RDS code. TP / TA: traffic program, and a traffic announcement in "
               "progress. Music or speech. Clock: the station's own clock. AF: other frequencies "
               "carrying the same station. Groups per second (about 11 when all get through) and the "
               "share of blocks lost to noise or echoes. On AM, when an add-on is decoding station "
               "data: click here (or press I) for the add-on's own window, if it has one.",
    lamp_stereo="Stereo is playing: the station's stereo pilot is received (or an add-on's own stereo "
                "system, such as Crosby, is in use).",
    lamp_rds="RDS data (station name, song text) is being decoded.",
    lamp_echo="The echo canceller is in use.",
    lamp_nr="Noise reduction is removing hiss.",
    lamp_static="Static cut is taking static out.",
    lamp_mp="Echoes (multipath) detected on this station.",
    lamp_agc="Automatic gain control is setting the tuner gain.",
    lamp_clip="The tuner is overloading. AGC will back the gain off.",
    lamp_lock="The receiver has locked onto the AM carrier.",
    lamp_amst="C-QUAM AM stereo is playing.",
    lamp_amsync="Synchronous detection is playing (Settings > AM detector): the carrier-locked signal "
              "instead of the envelope, the cure for the distortion and pumping of a fading station.",
    lamp_pilot="The C-QUAM stereo pilot is present.",
    lamp_data="An add-on is decoding station data on this AM station (name, text, program type).",
    lamp_alert="An alert is on the air: the station data carries an alert, an emergency or a test. "
               "The alert's text is in the text line.",
    am_data="How well the add-on hears its data. Its own window (press I) has the details.",
    lamp_fm_addon="An add-on has found what it listens for on this station. For Crosby stereo: the "
                  "station's 50 kHz stereo subcarrier, so the station plays in Crosby stereo.",
    fm_addon="What the add-on measures on this station. For Crosby stereo: the strength of the 50 kHz "
             "stereo subcarrier (the 1958 standard is 50%). The line under the station details has more.",
    am_blocks="Station data blocks that failed their check lately. Blocks the decoder could repair "
              "don't count.",
    recwhat="What Rec records. AUDIO: what you hear, as MP3 or WAV; it carries on when you change "
            "band. IQ: what the dongle sends, every station in its 0.9 or 2.2 MHz, to play back later "
            "with Play and tune around in; 1.9 MB a second (4.8 on FM), and tuning is held while it "
            "records. BOTH: the two at once.",
    recfmt="MP3: 160 kbps, about 70 MB an hour. WAV: uncompressed, 690 MB an hour; a WAV carries on "
           "in a new file every 3.9 GB.",
    recmp3="MP3 needs the lameenc package: pip install lameenc (in radioconda's prompt on Windows; "
           "on Ubuntu, pip install --user lameenc, with --break-system-packages on 23.04 and newer). "
           "Until then, audio is recorded as WAV.",
    recdir="Where recordings go: named for when, where and the mode (2026-12-08_190312_146.94MHz_NFM). "
           "An IQ recording's .json beside it says where it was tuned, for Play. OPEN shows the folder.",
    finish="The panels' finish: brushed silver; dark gunmetal; champagne, the warm brushed gold of a "
           "lot of 70s and 80s hi-fi; walnut woodgrain, the simulated wood of early-80s video "
           "recorders; or black. The printing changes with it to stay readable; the keys and displays "
           "stay as they are. The HIGH CONTRAST colour theme makes the panels black while it's chosen.",
    prename="A name for this preset, shown on the tuner's text row while you're on it (station data "
            "from the station itself comes first). A repeater's call sign, a club's name.",
)
