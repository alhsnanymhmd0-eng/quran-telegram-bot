#!/usr/bin/env python3
"""Tests for morning/night slots, reciter rotation, and schedules."""

from __future__ import annotations

import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import bot

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "daily-quran.yml"
NIGHT_RECITERS = {"badr", "juhani", "baleela", "qatami", "ghaylan", "mousa"}


def fake_timings(_reciter_key: str, surah: int) -> tuple[tuple[int, int], dict[int, tuple[int, int]]]:
    count = bot.AYAH_COUNTS[surah - 1]
    intro = (0, 1500)
    ayahs: dict[int, tuple[int, int]] = {}
    cursor = 1800
    for ayah in range(1, count + 1):
        ayahs[ayah] = (cursor, cursor + 3800)
        cursor += 4300
    return intro, ayahs


class ReciterSelectionTests(unittest.TestCase):
    def test_morning_is_always_ayyub(self) -> None:
        start = date(2026, 1, 1)
        for offset in range(40):
            plan_date = start + timedelta(days=offset)
            self.assertEqual(bot.reciter_for_slot(plan_date, "morning", None), "ayyub")
            self.assertEqual(bot.RECITERS["ayyub"]["name"], "محمد أيوب")
            self.assertEqual(bot.RECITERS["ayyub"]["folder"], "muhammad-ayyub")
            self.assertEqual(bot.RECITERS["ayyub"]["rev"], "r2")
            self.assertEqual(bot.RECITERS["ayyub"]["read"], 320)

    def test_night_excludes_ayyub_and_rotates_other_reciters(self) -> None:
        start = date(2026, 1, 1)
        seen: list[str] = []
        for offset in range(len(bot.NIGHT_ROTATION) * 3):
            plan_date = start + timedelta(days=offset)
            reciter = bot.reciter_for_slot(plan_date, "night", None)
            seen.append(reciter)
            self.assertNotEqual(reciter, "ayyub")
            self.assertIn(reciter, NIGHT_RECITERS)
            if offset:
                self.assertNotEqual(reciter, seen[-2])

        self.assertEqual(set(seen), NIGHT_RECITERS)
        badr_count = seen.count("badr")
        for reciter in NIGHT_RECITERS - {"badr"}:
            self.assertGreater(badr_count, seen.count(reciter))
            self.assertGreater(seen.count(reciter), 0)

    def test_night_rotation_never_repeats_across_cycle_boundary(self) -> None:
        self.assertNotEqual(bot.NIGHT_ROTATION[0], bot.NIGHT_ROTATION[-1])
        self.assertNotIn("ayyub", bot.NIGHT_ROTATION)


class SlotResolutionTests(unittest.TestCase):
    def test_morning_and_night_schedules(self) -> None:
        self.assertEqual(bot.MORNING_CRON, "0 5 * * *")
        self.assertEqual(bot.NIGHT_CRON, "0 18 * * *")
        self.assertEqual(bot.resolve_slot(schedule="0 5 * * *", env={}), "morning")
        self.assertEqual(bot.resolve_slot(schedule="0 18 * * *", env={}), "night")
        self.assertEqual(
            bot.resolve_slot(schedule=None, env={"GITHUB_SCHEDULE": "0 18 * * *"}),
            "night",
        )

    def test_late_github_start_still_uses_schedule(self) -> None:
        # A delayed 08:00 Riyadh job must stay morning even if the process
        # starts after the night slot would have begun.
        self.assertEqual(
            bot.resolve_slot(explicit=None, schedule="0 5 * * *", env={}),
            "morning",
        )
        self.assertEqual(
            bot.resolve_slot(explicit=None, schedule="0 18 * * *", env={}),
            "night",
        )

    def test_manual_runs_choose_the_slot(self) -> None:
        self.assertEqual(bot.resolve_slot(explicit="night", env={}), "night")
        self.assertEqual(bot.resolve_slot(explicit="morning", env={}), "morning")
        self.assertEqual(
            bot.resolve_slot(explicit="night", schedule="0 5 * * *", env={}),
            "night",
        )
        self.assertEqual(bot.resolve_slot(env={"QURAN_SLOT": "night"}), "night")

    def test_missing_slot_is_rejected(self) -> None:
        with self.assertRaises(RuntimeError):
            bot.resolve_slot(env={})

    def test_workflow_defines_both_schedules_and_manual_slot(self) -> None:
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn('cron: "0 5 * * *"', text)
        self.assertIn('cron: "0 18 * * *"', text)
        self.assertIn("workflow_dispatch:", text)
        self.assertIn("github.event.schedule", text)
        self.assertIn("github.event.inputs.slot", text)
        self.assertIn("--slot", text)
        self.assertIn("TELEGRAM_BOT_TOKEN", text)
        self.assertIn("TELEGRAM_CHANNEL_ID", text)


class ClipPlanningTests(unittest.TestCase):
    def setUp(self) -> None:
        self.timings = patch("bot.load_timings", side_effect=fake_timings)
        self.timings.start()
        self.addCleanup(self.timings.stop)

    def test_friday_morning_is_long_and_night_stays_short(self) -> None:
        friday = date(2026, 12, 25)
        self.assertEqual(friday.weekday(), 4)
        morning = bot.build_plan(friday, "ayyub", friday=True, slot="morning")
        night = bot.build_plan(
            friday,
            bot.reciter_for_slot(friday, "night", None),
            friday=False,
            slot="night",
        )
        self.assertEqual(morning.reciter_key, "ayyub")
        self.assertTrue(morning.friday)
        self.assertGreaterEqual(morning.duration_s, 180.0)
        self.assertLessEqual(morning.duration_s, 360.0)
        self.assertFalse(night.friday)
        self.assertGreaterEqual(night.duration_s, 30.0)
        self.assertLessEqual(night.duration_s, 60.0)
        self.assertNotEqual(night.reciter_key, "ayyub")

    def test_night_clip_differs_from_morning_passage(self) -> None:
        start = date(2026, 12, 20)
        for offset in range(10):
            plan_date = start + timedelta(days=offset)
            friday = bot.is_friday(plan_date, False)
            morning = bot.build_plan(plan_date, "ayyub", friday=friday, slot="morning")
            night = bot.build_plan(
                plan_date,
                bot.reciter_for_slot(plan_date, "night", None),
                friday=False,
                slot="night",
            )
            morning_clip = {
                "surah": morning.surah,
                "start_ayah": morning.start_ayah,
                "end_ayah": morning.end_ayah,
            }
            night_clip = {
                "surah": night.surah,
                "start_ayah": night.start_ayah,
                "end_ayah": night.end_ayah,
            }
            self.assertNotEqual(bot.clip_identity(morning_clip), bot.clip_identity(night_clip))
            self.assertFalse(bot.passages_overlap(morning_clip, night_clip))
            self.assertGreaterEqual(night.duration_s, 30.0)
            self.assertLessEqual(night.duration_s, 60.0)


if __name__ == "__main__":
    unittest.main()
