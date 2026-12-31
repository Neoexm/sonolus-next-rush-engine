"""Triggers change their groups in order and end up the same in replays."""

import unittest
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from sonolus.script.bucket import Judgment
from sonolus.script.debug import simulation_context
from sonolus.script.quad import Rect
from sonolus.script.sprite import Sprite, SpriteGroup
from sonolus.script.vec import Vec2

from sekai.lib import shape, shape_trigger
from sekai.lib.color_mix import color_channels, resolve_guide_color
from sekai.lib.ease import EaseType
from sekai.lib.guide_colors import GUIDE_FLAT_COLORS
from sekai.lib.layout import IDENTITY_STAGE_SCREEN_TRANSFORM, DynamicLayout, Layout
from sekai.lib.note import NoteKind
from sekai.lib.shape import ShapeLayer, ShapePlacement, ShapePose, draw_shape, shape_area
from sekai.lib.shape_trigger import (
    ShapeGroupState,
    ShapeTriggerAction,
    fire_shape_triggers,
    note_fires_triggers,
    shape_group_alpha,
    shape_group_pulse,
)
from sekai.lib.skin import ActiveSkin, GuideMixSprite
from sekai.play import shape as play_shape
from sekai.watch import shape as watch_shape


class ShapeTriggerTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(simulation_context())
        self.items: dict[int, Any] = {}
        self.enterContext(patch.object(shape_trigger, "shape_group_at", self.items.__getitem__))
        self.enterContext(patch.object(shape_trigger, "shape_trigger_at", self.items.__getitem__))
        self.enterContext(patch.object(shape, "shape_group_at", self.items.__getitem__))
        self.enterContext(patch.object(shape, "shape_trigger_at", self.items.__getitem__))
        Layout.field_h = 2
        DynamicLayout.t = 0.7
        DynamicLayout.w_scale = 0.12
        DynamicLayout.h_scale = -1.4
        DynamicLayout.stage_tilt = 1
        DynamicLayout.rotate_cos = 1

    def group(self, index: int, alpha: float = 1) -> Any:
        self.items[index] = SimpleNamespace(alpha=alpha, state=+ShapeGroupState, next_group=0)
        return self.items[index]

    def trigger(self, index: int, group: int, next_trigger: int = 0, **values: Any):
        defaults: dict[str, Any] = {
            "action": ShapeTriggerAction.FADE,
            "alpha": 0,
            "duration": 0,
            "color": resolve_guide_color(0xFFFFFF),
            "fade_in": 0,
            "hold": 0,
            "fade_out": 0,
            "ease": EaseType.LINEAR,
        }
        self.items[index] = SimpleNamespace(
            group_ref=SimpleNamespace(index=group), next_ref=SimpleNamespace(index=next_trigger), **(defaults | values)
        )

    def test_fade_starts_from_the_current_alpha(self):
        group = self.group(1, alpha=0.2)
        self.trigger(2, 1, alpha=1, duration=2)
        self.trigger(3, 1, alpha=0, duration=1)
        assert shape_group_alpha(group, 5) == 0.2
        fire_shape_triggers(2, 10)
        assert abs(shape_group_alpha(group, 11) - 0.6) < 1e-9
        fire_shape_triggers(3, 11)
        assert abs(shape_group_alpha(group, 11.5) - 0.3) < 1e-9
        assert shape_group_alpha(group, 12) == 0

    def test_pulse_appears_stays_and_goes(self):
        group = self.group(1)
        self.trigger(2, 1, action=ShapeTriggerAction.PULSE, fade_in=1, hold=2, fade_out=4)
        assert shape_group_pulse(group, 0) == 0
        fire_shape_triggers(2, 10)
        for t, expected in ((9, 0), (10.5, 0.5), (11, 1), (13, 1), (14, 0.75), (17, 0), (20, 0)):
            with self.subTest(t=t):
                assert shape_group_pulse(group, t) == expected
        assert shape_group_alpha(group, 12) == 1

    def test_linked_triggers_fire_together_and_loops_end(self):
        first = self.group(1)
        second = self.group(2)
        self.trigger(3, 1, next_trigger=4)
        self.trigger(4, 2, next_trigger=3)
        fire_shape_triggers(3, 1)
        assert shape_group_alpha(first, 1) == shape_group_alpha(second, 1) == 0

    def test_only_hits_fire(self):
        for judgment in (Judgment.PERFECT, Judgment.GREAT, Judgment.GOOD):
            assert note_fires_triggers(NoteKind.NORM_TAP, judgment)
            assert not note_fires_triggers(NoteKind.DAMAGE, judgment)
        assert not note_fires_triggers(NoteKind.NORM_TAP, Judgment.MISS)
        assert note_fires_triggers(NoteKind.HIDE_DAMAGE_TICK, Judgment.MISS)

    def test_pulse_covers_its_part_but_not_the_next(self):
        ActiveSkin.guide_mix = SpriteGroup(0, len(GuideMixSprite) + len(GUIDE_FLAT_COLORS))
        ActiveSkin.guide_mix_available = True
        colors = GUIDE_FLAT_COLORS[3], GUIDE_FLAT_COLORS[4], GUIDE_FLAT_COLORS[5]
        with patch.object(Sprite, "is_available", True):
            swatches = [resolve_guide_color(color) for color in colors]
        self.group(1)
        self.trigger(2, 1, action=ShapeTriggerAction.PULSE, color=swatches[2], fade_out=1)
        fire_shape_triggers(2, 0)
        points = dict(zip(("x1", "y1", "x2", "y2", "x3", "y3", "x4", "y4"), (-1, 0, -1, 1, 1, 1, 1, 0), strict=True))
        parts: list[Any] = [SimpleNamespace(**points, color=swatch) for swatch in swatches[:2]]

        class PartRef:
            def __init__(self, index: int):
                self.index = index

            def __pos__(self):
                return PartRef(self.index)

            def get(self):
                return parts[self.index - 1]

        parts[0].next_ref = PartRef(2)
        parts[1].next_ref = PartRef(0)
        pose = ShapePose(color=color_channels(0), swatch=swatches[0], alpha=1, x=0, y=0, rotate=0, x_scale=1, y_scale=1)
        for t, expected in ((0.75, [3, 5, 4, 5]), (0, [5, 5]), (2, [3, 4])):
            drawn = []
            with (
                patch.object(Sprite, "draw", lambda sprite, _quad, z, a, drawn=drawn: drawn.append((z, sprite.id, a))),
                patch.object(shape, "quad_touches_screen", return_value=True),
                patch.object(shape, "shape_pose_at", return_value=pose),
                patch.object(shape, "time", return_value=t),
            ):
                draw_shape(
                    1,
                    PartRef(1),  # type: ignore
                    PartRef(1),  # type: ignore
                    ShapeLayer.TOP,
                    0,
                    0,
                    0,
                    IDENTITY_STAGE_SCREEN_TRANSFORM,
                    1,
                )
            assert drawn == sorted(drawn, key=lambda item: item[0])
            assert len({z for z, _, _ in drawn}) == len(drawn)
            assert [sprite - len(GuideMixSprite) for _, sprite, _ in drawn] == expected
            if t == 0.75:
                assert [a for _, _, a in drawn] == [1, 0.25, 1, 0.25]

    def test_area_matches_shapes_drawn_in_the_same_place(self):
        area = shape_area(2, 1, 4, 2, 1, 0, IDENTITY_STAGE_SCREEN_TRANSFORM)
        pose = ShapePose(color=color_channels(0), swatch=-1, alpha=1, x=0, y=0, rotate=0, x_scale=1, y_scale=1)
        placement = ShapePlacement.of(pose, 1, 0, IDENTITY_STAGE_SCREEN_TRANSFORM)
        for x, y, inside in ((2, 1, True), (0.1, 0.1, True), (3.9, 1.9, True), (-0.1, 1, False), (2, 2.1, False)):
            with self.subTest(x=x, y=y):
                assert area.contains_point(placement.at(x, y)) == inside

    def test_every_new_touch_in_the_area_fires(self):
        fired = []
        touch = SimpleNamespace
        touches = [
            touch(started=True, start_time=1, position=Vec2(0, 0)),
            touch(started=False, start_time=1, position=Vec2(0, 0)),
            touch(started=True, start_time=1, position=Vec2(3, 0)),
            touch(started=True, start_time=1, position=Vec2(0.5, 0)),
            touch(started=True, start_time=5, position=Vec2(0, 0)),
        ]
        area: Any = SimpleNamespace(
            area=Rect(l=-1, r=1, b=-1, t=1).as_quad(), end_time=5, trigger_ref=SimpleNamespace(index=7)
        )
        with (
            patch.object(play_shape.input_manager, "processed_touches", return_value=touches),
            patch.object(play_shape, "fire_input_triggers", fired.append),
        ):
            play_shape.ShapeTouchArea.touch(area)
        assert fired == [7, 7]

    def test_triggers_in_one_frame_keep_their_order_in_replays(self):
        stream: dict[float, int] = {}
        play_shape.ShapeTriggerMemory.last_key = 0
        with (
            patch.object(play_shape, "Streams", SimpleNamespace(shape_triggers=stream)),
            patch.object(play_shape, "fire_shape_triggers"),
            patch.object(play_shape, "time", return_value=2.1),
            patch.object(play_shape, "offset_adjusted_time", return_value=2),
        ):
            for trigger in (5, 3, 4):
                play_shape.fire_input_triggers(trigger)
        assert list(stream.values()) == [5, 3, 4]
        assert list(stream) == sorted(stream)
        assert max(stream) < 2.001

    def test_jumping_around_gives_the_same_result_as_playing(self):
        group = self.group(1)
        self.trigger(2, 1, alpha=0, duration=1)
        self.trigger(3, 1, alpha=1, duration=2)
        self.trigger(4, 1, action=ShapeTriggerAction.PULSE, fade_out=1)
        ref = SimpleNamespace
        self.items[10] = ref(calc_time=1, trigger_ref=ref(index=2), next_ref=ref(index=11))
        self.items[11] = ref(calc_time=4, trigger_ref=ref(index=2), next_ref=ref(index=0))
        self.items[20] = ref(
            target_time=1.5, kind=NoteKind.NORM_TAP, trigger_ref=ref(index=3), score_next_ref=ref(index=21)
        )
        self.items[21] = ref(
            target_time=2, kind=NoteKind.DAMAGE, trigger_ref=ref(index=4), score_next_ref=ref(index=22)
        )
        self.items[22] = ref(
            target_time=3, kind=NoteKind.NORM_TAP, trigger_ref=ref(index=4), score_next_ref=ref(index=0)
        )
        lookup = SimpleNamespace(at=self.items.__getitem__)

        class Player:
            started = False
            last_time = 0.0
            rewind = watch_shape.WatchShapeTriggerPlayer.rewind
            next_input_time = watch_shape.WatchShapeTriggerPlayer.next_input_time
            fire_input = watch_shape.WatchShapeTriggerPlayer.fire_input
            update_sequential = watch_shape.WatchShapeTriggerPlayer.update_sequential

        now = 0.0
        self.enterContext(patch.object(watch_shape, "time", side_effect=lambda: now))
        self.enterContext(patch.object(watch_shape, "is_replay", return_value=False))
        for name in ("WatchShapeGroup", "WatchShapeTriggerTime", "WatchBaseNote"):
            self.enterContext(patch.object(watch_shape, name, lookup))
        stream = SimpleNamespace(next_key_or_default=lambda _key, default: default)
        self.enterContext(patch.object(watch_shape, "Streams", SimpleNamespace(shape_triggers=stream)))
        watch_shape.ShapeTriggerQueue.first_group = 1
        watch_shape.ShapeTriggerQueue.first_timed = 10
        watch_shape.ShapeTriggerQueue.first_note = 20

        def state_at(player: Any, t: float) -> tuple[float, float]:
            nonlocal now
            now = t
            player.update_sequential()
            return round(shape_group_alpha(group, t), 9), round(shape_group_pulse(group, t), 9)

        player = Player()
        played = {t / 10: state_at(player, t / 10) for t in range(60)}
        assert played[0.5] == (1, 0)
        assert played[1.5] == (0.5, 0)
        assert played[2.5] == (0.75, 0)
        assert played[3.2] == (0.925, 0.8)
        assert played[5.0] == (0, 0)
        for t in (5.9, 0.5, 3.2, 2.5, 4.4, 1.5, 0.0):
            with self.subTest(t=t):
                assert state_at(player, t) == played[t]


if __name__ == "__main__":
    unittest.main()
