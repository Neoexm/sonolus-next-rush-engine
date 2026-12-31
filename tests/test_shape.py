"""Shapes follow their events and stage, and never mix their layers."""

import unittest
from itertools import pairwise
from math import pi
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from sonolus.script.debug import simulation_context
from sonolus.script.quad import Quad
from sonolus.script.sprite import Sprite, SpriteGroup
from sonolus.script.vec import Vec2

from sekai.lib import shape
from sekai.lib.color_mix import NO_COLOR, color_channels, resolve_guide_color
from sekai.lib.ease import EaseType
from sekai.lib.guide_colors import GUIDE_FLAT_COLORS
from sekai.lib.layout import IDENTITY_STAGE_SCREEN_TRANSFORM, DynamicLayout, Layout, transformed_vec_at
from sekai.lib.shape import (
    ShapeLayer,
    ShapePlacement,
    ShapePose,
    draw_shape,
    first_visible_part,
    shape_end_time,
    shape_pose_at,
)
from sekai.lib.skin import ActiveSkin, GuideMixSprite


class FakeRef:
    def __init__(self, items: list[Any], index: int):
        self.items = items
        self.index = index

    def __pos__(self):
        return FakeRef(self.items, self.index)

    def get(self):
        return self.items[self.index - 1]


def linked(items: list[Any]) -> Any:
    for i, item in enumerate(items):
        item.next_ref = FakeRef(items, i + 2 if i + 1 < len(items) else 0)
    return FakeRef(items, 1)


def change(time: float, **values: Any) -> SimpleNamespace:
    defaults: dict[str, Any] = {
        "color": 0xFFFFFF,
        "alpha": 1,
        "x": 0,
        "y": 0,
        "rotate": 0,
        "x_scale": 1,
        "y_scale": 1,
        "ease": EaseType.LINEAR,
    }
    values = defaults | values
    return SimpleNamespace(time=time, swatch=resolve_guide_color(values["color"]), **values)


def part(points: tuple[float, ...] = (-1, 0, -1, 1, 1, 1, 1, 0), color: int = -1) -> SimpleNamespace:
    names = ("x1", "y1", "x2", "y2", "x3", "y3", "x4", "y4")
    return SimpleNamespace(**dict(zip(names, points, strict=True)), color=resolve_guide_color(color))


def query(first_ref: FakeRef, t: float, _accessor: Any):
    items = first_ref.items
    index = sum(item.time <= t for item in items)
    return FakeRef(items, index), FakeRef(items, index + 1 if index < len(items) else 0)


def assert_close(actual: Vec2, expected: Vec2):
    assert (actual - expected).magnitude < 1e-6, (actual, expected)


class ShapeTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(simulation_context())
        self.enterContext(patch.object(shape, "get_event_as", lambda ref, _archetype: ref.get()))
        self.enterContext(patch.object(shape, "_shape_change_archetype", lambda: None))
        self.enterContext(patch.object(shape, "query_event_list", query))
        Layout.field_h = 2
        DynamicLayout.t = 0.7
        DynamicLayout.w_scale = 0.12
        DynamicLayout.h_scale = -1.4
        DynamicLayout.stage_tilt = 1
        DynamicLayout.rotate_cos = 1
        ActiveSkin.guide_mix = SpriteGroup(0, len(GuideMixSprite) + len(GUIDE_FLAT_COLORS))
        self.enterContext(patch.object(Sprite, "is_available", True))
        ActiveSkin.guide_mix_available = True

    def test_events_blend_and_hold(self):
        first = linked(
            [change(1, color=0xFF0000, alpha=0, x=2), change(3, color=0x0000FF, x=4, rotate=pi), change(5, y=7)]
        )
        middle = shape_pose_at(first, 2)
        assert (middle.color.r, middle.color.g, middle.color.b) == (0.5, 0, 0.5)
        assert (middle.alpha, middle.x, middle.rotate) == (0.5, 3, pi / 2)
        assert shape_pose_at(first, 0).x == 2
        assert shape_pose_at(first, 9).y == 7

    def test_steady_colors_use_their_own_swatch(self):
        flat = GUIDE_FLAT_COLORS[7]
        changes = linked([change(0, color=flat), change(2, color=flat, x=5), change(4, color=0x123456)])
        drawn = []
        with (
            patch.object(Sprite, "draw", lambda sprite, _quad, z, a: drawn.append(int(sprite.id))),
            patch.object(shape, "quad_touches_screen", return_value=True),
        ):
            for t, part_color in ((1, NO_COLOR), (3, NO_COLOR), (3, GUIDE_FLAT_COLORS[20])):
                drawn.append(-1)
                parts = linked([part(color=part_color)])
                with patch.object(shape, "time", return_value=t):
                    draw_shape(1, parts, changes, ShapeLayer.TOP, 0, 0, 0, IDENTITY_STAGE_SCREEN_TRANSFORM)
        swatches = len(GuideMixSprite)
        assert drawn[:2] == [-1, swatches + 7]
        assert all(0 <= sprite < swatches for sprite in drawn[3:-2])
        assert drawn[-2:] == [-1, swatches + 20]

    def test_detail_setting_skips_parts(self):
        parts = linked([part(), part(), part(), part()])
        for item, detail in zip(parts.items, (0.5, 0, 0.3, 1), strict=True):
            item.detail = detail
        for setting, expected in ((0, [2]), (0.3, [2, 3]), (3 * 0.1, [2, 3]), (0.5, [1, 2, 3]), (1, [1, 2, 3, 4])):
            with (
                self.subTest(setting=setting),
                patch.object(shape, "Options", SimpleNamespace(shape_detail=setting)),
            ):
                shown = []
                ref: Any = first_visible_part(parts)
                while ref.index > 0:
                    shown.append(ref.index)
                    ref = first_visible_part(ref.get().next_ref)
                assert shown == expected

    def test_shape_ends_only_when_it_fades_out(self):
        assert shape_end_time(linked([change(1), change(4, alpha=0)])) == 4
        assert shape_end_time(linked([change(1, alpha=0), change(4)])) == 1e8

    def place(self, x: float, y: float, /, **pose: float) -> Vec2:
        values = ShapePose(color=color_channels(0), swatch=NO_COLOR, alpha=1, x=0, y=0, rotate=0, x_scale=1, y_scale=1)
        for name, value in pose.items():
            setattr(values, name, value)
        return ShapePlacement.of(values, 1, 0, IDENTITY_STAGE_SCREEN_TRANSFORM).at(x, y)

    def test_judge_line_coordinates_match_lanes(self):
        for tilt in (0, 0.5, 1):
            DynamicLayout.stage_tilt = tilt
            DynamicLayout.width_offset = 1 - tilt
            for lane in (-6, 0, 2.5):
                assert_close(self.place(lane, 0), transformed_vec_at(lane + 1))
            lane_width = (self.place(1, 0) - self.place(0, 0)).magnitude
            assert abs(self.place(0, 1).y - self.place(0, 0).y - lane_width) < 1e-6

    def test_scale_then_rotate_then_move(self):
        assert_close(self.place(1, 0, rotate=pi / 2), self.place(0, -1))
        assert_close(self.place(1, 0, rotate=pi / 2, x_scale=2, x=1, y=3), self.place(1, 1))

    def test_shapes_and_parts_stay_in_order(self):
        drawn = []

        def record(_sprite: Sprite, _quad: Quad, z: tuple[float, ...], a: float):
            drawn[-1].append(tuple(map(float, z)))

        parts = linked([part(), part(color=0x68C0C1), part()])
        changes = linked([change(0, color=0x9A7B31, alpha=0.5)])
        with (
            patch.object(Sprite, "draw", record),
            patch.object(shape, "time", return_value=1),
            patch.object(shape, "quad_touches_screen", return_value=True),
        ):
            for layer in ShapeLayer:
                for order, index in ((-127, 9), (0, 5), (0, 6), (0, 65535), (1, 2), (127, 1)):
                    drawn.append([])
                    draw_shape(index, parts, changes, layer, order, 0, 0, IDENTITY_STAGE_SCREEN_TRANSFORM)
        assert all(len(layers) == 12 for layers in drawn)
        groups = [sorted(layers) for layers in drawn]
        assert all(below[-1] < above[0] for below, above in pairwise(groups))
        # The three parts use separate depths.
        assert all(len(set(layers)) == 12 for layers in drawn)

    def test_nothing_is_drawn_without_the_sprites_or_when_transparent(self):
        with (
            patch.object(Sprite, "draw", side_effect=AssertionError("drew a hidden shape")),
            patch.object(shape, "time", return_value=1),
        ):
            hidden = linked([change(0, alpha=0)])
            draw_shape(1, linked([part()]), hidden, ShapeLayer.TOP, 0, 0, 0, IDENTITY_STAGE_SCREEN_TRANSFORM)
            ActiveSkin.guide_mix_available = False
            visible = linked([change(0)])
            draw_shape(1, linked([part()]), visible, ShapeLayer.TOP, 0, 0, 0, IDENTITY_STAGE_SCREEN_TRANSFORM)


if __name__ == "__main__":
    unittest.main()
