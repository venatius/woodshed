from engine import blend, patterns


def n(t, s, f, conf=0.8, **k):
    return {"t": t, "d": 0.2, "string": s, "fret": f, "midi": [40, 45, 50, 55, 59, 64][s] + f, "conf": conf, "vel": 80, "id": f"{t}{s}", **k}


def test_impossible_jump_drops_the_weaker_guitar():
    lead = [n(i * 0.25, 5, f) for i, f in enumerate([12, 15, 14, 12, 15, 17, 15, 14])]
    other = [m for i in range(7) for m in (n(i * 0.25 + 0.1, 0, 1, 0.5), n(i * 0.25 + 0.1, 1, 3, 0.5))]
    out = blend.one_guitar(lead + other)
    assert [m["fret"] for m in out] == [12, 15, 14, 12, 15, 17, 15, 14]
    assert all(m["role"] == "lead" for m in out)


def test_strums_the_same_hand_can_reach_stay():
    chord = [n(i * 0.5, s, f) for i in range(6) for s, f in ((1, 3), (2, 2), (3, 0), (4, 1))]
    out = blend.one_guitar(chord)
    assert len(out) == len(chord) and not any(m["role"] == "lead" for m in out)


def test_a_fixed_note_is_never_dropped():
    a = [n(i * 0.25, 5, 12) for i in range(8)]
    mine = n(0.3, 0, 1, 1.0, fixed=True)
    assert any(m.get("fixed") for m in blend.one_guitar(a + [mine]))


def test_nothing_is_invented():
    src = [n(i * 0.2, i % 6, (i * 3) % 9) for i in range(40)]
    have = {(m["t"], m["string"], m["fret"]) for m in src}
    assert {(m["t"], m["string"], m["fret"]) for m in blend.one_guitar(src)} <= have
    assert blend.one_guitar([]) == []


def test_styles_and_pinches():
    bars = [{"i": i, "start": i * 2.0, "end": i * 2.0 + 2, "beats": [i * 2.0 + b * 0.5 for b in range(4)]} for i in range(3)]
    strum = [n(b * 0.5, s, 2) for b in range(4) for s in (1, 2, 3, 4)]
    pick = [n(2 + b * 0.5, 3, 2) for b in range(4)] + [n(2.25, 1, 2), n(2.25, 4, 2)]
    st = blend.right_hand(patterns.strokes(strum + pick, bars, 4), 4)
    assert [r["kind"] for r in blend.styles(st, bars)] == ["strum", "pick", "rest"]
    assert [s["pinch"] for s in st if "pinch" in s] == [["p", "m"]]


def test_a_second_guitar_under_a_fast_lead_is_let_go():
    tun = [40, 45, 50, 55, 59, 64]
    at = lambda t: (-1, 0, 2, 2, 2, 0)
    lead = [n(i * 0.125, 5, f, tune=1) for i, f in enumerate([12, 15, 14, 17, 15, 12, 14, 15] * 3)]
    strums = [n(i * 0.25, s, f) for i in range(12) for s, f in ((1, 0), (2, 2), (3, 2), (4, 2))]
    out = blend.one_part(sorted(lead + strums, key=lambda m: (m["t"], m["midi"])), at, lambda x: x, tun)
    assert sum("tune" in m for m in out) >= 0.9 * len(lead)
    assert sum("tune" not in m for m in out) <= 0.5 * len(strums)


def test_plain_strumming_is_left_alone():
    at = lambda t: (-1, 0, 2, 2, 2, 0)
    strums = [n(i * 0.25, s, f) for i in range(16) for s, f in ((1, 0), (2, 2), (3, 2), (4, 2), (5, 0))]
    assert len(blend.one_part(strums, at, lambda x: x)) == len(strums)


def test_ringing_top_notes_of_a_strummed_song_are_not_a_lead():
    chord = ((1, 3), (2, 2), (3, 0), (4, 3), (5, 3))
    song = [n(i * 0.25, s, f) for i in range(64) for s, f in (chord if i % 4 == 0 else chord[-1:])]
    out = blend.one_part(song, lambda t: (None, 3, 2, 0, 3, 3), lambda x: x)
    assert len(out) == len(song)
