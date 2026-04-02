"""
Notification System — Desktop (Windows) and Telegram
"""

import logging
import subprocess
import sys
from typing import Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Desktop notifications
# ---------------------------------------------------------------------------

def send_desktop_notification(title: str, message: str, timeout: int = 15) -> None:
    """
    Send a Windows desktop toast notification.
    Tries plyer first, then falls back to a PowerShell balloon tip.
    """
    try:
        from plyer import notification  # type: ignore
        notification.notify(
            title=title,
            message=message,
            app_name="Stock Scanner",
            timeout=timeout,
        )
        logger.info("Desktop notification sent via plyer.")
        return
    except ImportError:
        logger.debug("plyer not available, trying PowerShell fallback.")
    except Exception as exc:
        logger.warning(f"plyer notification failed ({exc}), trying PowerShell fallback.")

    _powershell_notification(title, message, timeout)


def _powershell_notification(title: str, message: str, timeout_sec: int = 15) -> None:
    """PowerShell System.Windows.Forms balloon-tip (Windows only)."""
    # Sanitise strings — strip characters that could break the PS string literal
    def _clean(s: str) -> str:
        return s.replace('"', "'").replace('\n', ' ').replace('\r', '')

    safe_title = _clean(title)
    safe_msg = _clean(message)
    timeout_ms = timeout_sec * 1000

    ps_script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$icon = New-Object System.Windows.Forms.NotifyIcon; "
        "$icon.Icon = [System.Drawing.SystemIcons]::Information; "
        "$icon.Visible = $true; "
        f'$icon.ShowBalloonTip({timeout_ms}, "{safe_title}", "{safe_msg}", '
        "[System.Windows.Forms.ToolTipIcon]::Info); "
        "Start-Sleep -Seconds 3; "
        "$icon.Dispose()"
    )

    try:
        subprocess.Popen(
            ["powershell", "-WindowStyle", "Hidden", "-NoProfile", "-Command", ps_script],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        logger.info("Desktop notification sent via PowerShell.")
    except Exception as exc:
        logger.warning(f"PowerShell notification failed: {exc}")


# ---------------------------------------------------------------------------
# Telegram notifications
# ---------------------------------------------------------------------------

def send_telegram_message(
    token: str,
    chat_id: str,
    message: str,
    parse_mode: str = "Markdown",
) -> bool:
    """
    Send a message via Telegram Bot API.
    Returns True on success, False on failure.
    """
    try:
        import requests  # type: ignore
    except ImportError:
        logger.error("'requests' library not installed. Run: pip install requests")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"

    # Telegram message limit is 4096 chars
    if len(message) > 4000:
        message = message[:4000] + "\n…(truncated)"

    payload = {
        "chat_id": chat_id,
        "text": message,
        "parse_mode": parse_mode,
    }

    try:
        resp = requests.post(url, json=payload, timeout=15)
        resp.raise_for_status()
        data = resp.json()
        if data.get("ok"):
            logger.info("Telegram message sent successfully.")
            return True
        logger.error(f"Telegram API returned error: {data}")
        return False
    except requests.exceptions.ConnectionError:
        logger.error("Telegram: no internet connection.")
        return False
    except requests.exceptions.Timeout:
        logger.error("Telegram: request timed out.")
        return False
    except Exception as exc:
        logger.error(f"Telegram send failed: {exc}")
        return False
