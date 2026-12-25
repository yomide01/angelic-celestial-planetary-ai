"""How Junior is drawn: every picture is as Windows wants it, his face answers to the pose, and what hangs loose trails behind him."""
import numpy as np
import pytest

from jarvis.hud import dances, pixel, spirit

HE = spirit.Spirit()
PLAIN = spirit.TINTS[""]


def draw(px=2, tint=PLAIN, t=1.0, **k):
    pose = {**pixel.REST, **{n: k.pop(n) for n in list(k) if n in pixel.REST or n == "mic"}}
    return HE.draw(pose, t, px, tint, **k)


def sound(pic, px):
    return pic.dtype == np.uint8 and pic.shape == (pixel.H * px, pixel.W * px, 4) and (pic[..., :3] <= pic[..., 3:]).all()


def face(pic, px=2):
    return pic[int(12 * px):int(31 * px), int(35 * px):int(53 * px)].astype(int)


def middle(pic, rows):
    """How far to the right his light lies in these rows (cells)."""
    a = pic[rows[0] * 2:rows[1] * 2, :, 3].astype(float)
    return (a.sum(0) * np.arange(a.shape[1])).sum() / a.sum() / 2


@pytest.mark.parametrize("px", [1, 2, 3])
def test_every_light_makes_a_sound_picture(px):
    for light in ["", *sorted(set(spirit.FX.values()))]:
        assert sound(draw(px, light_as=light, since=0.7, beats=3.2, flow=0.6, mic=0.7, mouth=0.6, screen=not light), px), light


@pytest.mark.parametrize("style", sorted(dances.MOVES))
def test_every_dance_can_be_drawn(style):
    for beat in np.arange(0.3, 48, 6.7):                                       # (numpy's own numbers may come in as well)
        p = dict(pixel.REST, mic=0.0)
        dances.pose(p, style, beat, 0.8)
        assert sound(HE.draw(p, beat, 1, spirit.TINTS["dance " + style], light_as="dance", beats=beat, since=beat), 1)


def test_far_out_poses_do_not_break_him():
    for k in ({"x": 60.0}, {"air": 90.0}, {"x": -70.0, "mic": 1.0}, {"hip": 0.0, "lean": 1.2}, {"yaw": 1.0, "head": 0.8, "nod": 2.2}, {"yaw": -1.0, "lid": 1.0, "mouth": 1.0}):
        assert sound(draw(flow=5.0, light_as="dance", beats=1.0, **k), 2), k
    assert sound(draw(p := 2, tint=[150, 205.5, 255], flow=np.float64(0.3)), p)


def test_his_face_answers():
    calm = face(draw())
    for k in ({"smile": 1.0}, {"smile": -0.7}, {"brow": 1.3}, {"brow": -0.8}, {"lid": 1.0}, {"mouth": 1.0}, {"ex": 1.0}, {"ey": -1.0}, {"yaw": 0.75}, {"head": 0.15}, {"nod": 1.0}):
        assert (np.abs(face(draw(**k)) - calm).sum(2) > 90).sum() > 8, k
    dark = [((f[..., :3].sum(2) < 330) & (f[..., 3] > 240)).sum() for f in (face(draw())[13:22], face(draw(lid=1.0))[13:22])]      # (between brows and mouth)
    assert dark[1] < dark[0] / 2                                               # closed eyes are a line
    assert (np.abs(face(draw(lid=1.0)) - face(draw(lid=1.0, smile=1.0))).sum(2) > 90).sum() > 20      # and happy ones curve the other way


def test_what_hangs_loose_stays_behind():
    left, still, right = (draw(flow=f) for f in (-1.0, 0.0, 1.0))
    hem = [middle(x, (66, 76)) for x in (right, still, left)]
    assert hem[0] < hem[1] - 2 and hem[2] > hem[1] + 2
    assert abs(middle(right, (11, 17)) - middle(still, (11, 17))) < 2.5         # his head goes with him


def test_the_floor_lights_up_on_the_beat():
    on, off = (draw(light_as="dance", beats=b)[-8:, :, 3].astype(int).sum() for b in (4.0, 4.6))
    assert on > off * 1.2 and draw()[-8:, :, 3].astype(int).sum() < off / 4


def test_the_microphone_fades_in():
    none, half, full = (draw(mic=m, rx=-4.6, ry=-2.6, rb=1.0, light_as="").astype(int) for m in (0.0, 0.5, 1.0))
    assert np.abs(full - none).sum() > np.abs(half - full).sum() > 0


def test_he_ends_the_fold_as_himself():
    pose = dict(pixel.REST)
    a, b = HE.folding(pose, 1.0, 1.0, 2, PLAIN).astype(int), HE.draw(pose, 1.0, 2, PLAIN).astype(int)
    assert np.abs(a - b).max() <= 2
    assert all(sound(HE.folding(pose, 1.0, k, 2, PLAIN), 2) for k in (0, 0.3, 0.6, 0.8))
