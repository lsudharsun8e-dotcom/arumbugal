"""Generate kid-safe, stylized 3D cartoon video scripts, scene prompts,
and YouTube metadata using Gemini API free tier (with optional Groq fallback).
Supports analytics-driven topic creation and Google Sheets planner overrides.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import requests


def _extract_json_block(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            raise ValueError(f"LLM did not return valid JSON:\n{text[:500]}")
        return json.loads(match.group(0))


def _call_gemini(prompt: str) -> str:
    from google import genai

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set.")
    client = genai.Client(api_key=api_key)
    model_name = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
    response = client.models.generate_content(
        model=model_name,
        contents=prompt,
    )
    return response.text or ""


def _call_groq(prompt: str) -> str:
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is not set.")
    resp = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"),
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.8,
        },
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def generate_episode_script(
    config: dict[str, Any],
    video_format: str,
    history_path: Path,
    override_topic: str = "",
    analytics_insights: str = "",
) -> dict[str, Any]:
    """Generate a complete episode JSON object: title, description, tags, topic, scenes."""
    fmt_cfg = config["formats"][video_format]
    scene_count = fmt_cfg["scene_count"]
    duration_sec = fmt_cfg["target_duration_sec"]

    past_topics: list[str] = []
    if history_path.exists():
        try:
            history = json.loads(history_path.read_text(encoding="utf-8"))
            past_topics = [item.get("topic", "") for item in history[-40:] if item.get("topic")]
        except Exception:
            past_topics = []

    avoid_str = ", ".join(past_topics[-25:]) if past_topics else "none yet"
    if override_topic.strip():
        topic_instruction = f"Use this exact planned topic from Google Sheets: {override_topic}."
    elif analytics_insights.strip():
        topic_instruction = (
            f"Analytics-guided topic selection: {analytics_insights} "
            "Keep it wholesome and joyful for children ages 3-8."
        )
    else:
        topic_instruction = (
            "Pick a fresh, joyful, imaginative topic suitable for children ages 3-8 "
            "(animals, kindness, space, colors, numbers, ocean friends, nature curiosity, healthy habits, tiny adventures)."
        )

    if video_format == "short":
        format_guidance = (
            f"This is a vertical YouTube Short (~{duration_sec} seconds total). "
            f"Create EXACTLY {scene_count} short, snappy scenes. "
            "Each scene narration should be 1-2 cheerful, simple sentences (8-16 words). "
            "Start with a fun hook in Scene 1 and end with a happy takeaway in the final scene."
        )
    else:
        format_guidance = (
            f"This is a horizontal long-form YouTube kids story (~{duration_sec} seconds total). "
            f"Create EXACTLY {scene_count} scenes forming a complete story arc: "
            "bright introduction, cute problem or curiosity, fun adventure/discovery, and a heartwarming moral ending. "
            "Each scene narration should be 2-3 clear, warm sentences (20-35 words)."
        )

    prompt = f"""You are a creative children's animation writer for the YouTube channel "Arumbugal".
Audience: {config['audience']}
Visual Style: Stylized 3D motion graphics cartoon (Pixar/clay toy look).
Safety rules: 100% kid-safe, wholesome, zero violence, zero scary imagery, positive values only.

{topic_instruction}
Avoid repeating these recent topics: {avoid_str}

{format_guidance}

Return ONLY valid JSON (no markdown fences, no commentary) with this exact schema:
{{
  "topic": "short unique topic label",
  "title": "Catchy kid-friendly YouTube title (max 70 chars)",
  "description": "Warm 2-3 sentence description for parents and kids, plus 5 relevant hashtags",
  "tags": ["kids animation", "3d cartoon", "arumbugal", "moral story", "kids learning"],
  "scenes": [
    {{
      "scene_number": 1,
      "narration": "Spoken voiceover text for this scene.",
      "image_prompt": "Detailed visual description of the cute 3D cartoon characters, action, background, props, lighting, and camera angle. Do NOT include any text or letters in the image."
    }}
  ]
}}
"""

    raw_output = ""
    errors: list[str] = []
    if os.environ.get("GEMINI_API_KEY", "").strip():
        try:
            raw_output = _call_gemini(prompt)
        except Exception as exc:
            errors.append(f"Gemini error: {exc}")
    if not raw_output and os.environ.get("GROQ_API_KEY", "").strip():
        try:
            raw_output = _call_groq(prompt)
        except Exception as exc:
            errors.append(f"Groq error: {exc}")

    if not raw_output:
        detail = "; ".join(errors) if errors else "Neither GEMINI_API_KEY nor GROQ_API_KEY is configured."
        raise RuntimeError(f"Could not generate script. {detail}")

    data = _extract_json_block(raw_output)
    if not data.get("scenes") or not isinstance(data["scenes"], list):
        raise ValueError("Generated JSON is missing a valid 'scenes' list.")

    data["title"] = str(data.get("title", "Arumbugal Kids Adventure"))[:95]
    data["topic"] = str(data.get("topic", data["title"]))
    data["description"] = str(data.get("description", "A joyful 3D cartoon story from Arumbugal!"))
    data["tags"] = list(data.get("tags", ["kids", "animation", "3d cartoon", "arumbugal"]))[:15]
    return data
