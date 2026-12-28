"""Telegram mobile notification helper for Arumbugal.

Reads TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from environment variables.
Gracefully no-ops if Telegram secrets are not configured yet.
"""

from __future__ import annotations

import os
import sys
import requests


def send_telegram(message: str, parse_mode: str = "HTML") -> bool:
    """Send a status update message to the configured Telegram chat."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

    if not token or not chat_id:
        print(f"[Telegram skipped - secrets not set] {message}")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": message[:4000],
        "parse_mode": parse_mode,
        "disable_web_page_preview": False,
    }
    try:
        resp = requests.post(url, json=payload, timeout=20)
        resp.raise_for_status()
        print("[Telegram] Notification sent.")
        return True
    except Exception as exc:
        print(f"[Telegram ERROR] Failed to send notification: {exc}", file=sys.stderr)
        return False


if __name__ == "__main__":
    msg = " ".join(sys.argv[1:]).strip() or "Arumbugal pipeline update."
    send_telegram(msg)
