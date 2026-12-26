"""Where things live. Audio, models and song data stay outside OneDrive."""
import os
from pathlib import Path

DATA = Path(os.environ.get("WOODSHED_DATA", Path.home() / ".woodshed"))
LIBRARY = DATA / "library"
MODELS = DATA / "models"
BENCH = DATA / "bench"
for _p in (LIBRARY, MODELS, BENCH):
    _p.mkdir(parents=True, exist_ok=True)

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
