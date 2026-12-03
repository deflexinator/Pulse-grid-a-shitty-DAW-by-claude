# Pulse Grid Desktop

Pulse Grid with a plugin host and real project files. It opens on a project list, saves each song
to a folder on your computer, exports WAV, MP3 and MIDI, imports MIDI, looks in your VST3 and VST folders, and plays a
track through a VST3 instrument.

**Status: untested with real plugins, real Windows or the real MP3 encoder.** It was written and checked without access to Windows or to
any plugin, so expect to fix a few things on your machine. The page, project saving and opening, WAV export, MP3 export through ffmpeg, the folder scanning,
the local server and the render-and-play path were tested here with a built-in demo synth.

## Run it

You need Python 3.9 or newer from python.org (tick "Add python.exe to PATH" when installing).

1. Double-click `run.bat`. It installs `pedalboard`, `mido`, `numpy` and `lameenc` (the MP3
   encoder, optional), starts the app and opens an app-style window (Edge or Chrome). Closing the
   window quits the app.
2. The home screen is the project opener. Press **+ New project**, name it, and start writing.
   See "Projects and saving" below.
3. Click **Plugins** at the top. Your standard plugin folders are scanned automatically.
4. Paste a folder or a `.vst3` / `.dll` path into the box and press **Add** for anything stored
   somewhere else. In Explorer, shift + right-click a file and choose "Copy as path".
5. In the playlist, press **Notes** on a track to open its piano roll, then choose a plugin in the
   **Plugin** menu above the grid. Choosing a built-in **Sound** switches the track back.
6. Press **Play**. Plugin tracks are rendered first (a short wait), then play together with the
   built-in tracks.

## Projects and saving

- **Home screen.** The app starts on a list of your saved projects (newest first, with track count,
  length, tempo and when you last edited it). Press **+ New project** to make one. Press a card to
  open it. The back arrow at the top left returns to the list.
- **Where projects live.** By default in `Documents\PulseGrid\Projects`. Each project is its own
  folder with a `project.json` file (plus `project.backup.json`, the previous save) and any audio
  you export. Press **Change folder** on the home screen to use another folder. You can also set
  `PULSEGRID_PROJECTS_DIR`.
- **Saving.** Changes autosave about a second and a half after you stop. **Save** (next to
  Settings) or Ctrl+S saves right away. The name at the top shows Saved, Saving or Unsaved changes.
  Leaving to the project list saves first.
- **Save menu** (the arrow beside Save): Save project, **Save as .wav**, **Save as .mp3**, **Save as .mid**,
  and Show project folder. Audio is the whole song (Song length in Settings) as 44.1 kHz stereo, saved in
  the project folder as `<project name>.wav` or `.mp3` with a short tail so notes can ring out.
  Muted tracks, and tracks not soloed while another is soloed, are left out. Plugin tracks are
  rendered through their plugin.
- **MP3 needs an encoder.** `run.bat` installs `lameenc`. If it is missing, the app falls back to
  `ffmpeg` if that is on your PATH. With neither, the menu shows how to fix it. WAV always works.
- **Patterns.** In the playlist, click an empty spot in a lane to insert a new, empty pattern. It starts 4 bars long
  (less if the next pattern is closer). Its length is yours to set: drag its **right edge** to make it longer or
  shorter, or its **left edge** to change where it starts (the notes stay where they are in the song). Drag the middle
  to move it. It snaps to whole bars, is at least one bar, and can be as long as **Longest pattern** in Settings. It
  cannot run into the next pattern in its lane. Notes cut off by a shorter pattern are removed, and Undo brings them
  back. The part of the piano roll after the pattern's end is shaded and locked. Songs saved earlier keep the length
  their patterns had. Each pattern has its own notes. Right-click one (or press and hold on a touch screen) for **Copy**,
  **Paste**, **Rename**, **Delete** and **Edit notes**. Paste on a pattern replaces its notes. On empty
  space the menu offers **New pattern** and **Paste here**. Double-click a pattern to edit its notes.
  Projects saved by the previous version open fine: each old clip becomes its own pattern.
- **Synth window.** On a track that uses the **Synth** sound, press **Notes** and then **Edit synth** (next to the Sound
  buttons) to open a draggable synth window. It has three oscillators (sine, triangle, square, saw, rounded saw, noise), each with
  coarse tuning (±24 semitones), fine tuning (±1 semitone), detune, pan, phase offset, phase invert and level. Oscillator 3
  has an **AM** switch (it shapes the loudness of oscillators 1 and 2). There is also a filter (low/high/band-pass with
  cutoff, resonance, key tracking and an envelope), a volume envelope (ADSR), **Phase random**, and **HQ export**. The
  little keyboard at the bottom plays the sound. Settings are saved with the track and work in exports.
- **Track color.** Click the small colored square at the left of a track (or **Color** in the piano
  roll's track bar) to pick a color or slide through every hue.
- **Piano keys.** The piano roll shows a drawn keyboard with white and black keys. Click a key to hear
  it. Rows outside the chosen scale are greyed and locked; pick Chromatic in Settings to use every note.
- **Piano roll range.** New songs show the whole keyboard, C0 up to G9 (MIDI stops at note 127, so there
  is no C10). The roll scrolls up and down and opens on your notes, or on middle C when empty. Settings >
  Pitch lets you start lower or higher and use 1 to 10 octaves, for a smaller, taller-keyed roll.
- **MIDI files (.mid).** A MIDI file holds the notes, not the sounds, so it is the way to share a song
  without sharing instruments.
  - **Save as .mid** writes `<project name>.mid` in the project folder (standard type 1 file, 480 ticks per
    beat). Every track becomes a MIDI track named after it, with each pattern's name as a marker. Drums go
    on channel 10 as General MIDI kick 36, snare 38 and hat 42. Tempo and time signature are included.
    Instruments and plugin choices are not saved, since MIDI cannot carry them. The file opens in FL Studio,
    Ableton, GarageBand, MuseScore and similar programs.
  - **Import .mid** (home screen) makes a new project from a MIDI file and opens it. Give each track your
    own instrument afterwards. Notes snap to sixteenths and are cut into 4-bar patterns. Up to 8 tracks
    are kept. Notes outside the piano roll's range are moved by octaves to fit, drum sounds other than
    kick, snare and hats are skipped, and later tempo changes are ignored. A message after importing
    lists anything that was changed. Files timed in SMPTE frames are not supported.
- **Sharing a project.** Send the project's whole folder (zip it), or just the `.mid` file. To open a
  shared folder, unzip it into your projects folder. To use a `.mid`, press **Import .mid**.
- **The website version** has a Save button too. Its menu saves the project as `<name>.pulsegrid.json` and exports
  `.wav`, `.mp3` or `.mid` (each wrapped in a `.zip`, because the website only allows certain download types).
  **Open** in that menu loads a `.pulsegrid.json` or a `.mid`. Built-in sounds only; plugins need this desktop app.
- **Renaming** a project: rename its folder in Explorer while the app is on the home screen.

## Make the .exe

Double-click `build.bat`. It produces `dist\PulseGrid.exe`, which you can copy anywhere. Your
plugin folders, added paths and projects folder are stored in `%APPDATA%\PulseGrid\config.json`.

## Folders that are scanned

VST3: `C:\Program Files\Common Files\VST3`, the (x86) equivalent, and
`%LOCALAPPDATA%\Programs\Common\VST3`.

VST: `C:\Program Files\VSTPlugins`, `C:\Program Files\Steinberg\VSTPlugins`,
`C:\Program Files\Common Files\VST2`, `C:\Program Files\Common Files\Steinberg\VST2`, and the
(x86) equivalents.

To scan more folders without using the page, set `PULSEGRID_SCAN_DIRS` to a list separated by `;`.

## What works and what does not

- **VST3 instruments (synths, samplers, drum machines) work.** Pitched rows send MIDI notes with
  the note length you drew. The Kick, Snare and Hat rows send MIDI notes 36, 38 and 42.
- **VST2 `.dll` plugins are listed but cannot be played.** The audio engine (Pedalboard) only
  hosts VST3. Many VST2 plugins also come as a VST3, so check the VST3 folder for the same name.
  Some `.dll` files in VST folders are helper libraries rather than plugins.
- **Effect plugins (reverb, EQ) are not supported yet.** Choosing one gives an error message.
- **No live playing.** Plugin tracks are rendered before playback starts. Note edits and tempo
  changes take effect the next time you press Play. Mute and solo work while playing.
- **Tails are cut at the loop point.** A note ringing past the end of the song or pattern stops.
- **Open plugin** shows the plugin's own window so you can pick a sound. Close it to carry on.
  The plugin's settings are saved with the track when your Pedalboard version supports it.
  Update with `pip install -U pedalboard` if the button reports it cannot show windows.
- Each track gets its own copy of a plugin, so two tracks can use the same synth with different
  sounds.

## Trying it without a plugin

Set `PULSE_DEMO=1` before running (`set PULSE_DEMO=1` then `python app.py`). A "Demo synth (test)"
entry appears in the plugin menu so you can check the whole pipeline.

## Safety

The app only listens on `127.0.0.1`, checks a random token on every request, and only loads
plugins from the scanned list. Loading a plugin runs that plugin's code, so only add folders you
trust.
