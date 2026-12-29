"""The web server, on an empty throwaway library."""
import importlib, sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).parents[1]))


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("WOODSHED_DATA", str(tmp_path))
    for m in [m for m in sys.modules if m.startswith("engine")]:
        del sys.modules[m]
    s = importlib.import_module("engine.server")
    monkeypatch.setattr(s, "worker", lambda: None)
    from fastapi.testclient import TestClient
    with TestClient(s.app) as c:
        c.lib = s.LIBRARY
        yield c


def test_empty_library_and_pages(client):
    assert client.get("/api/songs").json() == []
    assert client.get("/").status_code == 200
    assert client.get("/js/app.js").headers["content-type"].startswith(("text/javascript", "application/javascript"))
    assert client.get("/api/progress").json()["suggestions"] == []


def test_other_sites_are_refused(client):
    assert client.get("/api/songs", headers={"origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/songs", headers={"host": "evil.example"}).status_code == 403
    assert client.get("/api/songs", headers={"origin": "http://localhost:4777"}).status_code == 200


def test_bad_input(client):
    assert client.post("/api/resolve", json={"text": "  "}).status_code == 400
    assert client.post("/api/resolve", json={"text": "https://example.com"}).status_code == 400
    assert client.post("/api/songs", json={"youtube": "nope"}).status_code == 400
    for p in ("/api/songs/..%2f..%2fx", "/api/songs/missing-song", "/audio/missing-song/guitar.ogg"):
        assert client.get(p).status_code == 404
    assert client.post("/api/upload", files={"file": ("x.mp3", b"not audio")}).status_code == 400
    assert list(client.lib.iterdir()) == []


def test_add_remove_twice(client):
    r = client.post("/api/songs", json={"youtube": "dQabcdefghI", "title": "A Band - A Song"}).json()
    assert client.post("/api/songs", json={"youtube": "dQabcdefghI"}).json()["id"] == r["id"]
    row = client.get("/api/songs").json()
    assert len(row) == 1 and row[0]["title"] == "A Song" and row[0]["status"]["state"] == "queued"
    assert client.get(f"/api/songs/{r['id']}").status_code == 409
    assert client.delete(f"/api/songs/{r['id']}").status_code == 200
    assert client.delete(f"/api/songs/{r['id']}").status_code == 404


def test_shapes(client):
    assert client.get("/api/shapes?label=F%23m7&capo=2").json()["shapes"][0]["frets"] == [0, 2, 2, 0, 3, 0]
    assert client.get("/api/shapes?label=zzz").status_code == 400


def test_video_routes_refuse_bad_input(client):
    sid = client.post("/api/songs", json={"youtube": "dQabcdefghI", "title": "A Band - A Song"}).json()["id"]
    assert client.get(f"/api/songs/{sid}/video").json()["state"] == "none"
    assert client.post(f"/api/songs/{sid}/video", json={"link": "https://example.com"}).status_code == 400
    assert client.get(f"/api/songs/{sid}/video/frame").status_code == 404
    assert client.post(f"/api/songs/{sid}/video/marks", json={"marks": []}).status_code == 409


def test_redo_keeps_the_playable_version(client):
    import json
    d = client.lib / "yt-aaaaaaaaaaa"
    (d / "cache").mkdir(parents=True)
    (d / "meta.json").write_text('{"title": "x"}')
    (d / "status.json").write_text('{"state": "ready"}')
    for f in ("separate", "notes", "lyrics"):
        (d / "cache" / f"{f}.json").write_text("{}")
    assert client.post("/api/songs/yt-aaaaaaaaaaa/redo").status_code == 200
    assert sorted(p.stem for p in (d / "cache").iterdir()) == ["lyrics", "notes", "separate"]
    assert [p.stem for p in (d / "cache-new").iterdir()] == ["separate"]
    assert json.loads((d / "status.json").read_text())["state"] == "queued"
    assert client.post("/api/songs/yt-aaaaaaaaaaa/redo").status_code == 409


def test_drawn_frets_need_four_corners():
    import numpy as np
    from engine import watch
    im = np.zeros((90, 160, 3), np.uint8)
    assert watch.draw_frets(im, [[.9, .4], [.3, .5], [.3, .7], [.9, .6]]).any()


def test_pages_cannot_be_framed_and_other_local_ports_are_refused(client):
    assert client.get("/").headers["x-frame-options"] == "DENY"
    assert client.post("/api/songs", json={"youtube": "x"}, headers={"origin": "http://localhost:3000"}).status_code == 403


def test_deleted_song_stays_deleted_when_its_download_ends(client):
    import sys, threading, time
    s = sys.modules["engine.server"]
    d = client.lib / "yt-bbbbbbbbbbb"
    d.mkdir()
    (d / "meta.json").write_text('{"title": "x", "youtube": "bbbbbbbbbbb"}')
    hold = threading.Event()

    def slow(vid, folder):
        hold.wait(5)
        folder.mkdir(parents=True, exist_ok=True)
        return {"title": "x"}
    s.ingest.fetch = slow
    ran = []
    s.run = lambda *a, **k: ran.append(a)
    code = {}                      # the fixture replaced worker(), so take the real one from the file
    text = open(s.__file__, encoding="utf8").read()
    part = text[text.index("def worker():"):text.index("def sweep(sid):")]
    exec(part, s.__dict__, code)
    threading.Thread(target=code["worker"], daemon=True).start()
    s.jobs.put("yt-bbbbbbbbbbb")
    time.sleep(.3)
    assert client.delete("/api/songs/yt-bbbbbbbbbbb").status_code == 200
    hold.set()
    time.sleep(.5)
    assert not d.exists() and not ran and client.get("/api/songs").json() == []


def test_saving_survives_a_reader_holding_the_file(client, tmp_path):
    import sys, threading, time
    pl = sys.modules["engine.pipeline"]
    f = tmp_path / "a.json"
    pl.jsave(f, {"n": 0})
    h = open(f)
    threading.Timer(.3, h.close).start()
    pl.jsave(f, {"n": 1})
    assert pl.jload(f) == {"n": 1} and not list(tmp_path.glob("a.*.tmp"))


def test_sound_in_pieces_matches_the_whole_file(client):
    """The page plays pieces joined end to end, so each must be exactly its part of the recording."""
    import numpy as np
    import soundfile as sf
    d = client.lib / "yt-dQabcdefghI"
    (d / "web").mkdir(parents=True)
    t = np.arange(48000 * 5) / 48000
    y = np.stack([0.4 * np.sin(2 * np.pi * (220 + 40 * t) * t), 0.3 * np.sin(2 * np.pi * 330 * t)], 1)
    for s in ("guitar", "vocals", "bass", "drums", "rest"):
        sf.write(str(d / "web" / f"{s}.ogg"), y, 48000, format="OGG", subtype="OPUS")
    whole = sf.read(str(d / "web" / "guitar.ogg"), dtype="float32")[0]
    got = []
    for at in (0, 2, 4):
        r = client.get(f"/audio/yt-dQabcdefghI/piece?at={at}&seconds=2")
        assert r.headers["x-channels"] == "7" and abs(float(r.headers["x-seconds"]) - 5) < 0.01
        got.append(np.frombuffer(r.content, "int16").reshape(7, -1) / 16384)
    got = np.concatenate(got, 1)
    assert got.shape[1] == len(whole)
    assert np.abs(got[:2].T - whole).max() < 2e-3
    assert np.abs(got[2] - whole.mean(1)).max() < 2e-3
    for q in ("at=-1", "at=nan", "at=0&seconds=900", "only=../x"):
        assert client.get(f"/audio/yt-dQabcdefghI/piece?{q}").status_code in (404, 422)
    assert client.get("/audio/nothing-here/piece").status_code == 404
