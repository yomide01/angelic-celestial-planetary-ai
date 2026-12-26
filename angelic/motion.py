"""Is the laptop standing still, in somebody's hands, or being carried?

This HP has a motion sensor, but its driver keeps it to itself (it only parks the disk when the laptop falls) and Windows offers no
tilt or motion sensor here. So the camera is the sense of balance: when the laptop moves, the WHOLE picture moves, walls too; when a person
moves, only a part does. How far it leans can't be known that way, only that it turns while he looks.
"""
from __future__ import annotations

import numpy as np

SIZE = (320, 240)


def step(a: np.ndarray, b: np.ndarray) -> tuple[float, float] | None:
    """How the camera itself moved between two grey pictures: (pixels, degrees turned). None = can't be told (dark, bare, or somebody fills the view)."""
    import cv2
    pts = cv2.goodFeaturesToTrack(a, 160, 0.01, 7)
    if pts is None or len(pts) < 14:
        return None
    to, ok, _ = cv2.calcOpticalFlowPyrLK(a, b, pts, None, winSize=(21, 21), maxLevel=3)
    keep = ok.ravel() == 1
    p, q = pts[keep].reshape(-1, 2), to[keep].reshape(-1, 2)
    if len(p) < 12:
        return None
    m, inside = cv2.estimateAffinePartial2D(p, q, method=cv2.RANSAC, ransacReprojThreshold=1.0)
    if m is None:
        return None
    good = p[inside.ravel() == 1]
    corners = {(x > SIZE[0] / 2, y > SIZE[1] / 2) for x, y in good}
    if len(good) < 0.4 * len(p) or len(corners) < 3:            # not one movement of the whole picture
        return None
    middle = np.array([SIZE[0] / 2, SIZE[1] / 2])
    return float(np.hypot(*(m[:, :2] @ middle + m[:, 2] - middle))), float(np.degrees(np.arctan2(m[1, 0], m[0, 0])))


def judge(frames: list) -> tuple[str, str]:
    """("still" | "held" | "carried" | "unknown", in words) from pictures taken over a few seconds."""
    import cv2
    grey = [cv2.resize(f if f.ndim == 2 else cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), SIZE, interpolation=cv2.INTER_AREA) for f in frames]
    if len(grey) < 6 or np.mean([g.mean() for g in grey]) < 18:
        return "unknown", "It's too dark for my camera to tell whether the laptop is moving."
    moves = [m for m in (step(a, b) for a, b in zip(grey, grey[1:], strict=False)) if m]
    if len(moves) < len(grey) / 2:
        return "unknown", "I can't tell from what my camera sees: there is too little in view that stands still."
    far, turn = np.array([m[0] for m in moves]), np.array([m[1] for m in moves])
    usual, most, turned = float(np.median(far)), float(np.percentile(far, 90)), abs(float(turn.sum()))
    leaning = f" It turned by about {turned:.0f} degrees while I looked." if turned >= 5 else ""
    if usual < 0.35 and most < 1.0:
        return "still", "The laptop isn't moving: it stands on something firm, like a desk."
    if usual < 3.5:
        return "held", "The laptop is moving a little all the time: it's on a lap or in someone's hands, not on a desk." + leaning
    return "carried", "The laptop is moving a lot: somebody is carrying it." + leaning


def look() -> tuple[str, str]:
    """Three seconds of camera."""
    from .tools import eyes
    return judge(eyes.grab(16, 0.18))
