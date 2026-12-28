"""Generate kid-friendly voiceover (edge-tts), word-synced ASS captions,
and stylized 3D cartoon AI images (Pollinations.ai) in the cloud runner.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import re
import time
import urllib.parse
from pathlib import Path
from typing import Any

import edge_tts
import requests
from PIL import Image, ImageDraw, ImageFont


def _format_ass_time(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    centis = int(round((seconds - int(seconds)) * 100))
    if centis >= 100:
        secs += 1
        centis -= 100
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def _build_ass_subtitles(
    word_timings: list[dict[str, Any]],
    out_ass: Path,
    fmt_cfg: dict[str, Any],
    preset: dict[str, Any],
    video_format: str,
) -> None:
    width = fmt_cfg["width"]
    height = fmt_cfg["height"]
    font_size = preset["font_size_short"] if video_format == "short" else preset["font_size_long"]
    margin_v = preset["margin_v_short"] if video_format == "short" else preset["margin_v_long"]
    max_words = preset.get("max_words_per_caption", 4)

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: KidsPop,{preset['font_name']},{font_size},{preset['primary_color']},{preset['secondary_color']},{preset['outline_color']},{preset['back_color']},-1,0,0,0,100,100,1,0,1,{preset['outline_width']},{preset['shadow_depth']},2,60,60,{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines: list[str] = []
    for i in range(0, len(word_timings), max_words):
        chunk = word_timings[i : i + max_words]
        if not chunk:
            continue
        start = chunk[0]["start"]
        end = chunk[-1]["end"]
        text = " ".join(item["text"] for item in chunk)
        # Subtle Ghost Editor-inspired pop-in animation
        lines.append(
            f"Dialogue: 0,{_format_ass_time(start)},{_format_ass_time(end)},KidsPop,,0,0,0,,{{\\fad(60,60)\\fscx108\\fscy108\\t(0,90,\\fscx100\\fscy100)}}{text}"
        )

    out_ass.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")


async def _synthesize_scene_tts(
    text: str,
    audio_path: Path,
    voice: str,
    rate: str,
    pitch: str,
) -> list[dict[str, Any]]:
    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch=pitch)
    words: list[dict[str, Any]] = []
    with audio_path.open("wb") as f:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / 10_000_000.0
                dur = chunk["duration"] / 10_000_000.0
                word = chunk["text"].strip()
                if word:
                    words.append({"text": word, "start": start, "end": start + dur})
    return words


def generate_voice_and_captions(
    scenes: list[dict[str, Any]],
    work_dir: Path,
    config: dict[str, Any],
    preset: dict[str, Any],
    video_format: str,
) -> tuple[list[Path], list[dict[str, Any]], Path]:
    """Generate per-scene TTS audio and a single unified word-timed ASS subtitle file."""
    voice_cfg = config["voice"]
    fmt_cfg = config["formats"][video_format]

    audio_paths: list[Path] = []
    all_words: list[dict[str, Any]] = []
    cumulative_offset = 0.0

    for idx, scene in enumerate(scenes):
        audio_path = work_dir / f"scene_{idx:02d}.mp3"
        narration = scene["narration"].strip()

        words: list[dict[str, Any]] = []
        last_err: Exception | None = None
        for voice in [voice_cfg["edge_tts_voice"], voice_cfg.get("backup_voice", "en-US-AriaNeural")]:
            for attempt in range(2):
                try:
                    words = asyncio.run(
                        _synthesize_scene_tts(
                            narration,
                            audio_path,
                            voice=voice,
                            rate=voice_cfg.get("rate", "+0%"),
                            pitch=voice_cfg.get("pitch", "+0Hz"),
                        )
                    )
                    if audio_path.exists() and audio_path.stat().st_size > 1000:
                        last_err = None
                        break
                except Exception as exc:
                    last_err = exc
                    time.sleep(2 + attempt * 2)
            if last_err is None:
                break

        if last_err is not None:
            raise RuntimeError(f"TTS failed for scene {idx}: {last_err}")

        # Estimate scene duration from ffprobe later; use word boundary end as fallback
        duration_sec = words[-1]["end"] + 0.25 if words else max(3.5, len(narration.split()) / 2.2)
        for w in words:
            all_words.append(
                {
                    "text": w["text"],
                    "start": w["start"] + cumulative_offset,
                    "end": w["end"] + cumulative_offset,
                }
            )
        scene["estimated_duration"] = duration_sec
        cumulative_offset += duration_sec
        audio_paths.append(audio_path)

    ass_path = work_dir / "captions.ass"
    _build_ass_subtitles(all_words, ass_path, fmt_cfg, preset, video_format)
    return audio_paths, all_words, ass_path


def _create_fallback_cartoon_card(out_path: Path, prompt: str, width: int, height: int, idx: int) -> None:
    """Create a bright, cheerful gradient fallback frame if the free image API rate-limits."""
    palettes = [
        ((255, 195, 113), (255, 95, 109)),
        ((86, 204, 242), (47, 128, 237)),
        ((168, 237, 234), (254, 214, 227)),
        ((132, 250, 176), (143, 211, 244)),
        ((251, 194, 235), (166, 193, 238)),
    ]
    c1, c2 = palettes[idx % len(palettes)]
    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        t = y / max(1, height - 1)
        r = int(c1[0] * (1 - t) + c2[0] * t)
        g = int(c1[1] * (1 - t) + c2[1] * t)
        b = int(c1[2] * (1 - t) + c2[2] * t)
        draw.line([(0, y), (width, y)], fill=(r, g, b))
    # Soft clouds/bubbles decoration
    rng = random.Random(idx + 42)
    for _ in range(12):
        cx = rng.randint(0, width)
        cy = rng.randint(0, height)
        rad = rng.randint(40, 160)
        draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=(255, 255, 255))
    img.save(out_path, quality=92)


def generate_3d_cartoon_images(
    scenes: list[dict[str, Any]],
    work_dir: Path,
    config: dict[str, Any],
    video_format: str,
) -> list[Path]:
    """Fetch stylized 3D motion-graphics cartoon images from Pollinations.ai (free)."""
    fmt_cfg = config["formats"][video_format]
    width = fmt_cfg["width"]
    height = fmt_cfg["height"]
    style_prefix = config["visual_style"]

    image_paths: list[Path] = []
    headers = {"User-Agent": "ArumbugalKidsBot/1.0"}

    for idx, scene in enumerate(scenes):
        out_path = work_dir / f"scene_{idx:02d}.jpg"
        raw_prompt = re.sub(r"\s+", " ", scene["image_prompt"]).strip()
        full_prompt = f"{raw_prompt}, {style_prefix}"
        encoded = urllib.parse.quote(full_prompt)
        seed = random.randint(1000, 999999)
        url = f"https://image.pollinations.ai/prompt/{encoded}?width={width}&height={height}&nologo=true&seed={seed}"

        ok = False
        for attempt in range(3):
            try:
                resp = requests.get(url, headers=headers, timeout=90)
                if resp.status_code == 200 and len(resp.content) > 10_000:
                    out_path.write_bytes(resp.content)
                    # Verify it's a valid image and resize cleanly to exact canvas dimensions
                    with Image.open(out_path) as im:
                        im = im.convert("RGB")
                        if im.size != (width, height):
                            im = im.resize((width, height), Image.Resampling.LANCZOS)
                        im.save(out_path, format="JPEG", quality=92)
                    ok = True
                    print(f"[Image {idx + 1}/{len(scenes)}] Generated via Pollinations.ai")
                    break
                print(f"[Image {idx + 1}] Attempt {attempt + 1} HTTP {resp.status_code}, retrying...")
            except Exception as exc:
                print(f"[Image {idx + 1}] Attempt {attempt + 1} failed: {exc}")
            time.sleep(3 + attempt * 3)

        if not ok:
            print(f"[Image {idx + 1}] Falling back to colorful cartoon backdrop.")
            _create_fallback_cartoon_card(out_path, raw_prompt, width, height, idx)

        image_paths.append(out_path)

    return image_paths


def generate_thumbnail(
    title: str,
    base_image: Path,
    out_path: Path,
    width: int = 1280,
    height: int = 720,
) -> Path:
    """Create a bright, high-contrast kids YouTube thumbnail using Pillow."""
    with Image.open(base_image) as im:
        im = im.convert("RGB")
        # Crop/resize to 16:9 thumbnail
        src_ratio = im.width / im.height
        dst_ratio = width / height
        if src_ratio > dst_ratio:
            new_w = int(im.height * dst_ratio)
            left = (im.width - new_w) // 2
            im = im.crop((left, 0, left + new_w, im.height))
        else:
            new_h = int(im.width / dst_ratio)
            top = (im.height - new_h) // 2
            im = im.crop((0, top, im.width, top + new_h))
        im = im.resize((width, height), Image.Resampling.LANCZOS)

    draw = ImageDraw.Draw(im)
    # Dark soft bottom gradient for readable title text
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for y in range(int(height * 0.45), height):
        alpha = int(170 * ((y - height * 0.45) / (height * 0.55)))
        od.line([(0, y), (width, y)], fill=(15, 20, 45, alpha))
    im = Image.alpha_composite(im.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(im)

    font_candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "DejaVuSans-Bold.ttf",
    ]
    font = None
    for path in font_candidates:
        if os.path.exists(path):
            font = ImageFont.truetype(path, 76)
            break
    if font is None:
        font = ImageFont.load_default()

    short_title = " ".join(title.split()[:6]).upper()
    bbox = draw.textbbox((0, 0), short_title, font=font)
    tw = bbox[2] - bbox[0]
    tx = max(40, (width - tw) // 2)
    ty = height - 150
    # Thick outline for cartoon punch
    draw.text((tx, ty), short_title, font=font, fill=(255, 230, 0), stroke_width=8, stroke_fill=(35, 20, 75))
    im.save(out_path, format="JPEG", quality=94)
    return out_path
