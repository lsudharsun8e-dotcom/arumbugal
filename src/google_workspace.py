"""Google Workspace & Analytics integration for Arumbugal:
1. Google Sheets  - Weekly content planner (reads today's task & updates status/links)
2. Google Drive   - Cloud storage backup for rendered MP4 & thumbnail (0 local storage)
3. YouTube/Google Analytics - Pulls recent video stats, sends insights to Telegram,
   and feeds top-performing topics back into the AI story generator.

All features gracefully skip when their corresponding secrets are not configured yet.
Auth supports either:
- GOOGLE_SERVICE_ACCOUNT_JSON (recommended for Sheets & Drive)
- Existing YOUTUBE_CLIENT_ID / YOUTUBE_CLIENT_SECRET / YOUTUBE_REFRESH_TOKEN OAuth
  (used for YouTube Data + YouTube Analytics API, and fallback for Sheets/Drive).
"""

from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2 import service_account
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SHEET_HEADERS = [
    "Date",
    "Day",
    "Format",
    "Topic",
    "Preset",
    "Renderer",
    "Status",
    "Title",
    "YouTube URL",
    "Drive URL",
    "Views",
    "Notes",
]

OAUTH_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.file",
]


def _get_service_account_creds(scopes: list[str]):
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        return None
    info = json.loads(raw)
    return service_account.Credentials.from_service_account_info(info, scopes=scopes)


def _get_oauth_creds(scopes: list[str] | None = None):
    client_id = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip()
    if not (client_id and client_secret and refresh_token):
        return None
    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=scopes or OAUTH_SCOPES,
    )
    creds.refresh(Request())
    return creds


def _get_workspace_creds(scopes: list[str]):
    creds = _get_service_account_creds(scopes)
    if creds is not None:
        return creds
    return _get_oauth_creds(scopes)


# ---------------------------------------------------------------------------
# 1. Google Sheets — Weekly Planner
# ---------------------------------------------------------------------------

def _ensure_sheet_headers(service, spreadsheet_id: str, tab: str) -> None:
    resp = service.spreadsheets().values().get(
        spreadsheetId=spreadsheet_id,
        range=f"'{tab}'!A1:L1",
    ).execute()
    if not resp.get("values"):
        service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range=f"'{tab}'!A1:L1",
            valueInputOption="USER_ENTERED",
            body={"values": [SHEET_HEADERS]},
        ).execute()


def get_todays_sheet_task(default_format: str) -> dict[str, Any] | None:
    """Find today's planned row in Google Sheets (matching Date or Day + Planned status)."""
    spreadsheet_id = os.environ.get("GOOGLE_SHEETS_ID", "").strip()
    if not spreadsheet_id:
        print("[Sheets] GOOGLE_SHEETS_ID not set; skipping weekly planner lookup.")
        return None

    tab = os.environ.get("GOOGLE_SHEETS_TAB", "WeeklyPlan").strip() or "WeeklyPlan"
    creds = _get_workspace_creds(["https://www.googleapis.com/auth/spreadsheets"])
    if creds is None:
        print("[Sheets] No Google credentials configured; skipping.")
        return None

    try:
        service = build("sheets", "v4", credentials=creds)
        _ensure_sheet_headers(service, spreadsheet_id, tab)
        resp = service.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id,
            range=f"'{tab}'!A2:L200",
        ).execute()
        rows = resp.get("values", [])

        now = dt.datetime.now(dt.timezone.utc)
        today_str = now.strftime("%Y-%m-%d")
        today_day = now.strftime("%A").lower()

        for offset, row in enumerate(rows):
            row_num = offset + 2
            padded = row + [""] * (len(SHEET_HEADERS) - len(row))
            date_val, day_val, fmt_val, topic_val, preset_val, renderer_val, status_val = [
                c.strip() for c in padded[:7]
            ]
            status_low = status_val.lower()
            if status_low in {"done", "completed", "skip", "skipped"}:
                continue

            date_match = date_val == today_str
            day_match = not date_val and day_val.lower() == today_day
            if date_match or day_match:
                fmt = fmt_val.lower() if fmt_val.lower() in {"short", "long"} else default_format
                return {
                    "row_num": row_num,
                    "tab": tab,
                    "spreadsheet_id": spreadsheet_id,
                    "format": fmt,
                    "topic": topic_val,
                    "preset": preset_val,
                    "renderer": renderer_val.lower(),
                }

        print(f"[Sheets] No matching planned row for {today_str} ({today_day}); using default schedule.")
        return None
    except Exception as exc:
        print(f"[Sheets WARNING] Could not read weekly plan: {exc}")
        return None


def log_result_to_sheet(
    sheet_task: dict[str, Any] | None,
    status: str,
    video_format: str,
    topic: str,
    preset: str,
    renderer: str,
    title: str,
    youtube_url: str | None,
    drive_url: str | None,
    views: int | str = "",
    notes: str = "",
) -> bool:
    """Update the matched row in Google Sheets, or append a new row if none existed."""
    spreadsheet_id = os.environ.get("GOOGLE_SHEETS_ID", "").strip()
    if not spreadsheet_id:
        return False

    tab = os.environ.get("GOOGLE_SHEETS_TAB", "WeeklyPlan").strip() or "WeeklyPlan"
    creds = _get_workspace_creds(["https://www.googleapis.com/auth/spreadsheets"])
    if creds is None:
        return False

    now = dt.datetime.now(dt.timezone.utc)
    values = [
        now.strftime("%Y-%m-%d"),
        now.strftime("%A"),
        video_format,
        topic,
        preset,
        renderer,
        status,
        title,
        youtube_url or "",
        drive_url or "",
        str(views),
        notes[:200],
    ]

    try:
        service = build("sheets", "v4", credentials=creds)
        _ensure_sheet_headers(service, spreadsheet_id, tab)
        if sheet_task and sheet_task.get("row_num"):
            row_num = sheet_task["row_num"]
            service.spreadsheets().values().update(
                spreadsheetId=spreadsheet_id,
                range=f"'{tab}'!A{row_num}:L{row_num}",
                valueInputOption="USER_ENTERED",
                body={"values": [values]},
            ).execute()
            print(f"[Sheets] Updated row {row_num} ({status}).")
        else:
            service.spreadsheets().values().append(
                spreadsheetId=spreadsheet_id,
                range=f"'{tab}'!A:L",
                valueInputOption="USER_ENTERED",
                insertDataOption="INSERT_ROWS",
                body={"values": [values]},
            ).execute()
            print(f"[Sheets] Appended new row ({status}).")
        return True
    except Exception as exc:
        print(f"[Sheets WARNING] Could not write result: {exc}")
        return False


# ---------------------------------------------------------------------------
# 2. Google Drive — Zero-Local-Storage Cloud Backup
# ---------------------------------------------------------------------------

def upload_to_drive(
    video_path: Path,
    thumbnail_path: Path | None,
    title: str,
    video_format: str,
) -> str | None:
    """Upload rendered MP4 (and thumbnail) to Google Drive and return the video share link."""
    folder_id = os.environ.get("GOOGLE_DRIVE_FOLDER_ID", "").strip()
    creds = _get_oauth_creds(["https://www.googleapis.com/auth/drive.file"]) or _get_service_account_creds(["https://www.googleapis.com/auth/drive.file"])
    if not folder_id or creds is None:
        print("[Drive] GOOGLE_DRIVE_FOLDER_ID or credentials not set; skipping Drive backup.")
        return None

    try:
        drive = build("drive", "v3", credentials=creds)
        safe_title = "".join(c for c in title if c.isalnum() or c in " -_").strip()[:60] or "arumbugal"
        date_tag = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")

        video_meta = {
            "name": f"{date_tag}_{video_format}_{safe_title}.mp4",
            "parents": [folder_id],
        }
        media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True)
        uploaded = drive.files().create(
            body=video_meta,
            media_body=media,
            fields="id, webViewLink",
        ).execute()
        drive_url = uploaded.get("webViewLink") or f"https://drive.google.com/file/d/{uploaded['id']}/view"
        print(f"[Drive] Video backed up: {drive_url}")

        if thumbnail_path and thumbnail_path.exists():
            thumb_meta = {
                "name": f"{date_tag}_{video_format}_{safe_title}_thumb.jpg",
                "parents": [folder_id],
            }
            thumb_media = MediaFileUpload(str(thumbnail_path), mimetype="image/jpeg", resumable=False)
            drive.files().create(body=thumb_meta, media_body=thumb_media, fields="id").execute()
            print("[Drive] Thumbnail backed up.")

        return drive_url
    except Exception as exc:
        print(f"[Drive WARNING] Upload failed: {exc}")
        return None


# ---------------------------------------------------------------------------
# 3. YouTube / Google Analytics — Data Feedback Loop
# ---------------------------------------------------------------------------

def fetch_channel_analytics(max_videos: int = 10) -> dict[str, Any]:
    """Fetch recent channel video stats via YouTube Data API v3 (+ optional Analytics v2).

    Returns a dict containing:
    - summary_text: Telegram-ready HTML report
    - insights_prompt: Plain text guidance fed into generate_content.py for the next story topic
    - total_views: int
    """
    creds = _get_oauth_creds(
        [
            "https://www.googleapis.com/auth/youtube.readonly",
            "https://www.googleapis.com/auth/yt-analytics.readonly",
        ]
    )
    if creds is None:
        return {
            "summary_text": "<i>Analytics skipped (add YouTube OAuth secrets to enable).</i>",
            "insights_prompt": "",
            "total_views": 0,
        }

    try:
        youtube = build("youtube", "v3", credentials=creds)
        ch_resp = youtube.channels().list(part="contentDetails,statistics", mine=True).execute()
        items = ch_resp.get("items", [])
        if not items:
            return {"summary_text": "<i>No YouTube channel found for token.</i>", "insights_prompt": "", "total_views": 0}

        stats = items[0].get("statistics", {})
        uploads_playlist = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        subs = int(stats.get("subscriberCount", 0))
        total_views = int(stats.get("viewCount", 0))

        pl_resp = youtube.playlistItems().list(
            part="contentDetails",
            playlistId=uploads_playlist,
            maxResults=max_videos,
        ).execute()
        video_ids = [i["contentDetails"]["videoId"] for i in pl_resp.get("items", [])]

        videos_ranked: list[dict[str, Any]] = []
        if video_ids:
            v_resp = youtube.videos().list(
                part="snippet,statistics",
                id=",".join(video_ids),
            ).execute()
            for v in v_resp.get("items", []):
                vs = v.get("statistics", {})
                videos_ranked.append(
                    {
                        "id": v["id"],
                        "title": v["snippet"].get("title", "Untitled"),
                        "views": int(vs.get("viewCount", 0)),
                        "likes": int(vs.get("likeCount", 0)),
                        "comments": int(vs.get("commentCount", 0)),
                    }
                )
            videos_ranked.sort(key=lambda x: x["views"], reverse=True)

        # Optional: 28-day watch time from YouTube Analytics API v2
        watch_line = ""
        try:
            yta = build("youtubeAnalytics", "v2", credentials=creds)
            end_d = dt.date.today().isoformat()
            start_d = (dt.date.today() - dt.timedelta(days=28)).isoformat()
            rep = yta.reports().query(
                ids="channel==MINE",
                startDate=start_d,
                endDate=end_d,
                metrics="views,estimatedMinutesWatched,averageViewDuration",
            ).execute()
            if rep.get("rows"):
                r_views, r_mins, r_avg = rep["rows"][0]
                watch_line = f"\n28d Watch Time: <b>{int(r_mins)} min</b> | Avg View: <b>{int(r_avg)}s</b>"
        except Exception:
            pass

        top_lines = []
        top_titles = []
        for idx, vid in enumerate(videos_ranked[:3], start=1):
            top_lines.append(f"{idx}. {vid['title'][:42]} — <b>{vid['views']}</b> views, {vid['likes']} likes")
            top_titles.append(f"{vid['title']} ({vid['views']} views, {vid['likes']} likes)")

        summary_html = (
            f"<b>Channel Analytics Update</b>\n"
            f"Subscribers: <b>{subs}</b> | Total Views: <b>{total_views}</b>"
            f"{watch_line}"
        )
        if top_lines:
            summary_html += "\n\n<b>Top Recent Videos:</b>\n" + "\n".join(top_lines)

        insights_prompt = ""
        if top_titles:
            insights_prompt = (
                "Recent top-performing videos on the Arumbugal channel: "
                + "; ".join(top_titles)
                + ". Create a NEW, original story topic inspired by the themes/energy of the top performers without repeating them."
            )

        return {
            "summary_text": summary_html,
            "insights_prompt": insights_prompt,
            "total_views": total_views,
        }
    except Exception as exc:
        print(f"[Analytics WARNING] Could not fetch analytics: {exc}")
        return {
            "summary_text": f"<i>Analytics check failed: {str(exc)[:180]}</i>",
            "insights_prompt": "",
            "total_views": 0,
        }
