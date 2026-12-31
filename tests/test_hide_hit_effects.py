"""Stages can hide the effects of their notes without muting them."""

import unittest
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

from sonolus.script.bucket import Judgment

from sekai.lib import note
from sekai.lib.layout import FlickDirection
from sekai.lib.note import NoteEffectKind, NoteKind
from sekai.play import note as play_note
from sekai.watch import connector as watch_connector
from sekai.watch import note as watch_note


class HideHitEffectsTests(unittest.TestCase):
    def test_notes_follow_their_stage(self):
        class StageRef:
            def __init__(self, index: int, hidden: bool = False):
                self.index = index
                self.hidden = hidden

            def __pos__(self):
                return StageRef(self.index, self.hidden)

            def __imatmul__(self, other: Any):
                return +other

            def get(self):
                return SimpleNamespace(hide_hit_effects=self.hidden)

        for notes in (play_note.BaseNote, watch_note.WatchBaseNote):
            hides: Any = notes.hides_hit_effects
            for index, hidden, expected in ((0, True, False), (1, False, False), (1, True, True)):
                with self.subTest(notes=notes, index=index, hidden=hidden):
                    stage_ref = StageRef(index, hidden)
                    assert bool(hides.fget(SimpleNamespace(stage_ref=stage_ref, is_attached=False))) == expected
                    head = SimpleNamespace(stage_ref=stage_ref)
                    attached = SimpleNamespace(
                        stage_ref=StageRef(0),
                        is_attached=True,
                        attach_head_ref=SimpleNamespace(get=lambda head=head: head),
                    )
                    assert bool(hides.fget(attached)) == expected

    def test_hidden_hits_keep_their_sound(self):
        options = SimpleNamespace(
            sfx_enabled=True,
            auto_sfx=False,
            note_effect_enabled=True,
            lane_effect_enabled=True,
            slot_effect_enabled=True,
        )
        for hidden in (False, True):
            sound = Mock(is_available=True)
            with (
                patch.object(note, "Options", options),
                patch.object(note, "get_note_effect", return_value=sound),
                patch.object(note, "is_watch", return_value=False),
                patch.object(note, "is_tutorial", return_value=False),
                patch.object(note, "time", return_value=1),
                patch.object(note, "current_layout_transform"),
                patch.object(note, "schedule_note_particles") as particles,
                patch.object(note, "schedule_note_slot_effects") as slots,
            ):
                note.play_note_hit_effects(
                    NoteKind.NORM_TAP,
                    NoteEffectKind.NORM_BASIC,
                    0,
                    1,
                    FlickDirection.UP_OMNI,
                    Judgment.PERFECT,
                    stage=Mock(),
                    hidden=hidden,
                )
            sound.play.assert_called_once()
            assert particles.call_count == slots.call_count == (0 if hidden else 1)

    def test_watch_schedules_no_slots_for_hidden_notes(self):
        with patch.object(watch_note, "schedule_note_slot_effects") as slots:
            fake: Any = SimpleNamespace(hides_hit_effects=True)
            watch_note.WatchBaseNote.schedule_slot_effects_at(fake, 1)
            slots.assert_not_called()

    def test_slides_reserve_no_hold_effects_when_hidden(self):
        for hidden in (False, True):
            head = SimpleNamespace(index=5, segment_kind=None, hides_hit_effects=hidden)
            fake: Any = SimpleNamespace(effect_pool_slot=0, active_head=head, despawn_time=lambda: 9)
            with (
                patch.object(watch_connector, "is_skip", return_value=False),
                patch.object(watch_connector, "get_connector_sfx_kind"),
                patch.object(watch_connector, "reserve_hold_particles", return_value=3),
            ):
                watch_connector.WatchSlideManager.update_sequential(fake)
            assert fake.effect_pool_slot == (0 if hidden else 3)


if __name__ == "__main__":
    unittest.main()
