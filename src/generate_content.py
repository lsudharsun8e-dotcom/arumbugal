"""Generate customizable Tanglish / Tamil / English dialogue-based Pixar 3D
cartoon scripts, character turnaround sheets, and cinematic AI video prompts.

LLM Failover Order (Gemini is tried ONCE only — zero waiting on 503 spikes):
1. Gemini API (GEMINI_API_KEY) — single attempt
2. OmniRoute (OMNIROUTE_BASE_URL + OMNIROUTE_API_KEY) — OpenAI-compatible gateway
3. OpenRouter (OPENROUTER_API_KEY) — free ':free' models
4. Cloudflare Workers AI (CLOUDFLARE_ACCOUNT_ID + CLOUDFLARE_API_TOKEN)
5. Groq API (GROQ_API_KEY)

Prompts & characters are fully customizable via:
- config/prompts.json
- config/characters.json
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


def _call_openai_compat(base_url: str, api_key: str, model: str, prompt: str, extra_headers: dict[str, str] | None = None) -> str:
    url = base_url.rstrip("/") + "/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if extra_headers:
        headers.update(extra_headers)
    resp = requests.post(
        url,
        headers=headers,
        json={
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.8,
        },
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def _call_gemini_once(prompt: str) -> str:
    from google import genai

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY not set")
    client = genai.Client(api_key=api_key)
    model_name = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
    response = client.models.generate_content(
        model=model_name,
        contents=prompt,
    )
    return response.text or ""


def _call_omniroute(prompt: str) -> str:
    base_url = os.environ.get("OMNIROUTE_BASE_URL", "").strip()
    api_key = os.environ.get("OMNIROUTE_API_KEY", "").strip()
    if not base_url:
        raise RuntimeError("OMNIROUTE_BASE_URL not set")
    model = os.environ.get("OMNIROUTE_MODEL", "auto").strip()
    return _call_openai_compat(base_url, api_key or "omniroute", model, prompt)


def _call_openrouter(prompt: str) -> str:
    api_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY not set")
    model = os.environ.get("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free").strip()
    return _call_openai_compat(
        "https://openrouter.ai/api/v1",
        api_key,
        model,
        prompt,
        extra_headers={"HTTP-Referer": "https://github.com/lsudharsun8e-dotcom/arumbugal", "X-Title": "Arumbugal"},
    )


def _call_cloudflare_ai(prompt: str) -> str:
    account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    api_token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    if not (account_id and api_token):
        raise RuntimeError("CLOUDFLARE_ACCOUNT_ID/CLOUDFLARE_API_TOKEN not set")
    model = os.environ.get("CLOUDFLARE_TEXT_MODEL", "@cf/meta/llama-3.1-8b-instruct").strip()
    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}"
    resp = requests.post(
        url,
        headers={"Authorization": f"Bearer {api_token}", "Content-Type": "application/json"},
        json={"messages": [{"role": "user", "content": prompt}]},
        timeout=60,
    )
    resp.raise_for_status()
    return resp.json()["result"]["response"]


def _call_groq(prompt: str) -> str:
    api_key = os.environ.get("GROQ_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GROQ_API_KEY not set")
    model = os.environ.get("GROQ_MODEL", "llama-3.1-8b-instant").strip()
    return _call_openai_compat("https://api.groq.com/openai/v1", api_key, model, prompt)


def _load_json_if_exists(path: Path) -> dict[str, Any]:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def generate_episode_script(
    config: dict[str, Any],
    video_format: str,
    history_path: Path,
    override_topic: str = "",
    analytics_insights: str = "",
) -> dict[str, Any]:
    """Generate episode JSON using customizable Tanglish/Tamil/English Pixar 3D dialogue prompts."""
    repo_root = history_path.resolve().parent.parent
    prompts_cfg = _load_json_if_exists(repo_root / "config" / "prompts.json")
    chars_cfg = _load_json_if_exists(repo_root / "config" / "characters.json")

    language = prompts_cfg.get("language", "tanglish").lower()
    lang_rule = prompts_cfg.get("supported_languages", {}).get(
        language,
        "Natural spoken Tamil written in English letters (Tanglish) suitable for Tamil Nadu family & kids audiences.",
    )
    main_char = chars_cfg.get("main_character", "Kutti Karthik")
    characters_list = chars_cfg.get("characters", [])
    chars_summary = "\n".join(
        f"- {c['name']} ({c.get('role', 'character')}): {c.get('appearance', '')}"
        for c in characters_list
    ) or f"- {main_char}: Cute South Indian kid in Pixar-inspired 3D cartoon style."

    fmt_cfg = config["formats"][video_format]
    scene_count = (
        prompts_cfg.get("short_scene_count", fmt_cfg["scene_count"])
        if video_format == "short"
        else prompts_cfg.get("long_scene_count", fmt_cfg["scene_count"])
    )
    video_style = prompts_cfg.get("video_prompt_style", config.get("visual_style", "Pixar-inspired 3D cartoon style"))
    char_sheet_rules = prompts_cfg.get(
        "character_sheet_prompt_rules",
        "Full body turnaround (front/back/left/right), expressions, consistent face/hair/costume, white background, Pixar 3D style.",
    )
    script_rules = "\n".join(f"- {r}" for r in prompts_cfg.get("script_rules", []))

    past_topics: list[str] = []
    if history_path.exists():
        try:
            history = json.loads(history_path.read_text(encoding="utf-8"))
            past_topics = [item.get("topic", "") for item in history[-40:] if item.get("topic")]
        except Exception:
            past_topics = []

    avoid_str = ", ".join(past_topics[-25:]) if past_topics else "none yet"
    series_mode = bool(prompts_cfg.get("series_mode", True))
    series_name = prompts_cfg.get("series_name", "Kutti Karthik Adventures")
    continuity_rule = prompts_cfg.get("continuity_rule", "")
    hook_cta_rule = prompts_cfg.get("hook_and_cta_rule", "")
    next_ep_num = 1
    prev_episode_summary = "This is Episode 1! Introduce the cheerful world and main characters."
    if history_path.exists():
        try:
            full_hist = json.loads(history_path.read_text(encoding="utf-8"))
            next_ep_num = len(full_hist) + 1
            if full_hist:
                last = full_hist[-1]
                prev_hook = last.get("next_episode_hook", "")
                prev_episode_summary = (
                    f"Previous Episode ({last.get('format', 'short').upper()}): "
                    f"Title='{last.get('title', '')}', Topic='{last.get('topic', '')}'"
                    + (f", Ending Cliffhanger/Hook='{prev_hook}'" if prev_hook else "")
                )
        except Exception:
            pass
    series_block = (
        f"SERIES MODE: ON — Series Name: {series_name} | Episode #{next_ep_num}\n"
        f"{continuity_rule}\n"
        f"PREVIOUS EPISODE CONTEXT:\n- {prev_episode_summary}\n"
        f"HOOK & SUBSCRIBE CTA:\n- {hook_cta_rule}\n"
        if series_mode
        else ""
    )
    if override_topic.strip():
        topic_instruction = f"Use this exact planned topic: {override_topic}."
    elif analytics_insights.strip():
        topic_instruction = f"Analytics-guided topic selection: {analytics_insights}"
    else:
        topic_instruction = (
            "Create a fresh, heartwarming, fun, original family-friendly story suitable for children & general audiences."
        )

    prompt = f"""You are a Pixar-style 3D children's animation scriptwriter for the YouTube channel "Arumbugal".

MAIN CHARACTER (MUST STAY UNCHANGED): {main_char}
CHARACTER DESCRIPTIONS (keep appearance consistent across ALL scenes):
{chars_summary}

LANGUAGE REQUIREMENT ({language.upper()}):
- {lang_rule}

{series_block}
SCRIPT RULES:
{script_rules}
- Scene count MUST be EXACTLY {scene_count} scenes.
- Each scene should be suitable for ~8-10 seconds of AI video.
- Format: {"Vertical 9:16 YouTube Short" if video_format == "short" else "Horizontal 16:9 Long-Form Story"}.
- {topic_instruction}
- Avoid repeating these recent topics: {avoid_str}

CHARACTER SHEET RULES (for image/video consistency):
- {char_sheet_rules}

VIDEO PROMPT STYLE (apply to every scene's video_prompt & image_prompt):
- {video_style}

Return ONLY valid JSON (no markdown fences, no commentary) with this exact schema:
{{
  "episode_number": 1,
  "next_episode_hook": "1 short cheerful teaser/cliffhanger sentence that the NEXT episode will continue from",
  "topic": "short unique topic label",
  "title": "Catchy YouTube title (max 75 chars, include Tanglish/Tamil appeal + | Arumbugal)",
  "description": "Warm 2-3 sentence description + 5 relevant hashtags",
  "tags": ["tanglish", "kids animation", "3d pixar", "arumbugal", "tamil kids"],
  "character_sheets": [
    {{
      "name": "{main_char}",
      "prompt": "English-only ultra-detailed character turnaround sheet prompt..."
    }}
  ],
  "scenes": [
    {{
      "scene_number": 1,
      "speaker": "{main_char}",
      "listener": "Amma",
      "emotion": "excited",  // one of: excited, happy, curious, surprised, warm, sad, gentle
      "narration": "Exact spoken dialogue ONLY (no speaker prefix, matches {language.upper()} rule).",
      "dialogue_line": "{main_char} -> Amma: \\"Exact spoken dialogue\\"",
      "image_prompt": "Detailed English 3D Pixar-style still frame prompt including character appearance, emotion, setting, lighting, camera angle. NO text in image.",
      "video_prompt": "Cinematic AI video prompt (for Veo 3 / Flow / Runway / Kling / Wan2.1) with character action, emotion, lip-sync, camera movement, and exact dialogue."
    }}
  ]
}}
"""

    providers = [
        ("Gemini (1 try)", _call_gemini_once),
        ("OmniRoute", _call_omniroute),
        ("OpenRouter", _call_openrouter),
        ("Cloudflare Workers AI", _call_cloudflare_ai),
        ("Groq", _call_groq),
    ]

    raw_output = ""
    errors: list[str] = []
    for label, fn in providers:
        try:
            print(f"[LLM] Trying {label}...")
            raw_output = fn(prompt)
            if raw_output and raw_output.strip():
                print(f"[LLM] Success with {label}!")
                break
        except Exception as exc:
            msg = str(exc)
            if "not set" not in msg:
                errors.append(f"{label}: {msg[:240]}")
                print(f"[LLM] {label} failed -> moving to next provider immediately. ({msg[:140]})")

    if not raw_output:
        raise RuntimeError("All LLM providers failed. " + " | ".join(errors))

    data = _extract_json_block(raw_output)
    if not data.get("scenes") or not isinstance(data["scenes"], list):
        raise ValueError("Generated JSON is missing a valid 'scenes' list.")

    data["title"] = str(data.get("title", "Arumbugal 3D Kids Story"))[:95]
    data["topic"] = str(data.get("topic", data["title"]))
    data["description"] = str(data.get("description", "A joyful 3D Pixar-style story from Arumbugal!"))
    data["tags"] = list(data.get("tags", ["tanglish", "kids animation", "3d cartoon", "arumbugal"]))[:15]
    return data
