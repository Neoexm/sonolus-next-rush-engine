from __future__ import annotations

from math import pi

from sonolus.script.archetype import (
    EntityRef,
    PlayArchetype,
    StandardImport,
    callback,
    entity_data,
    entity_memory,
    imported,
    shared_memory,
)
from sonolus.script.globals import level_memory
from sonolus.script.quad import Quad
from sonolus.script.record import Record
from sonolus.script.runtime import offset_adjusted_time, time
from sonolus.script.timing import beat_to_time

from sekai.lib import archetype_names
from sekai.lib.baseevent import BaseEvent, init_event_list
from sekai.lib.color_mix import NO_COLOR, resolve_guide_color
from sekai.lib.ease import EaseType
from sekai.lib.layout import IDENTITY_STAGE_SCREEN_TRANSFORM, StageScreenTransform
from sekai.lib.options import Options
from sekai.lib.shape import ShapeLayer, draw_shape, first_visible_part, is_detail_visible, shape_area, shape_end_time
from sekai.lib.shape_trigger import ShapeGroupState, ShapeTriggerAction, fire_shape_triggers
from sekai.lib.streams import Streams
from sekai.play import input_manager
from sekai.play.dynamic_stage import DynamicStage


class ShapePart(PlayArchetype):
    name = archetype_names.SHAPE_PART

    x1: float = imported()
    y1: float = imported()
    x2: float = imported()
    y2: float = imported()
    x3: float = imported()
    y3: float = imported()
    x4: float = imported()
    y4: float = imported()
    color: int = imported(default=NO_COLOR)
    detail: float = imported()
    next_ref: EntityRef[ShapePart] = imported(name="next")

    def preprocess(self):
        self.color = resolve_guide_color(self.color)
        self.next_ref @= first_visible_part(self.next_ref)

    def spawn_order(self) -> float:
        return 1e8

    def should_spawn(self) -> bool:
        return False


class ShapeChange(PlayArchetype, BaseEvent):
    name = archetype_names.SHAPE_CHANGE

    beat: StandardImport.BEAT
    color: int = imported(default=0xFFFFFF)
    alpha: float = imported(default=1)
    x: float = imported()
    y: float = imported()
    rotate: float = imported()
    x_scale: float = imported(name="xScale", default=1)
    y_scale: float = imported(name="yScale", default=1)
    ease: EaseType = imported()
    next_ref: EntityRef[ShapeChange] = imported(name="next")

    time: float = entity_data()
    swatch: int = entity_data()

    @callback(order=-2)
    def preprocess(self):
        self.time = beat_to_time(self.beat)
        self.swatch = resolve_guide_color(self.color)
        self.rotate = self.rotate * pi / 180
        if Options.mirror:
            self.x *= -1
            self.rotate *= -1
            self.x_scale *= -1

    def spawn_order(self) -> float:
        return 1e8

    def should_spawn(self) -> bool:
        return False


class ShapeGroup(PlayArchetype):
    name = archetype_names.SHAPE_GROUP

    alpha: float = imported(default=1)

    state: ShapeGroupState = shared_memory()

    def spawn_order(self) -> float:
        return 1e8

    def should_spawn(self) -> bool:
        return False


class ShapeTrigger(PlayArchetype):
    name = archetype_names.SHAPE_TRIGGER

    group_ref: EntityRef[ShapeGroup] = imported(name="group")
    action: ShapeTriggerAction = imported()
    alpha: float = imported()
    duration: float = imported()
    color: int = imported(default=0xFFFFFF)
    fade_in: float = imported(name="fadeIn")
    hold: float = imported()
    fade_out: float = imported(name="fadeOut")
    ease: EaseType = imported()
    next_ref: EntityRef[ShapeTrigger] = imported(name="next")

    def preprocess(self):
        self.color = resolve_guide_color(self.color)

    def spawn_order(self) -> float:
        return 1e8

    def should_spawn(self) -> bool:
        return False


class ShapeTriggerTime(PlayArchetype):
    name = archetype_names.SHAPE_TRIGGER_TIME

    beat: StandardImport.BEAT
    trigger_ref: EntityRef[ShapeTrigger] = imported(name="trigger")

    time: float = entity_data()

    def preprocess(self):
        self.time = beat_to_time(self.beat)

    def spawn_order(self) -> float:
        return self.time

    def should_spawn(self) -> bool:
        return time() >= self.time

    def update_sequential(self):
        # Replays work these out from the level.
        fire_shape_triggers(self.trigger_ref.index, self.time)
        self.despawn = True


@level_memory
class ShapeTriggerMemory:
    last_key: float


def fire_input_triggers(first_trigger: int):
    fire_shape_triggers(first_trigger, time())
    # Each entry of the stream needs its own time.
    ShapeTriggerMemory.last_key = max(offset_adjusted_time(), ShapeTriggerMemory.last_key + 1e-4)
    Streams.shape_triggers[ShapeTriggerMemory.last_key] = first_trigger


class ShapeTriggerShot(PlayArchetype):
    """Notes end in parallel, where groups cannot change yet."""

    name = archetype_names.SHAPE_TRIGGER_SHOT

    trigger: int = entity_memory()

    def update_sequential(self):
        fire_input_triggers(self.trigger)
        self.despawn = True


class ShapeStage(Record):
    pivot_lane: float
    y_offset: float
    transform: StageScreenTransform


def shape_stage(stage_ref: EntityRef[DynamicStage]) -> ShapeStage:
    result = ShapeStage(pivot_lane=0.0, y_offset=0.0, transform=+IDENTITY_STAGE_SCREEN_TRANSFORM)
    if stage_ref.index > 0:
        stage = stage_ref.get()
        result.pivot_lane = stage.props.pivot_lane
        result.y_offset = stage.props.y_offset
        result.transform @= stage.screen_transform()
    return result


class ShapeTouchArea(PlayArchetype):
    name = archetype_names.SHAPE_TOUCH_AREA

    beat: StandardImport.BEAT
    end_beat: float = imported(name="endBeat")
    stage_ref: EntityRef[DynamicStage] = imported(name="stage")
    trigger_ref: EntityRef[ShapeTrigger] = imported(name="trigger")
    x: float = imported()
    y: float = imported()
    width: float = imported(default=1)
    height: float = imported(default=1)

    start_time: float = entity_data()
    end_time: float = entity_data()

    def preprocess(self):
        self.start_time = beat_to_time(self.beat)
        self.end_time = beat_to_time(self.end_beat)
        if Options.mirror:
            self.x *= -1

    def spawn_order(self) -> float:
        return self.start_time

    def should_spawn(self) -> bool:
        return time() >= self.start_time

    def touch(self):
        area = self.area
        for touch in input_manager.processed_touches():
            if touch.started and touch.start_time < self.end_time and area.contains_point(touch.position):
                fire_input_triggers(self.trigger_ref.index)

    def update_parallel(self):
        if offset_adjusted_time() >= self.end_time:
            self.despawn = True

    @property
    def area(self) -> Quad:
        placement = shape_stage(self.stage_ref)
        return shape_area(
            self.x,
            self.y,
            self.width,
            self.height,
            placement.pivot_lane,
            placement.y_offset,
            placement.transform,
        )


class Shape(PlayArchetype):
    name = archetype_names.SHAPE

    stage_ref: EntityRef[DynamicStage] = imported(name="stage")
    first_part_ref: EntityRef[ShapePart] = imported(name="firstPart")
    first_change_ref: EntityRef[ShapeChange] = imported(name="firstChange")
    layer: ShapeLayer = imported(default=ShapeLayer.MIDDLE)
    order: int = imported()
    group_ref: EntityRef[ShapeGroup] = imported(name="group")
    detail: float = imported()

    start_time: float = entity_data()
    end_time: float = entity_data()

    @callback(order=-1)
    def preprocess(self):
        self.start_time = 1e8
        self.end_time = 1e8
        self.first_part_ref @= first_visible_part(self.first_part_ref)
        if self.first_change_ref.index > 0 and is_detail_visible(self.detail):
            init_event_list(self.first_change_ref)
            self.start_time = self.first_change_ref.get().time
            self.end_time = shape_end_time(self.first_change_ref)

    def spawn_order(self) -> float:
        return self.start_time

    def should_spawn(self) -> bool:
        return time() >= self.start_time

    def update_parallel(self):
        if time() >= self.end_time:
            self.despawn = True
            return
        self.draw()

    def draw(self):
        placement = shape_stage(self.stage_ref)
        draw_shape(
            self.index,
            self.first_part_ref,
            self.first_change_ref,
            self.layer,
            self.order,
            placement.pivot_lane,
            placement.y_offset,
            placement.transform,
            self.group_ref.index,
        )


SHAPE_ARCHETYPES = (
    Shape,
    ShapePart,
    ShapeChange,
    ShapeGroup,
    ShapeTrigger,
    ShapeTriggerTime,
    ShapeTouchArea,
    ShapeTriggerShot,
)
