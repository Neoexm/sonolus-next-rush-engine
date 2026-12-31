"""Flat shapes in any color that move with a stage."""

from enum import IntEnum
from math import cos, sin
from typing import Any, Protocol, Self, cast

from sonolus.script.archetype import EntityRef, get_archetype_by_name
from sonolus.script.interval import clamp, lerp
from sonolus.script.quad import Quad
from sonolus.script.record import Record
from sonolus.script.runtime import time
from sonolus.script.vec import Vec2

from sekai.lib import archetype_names
from sekai.lib.baseevent import get_event_as, query_event_list
from sekai.lib.color_mix import NO_COLOR, ColorChannels, ColorMixSprite, color_channels
from sekai.lib.ease import EaseType, event_progress
from sekai.lib.layer import Layer, layers
from sekai.lib.layout import (
    DynamicLayout,
    StageScreenTransform,
    approach,
    quad_touches_screen,
    tilt_width_factor,
    transform_vec,
)
from sekai.lib.options import Options
from sekai.lib.shape_trigger import shape_group_alpha, shape_group_at, shape_group_pulse, shape_trigger_at
from sekai.lib.skin import ActiveSkin

MAX_SHAPE_ORDER = 127


class ShapeLayer(IntEnum):
    BOTTOM = 0
    MIDDLE = 1
    TOP = 2


class ShapeChangeLike(Protocol):
    time: float
    color: int
    swatch: int
    alpha: float
    x: float
    y: float
    rotate: float
    x_scale: float
    y_scale: float
    ease: EaseType
    next_ref: EntityRef

    @classmethod
    def at(cls, index: int) -> Self: ...

    @property
    def index(self) -> int: ...


def _shape_change_archetype() -> type[ShapeChangeLike]:
    return cast(type[ShapeChangeLike], get_archetype_by_name(archetype_names.SHAPE_CHANGE))


class ShapePose(Record):
    color: ColorChannels
    swatch: int  # NO_COLOR while the color changes.
    alpha: float
    x: float
    y: float
    rotate: float
    x_scale: float
    y_scale: float


def shape_change_pose(change: ShapeChangeLike) -> ShapePose:
    return ShapePose(
        color=color_channels(change.color),
        swatch=change.swatch,
        alpha=change.alpha,
        x=change.x,
        y=change.y,
        rotate=change.rotate,
        x_scale=change.x_scale,
        y_scale=change.y_scale,
    )


def shape_pose_at(first_change_ref: EntityRef, t: float) -> ShapePose:
    change_ref, next_ref = query_event_list(
        first_change_ref, t, lambda change: get_event_as(change.ref(), _shape_change_archetype()).time
    )
    if change_ref.index <= 0:
        change_ref.index = next_ref.index
        next_ref.index = 0
    change = get_event_as(change_ref, _shape_change_archetype())
    result = shape_change_pose(change)
    if next_ref.index > 0:
        following = get_event_as(next_ref, _shape_change_archetype())
        end = shape_change_pose(following)
        frac = event_progress(change.ease, t, change.time, following.time, right_limit=True)
        if change.color != following.color:
            result.swatch = NO_COLOR
        result.color.r = clamp(lerp(result.color.r, end.color.r, frac), 0, 1)
        result.color.g = clamp(lerp(result.color.g, end.color.g, frac), 0, 1)
        result.color.b = clamp(lerp(result.color.b, end.color.b, frac), 0, 1)
        result.alpha = clamp(lerp(result.alpha, end.alpha, frac), 0, 1)
        result.x = lerp(result.x, end.x, frac)
        result.y = lerp(result.y, end.y, frac)
        result.rotate = lerp(result.rotate, end.rotate, frac)
        result.x_scale = lerp(result.x_scale, end.x_scale, frac)
        result.y_scale = lerp(result.y_scale, end.y_scale, frac)
    return result


def is_detail_visible(detail: float) -> bool:
    return detail <= Options.shape_detail + 1e-3


def first_visible_part[T: EntityRef](part_ref: T) -> T:
    result = +part_ref
    while result.index > 0 and not is_detail_visible(result.get().detail):
        result.index = result.get().next_ref.index
    return result


def shape_end_time(first_change_ref: EntityRef) -> float:
    """A shape that fades out ends with its last change. Any other shape stays until the end of the level."""
    ref = +first_change_ref
    result = -1e8
    while ref.index > 0:
        change = get_event_as(ref, _shape_change_archetype())
        result = change.time if change.alpha <= 0 else 1e8
        ref.index = change.next_ref.index
    return result


class ShapePlacement(Record):
    """Maps shape coordinates, in lane widths from the judge line, to the screen."""

    cs: float
    sn: float
    x: float
    y: float
    x_scale: float
    y_scale: float
    travel: float
    travel_per_lane: float
    transform: StageScreenTransform

    @classmethod
    def of(cls, pose: ShapePose, pivot_lane: float, y_offset: float, transform: StageScreenTransform) -> ShapePlacement:
        travel = approach(1 - y_offset)
        return cls(
            cs=cos(pose.rotate),
            sn=sin(pose.rotate),
            x=pivot_lane + pose.x,
            y=pose.y,
            x_scale=pose.x_scale,
            y_scale=pose.y_scale,
            travel=travel,
            travel_per_lane=tilt_width_factor(travel) * DynamicLayout.w_scale / DynamicLayout.h_scale,
            transform=transform,
        )

    def at(self, x: float, y: float) -> Vec2:
        x *= self.x_scale
        y *= self.y_scale
        lane = self.x + x * self.cs + y * self.sn
        travel = self.travel + (self.y - x * self.sn + y * self.cs) * self.travel_per_lane
        return self.transform.apply(transform_vec(Vec2(lane * max(tilt_width_factor(travel), 0), travel)))


def shape_area(
    x: float,
    y: float,
    width: float,
    height: float,
    pivot_lane: float,
    y_offset: float,
    transform: StageScreenTransform,
) -> Quad:
    """A rectangle around x, y in shape coordinates."""
    pose = ShapePose(
        color=color_channels(0), swatch=NO_COLOR, alpha=1, x=x, y=y, rotate=0, x_scale=width / 2, y_scale=height / 2
    )
    placement = ShapePlacement.of(pose, pivot_lane, y_offset, transform)
    return Quad(bl=placement.at(-1, -1), tl=placement.at(-1, 1), tr=placement.at(1, 1), br=placement.at(1, -1))


def shape_layer(layer: ShapeLayer) -> Layer:
    result = +Layer
    if layer == ShapeLayer.BOTTOM:
        result @= layers.shape_bottom
    elif layer == ShapeLayer.TOP:
        result @= layers.shape_top
    else:
        result @= layers.shape_middle
    return result


def draw_shape(
    index: int,
    first_part_ref: EntityRef[Any],
    first_change_ref: EntityRef[Any],
    layer: ShapeLayer,
    order: int,
    pivot_lane: float,
    y_offset: float,
    transform: StageScreenTransform,
    group_index: int = 0,
):
    if not ActiveSkin.guide_mix_available or first_change_ref.index <= 0:
        return
    pose = shape_pose_at(first_change_ref, time())
    pulse = 0.0
    pulse_sprite = ColorMixSprite.of(0, 0)
    if group_index > 0:
        group = shape_group_at(group_index)
        pose.alpha *= clamp(shape_group_alpha(group, time()), 0, 1)
        pulse = clamp(shape_group_pulse(group, time()), 0, 1)
        if pulse > 0:
            pulse_sprite @= ColorMixSprite.of(shape_trigger_at(group.state.pulse_trigger).color, 0)
    if pose.alpha <= 0:
        return
    placement = ShapePlacement.of(pose, pivot_lane, y_offset, transform)
    depth = shape_layer(layer)
    z = (
        depth.layer,
        depth.sublayer * 0.01 + transform.elevation,
        # Shapes with the same order keep the order of the level data.
        clamp(order, -MAX_SHAPE_ORDER, MAX_SHAPE_ORDER) + index % 65536 / 65536,
        0.0,
    )
    sprite = ColorMixSprite.mix(pose.color, 0)
    if pose.swatch != NO_COLOR:
        sprite @= ColorMixSprite.of(pose.swatch, 0)
    part_ref = +first_part_ref
    while part_ref.index > 0:
        part = part_ref.get()
        quad = Quad(
            bl=placement.at(part.x1, part.y1),
            tl=placement.at(part.x2, part.y2),
            tr=placement.at(part.x3, part.y3),
            br=placement.at(part.x4, part.y4),
        )
        if quad_touches_screen(quad, 0):
            if pulse >= 1:
                pass
            elif part.color != NO_COLOR:
                own_sprite = ColorMixSprite.of(part.color, 0)
                own_sprite.block = sprite.block
                own_sprite.draw(quad, z=z, a=pose.alpha)
            else:
                sprite.draw(quad, z=z, a=pose.alpha)
            if pulse > 0:
                sprite.block += 1
                pulse_sprite.block = sprite.block
                pulse_sprite.draw(quad, z=z, a=pose.alpha * pulse)
        sprite.block += 1
        part_ref.index = part.next_ref.index
