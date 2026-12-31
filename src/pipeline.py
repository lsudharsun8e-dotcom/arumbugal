"""Main end-to-end cloud pipeline for Arumbugal Kids YouTube Channel.

Zero local CPU, zero local storage: runs inside GitHub Actions ephemeral runners,
reads weekly plan from Google Sheets, pulls YouTube Analytics to guide the next topic,
backs up rendered videos to Google Drive, uploads directly to YouTube, logs status to
Telegram mobile, and updates both Google Sheets and data/history.json.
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
from google_workspace import (  # noqa: E402
    fetch_channel_analytics,
    get_todays_sheet_task,
    log_result_to_sheet,
    upload_to_drive,
)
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
    parser.add_argument("--save-preview", default="")
    args = parser.parse_args()

    config = json.loads((REPO_ROOT / "config" / "schedule.json").read_text(encoding="utf-8"))
    presets_file = json.loads((REPO_ROOT / "config" / "ghost_editor_presets.json").read_text(encoding="utf-8"))
    history_path = REPO_ROOT / "data" / "history.json"

    video_format = _resolve_format(args.format, config)
    if video_format == "rest":
        return 0

    # 1. Fetch Google Sheets weekly plan (overrides format/topic/preset/renderer if present)
    sheet_task = get_todays_sheet_task(video_format)
    if sheet_task:
        video_format = sheet_task.get("format") or video_format
    effective_topic = args.topic.strip() or (sheet_task.get("topic", "") if sheet_task else "")
    preset_name = (
        sheet_task.get("preset")
        if sheet_task and sheet_task.get("preset") in presets_file["presets"]
        else config.get("ghost_editor_preset", "kids_bouncy_3d")
    )
    preset = presets_file["presets"][preset_name]
    renderer = (
        args.renderer
        or (sheet_task.get("renderer") if sheet_task and sheet_task.get("renderer") in config["available_renderers"] else "")
        or config.get("default_renderer", "ffmpeg")
    )

    fmt_cfg = config["formats"][video_format]
    label = "SHORT (9:16)" if video_format == "short" else "LONG-FORM (16:9)"
    run_id = os.environ.get("GITHUB_RUN_ID", "local")
    started = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    # 2. Fetch YouTube/Google Analytics and send to Telegram mobile
    analytics = fetch_channel_analytics(max_videos=10)
    send_telegram(
        f"<b>Arumbugal Pipeline Started</b>\n"
        f"Format: {label}\n"
        f"Renderer: <code>{renderer}</code> | Preset: <code>{preset_name}</code>\n"
        f"Plan Source: {'Google Sheets' if sheet_task else 'Auto Schedule'}\n"
        f"Started: {started} | Run: <code>{run_id}</code>\n\n"
        f"{analytics['summary_text']}"
    )

    work_dir = Path(tempfile.mkdtemp(prefix="arumbugal_"))
    episode: dict | None = None
    try:
        # 3. Generate script (guided by Sheets topic OR Analytics insights)
        episode = generate_episode_script(
            config,
            video_format,
            history_path,
            override_topic=effective_topic,
            analytics_insights=analytics.get("insights_prompt", ""),
        )
        scenes = episode["scenes"]
        send_telegram(
            f"<b>Script Ready</b>\n"
            f"Title: {episode['title']}\n"
            f"Topic: {episode['topic']}\n"
            f"Scenes: {len(scenes)}"
        )

        # 4. Voiceover (edge-tts) + word-timed ASS captions
        audio_paths, word_timings, ass_path = generate_voice_and_captions(
            scenes, work_dir, config, preset, video_format
        )

        # 5. Stylized 3D cartoon AI images
        image_paths = generate_3d_cartoon_images(scenes, work_dir, config, video_format)

        # 6. Thumbnail
        thumb_path = generate_thumbnail(episode["title"], image_paths[0], work_dir / "thumbnail.jpg")

        # 7. Render video (FFmpeg / Remotion / HyperFrames)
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
        if args.save_preview:
            preview_dir = Path(args.save_preview)
            preview_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(out_mp4, preview_dir / out_mp4.name)
            shutil.copy2(thumb_path, preview_dir / "thumbnail.jpg")
            print(f"[Preview] Saved demo files to {preview_dir}")

        # 8. Backup video + thumbnail to Google Drive (0 local storage)
        drive_url = upload_to_drive(out_mp4, thumb_path, episode["title"], video_format)

        # 9. Upload to YouTube (optional if secrets not yet configured)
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

        # 10. Update Google Sheets weekly plan
        log_result_to_sheet(
            sheet_task=sheet_task,
            status="Done",
            video_format=video_format,
            topic=episode["topic"],
            preset=preset_name,
            renderer=renderer,
            title=episode["title"],
            youtube_url=video_url,
            drive_url=drive_url,
            views=analytics.get("total_views", 0),
            notes=f"{size_mb:.1f} MB",
        )

        # 11. Save lightweight history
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
                "episode_number": episode.get("episode_number", len(history) + 1),
                "next_episode_hook": episode.get("next_episode_hook", ""),
                "title": episode["title"],
                "youtube_url": video_url,
                "drive_url": drive_url,
                "size_mb": round(size_mb, 2),
            }
        )
        history_path.write_text(json.dumps(history[-200:], indent=2), encoding="utf-8")

        yt_line = f"YouTube: {video_url}" if video_url else "YouTube: skipped (add secrets)"
        dr_line = f"Drive: {drive_url}" if drive_url else "Drive: skipped (add folder ID)"
        send_telegram(
            f"<b>Arumbugal Finished!</b>\n"
            f"Title: {episode['title']}\n"
            f"Topic: {episode['topic']}\n"
            f"Format: {label} ({size_mb:.1f} MB)\n"
            f"{yt_line}\n"
            f"{dr_line}"
        )
        return 0

    except Exception as exc:
        tb = traceback.format_exc()[-1000:]
        print(tb, file=sys.stderr)
        log_result_to_sheet(
            sheet_task=sheet_task,
            status="Failed",
            video_format=video_format,
            topic=(episode or {}).get("topic", effective_topic),
            preset=preset_name,
            renderer=renderer,
            title=(episode or {}).get("title", ""),
            youtube_url=None,
            drive_url=None,
            notes=str(exc)[:180],
        )
        send_telegram(
            f"<b>Arumbugal Failed</b>\n"
            f"Format: {label}\n"
            f"Error: <code>{str(exc)[:400]}</code>"
        )
        return 1
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
