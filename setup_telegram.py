"""
Telegram Setup Wizard
Run this once to configure your Telegram bot credentials in config.json.

Steps:
  1. Open Telegram → search @BotFather → send /newbot
  2. Copy the bot token BotFather gives you
  3. Start a chat with your new bot (press Start)
  4. Run this script and follow the prompts
"""

import json
import os
import sys

CONFIG_FILE = "config.json"


def _load_config() -> dict:
    if not os.path.exists(CONFIG_FILE):
        print(f"ERROR: {CONFIG_FILE} not found. Run from the DailyScanner folder.")
        sys.exit(1)
    with open(CONFIG_FILE, encoding="utf-8") as fh:
        return json.load(fh)


def _save_config(config: dict) -> None:
    with open(CONFIG_FILE, "w", encoding="utf-8") as fh:
        json.dump(config, fh, indent=4)
    print(f"\n✅ Config saved to {CONFIG_FILE}")


def _get_chat_id(token: str) -> str | None:
    """Fetch the first available chat_id from recent bot updates."""
    try:
        import requests
    except ImportError:
        print("ERROR: 'requests' library missing. Run: pip install requests")
        return None

    url = f"https://api.telegram.org/bot{token}/getUpdates"
    try:
        resp = requests.get(url, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        updates = data.get("result", [])
        if not updates:
            return None
        # Return the chat_id from the most recent message
        return str(updates[-1]["message"]["chat"]["id"])
    except Exception as exc:
        print(f"Could not fetch chat_id automatically: {exc}")
        return None


def _test_message(token: str, chat_id: str) -> bool:
    try:
        import requests
    except ImportError:
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": "✅ *Stock Scanner connected successfully!*\n\nYou will receive buy signals here every morning.",
        "parse_mode": "Markdown",
    }
    try:
        resp = requests.post(url, json=payload, timeout=10)
        return resp.json().get("ok", False)
    except Exception:
        return False


def main() -> None:
    print("=" * 55)
    print("  TELEGRAM BOT SETUP WIZARD — Daily Stock Scanner")
    print("=" * 55)
    print()
    print("BEFORE YOU CONTINUE:")
    print("  1. Open Telegram and search for  @BotFather")
    print("  2. Send  /newbot  and follow the steps")
    print("  3. Copy the API token BotFather gives you")
    print("  4. Open your new bot and press  Start")
    print()

    config = _load_config()

    # --- Token ---
    token = input("Paste your bot token here: ").strip()
    if not token or len(token) < 20:
        print("Invalid token. Exiting.")
        sys.exit(1)

    print("\nFetching your chat_id automatically…")
    chat_id = _get_chat_id(token)

    if chat_id:
        print(f"  Found chat_id: {chat_id}")
    else:
        print("  Could not detect chat_id automatically.")
        print("  Tip: Send any message to your bot first, then re-run this script.")
        chat_id = input("  Or enter your chat_id manually: ").strip()
        if not chat_id:
            print("No chat_id provided. Exiting.")
            sys.exit(1)

    # --- Persist ---
    config["telegram"]["bot_token"] = token
    config["telegram"]["chat_id"] = chat_id
    config["telegram"]["enabled"] = True
    _save_config(config)

    # --- Test ---
    print("\nSending test message to your Telegram…")
    if _test_message(token, chat_id):
        print("✅ Test message sent! Check your Telegram.")
    else:
        print("⚠️  Could not send test message. Check the token/chat_id and try again.")

    print("\nSetup complete! The scanner will now send signals to Telegram.")


if __name__ == "__main__":
    main()
