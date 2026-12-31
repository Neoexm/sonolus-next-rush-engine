"""Scaling keeps the rotation center in place and carries everything on the stage with it."""

import random
import unittest

from sonolus.script.debug import simulation_context
from sonolus.script.quad import Quad
from sonolus.script.vec import Vec2

from sekai.lib.layout import (
    DynamicLayout,
    ElevationProjectionPreparation,
    Layout,
    StageRotationCenter,
    StageTransformParams,
    StageTransformPreparation,
    approach_at_tilt,
    blend_stage_transform,
    compute_hitbox,
    compute_stage_transform_at_elevation,
    current_layout_transform,
    width_factor_at_tilt,
)
from sekai.lib.stage import MIN_STAGE_SCALE, scale_growth

POINTS = (Vec2(-2, 0), Vec2(0, 1), Vec2(3, -0.5), Vec2(0.1, -0.7))


def assert_close(actual: Vec2, expected: Vec2):
    assert (actual - expected).magnitude < 1e-6, (actual, expected)


class StageScaleTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(simulation_context())
        self.random = random.Random(0)
        Layout.field_h = 2
        Layout.w_scale = 0.12
        Layout.h_scale = -1.4
        Layout.t = 0.7
        DynamicLayout.t = 0.7
        DynamicLayout.w_scale = 0.12
        DynamicLayout.h_scale = -1.4
        DynamicLayout.stage_tilt = 1
        DynamicLayout.size_zoom = 1

    def random_params(self) -> StageTransformParams:
        params = +StageTransformParams
        params.stage_rotate = self.random.uniform(-3, 3)
        params.x_lane_translate = self.random.uniform(-3, 3)
        params.y_lane_translate = self.random.uniform(-3, 3)
        params.mask_lane = self.random.uniform(-4, 4)
        params.elevation = self.random.uniform(-2, 4)
        DynamicLayout.rotate = self.random.uniform(-1, 1)
        DynamicLayout.stage_tilt = self.random.uniform(0.2, 1)
        return params

    def mask_center(self) -> Vec2:
        camera = current_layout_transform()
        travel = approach_at_tilt(1.0, camera.stage_tilt)
        return Vec2(
            self.params.mask_lane * width_factor_at_tilt(travel, camera.stage_tilt) * camera.w_scale
            + camera.x_translate,
            travel * camera.h_scale + camera.t,
        ).rotate(-camera.rotate)

    def test_every_point_moves_away_from_the_rotation_center(self):
        for _ in range(100):
            self.params = self.random_params()
            camera = current_layout_transform()
            plain = compute_stage_transform_at_elevation(camera, self.params, self.params.elevation)
            scale = self.random.uniform(0.01, 4)
            self.params.growth = scale_growth(scale)
            scaled = compute_stage_transform_at_elevation(camera, self.params, self.params.elevation)
            center = plain.to_screen_transform().apply(self.mask_center())
            for point in POINTS:
                expected = center + (plain.to_screen_transform().apply(point) - center) * scale
                assert_close(scaled.to_screen_transform().apply(point), expected)
                assert_close(scaled.to_screen_transform().apply_inverse(expected), point)

    def test_connectors_use_the_same_mapping_as_notes(self):
        for _ in range(100):
            params = self.random_params()
            params.growth = self.random.uniform(-0.9, 3)
            params.rotation_center = StageRotationCenter.VANISHING_POINT
            params.next_rotation_center = StageRotationCenter.SCREEN_CENTER
            params.rotation_center_progress = self.random.random()
            camera = current_layout_transform()
            shared = +ElevationProjectionPreparation
            shared.prepare(camera)
            prepared = +StageTransformPreparation
            prepared.prepare(camera, params, shared)
            actual = prepared.at(shared.at(params.elevation), shared.pivot).to_screen_transform()
            expected = compute_stage_transform_at_elevation(camera, params, params.elevation).to_screen_transform()
            for point in POINTS:
                assert_close(actual.apply(point), expected.apply(point))

    def test_overshooting_blend_does_not_flip(self):
        camera = current_layout_transform()
        params = +StageTransformParams
        params.growth = scale_growth(0.1)
        small = compute_stage_transform_at_elevation(camera, params, 0)
        params.growth = scale_growth(2)
        large = compute_stage_transform_at_elevation(camera, params, 0)
        for frac in (-0.5, -0.1, 0, 0.5, 1, 1.5):
            assert blend_stage_transform(small, large, frac).projection.a00 >= -1e-9
        assert abs(blend_stage_transform(small, large, 1.5).projection.scale - 2.95) < 1e-6

    def test_decorations_scale_with_the_stage(self):
        params = +StageTransformParams
        params.stage_rotate = 0.5
        params.growth = scale_growth(0.25)
        transform = compute_stage_transform_at_elevation(current_layout_transform(), params, 0).to_screen_transform()
        quad = Quad(bl=Vec2(-1, 0), br=Vec2(1, 0), tl=Vec2(-1, 1), tr=Vec2(1, 1))
        placed = transform.transform_billboard(quad, Vec2(0, 0))
        assert abs((placed.br - placed.bl).magnitude - 0.5) < 1e-6
        assert abs((placed.tl - placed.bl).magnitude - 0.25) < 1e-6

    def test_touch_area_covers_the_scaled_note(self):
        camera = current_layout_transform()
        params = +StageTransformParams
        for scale in (0.25, 1, 3):
            params.growth = scale_growth(scale)
            transform = compute_stage_transform_at_elevation(camera, params, 0).to_screen_transform()
            hitbox = compute_hitbox(camera, 1, 1.5, 0, stage_transform=transform)
            assert abs((hitbox.target.r - hitbox.target.l).magnitude - scale * 3 * camera.w_scale) < 1e-6
            assert (hitbox.bounds.br - hitbox.bounds.bl).magnitude >= scale * 3 * camera.w_scale - 1e-6

    def test_scale_stays_above_zero(self):
        assert scale_growth(1) == 0
        assert scale_growth(0) == scale_growth(-2) == MIN_STAGE_SCALE - 1


if __name__ == "__main__":
    unittest.main()
