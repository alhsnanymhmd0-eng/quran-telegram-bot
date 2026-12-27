#!/usr/bin/env python3
"""Daily Quran Telegram video bot.

Posts two clips per Asia/Riyadh day: a morning recitation by Muhammad
Ayyub and a night recitation by a rotating reciter. Each clip is a
waqf-aware passage rendered over nature backgrounds.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFilter, ImageFont, features

ROOT = Path(__file__).resolve().parent
FONTS_DIR = ROOT / "fonts"
BACKGROUNDS_DIR = ROOT / "backgrounds"
CACHE_DIR = ROOT / "cache"
OUT_DIR = ROOT / "out"
FONT_PATH = FONTS_DIR / "Amiri-Bold.ttf"

RIYADH = ZoneInfo("Asia/Riyadh")
VIDEO_W, VIDEO_H = 720, 1280
FPS = 30
TRAIL_MS = 550
FADE_OUT_S = 0.5
CROSSFADE_S = 1.0
TELEGRAM_MAX_BYTES = 50 * 1024 * 1024
USER_AGENT = "quran-telegram-bot/1.0 (+https://github.com/alhsnanymhmd0-eng/quran-telegram-bot)"

RECITERS: dict[str, dict[str, Any]] = {
    "ayyub": {
        "name": "محمد أيوب",
        "read": 320,
        "folder": "muhammad-ayyub",
        "rev": "r2",
    },
    "badr": {
        "name": "بدر التركي",
        "read": 254,
        "folder": "badr-turki",
        "rev": "r1",
    },
    "juhani": {
        "name": "عبدالله عواد الجهني",
        "read": 62,
        "folder": "abdullah-juhani",
        "rev": "r1",
    },
    "baleela": {
        "name": "بندر بليلة",
        "read": 217,
        "folder": "bandar-baleela",
        "rev": "r1",
    },
    "qatami": {
        "name": "ناصر القطامي",
        "read": 86,
        "folder": "nasser-qatami",
        "rev": "r1",
    },
    "ghaylan": {
        "name": "عبدالبديع غيلان",
        "read": 10915,
        "folder": "abdulbadi-ghailan",
        "rev": "r1",
    },
    "mousa": {
        "name": "عبدالله الموسى",
        "read": 243,
        "folder": "abdullah-mousa",
        "rev": "r1",
    },
}

SLOTS = ("morning", "night")
MORNING_RECITER = "ayyub"
MORNING_CRON = "0 5 * * *"  # 08:00 Asia/Riyadh
NIGHT_CRON = "0 18 * * *"  # 21:00 Asia/Riyadh
SCHEDULE_TO_SLOT = {
    MORNING_CRON: "morning",
    NIGHT_CRON: "night",
}

# Night reciters exclude Ayyub. Badr appears every other night; the other
# five reciters fill the remaining slots so none of them disappear.
NIGHT_ROTATION = [
    "badr",
    "juhani",
    "badr",
    "baleela",
    "badr",
    "qatami",
    "badr",
    "ghaylan",
    "badr",
    "mousa",
]

FRIDAY_SPECIAL_SURAHS = [67, 78, 36, 32]  # Al-Mulk, An-Naba, Ya-Sin, As-Sajdah
FRIDAY_EPOCH = date(2024, 1, 5)  # a Friday

BACKGROUND_SOURCES = [
    ("01_aurora.jpg", "https://images.unsplash.com/photo-1483347756197-71ef80e95f73"),
    ("02_beach.jpg", "https://images.unsplash.com/photo-1507525428034-b723cf961d3e"),
    ("03_beach_sunset.jpg", "https://images.unsplash.com/photo-1475924156734-496f6cac6ec1"),
    ("04_desert.jpg", "https://images.unsplash.com/photo-1509316785289-025f5b846b35"),
    ("05_fog_forest.jpg", "https://images.unsplash.com/photo-1418065460487-3e41a6c84dc5"),
    ("06_fog_hills.jpg", "https://images.unsplash.com/photo-1470071459604-3b5ec3a7fe05"),
    ("07_forest_sun.jpg", "https://images.unsplash.com/photo-1441974231531-c6227db76b6e"),
    ("08_mountain_lake.jpg", "https://images.unsplash.com/photo-1493246507139-91e8fad9978e"),
    ("09_snow_peaks.jpg", "https://images.unsplash.com/photo-1464822759023-fed622ff2c3b"),
    ("10_misty_mountains.jpg", "https://images.unsplash.com/photo-1506905925346-21bda4d32df4"),
    ("11_ocean.jpg", "https://images.unsplash.com/photo-1518837695005-2083093ee35b"),
    ("12_ocean_aerial.jpg", "https://images.unsplash.com/photo-1505142468610-359e7d316be0"),
    ("13_snow_night.jpg", "https://images.unsplash.com/photo-1519681393784-d120267933ba"),
    ("14_stars.jpg", "https://images.unsplash.com/photo-1419242902214-272b3f66ee7a"),
    ("15_sunrise_hills.jpg", "https://images.unsplash.com/photo-1470252649378-9c29740c9fa8"),
]

AYAH_COUNTS = [
    7, 286, 200, 176, 120, 165, 206, 75, 129, 109, 123, 111, 43, 52, 99, 128,
    111, 110, 98, 135, 112, 78, 118, 64, 77, 227, 93, 88, 69, 60, 34, 30, 73,
    54, 45, 83, 182, 88, 75, 85, 54, 53, 89, 59, 37, 35, 38, 29, 18, 45, 60,
    49, 62, 55, 78, 96, 29, 22, 24, 13, 14, 11, 11, 18, 12, 12, 30, 52, 52,
    44, 28, 28, 20, 56, 40, 31, 50, 40, 46, 42, 29, 19, 36, 25, 22, 17, 19,
    26, 30, 20, 15, 21, 11, 8, 8, 19, 5, 8, 8, 11, 11, 8, 3, 9, 5, 4, 7, 3,
    6, 3, 5, 4, 5, 6,
]

SURAH_NAMES = [
    "الفَاتِحَةِ",
    "البَقَرَةِ",
    "آلِ عِمْرَانَ",
    "النِّسَاءِ",
    "المَائِدَةِ",
    "الأَنْعَامِ",
    "الأَعْرَافِ",
    "الأَنْفَالِ",
    "التَّوْبَةِ",
    "يُونُسَ",
    "هُودٍ",
    "يُوسُفَ",
    "الرَّعْدِ",
    "إِبْرَاهِيمَ",
    "الحِجْرِ",
    "النَّحْلِ",
    "الإِسْرَاءِ",
    "الكَهْفِ",
    "مَرْيَمَ",
    "طه",
    "الأَنْبِيَاءِ",
    "الحَجِّ",
    "المُؤْمِنُونَ",
    "النُّورِ",
    "الفُرْقَانِ",
    "الشُّعَرَاءِ",
    "النَّمْلِ",
    "القَصَصِ",
    "العَنكَبُوتِ",
    "الرُّومِ",
    "لُقْمَانَ",
    "السَّجْدَةِ",
    "الأَحْزَابِ",
    "سَبَإٍ",
    "فَاطِرٍ",
    "يس",
    "الصَّافَّاتِ",
    "ص",
    "الزُّمَرِ",
    "غَافِرٍ",
    "فُصِّلَتْ",
    "الشُّورَى",
    "الزُّخْرُفِ",
    "الدُّخَانِ",
    "الجَاثِيَةِ",
    "الأَحْقَافِ",
    "مُحَمَّدٍ",
    "الفَتْحِ",
    "الحُجُرَاتِ",
    "ق",
    "الذَّارِيَاتِ",
    "الطُّورِ",
    "النَّجْمِ",
    "القَمَرِ",
    "الرَّحْمَنِ",
    "الوَاقِعَةِ",
    "الحَدِيدِ",
    "المُجَادِلَةِ",
    "الحَشْرِ",
    "المُمْتَحَنَةِ",
    "الصَّفِّ",
    "الجُمُعَةِ",
    "المُنَافِقُونَ",
    "التَّغَابُنِ",
    "الطَّلَاقِ",
    "التَّحْرِيمِ",
    "المُلْكِ",
    "القَلَمِ",
    "الحَاقَّةِ",
    "المَعَارِجِ",
    "نُوحٍ",
    "الجِنِّ",
    "المُزَّمِّلِ",
    "المُدَّثِّرِ",
    "القِيَامَةِ",
    "الإِنسَانِ",
    "المُرْسَلَاتِ",
    "النَّبَإِ",
    "النَّازِعَاتِ",
    "عَبَسَ",
    "التَّكْوِيرِ",
    "الانفِطَارِ",
    "المُطَفِّفِينَ",
    "الانشِقَاقِ",
    "البُرُوجِ",
    "الطَّارِقِ",
    "الأَعْلَى",
    "الغَاشِيَةِ",
    "الفَجْرِ",
    "البَلَدِ",
    "الشَّمْسِ",
    "اللَّيْلِ",
    "الضُّحَى",
    "الشَّرْحِ",
    "التِّينِ",
    "العَلَقِ",
    "القَدْرِ",
    "البَيِّنَةِ",
    "الزَّلْزَلَةِ",
    "العَادِيَاتِ",
    "القَارِعَةِ",
    "التَّكَاثُرِ",
    "العَصْرِ",
    "الهُمَزَةِ",
    "الفِيلِ",
    "قُرَيْشٍ",
    "المَاعُونِ",
    "الكَوْثَرِ",
    "الكَافِرُونَ",
    "النَّصْرِ",
    "المَسَدِ",
    "الإِخْلَاصِ",
    "الفَلَقِ",
    "النَّاسِ",
]

# Inclusive meaning-complete ranges used to prefer clean waqf points.
MEANING_RANGES: dict[int, list[tuple[int, int]]] = {
    1: [(1, 7)],
    2: [(1, 5), (6, 20), (21, 29), (30, 39), (255, 257), (284, 286)],
    18: [(1, 8), (9, 16), (17, 22), (23, 26), (27, 31), (32, 44), (45, 49),
         (50, 59), (60, 70), (71, 82), (83, 98), (99, 110)],
    19: [(1, 15), (16, 40), (41, 50), (51, 65), (66, 98)],
    32: [(1, 11), (12, 22), (23, 30)],
    36: [(1, 12), (13, 32), (33, 50), (51, 67), (68, 83)],
    55: [(1, 13), (14, 28), (29, 45), (46, 78)],
    56: [(1, 26), (27, 56), (57, 96)],
    67: [(1, 5), (6, 14), (15, 23), (24, 30)],
    78: [(1, 16), (17, 30), (31, 40)],
    87: [(1, 8), (9, 19)],
    89: [(1, 14), (15, 30)],
    91: [(1, 10), (11, 15)],
    92: [(1, 13), (14, 21)],
    93: [(1, 11)],
    94: [(1, 8)],
    95: [(1, 8)],
    96: [(1, 8), (9, 19)],
    97: [(1, 5)],
    99: [(1, 8)],
    103: [(1, 3)],
    112: [(1, 4)],
    113: [(1, 5)],
    114: [(1, 6)],
}

EASTERN_DIGITS = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")


@dataclass
class ClipPlan:
    date: str
    slot: str
    friday: bool
    reciter_key: str
    reciter_name: str
    read_id: int
    surah: int
    surah_name: str
    start_ayah: int
    end_ayah: int
    full_surah: bool
    start_ms: int
    end_ms: int
    duration_s: float
    audio_url: str
    waqf_gap_ms: int
    hold_s: float


def log(msg: str) -> None:
    print(msg, flush=True)


def ar_num(value: int) -> str:
    return str(value).translate(EASTERN_DIGITS)


def surah_title(surah: int) -> str:
    return f"سُورَةُ {SURAH_NAMES[surah - 1]}"


def verse_range_label(start_ayah: int, end_ayah: int, full_surah: bool) -> str:
    if full_surah:
        return "سورة كاملة"
    if start_ayah == end_ayah:
        return f"الآية {ar_num(start_ayah)}"
    return f"الآيات {ar_num(start_ayah)} – {ar_num(end_ayah)}"


def reciter_label(name: str) -> str:
    return f"القارئ {name}"


def caption_for(plan: ClipPlan) -> str:
    return "\n".join(
        [
            plan.surah_name,
            verse_range_label(plan.start_ayah, plan.end_ayah, plan.full_surah),
            reciter_label(plan.reciter_name),
        ]
    )


def riyadh_today() -> date:
    return datetime.now(RIYADH).date()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Daily Quran Telegram video bot")
    parser.add_argument("--dry-run", action="store_true", help="Render without posting")
    parser.add_argument("--friday", action="store_true", help="Force Friday long-clip mode")
    parser.add_argument("--output", type=Path, help="Output MP4 path")
    parser.add_argument("--date", dest="plan_date", help="Plan date YYYY-MM-DD (Asia/Riyadh)")
    parser.add_argument("--reciter", choices=sorted(RECITERS), help="Override reciter key")
    parser.add_argument("--slot", choices=SLOTS, help="Posting slot: morning or night")
    parser.add_argument(
        "--schedule",
        help="GitHub cron that triggered this run, for example '0 5 * * *'",
    )
    parser.add_argument("--plan-only", action="store_true", help="Print the clip plan and exit")
    return parser.parse_args()


def http_get(url: str, dest: Path | None = None, retries: int = 4) -> bytes:
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as response:
                data = response.read()
            if dest is not None:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
            return data
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = exc
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"Failed to download {url}: {last_error}")


def http_json(url: str) -> Any:
    return json.loads(http_get(url).decode("utf-8"))


def run_cmd(args: list[str]) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(args, check=False, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"Command failed ({result.returncode}): {' '.join(args)}\n{result.stderr[-4000:]}"
        )
    return result


def ffprobe_duration_ms(path: Path) -> int:
    result = run_cmd(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "csv=p=0",
            str(path),
        ]
    )
    return int(round(float(result.stdout.strip()) * 1000))


def ffprobe_video_info(path: Path) -> dict[str, Any]:
    result = run_cmd(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,codec_name,width,height,pix_fmt,color_range,duration:format=duration,size",
            "-of",
            "json",
            str(path),
        ]
    )
    return json.loads(result.stdout)


def normalize_slot(value: str | None) -> str | None:
    if value is None:
        return None
    slot = value.strip().lower()
    if not slot:
        return None
    if slot not in SLOTS:
        raise RuntimeError(f"Unknown slot {value!r}; expected morning or night")
    return slot


def slot_from_schedule(schedule: str | None) -> str | None:
    if schedule is None:
        return None
    cron = " ".join(schedule.split())
    if not cron:
        return None
    slot = SCHEDULE_TO_SLOT.get(cron)
    if slot is None:
        raise RuntimeError(f"Unknown schedule {schedule!r}")
    return slot


def resolve_slot(
    explicit: str | None = None,
    schedule: str | None = None,
    env: dict[str, str] | None = None,
) -> str:
    """Choose morning or night without using the wall clock.

    GitHub Actions can start a scheduled job late, so the slot comes from
    an explicit choice or from the cron that triggered the run.
    """
    source = env if env is not None else os.environ
    slot = normalize_slot(explicit) or normalize_slot(source.get("QURAN_SLOT"))
    if slot:
        return slot
    scheduled = slot_from_schedule(schedule) or slot_from_schedule(source.get("GITHUB_SCHEDULE"))
    if scheduled:
        return scheduled
    raise RuntimeError(
        "Slot is required. Pass --slot morning|night, set QURAN_SLOT, "
        "or provide the GitHub schedule cron."
    )


def night_reciter_for_date(plan_date: date) -> str:
    return NIGHT_ROTATION[plan_date.toordinal() % len(NIGHT_ROTATION)]


def reciter_for_slot(plan_date: date, slot: str, override: str | None) -> str:
    if override:
        return override
    if slot == "morning":
        return MORNING_RECITER
    if slot == "night":
        return night_reciter_for_date(plan_date)
    raise RuntimeError(f"Unknown slot {slot!r}")


def is_friday(plan_date: date, force: bool) -> bool:
    return force or plan_date.weekday() == 4


def friday_index(plan_date: date) -> int:
    return (plan_date - FRIDAY_EPOCH).days // 7


def friday_surah(plan_date: date) -> int:
    idx = friday_index(plan_date)
    if idx % 4 == 3:
        return FRIDAY_SPECIAL_SURAHS[(idx // 4) % len(FRIDAY_SPECIAL_SURAHS)]
    return 18


def hold_seconds(plan_date: date) -> float:
    return 9.0 + (plan_date.toordinal() % 3)


def audio_url(reciter_key: str, surah: int) -> str:
    info = RECITERS[reciter_key]
    rev = info.get("rev", "r1")
    return f"https://cdn.mp3quran.net/audio/{info['folder']}/{rev}/{surah:03d}.mp3"


def timing_url(reciter_key: str, surah: int) -> str:
    read_id = RECITERS[reciter_key]["read"]
    return f"https://www.mp3quran.net/api/v3/ayat_timing?surah={surah}&read={read_id}"


def load_timings(reciter_key: str, surah: int) -> tuple[tuple[int, int] | None, dict[int, tuple[int, int]]]:
    cache_path = CACHE_DIR / "timings" / f"{reciter_key}_{surah:03d}.json"
    if cache_path.exists():
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
    else:
        raw = http_json(timing_url(reciter_key, surah))
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    if not isinstance(raw, list) or not raw:
        raise RuntimeError(f"No ayah timings for {reciter_key} surah {surah}")

    intro: tuple[int, int] | None = None
    ayahs: dict[int, tuple[int, int]] = {}
    for row in raw:
        ayah = int(row["ayah"])
        start = int(row["start_time"])
        end = int(row["end_time"])
        if ayah == 0:
            intro = (start, end)
        elif ayah > 0:
            ayahs[ayah] = (start, end)
    if not ayahs:
        raise RuntimeError(f"Timing payload missing ayahs for {reciter_key} surah {surah}")
    return intro, ayahs


def download_audio(reciter_key: str, surah: int) -> Path:
    dest = CACHE_DIR / "audio" / reciter_key / f"{surah:03d}.mp3"
    if dest.exists() and dest.stat().st_size > 1000:
        return dest
    log(f"Downloading audio {audio_url(reciter_key, surah)}")
    http_get(audio_url(reciter_key, surah), dest)
    return dest


def clip_start_ms(intro: tuple[int, int] | None, ayahs: dict[int, tuple[int, int]], start_ayah: int) -> int:
    if start_ayah == 1:
        # Include basmala / ayah 0 intro when the clip opens a surah.
        if intro is not None:
            return max(0, intro[0])
        first_start = ayahs[1][0]
        return 0 if first_start > 0 else first_start
    start = ayahs[start_ayah][0]
    prev = ayahs.get(start_ayah - 1)
    if prev is not None:
        gap = start - prev[1]
        if gap > 80:
            start = max(prev[1] + 20, start - min(120, gap // 3))
    return max(0, start)


def clip_end_ms(
    ayahs: dict[int, tuple[int, int]],
    end_ayah: int,
    audio_duration_ms: int | None,
) -> tuple[int, int]:
    end = ayahs[end_ayah][1]
    next_ayah = ayahs.get(end_ayah + 1)
    if next_ayah is not None:
        next_start = next_ayah[0]
        gap = max(0, next_start - end)
        # Keep a natural pause, clamped safely before the next ayah begins.
        trail = min(TRAIL_MS, max(0, next_start - 30 - end))
        return end + trail, gap
    trail = TRAIL_MS
    if audio_duration_ms is not None:
        trail = min(TRAIL_MS, max(0, audio_duration_ms - end))
    return end + trail, trail


def meaning_starts(surah: int) -> set[int]:
    starts = {1}
    for start, _end in MEANING_RANGES.get(surah, []):
        starts.add(start)
    return starts


def meaning_ends(surah: int, last_ayah: int) -> set[int]:
    ends = {last_ayah}
    for _start, end in MEANING_RANGES.get(surah, []):
        ends.add(end)
    return ends


def pause_gap_ms(ayahs: dict[int, tuple[int, int]], ayah: int) -> int:
    nxt = ayahs.get(ayah + 1)
    if nxt is None:
        return 800
    return max(0, nxt[0] - ayahs[ayah][1])


def candidate_end_ayahs(surah: int, ayahs: dict[int, tuple[int, int]]) -> list[int]:
    last = max(ayahs)
    ends = meaning_ends(surah, last)
    for ayah in ayahs:
        if pause_gap_ms(ayahs, ayah) >= 220:
            ends.add(ayah)
    return sorted(a for a in ends if a in ayahs)


def score_clip(
    surah: int,
    start_ayah: int,
    end_ayah: int,
    duration_s: float,
    target_lo: float,
    target_hi: float,
    ayahs: dict[int, tuple[int, int]],
) -> float:
    last = max(ayahs)
    full = start_ayah == 1 and end_ayah == last
    score = 0.0
    if full:
        score += 240
    elif end_ayah == last:
        score += 90
    if (start_ayah, end_ayah) in MEANING_RANGES.get(surah, []):
        score += 110
    if start_ayah == 1:
        score += 70
    if start_ayah in meaning_starts(surah):
        score += 20
    gap = pause_gap_ms(ayahs, end_ayah)
    if gap >= 400:
        score += 40
    elif gap >= 220:
        score += 22
    elif gap >= 120:
        score += 8
    mid = (target_lo + target_hi) / 2
    score -= abs(duration_s - mid) * 0.35
    return score


def estimate_duration_s(
    intro: tuple[int, int] | None,
    ayahs: dict[int, tuple[int, int]],
    start_ayah: int,
    end_ayah: int,
) -> tuple[int, int, float, int]:
    start_ms = clip_start_ms(intro, ayahs, start_ayah)
    end_ms, gap = clip_end_ms(ayahs, end_ayah, None)
    duration_s = max(0.0, (end_ms - start_ms) / 1000)
    return start_ms, end_ms, duration_s, gap


def find_clips_in_surah(
    surah: int,
    intro: tuple[int, int] | None,
    ayahs: dict[int, tuple[int, int]],
    target_lo: float,
    target_hi: float,
    prefer_starts: set[int] | None = None,
) -> list[dict[str, Any]]:
    last = max(ayahs)
    starts = prefer_starts or meaning_starts(surah)
    starts = {s for s in starts if s in ayahs}
    ends = candidate_end_ayahs(surah, ayahs)
    found: list[dict[str, Any]] = []
    for start_ayah in sorted(starts):
        for end_ayah in ends:
            if end_ayah < start_ayah:
                continue
            start_ms, end_ms, duration_s, gap = estimate_duration_s(
                intro, ayahs, start_ayah, end_ayah
            )
            if target_lo <= duration_s <= target_hi:
                found.append(
                    {
                        "surah": surah,
                        "start_ayah": start_ayah,
                        "end_ayah": end_ayah,
                        "full_surah": start_ayah == 1 and end_ayah == last,
                        "start_ms": start_ms,
                        "end_ms": end_ms,
                        "duration_s": duration_s,
                        "gap_ms": gap,
                        "score": score_clip(
                            surah,
                            start_ayah,
                            end_ayah,
                            duration_s,
                            target_lo,
                            target_hi,
                            ayahs,
                        ),
                    }
                )
    found.sort(key=lambda item: item["score"], reverse=True)
    return found


def daily_surah_order(plan_date: date, slot: str = "morning") -> list[int]:
    # Rotate through the mushaf, visiting shorter surahs first so complete
    # recitations that already fit 30–60s are considered early.
    short = list(range(87, 115)) + [1, 78, 67, 55, 56, 36]
    rest = [n for n in range(1, 115) if n not in short]
    ordered = short + rest
    shift = plan_date.toordinal() % len(ordered)
    if slot == "night":
        shift = (shift + len(ordered) // 2) % len(ordered)
    return ordered[shift:] + ordered[:shift]


def clip_identity(clip: dict[str, Any]) -> tuple[int, int, int]:
    return int(clip["surah"]), int(clip["start_ayah"]), int(clip["end_ayah"])


def passages_overlap(left: dict[str, Any], right: dict[str, Any]) -> bool:
    if int(left["surah"]) != int(right["surah"]):
        return False
    return not (
        int(left["end_ayah"]) < int(right["start_ayah"])
        or int(right["end_ayah"]) < int(left["start_ayah"])
    )


def choose_daily_clip(
    plan_date: date,
    reciter_key: str,
    slot: str = "morning",
    exclude_clip: dict[str, Any] | None = None,
) -> dict[str, Any]:
    target_lo, target_hi = 30.0, 60.0
    best: dict[str, Any] | None = None
    examined = 0
    exclude_surah = int(exclude_clip["surah"]) if exclude_clip else None
    for surah in daily_surah_order(plan_date, slot):
        if exclude_surah is not None and surah == exclude_surah:
            continue
        try:
            intro, ayahs = load_timings(reciter_key, surah)
        except Exception as exc:
            log(f"Skipping surah {surah}: {exc}")
            continue
        clips = find_clips_in_surah(surah, intro, ayahs, target_lo, target_hi)
        if exclude_clip is not None:
            clips = [clip for clip in clips if not passages_overlap(clip, exclude_clip)]
        examined += 1
        if clips:
            candidate = clips[0]
            if best is None or candidate["score"] > best["score"]:
                best = candidate
            if candidate["full_surah"] or candidate["score"] >= 200:
                return candidate
        if examined >= 18 and best is not None:
            return best
    if best is not None:
        return best

    # Relax the window rather than fail the daily post.
    for surah in daily_surah_order(plan_date, slot)[:30]:
        if exclude_surah is not None and surah == exclude_surah:
            continue
        intro, ayahs = load_timings(reciter_key, surah)
        clips = find_clips_in_surah(surah, intro, ayahs, 25.0, 70.0)
        if exclude_clip is not None:
            clips = [clip for clip in clips if not passages_overlap(clip, exclude_clip)]
        if clips:
            return clips[0]
    raise RuntimeError("Unable to find a daily clip in the 30–60s window")


def choose_friday_clip(plan_date: date, reciter_key: str) -> dict[str, Any]:
    surah = friday_surah(plan_date)
    intro, ayahs = load_timings(reciter_key, surah)
    last = max(ayahs)
    _s, _e, full_dur, _g = estimate_duration_s(intro, ayahs, 1, last)

    # Complete Friday surahs that already sit near five minutes are the cleanest waqf.
    if 180.0 <= full_dur <= 360.0:
        start_ms, end_ms, duration_s, gap = estimate_duration_s(intro, ayahs, 1, last)
        return {
            "surah": surah,
            "start_ayah": 1,
            "end_ayah": last,
            "full_surah": True,
            "start_ms": start_ms,
            "end_ms": end_ms,
            "duration_s": duration_s,
            "gap_ms": gap,
            "score": 300,
        }

    windows = find_clips_in_surah(surah, intro, ayahs, 270.0, 330.0)
    if not windows:
        windows = find_clips_in_surah(surah, intro, ayahs, 240.0, 360.0)
    if not windows:
        # Fall back to Al-Kahf if a special surah cannot fill the Friday window.
        if surah != 18:
            intro, ayahs = load_timings(reciter_key, 18)
            windows = find_clips_in_surah(18, intro, ayahs, 270.0, 330.0)
            surah = 18
        if not windows:
            raise RuntimeError("Unable to find a Friday clip near five minutes")

    windows.sort(key=lambda item: (item["start_ayah"], item["end_ayah"]))
    pick = windows[friday_index(plan_date) % len(windows)]
    pick["surah"] = surah
    return pick


def morning_reference_clip(plan_date: date, friday: bool) -> dict[str, Any]:
    if friday:
        return choose_friday_clip(plan_date, MORNING_RECITER)
    return choose_daily_clip(plan_date, MORNING_RECITER, slot="morning")


def build_plan(
    plan_date: date,
    reciter_key: str,
    friday: bool,
    slot: str = "morning",
) -> ClipPlan:
    if slot == "night":
        morning_friday = is_friday(plan_date, False)
        exclude_clip = morning_reference_clip(plan_date, morning_friday)
        clip = choose_daily_clip(
            plan_date,
            reciter_key,
            slot="night",
            exclude_clip=exclude_clip,
        )
        friday = False
    elif friday:
        clip = choose_friday_clip(plan_date, reciter_key)
    else:
        clip = choose_daily_clip(plan_date, reciter_key, slot="morning")
    reciter = RECITERS[reciter_key]
    surah = int(clip["surah"])
    return ClipPlan(
        date=plan_date.isoformat(),
        slot=slot,
        friday=friday,
        reciter_key=reciter_key,
        reciter_name=reciter["name"],
        read_id=int(reciter["read"]),
        surah=surah,
        surah_name=surah_title(surah),
        start_ayah=int(clip["start_ayah"]),
        end_ayah=int(clip["end_ayah"]),
        full_surah=bool(clip["full_surah"]),
        start_ms=int(clip["start_ms"]),
        end_ms=int(clip["end_ms"]),
        duration_s=round(float(clip["duration_s"]), 3),
        audio_url=audio_url(reciter_key, surah),
        waqf_gap_ms=int(clip["gap_ms"]),
        hold_s=hold_seconds(plan_date),
    )


def center_crop(img: Image.Image, width: int, height: int) -> Image.Image:
    img = img.convert("RGB")
    src_w, src_h = img.size
    scale = max(width / src_w, height / src_h)
    new_w, new_h = int(round(src_w * scale)), int(round(src_h * scale))
    img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    left = (new_w - width) // 2
    top = (new_h - height) // 2
    return img.crop((left, top, left + width, top + height))


def ensure_backgrounds() -> list[Path]:
    BACKGROUNDS_DIR.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for name, url in BACKGROUND_SOURCES:
        path = BACKGROUNDS_DIR / name
        if not path.exists():
            log(f"Downloading background {name}")
            raw = http_get(url + "?auto=format&fit=crop&w=1600&q=85")
            from io import BytesIO

            cropped = center_crop(Image.open(BytesIO(raw)), VIDEO_W, VIDEO_H)
            cropped.save(path, "JPEG", quality=88, optimize=True)
        paths.append(path)
    return paths


def require_raqm() -> None:
    if not features.check("raqm"):
        raise RuntimeError(
            "Pillow was built without raqm/HarfBuzz; Arabic RTL shaping would be incorrect"
        )
    if not FONT_PATH.exists():
        raise RuntimeError(f"Missing font: {FONT_PATH}")


def draw_rtl(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int, int],
    anchor: str = "mm",
) -> None:
    # Pass logical Arabic order and let raqm/HarfBuzz shape RTL. Never reverse.
    draw.text(
        xy,
        text,
        font=font,
        fill=fill,
        anchor=anchor,
        direction="rtl",
        language="ar",
    )


def render_overlay(plan: ClipPlan, dest: Path) -> Path:
    require_raqm()
    overlay = Image.new("RGBA", (VIDEO_W, VIDEO_H), (0, 0, 0, 0))

    # Subtle dark atmospheric gradient and vignette for white typography.
    gradient = Image.new("RGBA", (VIDEO_W, VIDEO_H), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(gradient)
    for y in range(VIDEO_H):
        edge = min(y, VIDEO_H - 1 - y) / (VIDEO_H / 2)
        alpha = int(70 + 90 * (1 - edge) ** 1.35)
        gdraw.line([(0, y), (VIDEO_W, y)], fill=(6, 10, 16, alpha))
    overlay = Image.alpha_composite(overlay, gradient)

    vignette = Image.new("L", (VIDEO_W, VIDEO_H), 0)
    vdraw = ImageDraw.Draw(vignette)
    vdraw.ellipse((-80, -40, VIDEO_W + 80, VIDEO_H + 40), fill=255)
    vignette = vignette.filter(ImageFilter.GaussianBlur(90))
    shade = Image.new("RGBA", (VIDEO_W, VIDEO_H), (0, 0, 0, 150))
    inv = Image.eval(vignette, lambda p: 255 - p)
    shade.putalpha(inv)
    overlay = Image.alpha_composite(overlay, shade)

    draw = ImageDraw.Draw(overlay)
    title_font = ImageFont.truetype(str(FONT_PATH), 74)
    range_font = ImageFont.truetype(str(FONT_PATH), 40)
    reciter_font = ImageFont.truetype(str(FONT_PATH), 36)

    title = plan.surah_name
    rng = verse_range_label(plan.start_ayah, plan.end_ayah, plan.full_surah)
    reciter = reciter_label(plan.reciter_name)
    cx = VIDEO_W / 2

    def text_with_shadow(y: float, text: str, font: ImageFont.FreeTypeFont, fill: tuple[int, int, int, int]) -> None:
        draw_rtl(draw, (cx + 2, y + 3), text, font, (0, 0, 0, 140))
        draw_rtl(draw, (cx, y), text, font, fill)

    text_with_shadow(VIDEO_H * 0.46, title, title_font, (255, 255, 255, 240))
    text_with_shadow(VIDEO_H * 0.535, rng, range_font, (255, 255, 255, 200))
    text_with_shadow(VIDEO_H * 0.90, reciter, reciter_font, (255, 255, 255, 190))

    dest.parent.mkdir(parents=True, exist_ok=True)
    overlay.save(dest)
    return dest


def audio_mean_volume_db(path: Path) -> float:
    result = subprocess.run(
        ["ffmpeg", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
        check=False,
        capture_output=True,
        text=True,
    )
    for line in result.stderr.splitlines():
        if "mean_volume:" in line:
            return float(line.split("mean_volume:")[1].split("dB")[0].strip())
    raise RuntimeError(f"Unable to measure volume for {path}")


def extract_audio_clip(src: Path, plan: ClipPlan, dest: Path) -> Path:
    duration_s = (plan.end_ms - plan.start_ms) / 1000
    fade_start = max(0.0, duration_s - FADE_OUT_S)
    dest.parent.mkdir(parents=True, exist_ok=True)
    raw_clip = dest.with_suffix(".raw.wav")
    # Seek first, then fade on a zero-based timeline. Applying afade in the
    # same command as an MP3 seek can inherit source timestamps and mute
    # the whole clip. Map audio only so embedded cover art is ignored.
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(src),
            "-map",
            "0:a:0",
            "-ss",
            f"{plan.start_ms / 1000:.3f}",
            "-t",
            f"{duration_s:.3f}",
            "-ac",
            "2",
            "-ar",
            "44100",
            str(raw_clip),
        ]
    )
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(raw_clip),
            "-af",
            f"afade=t=out:st={fade_start:.3f}:d={FADE_OUT_S:.3f}",
            str(dest),
        ]
    )
    raw_clip.unlink(missing_ok=True)
    volume = audio_mean_volume_db(dest)
    if volume < -50:
        raise RuntimeError(f"Extracted audio is too quiet ({volume:.1f} dB)")
    return dest


def render_video(plan: ClipPlan, audio_clip: Path, output: Path) -> Path:
    backgrounds = ensure_backgrounds()
    overlay_path = CACHE_DIR / "overlay.png"
    render_overlay(plan, overlay_path)

    duration_s = max(0.5, (plan.end_ms - plan.start_ms) / 1000)
    hold = plan.hold_s
    fade = CROSSFADE_S
    step = max(1.0, hold - fade)
    n_needed = 1
    while (n_needed * hold - (n_needed - 1) * fade) < duration_s + 0.05:
        n_needed += 1

    start_idx = date.fromisoformat(plan.date).toordinal() % len(backgrounds)
    if plan.slot == "night":
        start_idx = (start_idx + 7) % len(backgrounds)
    chosen = [backgrounds[(start_idx + i) % len(backgrounds)] for i in range(n_needed)]

    output.parent.mkdir(parents=True, exist_ok=True)
    cmd: list[str] = ["ffmpeg", "-y"]
    for path in chosen:
        cmd += ["-loop", "1", "-t", f"{hold:.3f}", "-i", str(path)]
    cmd += ["-loop", "1", "-t", f"{duration_s:.3f}", "-i", str(overlay_path)]
    cmd += ["-i", str(audio_clip)]

    filters: list[str] = []
    for i in range(n_needed):
        # JPEG backgrounds decode as full-range yuvj420p. Convert to TV-range
        # yuv420p so players and ffprobe do not keep the JPEG pixel format.
        filters.append(
            f"[{i}:v]scale={VIDEO_W}:{VIDEO_H}:force_original_aspect_ratio=increase:out_range=tv,"
            f"crop={VIDEO_W}:{VIDEO_H},setsar=1,fps={FPS},format=yuv420p[v{i}]"
        )

    if n_needed == 1:
        last = "v0"
    else:
        prev = "v0"
        for i in range(1, n_needed):
            offset = i * step
            out = f"x{i}"
            filters.append(
                f"[{prev}][v{i}]xfade=transition=fade:duration={fade:.3f}:offset={offset:.3f}[{out}]"
            )
            prev = out
        last = prev

    overlay_index = n_needed
    audio_index = n_needed + 1
    filters.append(f"[{overlay_index}:v]format=rgba[ov]")
    filters.append(
        f"[{last}][ov]overlay=0:0:format=yuv420,scale=out_range=tv,format=yuv420p[vout]"
    )

    cmd += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[vout]",
        "-map",
        f"{audio_index}:a",
        "-t",
        f"{duration_s:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-color_range",
        "tv",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        "-shortest",
        str(output),
    ]
    log("Rendering video with ffmpeg...")
    run_cmd(cmd)
    return output


def refine_plan_with_audio(plan: ClipPlan, audio_path: Path) -> ClipPlan:
    duration_ms = ffprobe_duration_ms(audio_path)
    intro, ayahs = load_timings(plan.reciter_key, plan.surah)
    start_ms = clip_start_ms(intro, ayahs, plan.start_ayah)
    end_ms, gap = clip_end_ms(ayahs, plan.end_ayah, duration_ms)
    end_ms = min(end_ms, duration_ms)
    if end_ms <= start_ms:
        raise RuntimeError("Computed clip bounds are invalid")
    plan.start_ms = start_ms
    plan.end_ms = end_ms
    plan.duration_s = round((end_ms - start_ms) / 1000, 3)
    plan.waqf_gap_ms = gap
    return plan


def validate_output(path: Path, plan: ClipPlan) -> None:
    if not path.exists():
        raise RuntimeError(f"Output video was not created: {path}")
    size = path.stat().st_size
    if size > TELEGRAM_MAX_BYTES:
        raise RuntimeError(f"Video is {size} bytes, above Telegram's 50 MB limit")
    info = ffprobe_video_info(path)
    duration = float(info["format"]["duration"])
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    audio = next(s for s in info["streams"] if s["codec_type"] == "audio")
    if video["codec_name"] != "h264":
        raise RuntimeError(f"Unexpected video codec: {video['codec_name']}")
    pix_fmt = video.get("pix_fmt")
    if pix_fmt != "yuv420p":
        raise RuntimeError(f"Unexpected pixel format: {pix_fmt}")
    color_range = video.get("color_range")
    if color_range in {"pc", "jpeg", "full"}:
        raise RuntimeError(f"Unexpected color range: {color_range}")
    if int(video["width"]) != VIDEO_W or int(video["height"]) != VIDEO_H:
        raise RuntimeError(f"Unexpected frame size: {video['width']}x{video['height']}")
    if audio["codec_name"] != "aac":
        raise RuntimeError(f"Unexpected audio codec: {audio['codec_name']}")
    lo, hi = (270.0, 330.0) if plan.friday else (30.0, 60.0)
    # Friday complete surahs may sit slightly outside 270–330 when the whole
    # recitation is the cleanest waqf (for example Al-Mulk or An-Naba).
    if plan.friday and plan.full_surah:
        lo, hi = 180.0, 360.0
    if not (lo - 0.75 <= duration <= hi + 0.75):
        raise RuntimeError(
            f"Duration {duration:.2f}s is outside the expected window {lo:.0f}–{hi:.0f}s"
        )
    volume = audio_mean_volume_db(path)
    if volume < -50:
        raise RuntimeError(f"Rendered video audio is too quiet ({volume:.1f} dB)")
    log(
        f"Validated MP4: {duration:.2f}s, {size / (1024 * 1024):.2f} MB, "
        f"{video['width']}x{video['height']} {video['codec_name']}/{audio['codec_name']} "
        f"{video.get('pix_fmt')}/{video.get('color_range') or 'tv'}, "
        f"mean volume {volume:.1f} dB"
    )


def send_telegram_video(path: Path, caption: str) -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHANNEL_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHANNEL_ID must be set")

    boundary = "----QuranTelegramBotBoundary"
    url = f"https://api.telegram.org/bot{token}/sendVideo"
    fields = {
        "chat_id": chat_id,
        "caption": caption,
        "supports_streaming": "true",
        "width": str(VIDEO_W),
        "height": str(VIDEO_H),
    }
    body = bytearray()
    for key, value in fields.items():
        body.extend(f"--{boundary}\r\n".encode())
        body.extend(f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode())
        body.extend(value.encode("utf-8"))
        body.extend(b"\r\n")
    body.extend(f"--{boundary}\r\n".encode())
    body.extend(
        b'Content-Disposition: form-data; name="video"; filename="daily-quran.mp4"\r\n'
    )
    body.extend(b"Content-Type: video/mp4\r\n\r\n")
    body.extend(path.read_bytes())
    body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode())

    req = urllib.request.Request(
        url,
        data=bytes(body),
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Telegram sendVideo failed: {exc.code} {detail}") from exc
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram sendVideo failed: {payload}")
    log("Posted video to Telegram")


def main() -> int:
    args = parse_args()
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        raise RuntimeError("ffmpeg and ffprobe are required")

    plan_date = date.fromisoformat(args.plan_date) if args.plan_date else riyadh_today()
    slot = resolve_slot(explicit=args.slot, schedule=args.schedule)
    friday = slot == "morning" and is_friday(plan_date, args.friday)
    reciter_key = reciter_for_slot(plan_date, slot, args.reciter)
    log(
        f"Planning {plan_date.isoformat()} {slot} "
        f"({'Friday' if friday else 'daily'}) reciter={reciter_key}"
    )

    plan = build_plan(plan_date, reciter_key, friday, slot=slot)
    audio_path = download_audio(reciter_key, plan.surah)
    plan = refine_plan_with_audio(plan, audio_path)
    log(json.dumps(asdict(plan), ensure_ascii=False, indent=2))

    if args.plan_only:
        return 0

    output = args.output or (OUT_DIR / f"quran_{plan.date}_{plan.slot}_{plan.reciter_key}.mp4")
    audio_clip = CACHE_DIR / "clip.wav"
    extract_audio_clip(audio_path, plan, audio_clip)
    render_video(plan, audio_clip, output)
    validate_output(output, plan)

    if args.dry_run:
        log(f"Dry run complete: {output}")
        return 0

    send_telegram_video(output, caption_for(plan))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        log(f"ERROR: {exc}")
        sys.exit(1)
