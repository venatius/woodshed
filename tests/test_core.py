import sys
from pathlib import Path
import numpy as np
import pytest
sys.path.insert(0, str(Path(__file__).parents[1]))
from engine import arrange, fretting, harmony, imports, ingest, learn, lyrics, patterns, rhythm, shapes
from engine.config import TUNINGS

STD = TUNINGS["Standard"]
T = tuple(STD)
note = lambda t, m, d=0.3, **k: {"t": t, "d": d, "midi": m, "conf": 0.9, "vel": 90, **k}
BARS = [{"i": i, "start": 2.0 * i, "end": 2.0 * i + 2, "beats": [2 * i + .5 * k for k in range(4)]} for i in range(12)]


@pytest.mark.parametrize("label,want", [
    ("C:maj", (0, "maj", 0)), ("F#:min7", (6, "min7", 6)), ("Am7", (9, "min7", 9)), ("G/B", (7, "maj", 11)),
    ("G:maj/3", (7, "maj", 11)), ("A7sus4", (9, "7sus4", 9)), ("Bbmaj7", (10, "maj7", 10)), ("N", None), ("H", None), ("", None)])
def test_parse(label, want):
    assert shapes.parse(label) == want


@pytest.mark.parametrize("label,frets", [("G", (3, 2, 0, 0, 0, 3)), ("C", (None, 3, 2, 0, 1, 0)), ("F", (1, 3, 3, 2, 1, 1)),
                                         ("Bm", (None, 2, 4, 4, 3, 2)), ("Em", (0, 2, 2, 0, 0, 0))])
def test_common_shapes_come_first(label, frets):
    assert shapes.voicings(*shapes.parse(label), T)[0] == frets


def test_every_shape_is_playable_and_right():
    for r in range(12):
        for q in shapes.QUALITIES:
            for v in shapes.voicings(r, q, r, T):
                on = [f for f in v if f]
                assert not on or max(on) - min(on) <= 4, (r, q, v)
                assert shapes.fingers_needed(v)[0] <= 4, (r, q, v)
                assert {(STD[s] + f) % 12 for s, f in enumerate(v) if f is not None} <= shapes.tones(r, q), (r, q, v)


def test_held_shape_with_capo():
    assert shapes.voicings(*shapes.parse("F#:min7"), T, 2)[0] == (0, 2, 2, 0, 3, 0)
    assert shapes.voicings(*shapes.parse("A:maj"), T, 2)[0] == (3, 2, 0, 0, 0, 3)


def test_fretting_plays_the_right_pitch_on_separate_strings():
    rng = np.random.default_rng(0)
    ns = [note(round(i * .2, 2), int(m)) for i in range(150) for m in rng.choice(np.arange(40, 84), rng.integers(1, 5), replace=False)]
    out = fretting.assign(ns, STD)
    assert len(out) > 0.75 * len(ns)
    by = {}
    for n in out:
        assert STD[n["string"]] + n["fret"] == n["midi"]
        by.setdefault(n["t"], []).append(n)
    for g in by.values():
        assert len({n["string"] for n in g}) == len(g)
        fr = [n["fret"] for n in g if n["fret"]]
        assert not fr or max(fr) - min(fr) <= 5


def test_fretting_keeps_a_lock_and_handles_nothing():
    assert fretting.assign([], STD) == []
    out = fretting.assign([note(0, 64, lock=(3, 9))], STD)
    assert (out[0]["string"], out[0]["fret"]) == (3, 9)


def test_beats_fill_gaps_and_find_bars():
    b = np.arange(0.5, 40, 0.5)
    r = rhythm.clean(np.delete(b, [20, 21, 50]), b[::4], 40)
    assert r["meter"] == 4 and abs(r["bpm"] - 120) < 1
    full = [x for x in r["bars"][1:-1]]
    assert all(len(x["beats"]) == 4 for x in full)
    assert all(b2["start"] == b1["end"] for b1, b2 in zip(r["bars"], r["bars"][1:]))


def test_waltz_and_silence():
    b = np.arange(0, 40, 0.5)
    assert rhythm.clean(b, b[::3], 40)["meter"] == 3
    assert rhythm.clean(np.array([]), np.array([]), 10)["bars"]


def test_place_round_trips():
    for bar in (0, 3, 11):
        for slot in range(16):
            assert rhythm.place(BARS, rhythm.slot_time(BARS[bar], slot) + 0.004)[:2] == (bar, slot)


def test_shuffle_detection():
    on = [2 * i + .5 * k + d for i in range(12) for k in range(4) for d in (0, 1 / 3)]
    assert rhythm.subdivision(BARS, on) == 3
    on = [2 * i + .5 * k + d for i in range(12) for k in range(4) for d in (0, .25)]
    assert rhythm.subdivision(BARS, on) == 4


def test_key_and_capo():
    prog = ["F#:min7", "A:maj", "E:sus4", "B:sus4(b7)"] * 6
    ch = [{"start": 2.0 * i, "end": 2.0 * i + 2, "label": l} for i, l in enumerate(prog)]
    ns = [note(c["start"] + .01 * s, STD[s] + 2 + f) for c in ch
          for s, f in enumerate(shapes.voicings(*shapes.parse(c["label"]), T, 2)[0]) if f is not None]
    best = harmony.setups(ch, ns)[0]
    assert (best["tuning"], best["capo"]) == ("Standard", 2)


def test_strum_directions_and_label():
    ns = []
    for b in BARS[:8]:
        for k, slot in enumerate((0, 2, 4, 6, 8, 10, 12, 14)):
            t = rhythm.slot_time(b, slot)
            order = range(6) if k % 2 == 0 else range(5, -1, -1)
            ns += [note(t + .006 * j, 0, string=s) for j, s in enumerate(order)]
    st = patterns.strokes(ns, BARS, 4)
    assert [s["dir"] for s in st[:8]] == list("DUDUDUDU") and all(s["sure"] for s in st)
    d = patterns.describe(st, BARS, 0, 7, 4)
    assert d["kind"] == "strum" and patterns.count_text(d) == "1 & 2 & 3 & 4 &"


def test_arpeggio_label():
    ns = [note(rhythm.slot_time(b, s), 0, string=[1, 3, 4, 5, 4, 3, 4, 3][s // 2]) for b in BARS for s in range(0, 16, 2)]
    assert patterns.describe(patterns.strokes(ns, BARS, 4), BARS, 0, 11, 4)["kind"] == "arpeggio"


def test_fingerstyle_is_playable():
    mel = [{"t": 2.0 * b + .5 * k, "d": .4, "midi": 64 + k, "conf": .9, "bar": b, "slot": 4 * k} for b in range(6) for k in range(4)]
    ch = [{"start": 0, "end": 24.0, "label": "C:maj"}]
    for easy in (False, True):
        ns = arrange.fingerstyle(mel, ch, BARS, 4, STD, 0, [], easy)
        out = fretting.assign(ns, STD, 0, lambda t: (None, 3, 2, 0, 1, 0))
        assert len(out) >= 0.95 * len(ns) and any(n["role"] == "bass" for n in out)


def test_titles_and_links():
    assert ingest.split_title("A Band - A Song (Official Video)") == ("A Song", "A Band")
    assert ingest.split_title("A Song (Remastered)", "A Band - Topic") == ("A Song", "A Band")
    for u in ("https://youtu.be/dQabcdefghI?si=x", "https://www.youtube.com/watch?list=a&v=dQabcdefghI", "https://music.youtube.com/watch?v=dQabcdefghI"):
        assert ingest.youtube_id(u) == "dQabcdefghI"
    with pytest.raises(ValueError):
        ingest.resolve("https://example.com/x")
    with pytest.raises(ValueError):
        ingest.resolve("https://open.spotify.com/album/123")


def test_lyrics_offset():
    act = np.zeros(3000)
    lines = [{"t": 5.0 * i + 3, "end": None, "text": "la la", "words": []} for i in range(8)]
    for l in lines:
        k = int((l["t"] + 4.2) / .02)
        act[k:k + 120] = 1
    off, gain = lyrics.best_offset(lines, act)
    assert abs(off - 4.2) < .15 and gain > .06


SONG = {"id": "x", "tuning": {"name": "Standard", "strings": STD}, "capo": 0,
        "chords": [{"start": float(i), "end": i + 1., "label": l} for i, l in enumerate(["G:maj", "D:maj", "E:min", "C:maj"] * 2)],
        "versions": {"main": {"full": [{"t": i * .2, "midi": m, "string": 1, "fret": m - 45, "conf": .4, "key": f"main:{i * .2:.2f}:{m}"}
                                       for i, m in enumerate([48, 50, 52, 53, 55, 57, 55, 53, 52, 50])]}}}


def test_compare_with_pasted_sheet():
    r = imports.compare_text("G   D   Em   C\nhello there friend of mine\nG   D   Em   C", SONG)
    assert r["chords"]["agree"] > .9 and not r["chords"]["only_theirs"]
    tab = "\n".join(["e|--------------------|", "B|--------------------|", "G|--------------------|",
                     "D|----0-2-3-----------|".ljust(22), "A|3-5-------5-7-------|", "E|--------------------|"])
    assert imports.compare_text(tab, SONG)["tab"]["notes"] == 7
    with pytest.raises(ValueError):
        imports.compare_text("just some words", SONG)


def test_fixes(tmp_path, monkeypatch):
    monkeypatch.setattr(learn, "DATA", tmp_path)
    monkeypatch.setattr(learn, "LEARNED", tmp_path / "learned.json")
    fx, k = {}, SONG["versions"]["main"]["full"][0]["key"]
    learn.apply(fx, {"kind": "note", "key": k, "string": 2, "fret": 5}, SONG)
    assert fx["notes"][k] == {"string": 2, "fret": 5, "midi": 55}
    learn.apply(fx, {"kind": "chord", "start": 0.0, "label": "Gmaj7", "everywhere": True}, SONG)
    assert fx["chords"] == {"0.00": {"label": "Gmaj7", "end": 1.0}, "4.00": {"label": "Gmaj7", "end": 5.0}}
    for bad in ({"kind": "note", "key": k, "string": 9, "fret": 1}, {"kind": "chord", "start": 0.0, "label": "wat"}, {"kind": "nope"},
                {"kind": "setup", "tuning": "Standard", "capo": 40}):
        with pytest.raises(ValueError):
            learn.apply(fx, bad, SONG)


# ---- Found by the first independent review ----
from engine import check, form, pipeline, technique


def tone(m, t0, t1, sr=22050, dur=None, y=None):
    y = np.zeros(int((dur or t1) * sr)) if y is None else y
    n = np.arange(int(t0 * sr), int(t1 * sr))
    f = 440 * 2 ** ((m - 69) / 12)
    y[n] += sum(a * np.sin(2 * np.pi * f * h * (n - n[0]) / sr) for h, a in ((1, .5), (2, .3), (3, .15))) * np.exp(-(n - n[0]) / sr)
    return y


@pytest.mark.parametrize("first", [.05, .2, .4, .45])
def test_first_bar_starts_inside_the_song(first):
    b = np.arange(first, 40, .5)
    bars = rhythm.clean(b, b[::4], 40)["bars"]
    assert bars[0]["start"] >= 0
    y = tone(57, .02, 1.0, dur=40)
    C = check.spectrum(y, 22050)
    kept, _ = check.best_per_bar([[note(.02, 57, .9)]], C, bars)
    assert len(kept) == 1


def test_short_song_has_a_whole_section():
    s = form.sections({}, 22050, BARS[:5], [])
    assert s[0]["label"] and s[0]["start"] == 0 and s[0]["end"] == 10


def test_fixes_survive_small_time_shifts_one_to_one():
    fx = {"notes": {"main:1.00:50": {"delete": True}, "main:2.00:52": {"string": 2, "fret": 2, "midi": 52}},
          "added": [{"part": "main", "t": 3.0, "midi": 60, "string": 4, "fret": 1, "tech": "vibrato"}]}
    out = pipeline.apply_fixes([note(1.006, 50), note(1.05, 50), note(2.01, 52)], "main", fx)
    assert [round(n["t"], 2) for n in out] == [1.05, 2.01, 3.0]
    assert out[1]["lock"] == (2, 2) and out[1]["key"] == "main:2.00:52" and out[2]["tech"] == "vibrato"


def test_chord_fixes_go_by_time():
    ch = [{"start": 0., "end": 4., "label": "C:maj"}, {"start": 4., "end": 8., "label": "G:maj"}]
    out = pipeline.fix_chords(ch, {"chords": {"2.00": {"label": "Am7", "end": 4.0}}})
    assert [(c["start"], c["end"], c["label"]) for c in out] == [(0, 2, "C:maj"), (2, 4, "Am7"), (4, 8, "G:maj")]


def test_undo_forgets_shapes_and_setup_keeps_pitch(tmp_path, monkeypatch):
    monkeypatch.setattr(learn, "DATA", tmp_path)
    monkeypatch.setattr(learn, "LEARNED", tmp_path / "learned.json")
    fx, k = {}, SONG["versions"]["main"]["full"][0]["key"]
    back = learn.apply(fx, {"kind": "shape", "label": "G:maj", "frets": [3, 2, 0, 0, 3, 3]}, SONG)
    learn.forget(back)
    assert learn._load(learn.LEARNED, 0) == {"shapes": {}} and learn._load(tmp_path / "corrections.json", 0) == []
    learn.apply(fx, {"kind": "note", "key": k, "string": 2, "fret": 5}, SONG)
    learn.apply(fx, {"kind": "setup", "tuning": "Drop D", "capo": 0}, SONG)
    assert fx["notes"][k] == {"midi": 55}
    with pytest.raises(ValueError):
        learn.apply(fx, {"kind": "note", "key": k, "string": 0, "fret": 20}, {**SONG, "capo": 5})


@pytest.mark.parametrize("cents", [-45, 0, 45])
def test_detuned_hammer_on_is_not_a_bend(cents):
    y = tone(57 + cents / 100, .5, 1.0, dur=2)
    n0, n1 = int(1.0 * 22050), int(1.5 * 22050)
    f = 440 * 2 ** ((59 + cents / 100 - 69) / 12)
    n = np.arange(n0, n1)
    y[n0:n1] += .3 * np.sin(2 * np.pi * f * (n - n0) / 22050) * np.minimum(1, (n - n0) / 200)
    y[int(1.8 * 22050)] = 1  # one loud click so the attack threshold has a reference
    out = technique.tag([note(.5, 57, .5), note(1.0, 59, .5)], technique.Ear(y, 22050, cents))
    assert len(out) == 2 and out[1].get("tech") != "bend"


def test_easy_drops_offbeats_instead_of_stacking():
    ns = [note(rhythm.slot_time(BARS[0], s), 50 + s) for s in range(8)]
    e = arrange.ease(ns, BARS, 4)
    assert [n["midi"] for n in e] == [50, 52, 54, 56]


def test_silent_vocals_are_not_transcribed():
    rng = np.random.default_rng(0)
    mix, vox = rng.normal(0, .1, 44100 * 5), rng.normal(0, .0003, 44100 * 5)
    assert lyrics.is_silent(vox, mix) and lyrics.is_silent(vox * 0, mix) and not lyrics.is_silent(mix * .3, mix)


@pytest.mark.parametrize("label,home,want", [("A#:maj", 0, "Bb"), ("C#:min", 4, "C#m"), ("A:maj/3", 3, "A/C#"), ("D#:min", -3, "Ebm")])
def test_chord_spelling(label, home, want):
    assert shapes.name(*shapes.parse(label), home) == want


def test_typed_chords_must_be_real():
    assert all(shapes.parse(x, True) is None for x in ("Bananas", "Gfoo", "C/H"))
    assert shapes.parse("C6/9", True)[1] == "69" and shapes.parse("G7sus", True)[1] == "7sus4"


def test_locked_note_stays_put_inside_a_chord():
    ns = [note(0, 55, lock=(0, 15)), note(0, 59), note(0, 64)]
    out = fretting.assign(ns, STD)
    assert next((n["string"], n["fret"]) for n in out if n["midi"] == 55) == (0, 15)


# ---- Chord weighing, tidy strums, video hints ----
def test_fret_from_neck_position():
    from engine import watch
    for f in (0, 1, 5, 12):
        assert abs(float(watch.fret_of(2 * (1 - 2 ** (-f / 12)))) - f) < 1e-6


def test_reach_prefers_the_true_hand_position():
    from engine import watch
    ns = [note(i * .5, 45 + 12) for i in range(20)]          # A3: fret 17, 12, 7, 2
    near = [(n["t"], 6.5, 8.0) for n in ns]
    far = [(n["t"], 13.5, 13.6) for n in ns]
    assert watch.reach(ns, STD, 0, near)[0] == 1 and watch.reach(ns, STD, 0, far)[0] < 1


def test_seen_hand_moves_the_part():
    ns = [note(i * .3, m) for i, m in enumerate([57, 59, 60, 62, 64, 62, 60, 59])]
    low = fretting.assign(ns, STD)
    high = fretting.assign([{**n, "seen": (7.0, 10.0)} for n in ns], STD)
    assert np.mean([n["fret"] for n in high]) > np.mean([n["fret"] for n in low]) + 2


def test_long_songs_match_the_plain_search():
    rng = np.random.default_rng(3)
    ns = [note(round(i * .25, 2), int(m), .2) for i, m in enumerate(rng.choice([52, 55, 57, 59, 62, 64, 67], 240))]
    a, b = fretting.assign(ns, STD), fretting.assign_song(ns, STD, 0, lambda t: None)
    same = np.mean([(x["string"], x["fret"]) == (y["string"], y["fret"]) for x, y in zip(a, b)])
    assert len(a) == len(b) and same > .9


def test_bass_and_guitar_settle_an_ambiguous_chord():
    bars = BARS[:8]
    feats = {"chroma": [[1.0 if p in (4, 7, 9, 2) else .05 for p in range(12)]] * 32,
             "bass": [[1.0 if p == 9 else 0 for p in range(12)]] * 32}
    heard = [note(b, m, .5) for bar in bars for b in bar["beats"] for m in (45, 52, 55, 62)]
    out = harmony.fuse([{"start": 0., "end": 16., "label": "A:min7"}], feats, bars, heard)
    assert out[0]["label"] in ("A:7sus4", "A:sus4") and len(out) == 1


def test_strum_keeps_the_shape_and_drops_strays():
    sh = (3, 2, 0, 0, 0, 3)
    g = [note(0, m) for m in (43, 47, 50, 55, 59, 67)][:5] + [note(0, 42, conf=.6)]
    kept = [n["midi"] for n in pipeline.settle(g, lambda t: sh, STD, 0)]
    assert 42 not in kept and len(kept) == 5


def test_sung_notes_lean_to_the_key():
    key = {"tonic": 0, "mode": "major"}
    assert [n["midi"] for n in arrange.in_key([{"midi": 61, "raw": 60.6}, {"midi": 64, "raw": 64.2}], key, 10)] == [60, 64]


def test_separation_retries_when_the_chip_overflows():
    from engine.roformer_ov import Runner
    r = Runner.__new__(Runner)
    r.once = lambda x: np.full((6, 2, x.shape[1]), np.nan if np.abs(x).max() > .6 else .25, np.float32)
    out = r(np.ones((2, 100), np.float32))
    assert np.isfinite(out).all() and abs(out.mean() - .5) < .01
    r.once = lambda x: np.full((6, 2, x.shape[1]), np.nan, np.float32)
    with pytest.raises(RuntimeError):
        r(np.ones((2, 100), np.float32))


@pytest.mark.parametrize("lead,tail", [(0, 0), (150, 100)])
def test_video_lines_up_even_when_longer_than_the_song(lead, tail):
    from engine import watch
    rng = np.random.default_rng(0)
    unit = lambda x: x / np.linalg.norm(x, axis=0, keepdims=True)
    song = unit(np.repeat(rng.random((12, 60)) ** 3, 10, 1))
    clip = np.hstack([unit(rng.random((12, lead)) + .3), np.roll(song[:, 100:500] if not lead else song, 2, 0), unit(rng.random((12, tail)) + .3)])
    dt, when, fit = watch.line_up(clip, song, .2)
    k = lead + 200
    assert abs(when[k] - (200 + (0 if lead else 100)) * .2) < 1.0


def test_short_chord_sheet_agrees_with_a_long_song():
    from engine import imports
    seq = ["B:min", "E:7"] * 6 + ["G:maj", "A:maj", "B:min"] * 4
    song = {"chords": [{"label": c, "start": i * 2., "end": i * 2. + 2} for i, c in enumerate(seq)], "tuning": {"strings": STD}, "capo": 0, "versions": {}}
    good = imports.compare_text("Bm  E7\nla la\nG  A  Bm", song)["chords"]
    bad = imports.compare_text("F  Cm  Ab  Eb\nC7  F  Db", song)["chords"]
    assert good["agree"] > .9 and good["capo_hint"] == 0 and bad["agree"] < .6


def test_repeated_fixes_become_suggestions(tmp_path, monkeypatch):
    monkeypatch.setattr(learn, "DATA", tmp_path)
    monkeypatch.setattr(learn, "LIBRARY", tmp_path / "library")
    (tmp_path / "library").mkdir()
    assert learn.report()["suggestions"] == []
    for i in range(20):
        learn.remember("note", {"was": [2, 9, 59], "conf": .9, "now": {"string": 4, "fret": 0, "midi": 59}})
        learn.remember("note", {"was": [2, 9, 59], "conf": .3 + i / 100, "now": {"delete": True}})
    for typed in ("Am7", "Em7", "A:min7", "Dm7", "Bm7"):
        learn.remember("chord", {"was": typed[0] + ":min", "now": typed, "count": 1})
    tips = [t["title"] for t in learn.report()["suggestions"]]
    assert len(tips) == 3 and "lower" in tips[0] and "faint" in tips[1] and "min7" in tips[2]


def test_video_is_trusted_only_when_the_place_fits():
    from engine import watch
    ns = [note(i * .1, int(m)) for i, m in enumerate(np.random.default_rng(1).choice([57, 60, 64, 69, 72, 62, 67], 200))]
    ts = [n["t"] for n in ns]
    look = lambda lo, hi: watch.trust(*watch.reach(ns, STD, 0, [(t, lo, hi) for t in ts]),
                                      lambda k: watch.reach(ns, STD, 0, [(t, lo + k, hi + k) for t in ts])[0])[1]
    assert look(4.7, 7.8) and not look(15., 17.)
    assert watch.reach([note(0, 64)] * 5, STD, 0, [(0., 9., 10.)])[1] == 0         # an open string proves nothing


def strummed(prog, frets_of, up=0, times=8):
    """A strummed song. frets_of gives each chord's frets, up moves it all as a capo or a lower tuning would."""
    ch = [{"start": 2. * i, "end": 2. * i + 2, "label": l} for i, l in enumerate(prog * times)]
    ns = [note(c["start"] + k + .005 * s, STD[s] + up + f) for c in ch for k in (0, .5, 1, 1.5)
          for s, f in enumerate(frets_of[c["label"]]) if f is not None]
    return ch, ns


def test_barre_chords_do_not_prove_a_capo_or_a_lower_tuning():
    for root in (10, 11, 0, 1):                      # the A shape slid up to three frets, as a barre chord
        prog = [shapes.name((root + k) % 12, "maj") for k in (0, 2, 5)]
        frets = {n: tuple(None if o is None else o + (shapes.PC[n] - 9) % 12 for o in shapes.MOVABLE[1]["maj"]) for n in prog}
        best = harmony.setups(*strummed(prog, frets))[0]
        assert (best["tuning"], best["capo"]) == ("Standard", 0), prog


def test_a_riff_on_one_low_note_is_not_a_capo():
    for root in (41, 42, 43, 45):
        up = [0, 0, 0, 3, 0, 0, 5, 3] * 20
        ch = [{"start": i * .25, "end": i * .25 + .25, "label": shapes.name((root + r) % 12, "5")} for i, r in enumerate(up)]
        ns = [note(i * .25, root + r + k) for i, r in enumerate(up) for k in (0, 7, 12)]
        best = harmony.setups(ch, ns)[0]
        assert (best["tuning"], best["capo"]) == ("Standard", 0), root


def test_open_chords_moved_by_a_capo_or_a_lower_tuning_are_found():
    play = {(7, "maj"): "G", (0, "maj"): "C", (2, "maj"): "D", (4, "min"): "Em"}
    for up, want in ((0, ("Standard", 0)), (2, ("Standard", 2)), (3, ("Standard", 3)), (5, ("Standard", 5)),
                     (-1, ("Half step down", 0)), (-2, ("Whole step down", 0))):
        frets = {shapes.name((r + up) % 12, q): shapes.OPEN[r, q] for r, q in play}
        best = harmony.setups(*strummed(list(frets), frets, up))[0]
        assert (best["tuning"], best["capo"]) == want


def test_no_evidence_means_standard_and_a_close_guess_says_so():
    assert (r := harmony.setups([], [])[0])["tuning"] == "Standard" and r["capo"] == 0 and "close call" not in r["why"]
    line = [note(i * .25, 60 + (i * 5) % 12) for i in range(80)]                # a solo high on the neck
    best = harmony.setups([{"start": 0., "end": 20., "label": "Eb:maj"}], line)[0]
    assert (best["tuning"], best["capo"]) == ("Standard", 0)
    r = harmony.setups(*strummed(["Bb"], {"Bb": (None, 1, 3, 3, 3, 1)}))         # a barre at 1 or an open A with a capo?
    assert (r[0]["tuning"], r[0]["capo"]) == ("Standard", 0) and "close call" in r[0]["why"] and "close call" not in r[1]["why"]


def test_very_low_songs_get_a_low_tuning_not_a_capo():
    ns = [note(i * .25, m) for i, m in enumerate([36, 43, 48, 36] * 23)]
    best = harmony.setups([{"start": 0., "end": 23., "label": "C:5"}], ns)
    assert best[0]["capo"] == 0 and TUNINGS[best[0]["tuning"]][0] <= 36
    lower = harmony.setups([{"start": 0., "end": 23., "label": "A:5"}], [{**n, "midi": n["midi"] - 3} for n in ns])
    assert all(r["capo"] == 0 for r in lower)


def test_long_silence_is_counted_through():
    b = np.r_[np.arange(0, 19.6, .5), np.arange(32, 50, .5)]
    out = rhythm.clean(b, b[::4], 50)["bars"]
    assert max(x["end"] - x["start"] for x in out) < 2.6 and any(x.get("loose") for x in out) and not out[0].get("loose")


def test_a_pasted_copy_of_the_tab_matches():
    rng = np.random.default_rng(0)
    full = []
    for k in range(12):
        for s, f in ((1, 3), (2, 2), (3, 0), (4, 1)):
            full.append({"t": k * .5 + float(rng.uniform(0, .03)), "midi": STD[s] + f, "string": s, "fret": f, "bar": k // 4, "slot": (k % 4) * 4, "key": f"{k}{s}", "conf": .9})
    rows = ["".join("0123"[f] + "---" if s == q else "" for _ in range(12) for q, f in ((1, 3), (2, 2), (3, 0), (4, 1))) or "----" * 12 for s in range(5, -1, -1)]
    text = "\n".join(f"{n}|{r}| x4" for n, r in zip("eBGDAE", rows))
    r = imports.compare_text(text, {"tuning": {"strings": STD}, "capo": 0, "chords": [], "versions": {"main": {"full": full}}})["tab"]
    assert r["notes"] == 48 and r["matched"] == 1 and r["same_position"] == 1


def test_added_note_heard_later_is_not_doubled():
    fx = {"added": [{"part": "main", "t": 3.05, "d": .3, "midi": 67, "string": 5, "fret": 3}]}
    out = pipeline.apply_fixes([note(3.06, 67)], "main", fx)
    assert len(out) == 1 and out[0]["lock"] == (5, 3) and out[0]["added"]


def test_clear_note_stays_when_the_hand_can_hold_it():
    assert pipeline.holdable((40, 47, 52, 56, 62), tuple(STD), 0)
    assert not pipeline.holdable((40, 41, 42), tuple(STD), 0)


def test_leaking_bass_does_not_lower_the_tuning():
    ns = [note(i * .25, m) for i, m in enumerate([39, 46, 51, 44, 51, 56, 36, 51] * 20)]
    assert harmony.setups([{"start": 0., "end": 40., "label": "D#:5"}], ns)[0]["tuning"] == "Half step down"


def test_levelling_lifts_a_soft_intro_and_leaves_silence_alone():
    sr = 8000
    y = np.random.default_rng(0).normal(0, .1, sr * 60).astype(np.float32)
    y[:sr * 15] *= .1
    y[sr * 45:] *= 1e-4
    z = pipeline.level(y, sr)
    db = lambda a: 20 * np.log10(np.std(a) + 1e-12)
    assert db(z[sr * 3:sr * 10]) - db(y[sr * 3:sr * 10]) > 14 and abs(db(z[sr * 20:sr * 40]) - db(y[sr * 20:sr * 40])) < .5
    assert db(z[sr * 50:]) < -70 and np.abs(z).max() <= 1


def test_removing_an_added_note_that_is_also_heard_removes_both(tmp_path, monkeypatch):
    monkeypatch.setattr(learn, "DATA", tmp_path)
    fx = {"added": [{"part": "main", "t": 3.05, "d": .3, "midi": 67, "string": 5, "fret": 3}]}
    out = pipeline.apply_fixes([note(3.06, 67)], "main", fx)
    n = {**out[0], "string": 5, "fret": 3}
    learn.apply(fx, {"kind": "note", "key": n["key"], "delete": True}, {"id": "x", "versions": {"main": {"full": [n]}}})
    assert pipeline.apply_fixes([note(3.06, 67)], "main", fx) == []


def test_levelling_leaves_short_or_loud_audio_alone():
    y = np.array([.1, 1.6, -.2] * 1000, np.float32)
    assert np.array_equal(pipeline.level(y, 8000), y)
    y = np.tile(y, 60)
    assert np.array_equal(pipeline.level(y, 8000), y)


def test_odd_lyrics_record_falls_back_to_listening(monkeypatch):
    from engine import lyrics
    monkeypatch.setattr(lyrics, "find", lambda *a: {"hasWordSync": True, "lyricsfile": {"lines": [{"text": "x"}]}})
    monkeypatch.setattr(lyrics, "hear", lambda v: [[{"w": "hello", "t": 1.0, "e": 1.5, "p": .9}]])
    vox = np.random.default_rng(0).normal(0, .1, 16000 * 5).astype(np.float32)
    lines, src = lyrics.build("a", "b", 5, vox, 16000)
    assert src["from"] == "heard" and lines[0]["text"] == "hello"


def test_cut_off_conversion_is_not_a_song(tmp_path, monkeypatch):
    from engine import ingest
    def dl(*a, **k):
        if "-j" in a:
            return '{"title": "A - B", "duration": 5}'
        (tmp_path / "source.m4a").write_bytes(b"x")
    monkeypatch.setattr(ingest, "ytdlp", dl)
    def cut(src, dst):
        Path(dst).write_bytes(b"part")
        raise RuntimeError("stopped")
    monkeypatch.setattr(ingest, "to_wav", cut)
    with pytest.raises(RuntimeError):
        ingest.fetch("abcdefghijk", tmp_path)
    assert not (tmp_path / "song.wav").exists()


def test_easy_keeps_a_climbing_phrase_under_the_same_hand():
    strum = [{**note(0, m), "lock": (q, f)} for m, q, f in ((55, 3, 0), (60, 4, 1), (64, 5, 0))]
    high = [note(1, 72), note(1.5, 74)]
    got = arrange.gather([*strum, *high], STD, 0)
    assert [n["midi"] for n in got] == [55, 60, 64, 60, 62]                       # the whole phrase, so its tune is kept
    assert [n["midi"] for n in arrange.gather(high, STD, 0)] == [72, 74]          # no strum near it: left where it was


@pytest.mark.parametrize("label,want", [("D", "xx0232"), ("C", "x32010"), ("G", "320003"), ("Am", "x02210"), ("F", "xx3211"), ("E", "022100"), ("A", "x02220")])
def test_easy_uses_the_shapes_beginners_learn(label, want):
    v = arrange.simplest(shapes.voicings(*shapes.parse(label), T, 0, 12))
    assert "".join("x" if f is None else str(f) for f in v) == want
