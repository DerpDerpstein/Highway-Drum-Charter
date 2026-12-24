# Highway Drum Charter

Turns a song (MP3 or a YouTube link) into a Clone Hero **Expert pro-drums** chart, packed as one `.sng` file, then lets you fix it in a drum-highway editor that looks like Drum Chart Hero PC.

## What the AI does
1. **Splits the song** into a drum stem and a no-drums stem (Demucs `htdemucs_ft`, on your NVIDIA GPU).
2. **Finds the beat** (Beat This!). Stretches with a steady tempo (songs recorded to a click) become one exact tempo; songs played without a click get a beat map that follows the band, nudged onto the kick and snare.
3. **Finds drum hits** in the drum stem (ADTOF): kick, snare, toms, hi-hat, crash/ride. Toms are split into tom 1 / tom 2 / floor by pitch; ride vs crash by pattern.
4. **Snaps** every hit to the grid (16ths, triplets or 32nds, whichever fits each beat).

## Soundslice songs (three tracks)
If you have the **full mix** (playthrough), the **drumless** and the **drums-only** track, use the *Soundslice song* box instead. Drop all three files on it: they are sorted by file name, and you can change any box.
- The tracks are lined up by the click at the start of each file, and checked by matching the drums and the band against the full mix. Without a click, the music alone is used. The click is then silenced.
- The chart comes from the real drum track, so there is no AI separation. Quiet kicks, snares and toms are checked against the song's own drum sounds, toms are told apart in the stereo sides, and a crash that is played like a ride goes on green.
- Hits that keep landing on the same spot in the beat (a swung off-beat) all snap to the same grid line.

## Album art
Click a song's picture in *Your charts* (or in the editor) to choose one, or drop a picture on the song. The Soundslice box has its own *Album art* button. Export the song again after changing it.

## Lanes (Clone Hero 4-lane pro drums)
| Lane | Tom | Cymbal |
|---|---|---|
| Kick | orange bar across all lanes | |
| Red | snare | |
| Yellow | tom 1 | hi-hat |
| Blue | tom 2 | ride |
| Green | floor tom | crash |

## Install (once)
Double-click **Setup (run once).bat**. It installs Python 3.11, PyTorch with CUDA and the AI models into this folder (`.venv`, about 4 GB). Nothing else on the PC is changed.

## Run
Double-click **Start Highway Drum Charter.bat**. It opens http://localhost:47620/ in your browser. Keep the black window open while you chart.

## Editor
- **Click** a lane: tom (snare on red). **Double-click**: cymbal. **Click the KICK column**: kick.
- **Drag** a note to move it (snaps to the grid). **Right-click** or right-drag to delete. **Drag empty space** to select a box; **Del** deletes, **C** switches tom ↔ cymbal.
- **Snap**: 1/4, 1/8, 1/16, 1/32, 1/12 and 1/24 (triplets), or Off.
- **Speed**: 50–100 %, pitch stays the same.
- **Tap passes** (Tap tab, or keys 1–5): play the song and tap one part: 1 kick, 2 snare, 3 hi-hat/tom 1, 4 ride/tom 2, 5 crash/floor tom. Space or F = cymbal, J = tom. Your taps replace only that part, from where you started to where you stop (Enter). Esc cancels.
- **Beat map** tab: metronome check, drag beat lines, add/remove beats, set where bars start, or tap the beat to replace a stretch.
- **AI** tab: change how sensitive each drum is and re-detect only the parts you tick.
- **Export**: writes `Artist - Title.sng` (notes.chart, song.ogg, drums.ogg, album.jpg) to the output folder set in Settings.

Projects (stems and your edits) are kept in `Projects\`, exported songs in `Output\` unless you pick another folder.
