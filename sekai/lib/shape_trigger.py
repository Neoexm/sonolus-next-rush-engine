"""Triggers that fade or recolor groups of shapes while a level plays."""

from enum import IntEnum
from typing import Protocol, Self, cast

from sonolus.script.archetype import EntityRef, get_archetype_by_name
from sonolus.script.bucket import Judgment
from sonolus.script.interval import lerp
from sonolus.script.record import Record

from sekai.lib import archetype_names
from sekai.lib.ease import EaseType, ease
from sekai.lib.note import NoteKind

MAX_TRIGGER_CHAIN = 64


class ShapeTriggerAction(IntEnum):
    FADE = 0
    PULSE = 1


class ShapeGroupState(Record):
    fade_trigger: int
    fade_from: float
    fade_start: float
    pulse_trigger: int
    pulse_start: float


class ShapeGroupLike(Protocol):
    alpha: float
    state: ShapeGroupState

    @classmethod
    def at(cls, index: int) -> Self: ...


class ShapeTriggerLike(Protocol):
    group_ref: EntityRef
    action: ShapeTriggerAction
    alpha: float
    duration: float
    color: int
    fade_in: float
    hold: float
    fade_out: float
    ease: EaseType
    next_ref: EntityRef

    @classmethod
    def at(cls, index: int) -> Self: ...


def shape_group_at(index: int) -> ShapeGroupLike:
    return cast(type[ShapeGroupLike], get_archetype_by_name(archetype_names.SHAPE_GROUP)).at(index)


def shape_trigger_at(index: int) -> ShapeTriggerLike:
    return cast(type[ShapeTriggerLike], get_archetype_by_name(archetype_names.SHAPE_TRIGGER)).at(index)


def shape_group_alpha(group: ShapeGroupLike, t: float) -> float:
    if group.state.fade_trigger <= 0:
        return group.alpha
    trigger = shape_trigger_at(group.state.fade_trigger)
    elapsed = t - group.state.fade_start
    if elapsed >= trigger.duration:
        return trigger.alpha
    return lerp(group.state.fade_from, trigger.alpha, ease(trigger.ease, max(elapsed, 0) / trigger.duration))


def shape_group_pulse(group: ShapeGroupLike, t: float) -> float:
    """How much of the pulse color covers the group, from 0 to 1."""
    if group.state.pulse_trigger <= 0:
        return 0.0
    trigger = shape_trigger_at(group.state.pulse_trigger)
    elapsed = t - group.state.pulse_start
    left = trigger.fade_in + trigger.hold + trigger.fade_out - elapsed
    if elapsed < 0 or left <= 0:
        return 0.0
    if elapsed < trigger.fade_in:
        return ease(trigger.ease, elapsed / trigger.fade_in)
    if left < trigger.fade_out:
        return ease(trigger.ease, left / trigger.fade_out)
    return 1.0


def fire_shape_triggers(first_trigger: int, t: float):
    index = first_trigger
    for _ in range(MAX_TRIGGER_CHAIN):
        if index <= 0:
            return
        trigger = shape_trigger_at(index)
        if trigger.group_ref.index > 0:
            group = shape_group_at(trigger.group_ref.index)
            if trigger.action == ShapeTriggerAction.PULSE:
                group.state.pulse_trigger = index
                group.state.pulse_start = t
            else:
                group.state.fade_from = shape_group_alpha(group, t)
                group.state.fade_trigger = index
                group.state.fade_start = t
        index = trigger.next_ref.index


def note_fires_triggers(kind: NoteKind, judgment: Judgment) -> bool:
    is_damage = kind in (NoteKind.DAMAGE, NoteKind.HIDE_DAMAGE_TICK)
    return (judgment == Judgment.MISS) == is_damage
