"""Junior dances: every kind of song has its own moves, on the beat."""
import math

from jarvis import character, songs
from jarvis.hud import dances, pixel


def test_every_style_of_song_has_its_own_dance():
    asked = {"pop", "hiphop", "trap", "drill", "phonk", "afrobeats", "amapiano", "afro-amapiano", "rnb", "gospel", "reggae", "ballad", "lullaby", "highlife", "beatbox"}
    assert asked <= set(dances.MOVES) == set(dances.BPM) == set(dances.TINTS)
    assert len({m[:3] for m in dances.MOVES.values()}) == len(dances.MOVES)                # no two the same


def test_no_move_breaks_him():
    """Every number stays one his body can have, at every moment of every dance, loud or silent."""
    for style in (*dances.MOVES, "afrobeats+gospel", "something new"):
        for i in range(48 * 8):
            g = dict(pixel.REST)
            dances.pose(g, style, i / 8, (i % 9) / 8)
            assert set(g) == set(pixel.REST), style
            assert all(math.isfinite(v) for v in g.values())
            assert 14 < g["hip"] < 28 and abs(g["lean"]) < .4 and abs(g["x"]) < 6 and 0 <= g["air"] < 9 and abs(g["yaw"]) <= 1, (style, i, g)
            assert max(abs(g[k]) for k in ("lx", "ly", "rx", "ry")) <= 20, (style, i)


def test_he_moves_with_the_beat_and_finds_it_again():
    a = pixel.Actor()
    a.song = {"style": "afrobeats", "bpm": 104}
    a.set("stand", "dance")
    seen = []
    for i in range(300):
        at = (i / 30) * 104 / 60 + 0.3                                                    # the song's own beat: he starts 0.3 beats off
        a.level = 0.8 if at % 1 < 0.12 else 0.15
        a.step(1 / 30)
        seen.append(a.p["x"])
    off = (a.beats - (300 / 30 * 104 / 60 + 0.3) + 0.5) % 1 - 0.5
    assert abs(off) < 0.2 and max(seen) - min(seen) > 3 and a.p["mouth"] >= 0 and a.flow != 0


def test_seated_he_stays_seated():
    a = pixel.Actor()
    a.song = {"style": "gospel", "bpm": 82}
    a.set("sit", "dance")
    for _ in range(120):
        a.step(1 / 30)
    assert a.p["hip"] < 7 and a.p["air"] == 0


def test_dance_when_asked():
    dance = dict(character.COMMANDS)["dance"]
    for t in ("dance", "Junior dance for me", "dance to afrobeats", "show me some amapiano dance moves", "dance like hip hop", "do a gospel dance", "please dance to a highlife song"):
        assert dance.match(t), t
    for t in ("I love to dance", "what is a dance", "play dance music on YouTube", "dance studio near me"):
        assert not dance.match(t), t
    assert songs.asked_styles("a christmas afrobeat song mixed with gospel") == ["afrobeats", "gospel"] and songs.asked_styles("afro amapiano") == ["afro-amapiano"]
