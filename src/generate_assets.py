"""Generate multi-character dialogue voiceover (edge-tts), word-synced ASS captions,
and Pixar-inspired 3D cartoon AI images with automatic free-provider failover:
1. Cloudflare Workers AI (@cf/black-forest-labs/flux-1-schnell)
2. Hugging Face Inference API (black-forest-labs/FLUX.1-schnell)
3. Pollinations.ai (with polite spacing to reduce HTTP 402 rate limits)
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
import textwrap
from PIL import Image, ImageDraw, ImageEnhance, ImageFont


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


def _load_character_voices() -> dict[str, dict[str, str]]:
    chars_path = Path(__file__).resolve().parent.parent / "config" / "characters.json"
    if not chars_path.exists():
        return {}
    try:
        data = json.loads(chars_path.read_text(encoding="utf-8"))
        return {
            c["name"].strip().lower(): {
                "voice": c.get("voice", "en-IN-NeerjaNeural"),
                "rate": c.get("rate", "+0%"),
                "pitch": c.get("pitch", "+0Hz"),
            }
            for c in data.get("characters", [])
            if c.get("name")
        }
    except Exception:
        return {}


EMOTION_TONE = {
    "excited": (8, 6),
    "happy": (4, 3),
    "curious": (0, 5),
    "surprised": (10, 8),
    "warm": (-3, 0),
    "gentle": (-6, -2),
    "sad": (-10, -5),
}


def _apply_offset(base: str, delta: int, unit: str) -> str:
    m = re.match(r"([+-]?\d+)", str(base).strip())
    val = (int(m.group(1)) if m else 0) + delta
    return f"{val:+d}{unit}"


def _build_consistent_char_prompt(scene: dict[str, Any]) -> str:
    chars_path = Path(__file__).resolve().parent.parent / "config" / "characters.json"
    if not chars_path.exists():
        return ""
    try:
        data = json.loads(chars_path.read_text(encoding="utf-8"))
        chars = data.get("characters", [])
    except Exception:
        return ""
    text_check = " ".join([
        str(scene.get("speaker", "")),
        str(scene.get("listener", "")),
        str(scene.get("image_prompt", "")),
    ]).lower()
    matched = [
        f"{c['name']}: {c['appearance']}"
        for c in chars
        if c.get("name", "").lower() in text_check
    ]
    if not matched and chars:
        c0 = chars[0]
        matched = [f"{c0['name']}: {c0['appearance']}"]
    return "Consistent recurring characters (MUST match across Shorts and Long-Form): " + " | ".join(matched) + ". "


def generate_voice_and_captions(
    scenes: list[dict[str, Any]],
    work_dir: Path,
    config: dict[str, Any],
    preset: dict[str, Any],
    video_format: str,
) -> tuple[list[Path], list[dict[str, Any]], Path]:
    """Generate per-scene dialogue TTS (multi-character voices) and word-timed ASS subtitles."""
    voice_cfg = config["voice"]
    fmt_cfg = config["formats"][video_format]
    char_voices = _load_character_voices()

    audio_paths: list[Path] = []
    all_words: list[dict[str, Any]] = []
    cumulative_offset = 0.0

    for idx, scene in enumerate(scenes):
        audio_path = work_dir / f"scene_{idx:02d}.mp3"
        narration = scene["narration"].strip()
        speaker = str(scene.get("speaker", "")).strip().lower()

        chosen = char_voices.get(speaker)
        primary_voice = chosen["voice"] if chosen else voice_cfg["edge_tts_voice"]
        emotion = str(scene.get("emotion", "happy")).strip().lower()
        rate_d, pitch_d = EMOTION_TONE.get(emotion, (0, 0))
        base_rate = chosen["rate"] if chosen else voice_cfg.get("rate", "+0%")
        base_pitch = chosen["pitch"] if chosen else voice_cfg.get("pitch", "+0Hz")
        rate = _apply_offset(base_rate, rate_d, "%")
        pitch = _apply_offset(base_pitch, pitch_d, "Hz")
        backup_voice = voice_cfg.get("backup_voice", "en-IN-NeerjaNeural")

        words: list[dict[str, Any]] = []
        last_err: Exception | None = None
        for voice in [primary_voice, backup_voice, "en-US-AriaNeural"]:
            for attempt in range(2):
                try:
                    words = asyncio.run(
                        _synthesize_scene_tts(narration, audio_path, voice=voice, rate=rate, pitch=pitch)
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


def _save_normalized_image(content: bytes, out_path: Path, width: int, height: int) -> bool:
    if len(content) < 8_000:
        return False
    out_path.write_bytes(content)
    with Image.open(out_path) as im:
        im = im.convert("RGB")
        if im.size != (width, height):
            im = im.resize((width, height), Image.Resampling.LANCZOS)
        im = ImageEnhance.Color(im).enhance(1.12)
        im = ImageEnhance.Contrast(im).enhance(1.06)
        im = ImageEnhance.Sharpness(im).enhance(1.15)
        im.save(out_path, format="JPEG", quality=95)
    return True


def _try_cloudflare_image(prompt: str, out_path: Path, width: int, height: int) -> bool:
    account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    api_token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    if not (account_id and api_token):
        return False
    model = os.environ.get("CLOUDFLARE_IMAGE_MODEL", "@cf/black-forest-labs/flux-1-schnell").strip()
    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}"
    try:
        resp = requests.post(
            url,
            headers={"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"},
            json={"prompt": prompt, "num_steps": 8, "width": 576 if height > width else 1024, "height": 1024 if height > width else 576},
            timeout=90,
        )
        if resp.status_code == 200:
            ctype = resp.headers.get("content-type", "")
            if "image" in ctype:
                return _save_normalized_image(resp.content, out_path, width, height)
            data = resp.json()
            import base64
            img_b64 = data.get("result", {}).get("image")
            if img_b64:
                return _save_normalized_image(base64.b64decode(img_b64), out_path, width, height)
    except Exception as exc:
        print(f"[Cloudflare Image] failed: {exc}")
    return False


def _try_hf_image(prompt: str, out_path: Path, width: int, height: int) -> bool:
    token = os.environ.get("HF_TOKEN", "").strip()
    if not token:
        return False
    model = os.environ.get("HF_IMAGE_MODEL", "black-forest-labs/FLUX.1-schnell").strip()
    url = f"https://api-inference.huggingface.co/models/{model}"
    try:
        resp = requests.post(
            url,
            headers={"Authorization": f"Bearer {token}"},
            json={"inputs": prompt},
            timeout=90,
        )
        if resp.status_code == 200 and "image" in resp.headers.get("content-type", ""):
            return _save_normalized_image(resp.content, out_path, width, height)
    except Exception as exc:
        print(f"[HuggingFace Image] failed: {exc}")
    return False


def _create_fallback_cartoon_card(out_path: Path, width: int, height: int, idx: int) -> None:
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
        draw.line(
            [(0, y), (width, y)],
            fill=(int(c1[0] * (1 - t) + c2[0] * t), int(c1[1] * (1 - t) + c2[1] * t), int(c1[2] * (1 - t) + c2[2] * t)),
        )
    rng = random.Random(idx + 42)
    for _ in range(10):
        cx, cy = rng.randint(0, width), rng.randint(0, height)
        rad = rng.randint(40, 150)
        draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=(255, 255, 255))
    img.save(out_path, quality=92)


def generate_3d_cartoon_images(
    scenes: list[dict[str, Any]],
    work_dir: Path,
    config: dict[str, Any],
    video_format: str,
) -> list[Path]:
    """Fetch stylized 3D Pixar cartoon images (Cloudflare -> HF -> Pollinations -> fallback)."""
    fmt_cfg = config["formats"][video_format]
    width, height = fmt_cfg["width"], fmt_cfg["height"]
    style_prefix = config["visual_style"]
    headers = {"User-Agent": "ArumbugalKidsBot/2.0"}
    image_paths: list[Path] = []

    for idx, scene in enumerate(scenes):
        out_path = work_dir / f"scene_{idx:02d}.jpg"
        raw_prompt = re.sub(r"\s+", " ", scene["image_prompt"]).strip()
        char_lock = _build_consistent_char_prompt(scene)

        full_prompt = f"{char_lock}{raw_prompt}, {style_prefix}"

        ok = False
        if _try_cloudflare_image(full_prompt, out_path, width, height):
            print(f"[Image {idx + 1}/{len(scenes)}] Generated via Cloudflare Workers AI (FLUX)")
            ok = True
        elif _try_hf_image(full_prompt, out_path, width, height):
            print(f"[Image {idx + 1}/{len(scenes)}] Generated via Hugging Face (FLUX)")
            ok = True
        else:
            if idx > 0:
                time.sleep(4)
            encoded = urllib.parse.quote(full_prompt)
            seed = random.randint(1000, 999999)
            url = f"https://image.pollinations.ai/prompt/{encoded}?width={width}&height={height}&nologo=true&seed={seed}"
            for attempt in range(3):
                try:
                    resp = requests.get(url, headers=headers, timeout=90)
                    if resp.status_code == 200 and _save_normalized_image(resp.content, out_path, width, height):
                        print(f"[Image {idx + 1}/{len(scenes)}] Generated via Pollinations.ai")
                        ok = True
                        break
                    print(f"[Image {idx + 1}] Attempt {attempt + 1} HTTP {resp.status_code}, retrying...")
                except Exception as exc:
                    print(f"[Image {idx + 1}] Attempt {attempt + 1} failed: {exc}")
                time.sleep(5 + attempt * 4)

        if not ok:
            print(f"[Image {idx + 1}] Falling back to colorful cartoon backdrop.")
            _create_fallback_cartoon_card(out_path, width, height, idx)
        image_paths.append(out_path)

    return image_paths


def generate_thumbnail(
    title: str,
    base_image: Path,
    out_path: Path,
    width: int = 1280,
    height: int = 720,
) -> Path:
    with Image.open(base_image) as im:
        im = im.convert("RGB")
        src_ratio, dst_ratio = im.width / im.height, width / height
        if src_ratio > dst_ratio:
            new_w = int(im.height * dst_ratio)
            left = (im.width - new_w) // 2
            im = im.crop((left, 0, left + new_w, im.height))
        else:
            new_h = int(im.width / dst_ratio)
            # Bias crop upward so character faces/heads stay centered in frame
            top = max(0, int((im.height - new_h) * 0.25))
            im = im.crop((0, top, im.width, top + new_h))
        im = im.resize((width, height), Image.Resampling.LANCZOS)

    # Extra punch for YouTube feed click-through
    im = ImageEnhance.Color(im).enhance(1.18)
    im = ImageEnhance.Contrast(im).enhance(1.10)
    im = ImageEnhance.Sharpness(im).enhance(1.20)

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for y in range(int(height * 0.42), height):
        alpha = int(190 * ((y - height * 0.42) / (height * 0.58)))
        od.line([(0, y), (width, y)], fill=(18, 12, 52, alpha))
    im = Image.alpha_composite(im.convert("RGBA"), overlay).convert("RGB")
    draw = ImageDraw.Draw(im)

    font_big = None
    font_badge = None
    for fpath in ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "DejaVuSans-Bold.ttf"]:
        if os.path.exists(fpath):
            font_big = ImageFont.truetype(fpath, 72)
            font_badge = ImageFont.truetype(fpath, 34)
            break
    if font_big is None:
        font_big = ImageFont.load_default()
        font_badge = font_big

    # Top-left bright channel pill badge
    draw.rounded_rectangle((36, 30, 310, 92), radius=30, fill=(255, 222, 0), outline=(40, 20, 90), width=5)
    draw.text((62, 42), "ARUMBUGAL", font=font_badge, fill=(40, 20, 90))

    # Clean 2-line max wrapped title (never clips off screen)
    clean_title = title.split("|")[0].strip().upper()
    wrapped = textwrap.wrap(clean_title, width=22)[:2]
    y_cursor = height - (len(wrapped) * 86) - 36
    for line in wrapped:
        bbox = draw.textbbox((0, 0), line, font=font_big)
        tx = max(36, (width - (bbox[2] - bbox[0])) // 2)
        draw.text((tx + 5, y_cursor + 6), line, font=font_big, fill=(15, 8, 35))
        draw.text((tx, y_cursor), line, font=font_big, fill=(255, 232, 0), stroke_width=8, stroke_fill=(38, 18, 82))
        y_cursor += 86

    im.save(out_path, format="JPEG", quality=95)
    return out_path