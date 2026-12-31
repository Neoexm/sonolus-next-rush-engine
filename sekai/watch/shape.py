from __future__ import annotations

from math import pi

from sonolus.script.archetype import (
    EntityRef,
    StandardImport,
    WatchArchetype,
    callback,
    entity_data,
    entity_memory,
    imported,
    shared_memory,
)
from sonolus.script.bucket import Judgment
from sonolus.script.globals import level_data
from sonolus.script.runtime import is_replay, time
from sonolus.script.timing import beat_to_time

from sekai.lib import archetype_names
from sekai.lib.baseevent import BaseEvent, init_event_list
from sekai.lib.color_mix import NO_COLOR, resolve_guide_color
from sekai.lib.ease import EaseType
from sekai.lib.initialization import sort_entities_by_time
from sekai.lib.layout import IDENTITY_STAGE_SCREEN_TRANSFORM
from sekai.lib.options import Options
from sekai.lib.shape import ShapeLayer, draw_shape, first_visible_part, is_detail_visible, shape_end_time
from sekai.lib.shape_trigger import ShapeGroupState, ShapeTriggerAction, fire_shape_triggers, note_fires_triggers
from sekai.lib.streams import Streams
from sekai.watch.dynamic_stage import WatchDynamicStage
from sekai.watch.note import WatchBaseNote


class WatchShapePart(WatchArchetype):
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
    next_ref: EntityRef[WatchShapePart] = imported(name="next")

    def preprocess(self):
        self.color = resolve_guide_color(self.color)
        self.next_ref @= first_visible_part(self.next_ref)

    def spawn_time(self) -> float:
        return 1e8

    def despawn_time(self) -> float:
        return 1e8


class WatchShapeChange(WatchArchetype, BaseEvent):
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
    next_ref: EntityRef[WatchShapeChange] = imported(name="next")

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

    def spawn_time(self) -> float:
        return 1e8

    def despawn_time(self) -> float:
        return 1e8


@level_data
class ShapeTriggerQueue:
    ready: bool
    first_group: int
    first_note: int  # Sorted by time.
    first_timed: int
    last_timed: int


class WatchShapeGroup(WatchArchetype):
    name = archetype_names.SHAPE_GROUP

    alpha: float = imported(default=1)

    next_group: int = entity_data()
    state: ShapeGroupState = shared_memory()

    @callback(order=1)
    def preprocess(self):
        self.next_group = ShapeTriggerQueue.first_group
        ShapeTriggerQueue.first_group = self.index
        if ShapeTriggerQueue.ready:
            return
        ShapeTriggerQueue.ready = True
        if ShapeTriggerQueue.first_timed > 0:
            ShapeTriggerQueue.first_timed = sort_entities_by_time(
                ShapeTriggerQueue.first_timed, WatchShapeTriggerTime
            ).index
        WatchShapeTriggerPlayer.spawn()

    def spawn_time(self) -> float:
        return 1e8

    def despawn_time(self) -> float:
        return 1e8


class WatchShapeTrigger(WatchArchetype):
    name = archetype_names.SHAPE_TRIGGER

    group_ref: EntityRef[WatchShapeGroup] = imported(name="group")
    action: ShapeTriggerAction = imported()
    alpha: float = imported()
    duration: float = imported()
    color: int = imported(default=0xFFFFFF)
    fade_in: float = imported(name="fadeIn")
    hold: float = imported()
    fade_out: float = imported(name="fadeOut")
    ease: EaseType = imported()
    next_ref: EntityRef[WatchShapeTrigger] = imported(name="next")

    def preprocess(self):
        self.color = resolve_guide_color(self.color)

    def spawn_time(self) -> float:
        return 1e8

    def despawn_time(self) -> float:
        return 1e8


class WatchShapeTriggerTime(WatchArchetype):
    name = archetype_names.SHAPE_TRIGGER_TIME

    beat: StandardImport.BEAT
    trigger_ref: EntityRef[WatchShapeTrigger] = imported(name="trigger")

    calc_time: float = entity_data()
    next_ref: EntityRef[WatchShapeTriggerTime] = entity_data()

    def preprocess(self):
        self.calc_time = beat_to_time(self.beat)
        if ShapeTriggerQueue.last_timed > 0:
            WatchShapeTriggerTime.at(ShapeTriggerQueue.last_timed).next_ref.index = self.index
        else:
            ShapeTriggerQueue.first_timed = self.index
        ShapeTriggerQueue.last_timed = self.index

    def spawn_time(self) -> float:
        return 1e8

    def despawn_time(self) -> float:
        return 1e8


class WatchShapeTriggerPlayer(WatchArchetype):
    """Fires triggers in order, and starts over when the level jumps back."""

    name = archetype_names.SHAPE_TRIGGER_PLAYER

    started: bool = entity_memory()
    last_time: float = entity_memory()
    timed: int = entity_memory()
    note: int = entity_memory()
    input_time: float = entity_memory()

    def spawn_time(self) -> float:
        return -1e8

    def despawn_time(self) -> float:
        return 1e8

    def rewind(self):
        self.started = True
        self.timed = ShapeTriggerQueue.first_timed
        self.note = ShapeTriggerQueue.first_note
        self.input_time = Streams.shape_triggers.next_key_or_default(-1e8, 1e8)
        group_index = +ShapeTriggerQueue.first_group
        while group_index > 0:
            group = WatchShapeGroup.at(group_index)
            group.state.fade_trigger = 0
            group.state.pulse_trigger = 0
            group_index = group.next_group

    @callback(order=-1)
    def update_sequential(self):
        now = time()
        if not self.started or now < self.last_time:
            self.rewind()
        self.last_time = now
        while True:
            timed_time = WatchShapeTriggerTime.at(self.timed).calc_time if self.timed > 0 else 1e8
            input_time = self.next_input_time()
            if min(timed_time, input_time) > now:
                break
            if timed_time <= input_time:
                timed = WatchShapeTriggerTime.at(self.timed)
                fire_shape_triggers(timed.trigger_ref.index, timed_time)
                self.timed = timed.next_ref.index
            else:
                self.fire_input(input_time)

    def next_input_time(self) -> float:
        if is_replay():
            return self.input_time
        return WatchBaseNote.at(self.note).target_time if self.note > 0 else 1e8

    def fire_input(self, input_time: float):
        if is_replay():
            fire_shape_triggers(Streams.shape_triggers[input_time], input_time)
            self.input_time = Streams.shape_triggers.next_key_or_default(input_time, 1e8)
            return
        note = WatchBaseNote.at(self.note)
        if note_fires_triggers(note.kind, Judgment.PERFECT):
            fire_shape_triggers(note.trigger_ref.index, input_time)
        self.note = note.score_next_ref.index


class WatchShape(WatchArchetype):
    name = archetype_names.SHAPE

    stage_ref: EntityRef[WatchDynamicStage] = imported(name="stage")
    first_part_ref: EntityRef[WatchShapePart] = imported(name="firstPart")
    first_change_ref: EntityRef[WatchShapeChange] = imported(name="firstChange")
    layer: ShapeLayer = imported(default=ShapeLayer.MIDDLE)
    order: int = imported()
    group_ref: EntityRef[WatchShapeGroup] = imported(name="group")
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

    def spawn_time(self) -> float:
        return self.start_time

    def despawn_time(self) -> float:
        return self.end_time

    def update_parallel(self):
        self.draw()

    def draw(self):
        pivot_lane = 0.0
        y_offset = 0.0
        transform = +IDENTITY_STAGE_SCREEN_TRANSFORM
        if self.stage_ref.index > 0:
            stage = self.stage_ref.get()
            pivot_lane = stage.props.pivot_lane
            y_offset = stage.props.y_offset
            transform @= stage.screen_transform()
        draw_shape(
            self.index,
            self.first_part_ref,
            self.first_change_ref,
            self.layer,
            self.order,
            pivot_lane,
            y_offset,
            transform,
            self.group_ref.index,
        )


WATCH_SHAPE_ARCHETYPES = (
    WatchShape,
    WatchShapePart,
    WatchShapeChange,
    WatchShapeGroup,
    WatchShapeTrigger,
    WatchShapeTriggerTime,
    WatchShapeTriggerPlayer,
)
