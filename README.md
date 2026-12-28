# Arumbugal — Zero-Cost Cloud AI Kids YouTube Pipeline

Fully automated **zero-cost, zero-local-CPU, zero-local-storage** YouTube channel engine for stylized **3D motion graphics cartoons** aimed at children (ages 3–8).

Everything runs inside **GitHub Actions** ephemeral Ubuntu runners. Your laptop is never used for rendering, storage, or scheduling—and you get live task updates directly on your phone via **Telegram**.

---

## Automated Weekly Schedule

| Day | Format | Aspect | Time (UTC) | Time (IST) |
| :--- | :--- | :--- | :--- | :--- |
| **Monday** | YouTube Short | 9:16 (1080×1920) | 03:30 UTC | 09:00 AM |
| **Tuesday** | YouTube Short | 9:16 (1080×1920) | 03:30 UTC | 09:00 AM |
| **Wednesday** | Long-Form Story | 16:9 (1920×1080) | 04:30 UTC | 10:00 AM |
| **Thursday** | Rest | — | — | — |
| **Friday** | YouTube Short | 9:16 (1080×1920) | 03:30 UTC | 09:00 AM |
| **Saturday** | Long-Form Story | 16:9 (1920×1080) | 04:30 UTC | 10:00 AM |
| **Sunday** | Rest | — | — | — |

---

## Integrated Open-Source Stack

- **[FFmpeg](https://github.com/FFmpeg/FFmpeg)** (`ffmpeg` — default engine): Fast Ken Burns motion, concat, audio mixing, and burned-in animated subtitles on free CPU runners.
- **[Remotion](https://github.com/remotion-dev/remotion)** (`remotion/`): React/TypeScript starter composition (`KidsCartoon.tsx`) with spring entrances and word-pop captions.
- **[HyperFrames](https://github.com/heygen-com/hyperframes)** (`hyperframes/`): HTML/CSS/JS deterministic motion-graphics starter template (`composition.html`).
- **[Ghost Editor](https://github.com/kurbaitaev/ghost-editor)** (`config/ghost_editor_presets.json`): Kinetic caption sizing, bounce pop-in, zoom pacing, and safe-margin presets adapted for kids cartoon videos.
- **Script AI:** Google **Gemini API** (free tier) with optional **Groq API** fallback.
- **3D Cartoon Visuals:** **Pollinations.ai** (free AI image generation, stylized 3D Pixar/clay toy aesthetic).
- **Voiceover & Word Captions:** **`edge-tts`** (free neural kid-friendly voice `en-US-AnaNeural` + word boundaries → `.ass`).
- **Mobile Monitoring:** **Telegram Bot API** sends start, script preview, completion, YouTube link, and failure alerts to your phone.
- **Publishing:** **YouTube Data API v3** with `selfDeclaredMadeForKids: true` (COPPA-compliant).

---

## Project Structure

```text
arumbugal/
├── .github/workflows/arumbugal.yml   # Automated Mon/Tue/Fri/Wed/Sat schedule + manual trigger
├── config/
│   ├── schedule.json                 # Channel theme, 3D style prompt, voice, schedule, dimensions
│   └── ghost_editor_presets.json     # Ghost Editor-inspired caption & motion presets
├── data/
│   └── history.json                  # Auto-updated log so topics never repeat
├── hyperframes/
│   └── composition.html              # HyperFrames HTML/CSS/GSAP starter scene
├── remotion/
│   ├── package.json
│   └── src/
│       ├── index.ts                  # Remotion root composition
│       └── KidsCartoon.tsx           # Stylized 3D cartoon React template
├── src/
│   ├── pipeline.py                   # Main cloud orchestrator
│   ├── generate_content.py           # Gemini/Groq script & scene prompt writer
│   ├── generate_assets.py            # edge-tts + ASS captions + Pollinations 3D images + thumbnail
│   ├── render_video.py               # Pluggable FFmpeg / Remotion / HyperFrames renderer
│   ├── upload_youtube.py             # YouTube Data API v3 uploader
│   └── notify_telegram.py            # Telegram mobile notifications
└── requirements.txt
```

---

## One-Time Setup (GitHub Secrets — Zero Local Files)

Go to **Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret | Required? | Where to Get It (Free) |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | **Yes** (or `GROQ_API_KEY`) | [Google AI Studio](https://aistudio.google.com/) |
| `GROQ_API_KEY` | Optional backup | [Groq Console](https://console.groq.com/) |
| `TELEGRAM_BOT_TOKEN` | Recommended | Message `@BotFather` on Telegram → `/newbot` |
| `TELEGRAM_CHAT_ID` | Recommended | Message `@userinfobot` on Telegram |
| `YOUTUBE_CLIENT_ID` | For auto-upload | Google Cloud Console (enable YouTube Data API v3) |
| `YOUTUBE_CLIENT_SECRET` | For auto-upload | Google Cloud Console OAuth Desktop credentials |
| `YOUTUBE_REFRESH_TOKEN` | For auto-upload | One-time OAuth refresh token for your channel |
| `YOUTUBE_PRIVACY_STATUS` | Optional | `private` (default), `unlisted`, or `public` |

> **Tip:** Without YouTube secrets yet, the pipeline still runs completely in the cloud, renders the video, updates `history.json`, and sends you Telegram notifications!

> **YouTube Note:** Unverified Google Cloud apps keep API-uploaded videos as **Private** until verified. You can switch them to *Public* in seconds from the YouTube Studio mobile app.

---

## Manual Run from Your Phone

Open **Actions → Arumbugal Kids Auto-Pipeline → Run workflow** on the GitHub mobile app or browser. Choose:
- `format`: `auto` / `short` / `long`
- `renderer`: `ffmpeg` / `remotion` / `hyperframes`
- `topic`: Optional custom story idea (or leave blank for AI to pick)
- `skip_upload`: Test without uploading to YouTube
