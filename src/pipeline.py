"""Main end-to-end cloud pipeline for Arumbugal Kids YouTube Channel.

Zero local CPU, zero local storage: runs inside GitHub Actions ephemeral runners,
uploads directly to YouTube, logs status to Telegram mobile, and saves tiny history.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from generate_assets import (  # noqa: E402
    generate_3d_cartoon_images,
    generate_thumbnail,
    generate_voice_and_captions,
)
from generate_content import generate_episode_script  # noqa: E402
from notify_telegram import send_telegram  # noqa: E402
from render_video import render_video  # noqa: E402
from upload_youtube import upload_to_youtube  # noqa: E402


def _resolve_format(requested: str, config: dict) -> str:
    if requested in {"short", "long"}:
        return requested
    weekday = dt.datetime.now(dt.timezone.utc).strftime("%A").lower()
    scheduled = config["schedule"].get(weekday, "rest")
    if scheduled == "rest":
        print(f"[Schedule] Today ({weekday} UTC) is a rest day. Nothing to run.")
        return "rest"
    return scheduled


def main() -> int:
    parser = argparse.ArgumentParser(description="Arumbugal automated kids YouTube pipeline")
    parser.add_argument("--format", default="auto", choices=["auto", "short", "long"])
    parser.add_argument("--renderer", default="", choices=["", "ffmpeg", "remotion", "hyperframes"])
    parser.add_argument("--topic", default="")
    parser.add_argument("--skip-upload", action="store_true")
    args = parser.parse_args()

    config = json.loads((REPO_ROOT / "config" / "schedule.json").read_text(encoding="utf-8"))
    presets_file = json.loads((REPO_ROOT / "config" / "ghost_editor_presets.json").read_text(encoding="utf-8"))
    preset_name = config.get("ghost_editor_preset", "kids_bouncy_3d")
    preset = presets_file["presets"][preset_name]
    history_path = REPO_ROOT / "data" / "history.json"

    video_format = _resolve_format(args.format, config)
    if video_format == "rest":
        return 0

    renderer = args.renderer or config.get("default_renderer", "ffmpeg")
    fmt_cfg = config["formats"][video_format]
    label = "SHORT (9:16)" if video_format == "short" else "LONG-FORM (16:9)"
    run_id = os.environ.get("GITHUB_RUN_ID", "local")
    started = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    send_telegram(
        f"<b>Arumbugal Pipeline Started</b>\n"
        f"Format: {label}\n"
        f"Renderer: <code>{renderer}</code>\n"
        f"Started: {started}\n"
        f"Run ID: <code>{run_id}</code>"
    )

    work_dir = Path(tempfile.mkdtemp(prefix="arumbugal_"))
    try:
        # 1. Script & metadata
        episode = generate_episode_script(config, video_format, history_path, args.topic)
        scenes = episode["scenes"]
        send_telegram(
            f"<b>Script Ready</b>\n"
            f"Title: {episode['title']}\n"
            f"Topic: {episode['topic']}\n"
            f"Scenes: {len(scenes)}"
        )

        # 2. Voiceover (edge-tts) + word-timed ASS captions
        audio_paths, word_timings, ass_path = generate_voice_and_captions(
            scenes, work_dir, config, preset, video_format
        )

        # 3. Stylized 3D cartoon AI images
        image_paths = generate_3d_cartoon_images(scenes, work_dir, config, video_format)

        # 4. Thumbnail
        thumb_path = generate_thumbnail(episode["title"], image_paths[0], work_dir / "thumbnail.jpg")

        # 5. Render video (FFmpeg / Remotion / HyperFrames)
        out_mp4 = work_dir / f"arumbugal_{video_format}.mp4"
        render_video(
            renderer=renderer,
            scenes=scenes,
            image_paths=image_paths,
            audio_paths=audio_paths,
            word_timings=word_timings,
            ass_path=ass_path,
            out_mp4=out_mp4,
            work_dir=work_dir,
            fmt_cfg=fmt_cfg,
            preset=preset,
            repo_root=REPO_ROOT,
        )

        size_mb = out_mp4.stat().st_size / (1024 * 1024)
        print(f"[Render] Completed {out_mp4.name} ({size_mb:.2f} MB)")

        # 6. Upload to YouTube (optional if secrets not yet configured)
        video_url = None
        if not args.skip_upload:
            video_url = upload_to_youtube(
                video_path=out_mp4,
                thumbnail_path=thumb_path,
                title=episode["title"],
                description=episode["description"],
                tags=episode["tags"],
                made_for_kids=config.get("made_for_kids", True),
            )

        # 7. Save lightweight history
        history = []
        if history_path.exists():
            try:
                history = json.loads(history_path.read_text(encoding="utf-8"))
            except Exception:
                history = []
        history.append(
            {
                "date": dt.datetime.now(dt.timezone.utc).isoformat(),
                "format": video_format,
                "renderer": renderer,
                "topic": episode["topic"],
                "title": episode["title"],
                "youtube_url": video_url,
                "size_mb": round(size_mb, 2),
            }
        )
        history_path.write_text(json.dumps(history[-200:], indent=2), encoding="utf-8")

        status_line = f"YouTube: {video_url}" if video_url else "Upload skipped (add YouTube secrets to enable auto-upload)"
        send_telegram(
            f"<b>Arumbugal Finished!</b>\n"
            f"Title: {episode['title']}\n"
            f"Format: {label}\n"
            f"Size: {size_mb:.1f} MB\n"
            f"{status_line}"
        )
        return 0

    except Exception as exc:
        tb = traceback.format_exc()[-1000:]
        print(tb, file=sys.stderr)
        send_telegram(
            f"<b>Arumbugal Failed</b>\n"
            f"Format: {label}\n"
            f"Error: <code>{str(exc)[:400]}</code>"
        )
        return 1
    finally:
        # Clean up ephemeral runner scratch files
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
