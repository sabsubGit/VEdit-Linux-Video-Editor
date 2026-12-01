"""Where an image sits when it is laid over the picture.

A still image on the timeline is not a shot: it is drawn *over* whatever is on
the lanes beneath it, the way a title is. That is what lets a logo sit in a
corner, a photograph be shown smaller than the frame, and a PNG's transparent
parts show the video through them.

Qt-free and FFmpeg-free, like `framing.py` and for the same reason. The viewer
draws the image with `QPainter` and the export places it with `overlay`, and the
rectangle below is the one answer both of them use.

This is not `Framing`. Framing chooses which part of a shot fills the frame and
can only zoom in; a placement says how big a whole image is and where its
middle goes, and can make it smaller than the frame — which is the entire point.
"""

from __future__ import annotations

from dataclasses import dataclass

from vedit.timeline.framing import Rect

# As a multiple of the size at which the whole image just fits in the frame.
# The floor is small enough for a watermark; the ceiling lets a small logo be
# blown up to fill a 4K frame and beyond.
MIN_SCALE = 0.02
MAX_SCALE = 8.0


class PlacementError(ValueError):
    """A placement value was rejected. A `ValueError` so the project loader's
    "drop the clip, keep the project" path catches it."""


@dataclass(frozen=True, slots=True)
class Placement:
    """How big an overlaid image is, and where its centre goes."""

    scale: float = 1.0   # 1.0 = as large as fits in the frame without cropping
    x: float = 0.0       # centre, as a fraction of the frame's width from the middle
    y: float = 0.0       # and of its height; positive is right and down

    def __post_init__(self) -> None:
        if not MIN_SCALE <= self.scale <= MAX_SCALE:
            raise PlacementError(
                f"size {self.scale:g}× is outside {MIN_SCALE:g}× to {MAX_SCALE:g}×"
            )
        for name, value in (("x", self.x), ("y", self.y)):
            if not -1.5 <= value <= 1.5:
                raise PlacementError(f"position {name}={value:g} is too far off the frame")

    @property
    def is_identity(self) -> bool:
        return self.scale == 1.0 and self.x == 0.0 and self.y == 0.0

    def moved(self, *, scale: float | None = None, dx: float = 0.0, dy: float = 0.0) -> Placement:
        """A copy changed and clamped into range — what a drag calls, so the
        mouse running past the limit stops there rather than raising."""
        wanted = self.scale if scale is None else scale
        return Placement(
            scale=max(MIN_SCALE, min(MAX_SCALE, wanted)),
            x=max(-1.5, min(1.5, self.x + dx)),
            y=max(-1.5, min(1.5, self.y + dy)),
        )


CENTRED = Placement()


def placed_rect(
    placement: Placement, image: tuple[int, int], frame: tuple[int, int]
) -> Rect:
    """The rectangle an image occupies in the project frame, in frame pixels.

    At scale 1 the image is as large as it can be with all of it showing, the
    same letterboxing a shot gets. Scale multiplies that; the position moves
    its centre. Nothing is clamped to the frame: an image hanging half off the
    edge is a legitimate thing to want.
    """
    image_w, image_h = max(1, image[0]), max(1, image[1])
    frame_w, frame_h = frame
    fit = min(frame_w / image_w, frame_h / image_h)
    width = image_w * fit * placement.scale
    height = image_h * fit * placement.scale
    centre_x = frame_w / 2 + placement.x * frame_w
    centre_y = frame_h / 2 + placement.y * frame_h
    return Rect(centre_x - width / 2, centre_y - height / 2, width, height)


def fill_scale(image: tuple[int, int], frame: tuple[int, int]) -> float:
    """The scale at which the image covers the whole frame, cropping what
    overhangs — the opposite of the fit that scale 1 means."""
    image_w, image_h = max(1, image[0]), max(1, image[1])
    fit = min(frame[0] / image_w, frame[1] / image_h)
    cover = max(frame[0] / image_w, frame[1] / image_h)
    return max(MIN_SCALE, min(MAX_SCALE, cover / fit))
