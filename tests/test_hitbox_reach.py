"""Notes can set how far their touch area reaches."""

import unittest
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from sonolus.script.debug import simulation_context
from sonolus.script.interval import Interval
from sonolus.script.vec import Vec2

from sekai.lib.layout import (
    DEFAULT_HITBOX_REACH,
    NOTE_BODY_HEIGHT,
    NOTE_REFERENCE_LANE_WIDTH,
    DynamicLayout,
    HitboxReach,
    HitboxTarget,
    Layout,
    StageTransformParams,
    compute_hitbox,
    compute_stage_transform_at_elevation,
    current_layout_transform,
)
from sekai.play import input_manager

LANE = 0.12


class HitboxReachTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(simulation_context())
        Layout.field_h = 2
        Layout.w_scale = LANE
        Layout.h_scale = -1.4
        Layout.t = 0.7
        DynamicLayout.t = 0.7
        DynamicLayout.w_scale = LANE
        DynamicLayout.h_scale = -1.4
        DynamicLayout.stage_tilt = 1
        DynamicLayout.size_zoom = 1

    def extents(self, reach: HitboxReach, *, scale: float = 1, rotate: float = 0, leniency: float = 0.75):
        params = +StageTransformParams
        params.growth = scale - 1
        params.stage_rotate = rotate
        camera = current_layout_transform()
        transform = compute_stage_transform_at_elevation(camera, params, 0).to_screen_transform()
        hitbox = compute_hitbox(
            camera, 2, 1, leniency, stage_transform=transform, stage_bounds=Interval(-3, 3), reach=reach
        )
        along = (hitbox.target.r - hitbox.target.l).normalize()
        up = along.orthogonal()
        bounds = hitbox.bounds
        return (
            (hitbox.target.l - bounds.bl).dot(along) / LANE,
            (bounds.br - hitbox.target.r).dot(along) / LANE,
            (bounds.tl - hitbox.target.l).dot(up) / LANE,
            (hitbox.target.l - bounds.bl).dot(up) / LANE,
        )

    def assert_extents(self, actual, expected):
        for a, b in zip(actual, expected, strict=True):
            assert abs(a - b) < 1e-6, (actual, expected)

    def test_reach_follows_the_note_and_its_stage(self):
        reach = HitboxReach(sides=0.5, up=2, down=1)
        self.assert_extents(self.extents(reach), (0.5, 0.5, 2, 1))
        self.assert_extents(self.extents(reach, rotate=2), (0.5, 0.5, 2, 1))
        self.assert_extents(self.extents(reach, scale=3), (1.5, 1.5, 6, 3))

    def test_the_area_is_never_smaller_than_the_note(self):
        note = NOTE_BODY_HEIGHT / (2 * NOTE_REFERENCE_LANE_WIDTH)
        self.assert_extents(self.extents(HitboxReach(sides=0, up=0, down=0)), (0, 0, note, note))

    def test_each_direction_keeps_its_default_separately(self):
        default = self.extents(DEFAULT_HITBOX_REACH)
        self.assert_extents(self.extents(HitboxReach(sides=0, up=-1, down=-1)), (0, 0, *default[2:]))
        self.assert_extents(self.extents(HitboxReach(sides=-1, up=1, down=-1)), (*default[:2], 1, default[3]))
        assert not DEFAULT_HITBOX_REACH.is_custom
        assert HitboxReach(sides=-1, up=0, down=-1).is_custom

    def test_overlapping_custom_areas_pick_the_closest_note(self):
        def target(x: float, y: float) -> Any:
            segment = HitboxTarget(l=Vec2(x - 0.1, y), r=Vec2(x + 0.1, y))
            return SimpleNamespace(hitbox=SimpleNamespace(target=segment))

        touch = SimpleNamespace(position=Vec2(0, 0))
        above, beside = target(0, 0.5), target(0.2, 0)
        for custom, closest in ((False, above), (True, beside)):
            with patch.object(input_manager, "LevelConfig", SimpleNamespace(has_custom_hitboxes=custom)):
                scores = [input_manager.tap_center_score(touch, note) for note in (above, beside)]
            assert (above, beside)[scores.index(max(scores))] is closest


if __name__ == "__main__":
    unittest.main()
