"""The quick draft, the full pass behind it, and the split note network."""
import importlib, json, sys, time
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0, str(Path(__file__).parents[1]))


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("WOODSHED_DATA", str(tmp_path))
    for m in [m for m in sys.modules if m.startswith("engine")]:
        del sys.modules[m]
    pl = importlib.import_module("engine.pipeline")
    d = pl.LIBRARY / "yt-ccccccccccc"
    d.mkdir()
    (d / "song.wav").write_bytes(b"")
    pl.jsave(d / "meta.json", {"title": "x", "duration": 240})
    return pl, d


def fakes(pl, monkeypatch, seen, split=None):
    """The real order of work with the slow listening replaced."""
    bars = [{"i": 0, "start": 0, "end": 2, "beats": [0, .5, 1, 1.5]}]
    monkeypatch.setattr(pl, "load", lambda *a, **k: np.zeros((100, 2), np.float32) if not k.get("mono") else np.zeros(100, np.float32))
    monkeypatch.setattr(pl.rhythm, "track", lambda *a: {"bars": bars, "bpm": 120, "meter": 4})
    monkeypatch.setattr(pl, "draft_split", split or (lambda song: song.dir / "stems-draft"))
    monkeypatch.setattr(pl, "warm", lambda: None)
    monkeypatch.setattr(pl, "write_web", lambda *a: None)
    monkeypatch.setattr(pl, "do_chords", lambda *a: [])
    monkeypatch.setattr(pl, "small", lambda *a: {})
    monkeypatch.setattr(pl.harmony, "beat_features", lambda *a: {})
    monkeypatch.setattr(pl, "do_words", lambda *a: ([], {"from": "none"}))
    monkeypatch.setattr(pl, "do_form", lambda *a: [])
    monkeypatch.setattr(pl, "do_notes", lambda song, bars, stems=None, quick=False, heard=None: {"parts": [], "quick": quick})

    def finish(sid):
        c = pl.LIBRARY / sid / "cache"
        q = pl.jload(c / "notes.json")["quick"]
        seen.append(("draft" if q else "final", (pl.LIBRARY / sid / "song.json").exists()))
        pl.jsave(pl.LIBRARY / sid / "song.json", {"quick": q})
    monkeypatch.setattr(pl, "finish", finish)


def test_draft_first_then_the_full_version_replaces_it(lib, monkeypatch):
    pl, d = lib
    seen = []
    fakes(pl, monkeypatch, seen)

    def slow(song):
        for _ in range(200):
            if pl.is_draft(d) and pl.jload(d / "status.json")["draft_ready"]:
                break
            time.sleep(.02)
        s = pl.jload(d / "status.json")
        assert s["draft_ready"] and s["state"] == "working" and s["eta"] > 0
        assert not (d / "cache" / "separate.json").exists()
        return {}
    monkeypatch.setattr(pl, "do_separate", slow)
    pl.analyse(d.name)
    assert [s[0] for s in seen] == ["draft", "final"]
    assert pl.jload(d / "song.json") == {"quick": False} and not pl.is_draft(d)
    assert not (d / "cache-new").exists() and not (d / "stems-draft").exists()
    assert pl.jload(d / "status.json")["state"] == "ready"


def test_a_failed_draft_does_not_stop_the_full_version(lib, monkeypatch):
    pl, d = lib
    seen = []

    def broken(song):
        raise RuntimeError("no graphics chip")
    fakes(pl, monkeypatch, seen, broken)
    monkeypatch.setattr(pl, "do_separate", lambda s: {})
    pl.analyse(d.name)
    assert [s[0] for s in seen] == ["final"]


def test_closing_during_the_full_pass_carries_on_without_a_second_draft(lib, monkeypatch):
    pl, d = lib
    seen = []
    fakes(pl, monkeypatch, seen)

    def closed(song):
        raise RuntimeError("closed")
    monkeypatch.setattr(pl, "do_separate", closed)
    with pytest.raises(RuntimeError):
        pl.analyse(d.name)
    for _ in range(100):
        if pl.is_draft(d):
            break
        time.sleep(.02)
    time.sleep(.2)
    assert pl.is_draft(d)
    # "Listen again" on a draft must not pass its rough notes off as final ones.
    pl.start_over(d.name, ("lyrics", "form"))
    assert not (d / "cache-new" / "notes.json").exists()
    monkeypatch.setattr(pl, "do_separate", lambda s: {})
    pl.analyse(d.name)
    assert [s[0] for s in seen] == ["draft", "final"] and pl.jload(d / "song.json") == {"quick": False}


def test_songs_list_shows_a_draft(lib):
    pl, d = lib
    s = importlib.import_module("engine.server")
    pl.jsave(d / "song.json", {})
    pl.jsave(d / "draft.json", {})
    pl.Song(d.name).status("separate")
    (d / "cache-new").mkdir()
    pl.jsave(d / "cache-new" / "separating.json", {"done": 2, "of": 24, "left": 100})
    row = s.songs()[0]
    assert row["ready"] and row["draft"] and row["status"]["draft_ready"] and row["status"]["state"] == "working"
    assert row["status"]["done"] == 2 and 100 < row["status"]["eta"] < 400
    (d / "draft.json").unlink()
    assert not s.songs()[0]["draft"]


def test_side_by_side_recurrent_layers_match_torch():
    import torch
    from engine.notes_ov import gru
    g = [torch.nn.GRU(20, 256, num_layers=2, batch_first=True, bidirectional=True) for _ in range(3)]
    x = torch.randn(3, 2, 30, 20)
    with torch.no_grad():
        got = gru([(m, 1) for m in g], gru([(m, 0) for m in g], x))
        for i, m in enumerate(g):
            assert torch.allclose(got[i], m(x[i])[0], atol=1e-5)


def test_separator_frames_suit_the_graphics_chip():
    from engine import roformer_ov as R
    assert R.frames(R.CHUNK, 512) * 62 % 8 == 0


def test_listen_again_on_a_draft_keeps_finished_separation(lib):
    pl, d = lib
    pl.jsave(d / "song.json", {})
    pl.jsave(d / "draft.json", {})
    (d / "cache-new").mkdir()
    for f in ("separate", "lyrics"):
        pl.jsave(d / "cache-new" / f"{f}.json", {})
    pl.start_over(d.name, ("lyrics", "form"))
    assert [f.stem for f in (d / "cache-new").iterdir()] == ["separate"]


def test_a_fix_saved_while_the_full_version_lands_is_kept(lib, monkeypatch):
    pl, d = lib
    fakes(pl, monkeypatch, [])
    monkeypatch.setattr(pl, "do_separate", lambda s: {})
    pl.jsave(d / "fixes.json", {"setup": {"tuning": "Standard", "capo": 0, "auto": True}})
    real, hit = pl.lock, []

    def lock(sid):                                  # someone saves a fix just before the lock is taken
        if not (d / "draft.json").exists() and (d / "cache" / "notes.json").exists() and not hit:
            hit.append(1)
            pl.jsave(d / "fixes.json", {"setup": {"tuning": "Standard", "capo": 0, "auto": True}, "notes": {"main:1.00:60": {"delete": True}}})
        return real(sid)
    monkeypatch.setattr(pl, "lock", lock)
    pl.analyse(d.name)
    assert hit and pl.jload(d / "fixes.json").get("notes")


def side_song(pl, d):
    pl.jsave(d / "cache" / "rhythm.json", {"bars": []})
    pl.jsave(d / "cache" / "notes.json", {"more": True, "parts": [{"id": "main"}]})


def test_left_and_right_guitars_join_after_the_song_is_ready(lib, monkeypatch):
    pl, d = lib
    (d / "cache").mkdir()
    side_song(pl, d)
    pl.Song(d.name).status("done", "ready", sides=True)
    seen = []

    def notes(song, bars, sides=False):
        seen.append(pl.jload(d / "status.json"))
        return {"parts": [{"id": "left"}, {"id": "right"}]}
    monkeypatch.setattr(pl, "do_notes", notes)
    monkeypatch.setattr(pl, "finish", lambda sid: {"done": True})
    assert pl.add_sides(d.name) == {"done": True}
    assert seen[0]["state"] == "ready" and seen[0]["sides"]          # already open to play while they are written
    kept = pl.jload(d / "cache" / "notes.json")
    assert [p["id"] for p in kept["parts"]] == ["main", "left", "right"] and not kept["more"]
    assert not pl.jload(d / "status.json")["sides"]
    assert pl.add_sides(d.name) is None and len(seen) == 1           # and only once


def test_a_failure_in_the_side_guitars_leaves_the_song_ready(lib, monkeypatch):
    pl, d = lib
    (d / "cache").mkdir()
    side_song(pl, d)
    pl.Song(d.name).status("done", "ready", sides=True)

    def broken(*a, **k):
        raise RuntimeError("no graphics chip")
    monkeypatch.setattr(pl, "do_notes", broken)
    assert pl.add_sides(d.name) is None
    s = pl.jload(d / "status.json")
    assert s["state"] == "ready" and not s["sides"] and not s["error"]
    assert [p["id"] for p in pl.jload(d / "cache" / "notes.json")["parts"]] == ["main"]


def test_listen_again_during_the_side_guitars_stays_queued(lib, monkeypatch):
    pl, d = lib
    (d / "cache").mkdir()
    side_song(pl, d)
    pl.Song(d.name).status("done", "ready", sides=True)

    def asked(song, bars, sides=False):              # what the server writes when someone presses Listen again
        pl.jsave(d / "status.json", {"state": "queued", "sides": False})
        return {"parts": [{"id": "left"}]}
    monkeypatch.setattr(pl, "do_notes", asked)
    assert pl.add_sides(d.name) is None
    assert pl.jload(d / "status.json")["state"] == "queued"


def test_a_crash_in_the_side_guitars_keeps_the_song_ready(lib):
    pl, d = lib
    s = importlib.import_module("engine.server")
    pl.jsave(d / "song.json", {})
    pl.Song(d.name).status("done", "ready", sides=True)
    s.run([sys.executable, "-c", "raise SystemExit(3)"], d, d.name)
    got = pl.jload(d / "status.json")
    assert got["state"] == "ready" and got["sides"]


def test_older_songs_are_brought_up_to_date(lib, monkeypatch):
    pl, d = lib
    (d / "cache").mkdir()
    side_song(pl, d)
    pl.jsave(d / "song.json", {"version": pl.VERSION - 1})
    assert pl.old(d)
    monkeypatch.setattr(pl, "finish", lambda sid: pl.jsave(d / "song.json", {"version": pl.VERSION}))
    pl.freshen()
    assert not pl.old(d)
