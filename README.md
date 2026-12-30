[![Woodshed: hear a song, play its guitar part](docs/images/cover.png)](https://venatius.github.io/woodshed/)

**[Try the demo in your browser](https://venatius.github.io/woodshed/)**: four recordings in the real player, nothing to install.

# Woodshed

**Woodshed learns a song the way a guitarist does: it listens, works out where your hands go, and tells you when it isn't sure.**

For guitarists who love a song but don't know the notes. Give it a recording and it writes one playable electric guitar part, with tab, chords, strumming, picking and lyrics in time with the music. It runs on an ordinary laptop, with no cloud AI service.

![The tab lights up in time with the song, the fretboard and chord show where each hand goes, then the whole app plays along](docs/images/demo.webp)

## What it does

![Close-ups of the tab, the chord panel and the fretboard, each in a different guitar colour](docs/images/features.webp)

| Feature | What you get |
|---|---|
| **One part for one guitarist** | Records layer two or three guitars. Where a lead plays, Woodshed follows it and keeps the chords the same hand can reach. Where the song is strummed or picked, the full part stays. The other guitars are one click away. |
| **Both hands** | A live fretboard shows where the fretting hand goes. Beside it are the chord you are holding, the next one, and what the picking hand does in each bar. |
| **Honest about doubt** | Notes it is less sure of are in brackets, and bars to check by ear are marked. |
| **Built for practice** | Loop a section, slow it down without changing the pitch, build the speed back up, and turn any instrument in the record up or down. |

[How accurate is it?](#how-accurate-is-it) · [Use it](#use-it) · [How it works](#how-it-works) · [Limits](#what-it-cannot-do-well) · [Set it up](docs/SETUP.md)

## How accurate is it?

Tested on [GuitarSet](https://guitarset.weebly.com/), recordings where every note is known, by two players whose recordings were not used to tune the app. Each one goes through the whole app: audio in, finished tab out.

| One guitar, ten recordings | Score (F1, out of 1) |
|---|---|
| Right note, within 50 ms | 0.90 |
| Right note on the right string and fret, with the tuning set by you | 0.83 |
| Right note on the right string and fret, with the tuning guessed | 0.69 |

The last two differ because a wrong guess of the tuning or capo (2 of the 10 recordings) moves every note to other frets, even though the notes are right. Setting the tuning and capo in the Tuning panel fixes that.

| The same kind of recording with a band around it | Right note, within 50 ms |
|---|---|
| Guitar alone | 0.93 |
| Guitar mixed with drums, bass and the rest of a band, then separated again | 0.92 |

This one scores the notes heard, before the tab is written. Of the twelve recordings used, one is left out because its reference notes start 0.4 seconds early. The band is mixed in from other songs, so it does not play along with the guitar. That makes this a test of the separation, not of a real record. A real one, with distortion and layered guitars, is harder and has not been scored.

| Two guitars at once, four recordings | Share of its notes in the tab |
|---|---|
| Lead guitar, heard | 79% |
| Lead guitar, kept in the one-guitar part | 66% |
| Backing guitar, kept in the one-guitar part | 45% (one player cannot play both) |

With only four two-guitar recordings, treat those shares as rough: the lead kept ranged from 52% to 92%. These four are clean recordings with no band. Expect more mistakes on real songs. Run `tests/bench_app.py`, `tests/bench_app.py two` and `tests/bench_band.py` to repeat the tests.

## Use it

1. Double-click `Start Woodshed.bat`. It opens http://localhost:4777. Keep the black window open while you play.
2. Paste a YouTube link, a Spotify song link or a song name, or drop in an audio file.
3. Open the quick draft while the full version is worked out. Woodshed tells you when it is ready. Songs are saved after that and open straight away.

| View | What it shows |
|---|---|
| Guitar part | The record's guitars as one playable part: picking, strums, bends, slides and hammer-ons |
| Fingerstyle | Bass, tune and chords arranged for one guitar |
| Easy or Full | Easy keeps the beat and the shape of the part, with fewer notes and simpler chords |
| Chords | Lyrics with chords above the words and the strum pattern for each section |

**How sure it is:** plain numbers were heard clearly. Numbers in brackets, and bars with a wavy pencil line, need checking by ear. Thin strum arrows are suggested from the rhythm; thick ones were heard.

**Repeated strums:** a chord strummed over and over is written once, then each strum is a single line. A different shape or a clearly heard extra note is still written. Doubtful notes inside those strums are left out. Click a line to see every note in that bar, or press More, Repeated strums, Every note.

**Fix things:** click a note or chord. Double-click a string to add a note. Ctrl+Z undoes. Fixes survive "Listen again".

**Watch the hands in a video:** the same note can be played in several places, and sound alone cannot always tell which. Press the camera button and paste a lesson, cover or live video of the song. Woodshed finds the guitar neck by itself and follows both hands. Each hand changes the tab only when it fits the notes clearly better than chance. If the neck is too hard to find, the app asks you to click its four corners. It works best with a still camera and the whole neck in view.

**Published tabs:** copy a tab from any site, then More, Compare with a tab. The app does not scrape tab sites, because their terms forbid it.

**Look and feel:** each song has a guitar finish as its colour. More lets you change it, switch between light and dark, or turn animation off.

Press More, Keyboard shortcuts for all the keys. Page Up and Page Down work with most foot pedals.

## How it works

| Step | Tool | File |
|---|---|---|
| Get the audio | yt-dlp, ffmpeg. Spotify links only give the title; audio comes from YouTube | `engine/ingest.py` |
| Separate instruments | BS-Roformer-SW on the Intel graphics chip through OpenVINO | `engine/roformer_ov.py` |
| Beats and bars | Beat This! | `engine/rhythm.py` |
| Chords, key, tuning, capo | lv-chordia plus own logic | `engine/harmony.py`, `shapes.py` |
| Guitar notes | hf_midi_transcription, `guitar-fl` weights | `engine/notes.py` |
| Check its own work, bar by bar | own | `engine/check.py` |
| Bends, slides, mutes | own | `engine/technique.py` |
| Where to play each note | own, tuned on GuitarSet | `engine/fretting.py` |
| Lyrics | LRCLIB, or faster-whisper when none exist | `engine/lyrics.py` |
| Quick first draft | the same steps on a lighter split | `engine/draft.py` |
| Both hands from a video | YOLO keypoints, OpenCV tracking and MediaPipe hands | `engine/vision.py`, `watch.py` |
| One part from several guitars | own | `engine/blend.py` |
| Fingerstyle and easy versions | own | `engine/arrange.py` |

Code is here. Python, models, songs and test recordings are in `%USERPROFILE%\.woodshed`, because they are several GB. Each song folder keeps its fixes in `fixes.json`.

## What it cannot do well

- Several distorted guitars at once: it hears the mix, so parts can blend together.
- Fast solos: the notes are usually right, the place on the neck is right about 7 times in 10.
- Tuning and capo cannot be proven from sound. Without ringing open strings, a capo usually cannot be heard, so Woodshed assumes standard tuning. It suggests the most comfortable setup; change it by clicking Tuning.
- Strumming hands in videos: they blur and leave the picture, so often only the fretting hand is used. It cannot tell which finger of the picking hand plays.
- Thin strum arrows are worked out from the rhythm, not heard.
- Songs tuned lower than two whole steps down: the lowest notes are left out, and the Tuning panel says how many.

## Improving it

- It remembers your fixes and chord shapes. The Accuracy page turns patterns in them into suggestions you can review. It never edits its own code.
- Measure any change before keeping it:

```powershell
& "$HOME\.woodshed\venv\Scripts\python.exe" -m pytest -q tests
& "$HOME\.woodshed\venv\Scripts\python.exe" tests/bench_app.py --save "what changed"
& "$HOME\.woodshed\venv\Scripts\python.exe" tests/bench_fretting.py 60 --fit
node --test tests/strum.test.mjs
node tests/page.mjs
```

## Licences worth knowing

This is a personal project. Apart from the four GuitarSet recordings in the demo, no songs, lyrics or model weights are in this repository, and there is no licence yet for reusing its own code.

- **Included here:** the Instrument Sans font (OFL), Lucide icons (ISC) and Signalsmith Stretch (MIT). Their licences are in `licenses/`.
- **Neck finder weights, not included:** they come from [Guitar-Analyzer](https://github.com/MaksymMaryniuk/Guitar-Analyzer), which says MIT. They were trained with Ultralytics YOLO, and Ultralytics says models made with it fall under AGPL-3.0 unless you buy a licence. Treat them as AGPL-3.0.
- **Separation weights, not included:** no licence is stated, so check before using them for anything else.
- **Test recordings, not included:** GuitarSet is CC BY 4.0.
- **Pictures on this page:** they show recordings from GuitarSet by Xi, Bittner, Pauwels, Ye and Bello, with two guitars mixed together, used under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## Another computer

Woodshed needs Windows 11 and an Intel graphics chip. See [docs/SETUP.md](docs/SETUP.md).
