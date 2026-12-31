import random
import unittest
from struct import pack, unpack
from types import SimpleNamespace
from unittest.mock import patch

from sonolus.script.debug import simulation_context
from sonolus.script.quad import Quad
from sonolus.script.sprite import Sprite, SpriteGroup
from sonolus.script.vec import Vec2

from sekai.lib import connector_render as render
from sekai.lib.color_mix import NO_COLOR, ColorMixSprite, has_guide_color, resolve_guide_color
from sekai.lib.connector import (
    ConnectorKind,
    ConnectorLayer,
    get_connector_depth_order,
    get_connector_render_info,
    get_connector_z,
)
from sekai.lib.guide_colors import GUIDE_FLAT_COLORS
from sekai.lib.layer import get_z
from sekai.lib.level_config import LevelConfig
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
GUIDE_KINDS = (
    ConnectorKind.GUIDE_NEUTRAL,
    ConnectorKind.GUIDE_RED,
    ConnectorKind.GUIDE_BLACK,
    ConnectorKind.DAMAGE,
)


def drawn_sprites(color: int, alpha: float) -> list[tuple[int, float]]:
    drawn = []
    quad = Quad(bl=Vec2(0, 0), br=Vec2(1, 0), tl=Vec2(0, 1), tr=Vec2(1, 1))
    with patch.object(Sprite, "draw", lambda sprite, quad, z, a: drawn.append((int(sprite.id), float(a)))):
        ColorMixSprite.of(color, 0).draw(quad, z=(1.0, 0.0, 0.0, 0.0), a=alpha)
    return drawn


def drawn_layers(
    color: int, alpha: float, index: int = 0, z=(1.0, 0.0, 0.0, 0.0)
) -> list[tuple[float, GuideMixSprite, float]]:
    layers = []

    def record(sprite: Sprite, quad: Quad, z: tuple[float, ...], a: float):
        layers.append((z[3], GuideMixSprite(int(sprite.id) - FIRST_ID), float(a)))

    quad = Quad(bl=Vec2(0, 0), br=Vec2(1, 0), tl=Vec2(0, 1), tr=Vec2(1, 1))
    with patch.object(Sprite, "draw", record):
        ColorMixSprite.of(color, index).draw(quad, z=z, a=alpha)
    return sorted(layers)


class ColorMixTests(unittest.TestCase):
    def setUp(self):
        context = simulation_context()
        context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        ActiveSkin.guide_mix = SpriteGroup(FIRST_ID, len(GuideMixSprite) + len(GUIDE_FLAT_COLORS))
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

    def test_mixed_guides_keep_the_lane_and_kind_order(self):
        LevelConfig.has_guide_colors = True
        guides = []
        for lane in (0, -0.02, 0.5, -5.5, 5.5, 12, -40, 60):
            for kind in GUIDE_KINDS:
                plain = get_connector_z(kind, 1, lane, active=False, layer=ConnectorLayer.TOP).z4
                info = get_connector_render_info(kind, ConnectorLayer.TOP, 1, lane)
                assert info.z_normal.z4 == plain
                assert info.active_z4 == get_connector_z(kind, 1, lane, active=True, layer=ConnectorLayer.TOP).z4
                guides.append([info.active_z4, plain])
                for index in (0, 63, 126):
                    mixed = drawn_layers(0x68C0C1, 1, index, (1.0, 0.0, 0.0, plain))
                    guides.append([z for z, *_ in mixed])
        depths = [z for guide in guides for z in guide]
        # Sorted, unique and exact in a 32-bit float, so no guide falls between the layers of another.
        assert depths == sorted(set(depths))
        assert depths == [unpack("f", pack("f", z))[0] for z in depths]

    def test_levels_without_colors_keep_their_depths(self):
        for lane in (-5.5, 0, 0.001, 5.5):
            for kind in GUIDE_KINDS:
                order = get_connector_depth_order(kind)
                info = get_connector_render_info(kind, ConnectorLayer.TOP, 1, lane)
                expected = get_z(0, lane=lane, etc=order).z4
                assert info.z_normal.z4 == expected
                assert info.active_z4 == get_z(0, lane=lane, etc=order - 1).z4
                assert get_connector_z(kind, 1, lane, active=False, layer=ConnectorLayer.TOP).z4 == expected

    def test_static_guides_draw_the_same_shape_in_any_color(self):
        drawn = []
        with (
            patch.object(render, "draw_static_guide", lambda curve, style, *args: drawn.append((style, args)) or True),
            patch.object(render, "get_mixed_connector_render_info", lambda info, color, index: (info, color, index)),
        ):
            for color in (NO_COLOR, 0xF84828):
                connector = SimpleNamespace(color=color, index=7, render_info="plain", curve=None)
                assert render.draw_prepared_static_guide(connector, "head", "tail", 0.2, 0.8)
        assert drawn == [("plain", ("head", "tail", 0.2, 0.8)), (("plain", 0xF84828, 7), ("head", "tail", 0.2, 0.8))]

    def test_flat_colors_need_one_sprite_and_no_mixing(self):
        with patch.object(Sprite, "is_available", True):
            for i in (0, 57, len(GUIDE_FLAT_COLORS) - 1):
                color = resolve_guide_color(GUIDE_FLAT_COLORS[i])
                assert drawn_sprites(color, 0.7) == [(FIRST_ID + len(GuideMixSprite) + i, 0.7)]
                assert unpack("f", pack("f", color))[0] == color
            assert resolve_guide_color(0x123456) == 0x123456
            assert resolve_guide_color(NO_COLOR) == NO_COLOR
        with patch.object(Sprite, "is_available", False):
            assert resolve_guide_color(GUIDE_FLAT_COLORS[0]) == GUIDE_FLAT_COLORS[0]

    def test_flat_colors_are_unique_and_in_range(self):
        assert list(GUIDE_FLAT_COLORS) == sorted(set(GUIDE_FLAT_COLORS))
        assert 0 <= GUIDE_FLAT_COLORS[0] <= GUIDE_FLAT_COLORS[-1] <= 0xFFFFFF

    def test_unset_color_or_old_skin_keeps_the_kind(self):
        assert not has_guide_color(NO_COLOR)
        assert has_guide_color(0x000000)
        ActiveSkin.guide_mix_available = False
        assert not has_guide_color(0xFF0000)


if __name__ == "__main__":
    unittest.main()
