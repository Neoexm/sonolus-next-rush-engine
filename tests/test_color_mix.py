import random
import unittest
from unittest.mock import patch

from sonolus.script.debug import simulation_context
from sonolus.script.quad import Quad
from sonolus.script.sprite import Sprite, SpriteGroup
from sonolus.script.vec import Vec2

from sekai.lib.color_mix import NO_COLOR, ColorMixSprite, has_guide_color
from sekai.lib.connector import ConnectorKind, ConnectorLayer, get_connector_z
from sekai.lib.skin import ActiveSkin, GuideMixSprite

PURE = {
    GuideMixSprite.BLACK: (0, 0, 0),
    GuideMixSprite.WHITE: (255, 255, 255),
    GuideMixSprite.RED: (255, 0, 0),
    GuideMixSprite.YELLOW: (255, 255, 0),
    GuideMixSprite.GREEN: (0, 255, 0),
    GuideMixSprite.CYAN: (0, 255, 255),
    GuideMixSprite.BLUE: (0, 0, 255),
    GuideMixSprite.MAGENTA: (255, 0, 255),
}
FIRST_ID = 100


def drawn_layers(color: int, alpha: float, index: int = 0) -> list[tuple[float, GuideMixSprite, float]]:
    layers = []

    def record(sprite: Sprite, quad: Quad, z: tuple[float, ...], a: float):
        layers.append((z[3], GuideMixSprite(int(sprite.id) - FIRST_ID), float(a)))

    quad = Quad(bl=Vec2(0, 0), br=Vec2(1, 0), tl=Vec2(0, 1), tr=Vec2(1, 1))
    with patch.object(Sprite, "draw", record):
        ColorMixSprite.of(color, index).draw(quad, z=(1.0, 0.0, 0.0, 0.0), a=alpha)
    return sorted(layers)


class ColorMixTests(unittest.TestCase):
    def setUp(self):
        context = simulation_context()
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        ActiveSkin.guide_mix = SpriteGroup(FIRST_ID, len(GuideMixSprite))
        ActiveSkin.guide_mix_available = True

    def assert_shows(self, color: int, alpha: float, background: tuple[int, int, int]):
        shown = [float(c) for c in background]
        layers = drawn_layers(color, alpha)
        assert len(layers) <= 4
        for _, sprite, a in layers:
            assert 0 <= a <= 1
            shown = [s * (1 - a) + p * a for s, p in zip(shown, PURE[sprite], strict=True)]
        wanted = [
            b * (1 - alpha) + (color >> shift & 255) * alpha for b, shift in zip(background, (16, 8, 0), strict=True)
        ]
        for actual, expected in zip(shown, wanted, strict=True):
            assert abs(actual - expected) < 1, (hex(color), alpha, shown, wanted)

    def test_any_color_and_opacity_is_exact(self):
        rng = random.Random(0)
        for _ in range(400):
            background = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
            self.assert_shows(rng.randrange(1 << 24), rng.uniform(0.02, 1), background)

    def test_edge_colors(self):
        for color in (
            0x000000,
            0xFFFFFF,
            0x808080,
            0xFF0000,
            0xFFFF00,
            0x00FFFF,
            0xFF00FF,
            0x010000,
            0xFFFFFE,
            0x7F7F80,
        ):
            for alpha in (0.05, 0.5, 1.0):
                self.assert_shows(color, alpha, (37, 180, 220))

    def test_pure_colors_need_one_layer(self):
        for sprite, (r, g, b) in PURE.items():
            assert [layer[1:] for layer in drawn_layers(r << 16 | g << 8 | b, 0.7)] == [(sprite, 0.7)]

    def test_overlapping_mixed_guides_do_not_interleave(self):
        for index in (0, 1, 20000):
            lower = drawn_layers(0x68C0C1, 1, index)
            upper = drawn_layers(0xF84828, 1, index + 1)
            assert len(lower) == 4
            assert max(z for z, *_ in lower) < min(z for z, *_ in upper)

    def test_other_guides_stay_out_of_the_layers(self):
        mixed = min(z for z, *_ in drawn_layers(0x808080, 1))
        for lane in (-20, -5.5, 0, 5.5, 20):
            for kind in (ConnectorKind.GUIDE_NEUTRAL, ConnectorKind.GUIDE_RED, ConnectorKind.GUIDE_BLACK):
                assert get_connector_z(kind, 1, lane, active=False, layer=ConnectorLayer.TOP).z4 < mixed

    def test_unset_color_or_old_skin_keeps_the_kind(self):
        assert not has_guide_color(NO_COLOR)
        assert has_guide_color(0x000000)
        ActiveSkin.guide_mix_available = False
        assert not has_guide_color(0xFF0000)


if __name__ == "__main__":
    unittest.main()
