from __future__ import annotations

from math import pi

from sonolus.script.archetype import EntityRef, StandardImport, WatchArchetype, callback, entity_data, imported
from sonolus.script.timing import beat_to_time

from sekai.lib import archetype_names
from sekai.lib.baseevent import BaseEvent, init_event_list
from sekai.lib.color_mix import NO_COLOR, resolve_guide_color
from sekai.lib.ease import EaseType
from sekai.lib.layout import IDENTITY_STAGE_SCREEN_TRANSFORM
from sekai.lib.options import Options
from sekai.lib.shape import ShapeLayer, draw_shape, shape_end_time
from sekai.watch.dynamic_stage import WatchDynamicStage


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
    next_ref: EntityRef[WatchShapePart] = imported(name="next")

    def preprocess(self):
        self.color = resolve_guide_color(self.color)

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


class WatchShape(WatchArchetype):
    name = archetype_names.SHAPE

    stage_ref: EntityRef[WatchDynamicStage] = imported(name="stage")
    first_part_ref: EntityRef[WatchShapePart] = imported(name="firstPart")
    first_change_ref: EntityRef[WatchShapeChange] = imported(name="firstChange")
    layer: ShapeLayer = imported(default=ShapeLayer.MIDDLE)
    order: int = imported()

    start_time: float = entity_data()
    end_time: float = entity_data()

    @callback(order=-1)
    def preprocess(self):
        self.start_time = 1e8
        self.end_time = 1e8
        if self.first_change_ref.index > 0:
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
        )


WATCH_SHAPE_ARCHETYPES = (WatchShape, WatchShapePart, WatchShapeChange)
