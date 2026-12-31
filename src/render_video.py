"""Render stylized 3D cartoon videos in the cloud using pluggable engines:
- ffmpeg (default: fastest & zero-extra-RAM on free GitHub Actions CPU runners)
- remotion (React motion-graphics template in remotion/)
- hyperframes (HTML/CSS/GSAP deterministic template in hyperframes/)

Caption & motion styling uses Ghost Editor-inspired presets (config/ghost_editor_presets.json).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any


def _run(cmd: list[str], cwd: Path | None = None) -> None:
    print(f"[CMD] {' '.join(cmd)}")
    proc = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(cmd)}\n"
            f"STDOUT:\n{proc.stdout[-1200:]}\nSTDERR:\n{proc.stderr[-1500:]}"
        )


def _probe_duration(media_path: Path) -> float:
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(media_path),
        ],
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return 4.0
    try:
        return max(1.0, float(proc.stdout.strip()))
    except ValueError:
        return 4.0


def render_with_ffmpeg(
    image_paths: list[Path],
    audio_paths: list[Path],
    ass_path: Path,
    out_mp4: Path,
    work_dir: Path,
    fmt_cfg: dict[str, Any],
    preset: dict[str, Any],
) -> Path:
    """Render each scene with smooth Ken Burns zoompan, concat, and burn Ghost Editor-style ASS captions."""
    width = fmt_cfg["width"]
    height = fmt_cfg["height"]
    fps = fmt_cfg["fps"]
    zoom_speed = preset.get("zoom_speed", 0.0012)
    zoom_max = preset.get("zoom_max", 1.15)

    clip_paths: list[Path] = []
    for idx, (img, aud) in enumerate(zip(image_paths, audio_paths)):
        dur = _probe_duration(aud) + 0.20
        frames = max(int(dur * fps), fps)
        clip_path = work_dir / f"clip_{idx:02d}.mp4"

        # Alternate zoom-in / zoom-out for lively kids motion graphics feel
        if idx % 2 == 0:
            z_expr = f"min(zoom+{zoom_speed},{zoom_max})"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"
        else:
            z_expr = f"if(eq(on,1),{zoom_max},max(1.0,zoom-{zoom_speed}))"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"

        vf = (
            f"scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase,"
            f"crop={width * 2}:{height * 2},"
            f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s={width}x{height}:fps={fps},"
            f"format=yuv420p"
        )

        _run(
            [
                "ffmpeg",
                "-y",
                "-loop",
                "1",
                "-i",
                str(img),
                "-i",
                str(aud),
                "-vf",
                vf,
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "23",
                "-c:a",
                "aac",
                "-b:a",
                "128k",
                "-ar",
                "44100",
                "-ac",
                "2",
                "-t",
                f"{dur:.3f}",
                "-shortest",
                str(clip_path),
            ]
        )
        clip_paths.append(clip_path)

    concat_list = work_dir / "concat.txt"
    concat_list.write_text(
        "\n".join(f"file '{p.resolve().as_posix()}'" for p in clip_paths) + "\n",
        encoding="utf-8",
    )

    merged_mp4 = work_dir / "merged_raw.mp4"
    _run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-c",
            "copy",
            str(merged_mp4),
        ]
    )

    # Create a cheerful, gentle, copyright-free kids music bed (soft C-major chord pulse)
    total_dur = _probe_duration(merged_mp4)
    bgm_vol = preset.get("music_volume", 0.07)
    bgm_wav = work_dir / "bgm.wav"
    _run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"aevalsrc=0.18*sin(2*PI*261.63*t)*exp(-2*mod(t\\,2))+0.14*sin(2*PI*329.63*t)*exp(-2*mod(t+0.5\\,2))+0.12*sin(2*PI*392.00*t)*exp(-2*mod(t+1.0\\,2))+0.10*sin(2*PI*523.25*t)*exp(-3*mod(t+1.5\\,2)):s=44100:d={total_dur:.2f}",
            "-af",
            f"lowpass=f=1200,volume={bgm_vol},afade=t=in:st=0:d=0.6,afade=t=out:st={max(0.5, total_dur - 1.2):.2f}:d=1.2",
            str(bgm_wav),
        ]
    )

    # Escape path for FFmpeg subtitles filter
    ass_escaped = ass_path.resolve().as_posix().replace(":", "\\:")
    _run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(merged_mp4),
            "-i",
            str(bgm_wav),
            "-filter_complex",
            f"[0:v]subtitles='{ass_escaped}'[v];[0:a]loudnorm=I=-16:TP=-1.5:LRA=11[vo];[vo][1:a]amix=inputs=2:duration=first:dropout_transition=2[a]",
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "21",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ]
    )
    return out_mp4


def write_scene_manifest(
    scenes: list[dict[str, Any]],
    image_paths: list[Path],
    audio_paths: list[Path],
    word_timings: list[dict[str, Any]],
    fmt_cfg: dict[str, Any],
    manifest_path: Path,
) -> Path:
    """Export JSON manifest consumed by Remotion and HyperFrames compositions."""
    items = []
    for idx, scene in enumerate(scenes):
        items.append(
            {
                "index": idx,
                "narration": scene["narration"],
                "image": str(image_paths[idx].resolve()),
                "audio": str(audio_paths[idx].resolve()),
                "durationSec": round(_probe_duration(audio_paths[idx]) + 0.2, 3),
            }
        )
    manifest = {
        "width": fmt_cfg["width"],
        "height": fmt_cfg["height"],
        "fps": fmt_cfg["fps"],
        "scenes": items,
        "words": word_timings,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest_path


def render_video(
    renderer: str,
    scenes: list[dict[str, Any]],
    image_paths: list[Path],
    audio_paths: list[Path],
    word_timings: list[dict[str, Any]],
    ass_path: Path,
    out_mp4: Path,
    work_dir: Path,
    fmt_cfg: dict[str, Any],
    preset: dict[str, Any],
    repo_root: Path,
) -> Path:
    """Dispatch rendering to ffmpeg, remotion, or hyperframes (falling back cleanly to ffmpeg)."""
    manifest_path = write_scene_manifest(
        scenes, image_paths, audio_paths, word_timings, fmt_cfg, work_dir / "manifest.json"
    )

    if renderer == "remotion":
        remotion_dir = repo_root / "remotion"
        if (remotion_dir / "node_modules").exists():
            try:
                _run(
                    [
                        "npx",
                        "remotion",
                        "render",
                        "src/index.ts",
                        "KidsCartoon",
                        str(out_mp4.resolve()),
                        f"--props={manifest_path.resolve()}",
                    ],
                    cwd=remotion_dir,
                )
                return out_mp4
            except Exception as exc:
                print(f"[Remotion fallback -> FFmpeg] {exc}")
        else:
            print("[Remotion] node_modules not installed; falling back to FFmpeg.")

    elif renderer == "hyperframes":
        hf_dir = repo_root / "hyperframes"
        if (hf_dir / "composition.html").exists():
            try:
                _run(
                    [
                        "npx",
                        "--yes",
                        "hyperframes",
                        "render",
                        str((hf_dir / "composition.html").resolve()),
                        "--output",
                        str(out_mp4.resolve()),
                    ],
                    cwd=hf_dir,
                )
                return out_mp4
            except Exception as exc:
                print(f"[HyperFrames fallback -> FFmpeg] {exc}")

    return render_with_ffmpeg(image_paths, audio_paths, ass_path, out_mp4, work_dir, fmt_cfg, preset)
