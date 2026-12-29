"""Bad input, damaged files, two requests at once, and going easy while a song is playing."""
import io, json, os, subprocess, sys, threading, time
from pathlib import Path
import numpy as np
import pytest
import soundfile as sf
sys.path.insert(0, str(Path(__file__).parents[1]))
from test_server import client                              # noqa: F401  (the same throwaway library)

SID = "file-0123456789ab"
U = f"/api/songs/{SID}"


def server():
    return sys.modules["engine.server"]


@pytest.fixture
def song(client):
    """A tiny real song, put together from what the listening would have found."""
    pl = sys.modules["engine.pipeline"]
    d = client.lib / SID
    (d / "cache").mkdir(parents=True)
    bars = [{"i": i, "start": i * 2.0, "end": i * 2.0 + 2, "beats": [i * 2 + k / 2 for k in range(4)]} for i in range(6)]
    notes = [{"t": i / 2, "d": .4, "midi": m, "vel": 90, "conf": .9} for i, m in enumerate([52, 55, 59, 64] * 6)]
    for name, v in {"rhythm": {"bars": bars, "bpm": 120, "meter": 4}, "harm": None,
                    "notes": {"cents": 0, "parts": [{"id": "main", "label": "Whole", "notes": notes, "bar_score": [.8] * 6}]},
                    "chords": [{"start": 0, "end": 12, "label": "E:min"}],
                    "lyrics": {"lines": [], "source": {"from": "none"}, "melody": []},
                    "form": [{"label": "Verse", "start": 0, "end": 12, "first": 0, "last": 5}]}.items():
        pl.jsave(d / "cache" / f"{name}.json", v)
    pl.jsave(d / "meta.json", {"title": "x", "artist": "", "duration": 12, "added": 1})
    pl.jsave(d / "status.json", {"state": "ready"})
    pl.finish(SID)
    client.dir = d
    return client


def wav(y, sr=44100):
    f = io.BytesIO()
    sf.write(f, y, sr, format="WAV")
    return f.getvalue()


def send(client, data, name="x.mp3"):
    return client.post("/api/upload", files={"file": (name, data)})


def raw(c, path, text, how="POST"):
    """Send text as it is, since NaN and half letters are not proper JSON."""
    return c.request(how, U + path, content=text, headers={"content-type": "application/json"})


def tone(s, amp=.3):
    return amp * np.sin(np.arange(int(44100 * s)) * .05)


@pytest.mark.parametrize("data,say", [(b"", "no audio"), (wav(np.zeros(0)), "less than a second"), (wav(tone(.2)), "less than a second"),
                                      (wav(np.zeros(44100 * 3)), "silent"), (b"#EXTM3U\nhttp://127.0.0.1:9/a.ts\n", "no audio")])
def test_recordings_without_a_song_are_refused(client, data, say):
    r = send(client, data)
    assert r.status_code == 400 and say in r.json()["detail"]
    assert list(client.lib.iterdir()) == [] and not list((client.lib.parent / "incoming").iterdir())


@pytest.mark.parametrize("name,title", [("___.mp3", "New song"), ("..\\..\\evil.mp3", "evil"), ("\U0001f3b8 <b>.txt", "\U0001f3b8 <b>")])
def test_odd_file_names(client, name, title):
    sid = send(client, wav(tone(2, .02)), name).json()["id"]                  # mono, quiet and wrongly named is fine
    assert client.get("/api/songs").json()[0]["title"] == title
    assert sf.info(str(client.lib / sid / "song.wav")).channels == 2


def test_the_same_request_several_times_at_once_starts_one_job(song):
    def four(fn):
        got = []
        ts = [threading.Thread(target=lambda: got.append(fn().status_code)) for _ in range(4)]
        [t.start() for t in ts], [t.join() for t in ts]
        return sorted(got)
    jobs, data = server().jobs, wav(tone(2))
    assert four(lambda: send(song, data)) == [200] * 4 and jobs.qsize() == 1
    assert four(lambda: song.post("/api/songs", json={"youtube": "ccccccccccc"})) == [200] * 4 and jobs.qsize() == 2
    assert four(lambda: song.post(U + "/redo")) == [200, 409, 409, 409] and jobs.qsize() == 3
    assert four(lambda: song.delete(U))[0] == 200 and not song.dir.exists()


N = {"kind": "note", "key": "main:0.00:52"}
A = {"kind": "add", "part": "main", "t": 1.2, "string": 5, "fret": 3}


@pytest.mark.parametrize("body", [
    {}, {"kind": []}, {**N, "string": 1e400, "fret": 1}, {**N, "string": 10 ** 400, "fret": 1}, {**N, "string": None, "fret": 1}, {**N, "tech": "x" * 9999},
    {**A, "t": float("nan")}, {**A, "t": "nan"}, {**A, "t": 1e9}, {**A, "t": -5}, {**A, "d": "nan"}, {**A, "d": -1}, {**A, "part": "zz"},
    {"kind": "moves", "moves": [1]}, {"kind": "chord", "label": ["A"], "start": 0}, {"kind": "chord", "label": "Am", "start": "x"},
    {"kind": "shape", "label": "E:min", "frets": [99] * 6}, {"kind": "shape", "label": "E:min", "frets": [None] * 6},
    {"kind": "shape", "label": "zz", "frets": [0] * 6}, {"kind": "setup", "tuning": "Standard", "capo": None},
    {"kind": "section", "first": -1, "label": "x"}, {"kind": "bar_ok", "bar": -1}, {"kind": "sub", "sub": float("inf")}])
def test_a_bad_fix_is_refused_in_plain_words_and_changes_nothing(song, body):
    before = song.get(U).content
    r = raw(song, "/fix", json.dumps(body))
    assert r.status_code == 400 and r.json()["detail"].startswith("That could not be saved: ")
    assert not any(x in r.json()["detail"] for x in ("'", "()", "object", "literal"))
    assert song.get(U).content == before and not (song.dir / "fixes.json").exists() and not (song.lib.parent / "learned.json").exists()


def test_good_fixes_still_save(song):
    for b in ({**N, "string": 0, "fret": 12}, {**N, "tech": "slide"}, A, {"kind": "shape", "label": "E:min", "frets": [0, 2, 2, 0, 0, 0]},
              {"kind": "section", "first": 0, "label": "Intro"}, {"kind": "bar_ok", "bar": 5}, {"kind": "undo"}):
        assert song.post(U + "/fix", json=b).status_code == 200, b


def test_half_an_emoji_does_not_break_saving(song):
    r = raw(song, "/fix", '{"kind":"section","first":0,"label":"\\ud83c"}')
    assert r.status_code == 200 and r.json()["sections"][0]["label"] == "?"
    assert raw(song, "/meta", '{"title":"\\ud83c","artist":""}', "PATCH").status_code == 200
    assert client_ok(song)


def client_ok(c):
    return c.get("/api/songs").status_code == 200


def test_requests_too_early_or_too_big(song):
    assert song.post(U + "/fix", content=b'{"kind":"' + b"x" * 5_000_001 + b'"}').status_code == 413
    assert song.post("/api/resolve", json={"text": "-" * 50_000}).status_code == 400
    assert song.post("/api/resolve", json={"text": "\0"}).status_code == 400
    (song.dir / "song.json").unlink()
    for path, body in (("/fix", {"kind": "undo"}), ("/compare", {"text": "Am C G"}), ("/video", {"link": "https://youtu.be/aaaaaaaaaaa"}),
                       ("/video/marks", {"marks": []})):
        assert song.post(U + path, json=body).status_code == 409


def test_neck_corners_must_make_a_neck(song):
    (song.dir / "video").mkdir()
    (song.dir / "video" / "clip.mp4").write_bytes(b"x")
    sq = [[0, 0], [1, 0], [1, 1], [0, 1]]
    for m in ({"t": 0, "corners": [[.5, .5]] * 4}, {"t": "nan", "corners": sq}, {"t": "inf", "corners": sq}, {"t": 0, "corners": [[10 ** 400, 1]] * 4}):
        assert raw(song, "/video/marks", json.dumps({"marks": [m]})).status_code == 400


@pytest.mark.parametrize("bad", [b"\0" * 50, b"", b'{"title": "x"'])
@pytest.mark.parametrize("name", ["meta", "status", "summary", "song", "fixes", "undo", "cache/lyrics"])
def test_a_damaged_file_costs_at_most_that_file(song, name, bad):
    (song.dir / f"{name}.json").write_bytes(bad)
    if name in ("meta", "status", "summary"):
        assert client_ok(song)
    server().boot()
    row = song.get("/api/songs").json()[0]
    assert row["title"] == "x" and row["ready"] and song.get(U).status_code == 200


def test_a_song_from_an_older_version_opens_even_when_it_cannot_be_rebuilt(song):
    pl = sys.modules["engine.pipeline"]
    pl.jsave(song.dir / "song.json", {**pl.jload(song.dir / "song.json"), "version": 0})
    pl.jsave(song.dir / "cache" / "rhythm.json", {})
    assert song.get(U).json()["title"] == "x"


def test_a_job_cut_off_by_closing_can_be_carried_on(song):
    pl = sys.modules["engine.pipeline"]
    pl.start_over(SID, ("lyrics", "form"))
    pl.Song(SID, work=True).status("lyrics")
    server().boot()
    s = song.get(U + "/status").json()
    assert s["state"] == "ready" and "closed" in s["error"] and song.get(U).status_code == 200
    assert song.post(U + "/retry").status_code == 200 and server().jobs.get(timeout=1) == SID
    assert (song.dir / "cache-new" / "notes.json").exists()


def test_only_plain_errors_are_shown():
    from engine.config import Plain, why
    assert why(Plain("The disk is slow.")) == "The disk is slow."
    assert "shape" not in why(RuntimeError("shape mismatch [0, 2]")) and "memory" in why(MemoryError())


# ---- going easy while a song plays

LOOK = ("import ctypes as C, sys, time, os\nk = C.WinDLL('kernel32'); k.GetCurrentProcess.restype = C.c_void_p\n"
        "def look():\n a, b = C.c_size_t(), C.c_size_t(); h = C.c_void_p(k.GetCurrentProcess())\n"
        " k.GetProcessAffinityMask(h, C.byref(a), C.byref(b)); print(a.value, k.GetPriorityClass(h), os.environ['OMP_NUM_THREADS'], flush=True)\n"
        "look()\nfor _ in sys.stdin: look()\n")


def test_background_work_goes_easy_only_while_playing(client):
    s, c = server(), sys.modules["engine.config"]
    p = s.leash.start([sys.executable, "-c", LOOK], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def look(ask=True):
        if ask:
            p.stdin.write("\n")
            p.stdin.flush()
        return p.stdout.readline().split()
    try:
        full = look(False)
        assert int(full[0]) == s.leash.all and int(full[1]) == 0x20
        assert client.post("/api/playing", headers={"origin": "https://evil.example"}).status_code == 403 and not c.playing()
        assert client.post("/api/playing", headers={"origin": "http://localhost:4777"}).status_code == 200 and c.playing()
        easy = look()
        assert int(easy[0]) == s.leash.small and 0 < s.leash.small < s.leash.all and int(easy[1]) == 0x4000
        assert easy[2] == full[2]                           # the same number of threads, so the same answers
        os.utime(c.PLAYING, (time.time() - 13,) * 2)        # the tab was closed: no more word from the page
        s.leash.pace()
        assert look() == full
    finally:
        p.stdin.close()
        s.leash.wait(p)


def test_work_stops_when_the_server_is_killed(tmp_path):
    code = ("import sys, time; sys.path.insert(0, sys.argv[1]); from engine.server import leash\n"
            "p = leash.start([sys.executable, '-c', 'import time; time.sleep(60)']); print(p.pid, flush=True); time.sleep(60)")
    q = subprocess.Popen([sys.executable, "-W", "ignore", "-c", code, str(Path(__file__).parents[1])], stdout=subprocess.PIPE, text=True,
                         env={**os.environ, "WOODSHED_DATA": str(tmp_path)})
    child = int(q.stdout.readline())
    alive = lambda: str(child) in subprocess.run(["tasklist", "/FI", f"PID eq {child}"], capture_output=True, text=True).stdout
    assert alive()
    q.kill()
    for _ in range(50):
        if not alive():
            break
        time.sleep(.1)
    assert not alive()


def test_breathing_costs_nothing_unless_playing(client, monkeypatch):
    c, now = sys.modules["engine.config"], [1e9]
    monkeypatch.setattr(c, "time", type("Clock", (), {"time": lambda: now[0], "sleep": lambda s: now.__setitem__(0, now[0] + s)}))
    said = lambda: os.utime(c.PLAYING, (now[0],) * 2)

    def rest(worked):
        t = now[0]
        c.breathe(worked)
        return now[0] - t
    c.PLAYING.touch()
    os.utime(c.PLAYING, (0, 0))
    assert rest(8) == 0
    said()
    assert rest(.5) == 2 and rest(8) == 10                  # no longer than the page keeps saying that it plays
    monkeypatch.setattr(c, "playing", lambda: True)
    assert rest(8) == 30


@pytest.mark.parametrize("bad", [b"\0" * 50, b""])
def test_damaged_fixes_go_back_to_the_ones_before(song, bad):
    for label in ("Chorus", "Bridge"):
        assert song.post(U + "/fix", json={"kind": "section", "first": 0, "label": label}).status_code == 200
    before = json.loads((song.dir / "undo.json").read_text("utf8"))[-1]["fixes"]
    assert len(before) > 1
    (song.dir / "fixes.json").write_bytes(bad)
    server().boot()
    assert json.loads((song.dir / "fixes.json").read_text("utf8")) == before
    assert "damaged" in song.get(U).json()["notice"] and "notice" not in song.get(U).json()
    assert (song.dir / "fixes.json.damaged").read_bytes() == bad


def test_a_damaged_file_in_use_does_not_stop_the_app(song):
    (song.dir / "fixes.json").write_bytes(b"\0" * 50)
    with (song.dir / "fixes.json").open("rb"):
        server().boot()
    assert song.get("/api/songs").json()[0]["ready"]


def test_a_song_that_cannot_be_put_back_offers_another_try(song):
    (song.dir / "song.json").unlink()
    (song.dir / "status.json").write_bytes(b"\0" * 50)
    server().boot()
    assert song.get(U + "/status").json()["state"] == "failed"


def test_damage_in_the_middle_of_a_big_tab_is_mended_on_opening(song):
    (song.dir / "song.json").write_bytes(b"{" + b"\0" * 200_000 + b"}")
    server().boot()
    r = song.get(U)
    assert r.status_code == 200 and r.json()["title"] == "x"


def test_positions_are_dropped_with_the_setup_they_were_for():
    from engine import learn
    fx = {"notes": {"main:1.00:52": {"midi": 52, "string": 0, "fret": 10}}, "added": [{"midi": 55, "t": 1, "string": 3, "fret": 0}],
          "shapes": {"E:min": [0, 2, 2, 0, 0, 0]}}
    learn.unplace(fx)
    assert fx == {"notes": {"main:1.00:52": {"midi": 52}}, "added": [{"midi": 55, "t": 1}]}
