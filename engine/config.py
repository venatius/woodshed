"""Where things live. Audio, models and song data stay outside OneDrive."""
import os
import time
from pathlib import Path

DATA = Path(os.environ.get("WOODSHED_DATA", Path.home() / ".woodshed"))
LIBRARY = DATA / "library"
MODELS = DATA / "models"
BENCH = DATA / "bench"
for _p in (LIBRARY, MODELS, BENCH):
    _p.mkdir(parents=True, exist_ok=True)

PLAYING = DATA / "playing"          # its date is the last time the page said a song is playing


def playing():
    """Is someone playing a song right now? The page repeats it every few seconds, so a closed tab stops counting by itself."""
    try:
        return time.time() - PLAYING.stat().st_mtime < 12
    except OSError:
        return False


def breathe(worked):
    """Between two pieces of work on the graphics chip. The browser draws with the same chip and drops frames while a
    piece runs, so a playing song gets it four fifths of the time, and work goes on as soon as the music stops."""
    end = time.time() + min(30.0, worked * 4)
    while playing() and time.time() < end:
        time.sleep(0.25)


class Plain(ValueError, RuntimeError):
    """A problem described in words the person can act on. Only these are shown as they are."""


def why(e, other="Something went wrong inside Woodshed. Try again."):
    if isinstance(e, Plain):
        return str(e)
    if isinstance(e, MemoryError):
        return "This computer ran out of memory. Close other apps, then try again."
    if getattr(e, "errno", None) == 28:
        return "The disk is full. Free some space, then try again."
    return other


# Low string to high string, as MIDI note numbers.
TUNINGS = {
    "Standard": [40, 45, 50, 55, 59, 64],
    "Half step down": [39, 44, 49, 54, 58, 63],
    "Whole step down": [38, 43, 48, 53, 57, 62],
    "Drop D": [38, 45, 50, 55, 59, 64],
    "Drop D, half step down": [37, 44, 49, 54, 58, 63],
    "Drop C": [36, 43, 48, 53, 57, 62],
    "Two whole steps down": [36, 41, 46, 51, 55, 60],
}
MAX_FRET = 22
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLAT_NAMES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
