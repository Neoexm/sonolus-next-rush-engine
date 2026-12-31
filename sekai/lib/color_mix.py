from math import floor
from typing import Any

from sonolus.script.array import Array, Dim
from sonolus.script.quad import QuadLike
from sonolus.script.record import Record
from sonolus.script.sprite import Sprite
from sonolus.script.vec import Vec2

from sekai.lib.guide_colors import GUIDE_FLAT_COLORS
from sekai.lib.skin import ActiveSkin, GuideMixSprite

NO_COLOR = -1
FLAT_COLOR_BASE = -2  # Colors from here down stand for GUIDE_FLAT_COLORS. 32-bit floats have no room above 0xFFFFFF.
MIX_LAYERS = 4
MIN_LAYER_WEIGHT = 1 / 512

# Guide depths stay below 2**24, where 32-bit floats still hold every integer.
GUIDE_LANE_STEPS = 50
GUIDE_MAX_LANE_STEP = 3600
GUIDE_KINDS = 9  # Damage connectors share the guide layers.
GUIDE_BLOCKS = 127
GUIDE_SLOTS = 2 + GUIDE_BLOCKS * MIX_LAYERS  # Active, normal, then the mixed colors.


def has_guide_color(color: int) -> bool:
    return color >= 0 and ActiveSkin.guide_mix_available


def resolve_guide_color(color: int) -> int:
    """Replace a color with the index of its own swatch if the skin has one."""
    result = color
    for i, flat_color in enumerate(GUIDE_FLAT_COLORS):
        if color == flat_color and ActiveSkin.guide_mix[len(GuideMixSprite) + i].is_available:
            result = FLAT_COLOR_BASE - i
    return result


def guide_order(lane: float, kind_order: int, active: bool = False) -> float:
    """Order guides by lane, then kind, and leave room above each for the layers of mixed colors."""
    step = min(round((abs(lane) + (1 / 20) * (lane > 0)) * GUIDE_LANE_STEPS), GUIDE_MAX_LANE_STEP)
    return (step * GUIDE_KINDS + kind_order) * GUIDE_SLOTS + (not active)


class ColorChannels(Record):
    r: float
    g: float
    b: float


def color_channels(color: int) -> ColorChannels:
    return ColorChannels(
        r=floor(color / 65536) % 256 / 255,
        g=floor(color / 256) % 256 / 255,
        b=color % 256 / 255,
    )


class NoSprite(Record):
    unused: int

    @property
    def is_available(self) -> bool:
        return False

    def draw(self, quad: QuadLike, z: Any = 0.0, a: float = 1.0):
        pass

    def draw_curved_lr(self, quad: QuadLike, cp1: Vec2, cp2: Vec2, n: float, z: Any = 0.0, a: float = 1.0):
        pass


class ColorMixSprite(Record):
    # Top to bottom.
    sprites: Array[int, Dim[4]]
    weights: Array[float, Dim[4]]
    block: int

    @classmethod
    def of(cls, color: int, index: int) -> ColorMixSprite:
        result = cls.mix(color_channels(color), index % GUIDE_BLOCKS)
        if color <= FLAT_COLOR_BASE:
            result.sprites[0] = len(GuideMixSprite) + FLAT_COLOR_BASE - color
            result.weights @= Array(1.0, 0.0, 0.0, 0.0)
        return result

    @classmethod
    def mix(cls, color: ColorChannels, block: int) -> ColorMixSprite:
        r = color.r
        g = color.g
        b = color.b
        low = min(r, g, b)
        high = max(r, g, b)
        middle = r + g + b - low - high
        primary = GuideMixSprite.BLUE
        secondary = GuideMixSprite.CYAN if g >= r else GuideMixSprite.MAGENTA
        if r >= g and r >= b:
            primary = GuideMixSprite.RED
            secondary = GuideMixSprite.YELLOW if g >= b else GuideMixSprite.MAGENTA
        elif g >= b:
            primary = GuideMixSprite.GREEN
            secondary = GuideMixSprite.YELLOW if r >= b else GuideMixSprite.CYAN
        return cls(
            sprites=Array(secondary, primary, GuideMixSprite.WHITE, GuideMixSprite.BLACK),
            weights=Array(middle - low, high - middle, low, 1 - high),
            block=block,
        )

    @property
    def is_available(self) -> bool:
        return True

    def sprite(self, layer: int) -> Sprite:
        return ActiveSkin.guide_mix[self.sprites[layer]]

    def layer_z(self, z: tuple[float, float, float, float], layer: int) -> tuple[float, float, float, float]:
        # Each connector has its own block of layers, so overlapping guides do not interleave.
        return z[0], z[1], z[2], z[3] + self.block * MIX_LAYERS + MIX_LAYERS - layer

    def draw(self, quad: QuadLike, z: tuple[float, float, float, float], a: float = 1.0):
        covered = 0.0
        for i in range(MIX_LAYERS):
            weight = self.weights[i]
            if weight >= MIN_LAYER_WEIGHT:
                self.sprite(i).draw(quad, z=self.layer_z(z, i), a=layer_alpha(weight, covered, a))
                covered += weight

    def draw_curved_lr(
        self, quad: QuadLike, cp1: Vec2, cp2: Vec2, n: float, z: tuple[float, float, float, float], a: float = 1.0
    ):
        covered = 0.0
        for i in range(MIX_LAYERS):
            weight = self.weights[i]
            if weight >= MIN_LAYER_WEIGHT:
                self.sprite(i).draw_curved_lr(
                    quad, cp1, cp2, n, z=self.layer_z(z, i), a=layer_alpha(weight, covered, a)
                )
                covered += weight


def layer_alpha(weight: float, covered: float, alpha: float) -> float:
    # The layers above already cover part of this one.
    return min(1.0, alpha * weight / max(1 - alpha * covered, 1e-6))
