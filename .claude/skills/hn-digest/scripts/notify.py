#!/usr/bin/env python3
"""
Announce a published edition: Bark, Telegram, Discord.

Runs in the publish job, after the edition is on main. A channel whose secrets
are not set is skipped. A channel that is set and delivers nothing makes this
exit 1: a dead channel looks exactly like a quiet one until someone checks.

  notify.py /tmp/digest.json            # reads DIGEST_DATE and the channel secrets
  notify.py /tmp/digest.json --dry-run  # prints the messages, sends nothing
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from org2html import SITE_URL, edition_path, story_anchor

ICON = "https://raw.githubusercontent.com/thevibeworks/claude-reads-hn/main/icon.png"
TELEGRAM_API = os.environ.get("TELEGRAM_API", "https://api.telegram.org")
ATTEMPTS = 3


def post(url: str, payload: dict) -> tuple[int, dict]:
    """POST JSON. Returns (status, reply); status 0 means no answer."""
    req = urllib.request.Request(
        url, json.dumps(payload).encode(),
        {"Content-Type": "application/json", "User-Agent": "claude-reads-hn"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    except OSError:
        return 0, {}  # the URL holds a secret, so the exception is not printed
    try:
        reply = json.loads(raw)
    except ValueError:
        reply = {}
    return status, reply if isinstance(reply, dict) else {}


def deliver(name: str, url: str, payload: dict) -> bool:
    """Send one message, retrying what can pass on its own: 429, 5xx, no answer."""
    for attempt in range(1, ATTEMPTS + 1):
        status, reply = post(url, payload)
        # Bark reports an unknown device in the body as well as in the status.
        if 200 <= status < 300 and reply.get("code", 200) == 200:
            return True
        if status and status != 429 and status < 500:
            break
        if attempt < ATTEMPTS:
            wait = (reply.get("parameters") or {}).get("retry_after") or 2 * attempt
            time.sleep(min(float(wait), 30))
    why = reply.get("description") or reply.get("message") or "no reason given"
    print(f"::warning::{name}: not delivered, HTTP {status or 'no answer'}: {why}")
    return False


def bark_keys(devices: str) -> list[str]:
    """Same format as barkme-mcp-server: "iPhone:key1,iPad:key2" or "key1,key2"."""
    return [k for k in (d.rpartition(":")[2].strip() for d in devices.split(",")) if k]


def bark_message(d: dict) -> dict:
    return {"title": d["vibe"], "body": f"{len(d['stories'])} stories curated",
            "url": SITE_URL, "group": "Claude HN Digest", "icon": ICON}


def telegram_messages(d: dict) -> list[str]:
    page = f"{SITE_URL}/{edition_path(d)}"
    text = lambda s: escape(s, quote=False)
    return [
        f"<b>{text(s['title'])}</b>\n\n{text(s['tldr'])}\n\n<i>Take: {text(s['take'])}</i>\n\n"
        f'<a href="{page}#{story_anchor(s["id"], d["date"])}">Read →</a> | '
        f'<a href="{escape(s["hn_url"])}">HN</a>'
        for s in d["stories"]
    ]


def discord_message(d: dict) -> dict:
    page = f"{SITE_URL}/{edition_path(d)}"
    lines = [f"• [{s['title']}]({page}#{story_anchor(s['id'], d['date'])}) - {s['tldr']}"
             for s in d["stories"]]
    room = 4096 // len(lines) - 1  # Discord's limit on an embed description
    return {"embeds": [{
        "title": d["vibe"][:256],
        "description": "\n".join(x if len(x) <= room else x[:room - 1] + "…" for x in lines),
        "url": SITE_URL, "color": 16737280,
        "footer": {"text": "Claude Reads HN • 4x daily"}}]}


def main() -> int:
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    if len(args) != 1:
        print("usage: notify.py digest.json [--dry-run]", file=sys.stderr)
        return 2
    d = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    d["date"] = os.environ.get("DIGEST_DATE") or d["date"]
    if "--dry-run" in sys.argv:
        print(json.dumps({"bark": bark_message(d), "telegram": telegram_messages(d),
                          "discord": discord_message(d)}, ensure_ascii=False, indent=2))
        return 0

    env = lambda k: os.environ.get(k, "").strip()
    sent: dict[str, list[bool]] = {}
    if env("BARK_SERVER") and env("BARK_DEVICES"):
        url = env("BARK_SERVER").rstrip("/") + "/push"
        sent["bark"] = [deliver(f"bark device {i}", url, {"device_key": k, **bark_message(d)})
                        for i, k in enumerate(bark_keys(env("BARK_DEVICES")), 1)]
    if env("TG_BOT_TOKEN") and env("TG_CHANNEL_ID"):
        url = f"{TELEGRAM_API}/bot{env('TG_BOT_TOKEN')}/sendMessage"
        sent["telegram"] = []
        for i, text in enumerate(telegram_messages(d), 1):
            sent["telegram"].append(deliver(f"telegram message {i}", url, {
                "chat_id": env("TG_CHANNEL_ID"), "parse_mode": "HTML", "text": text}))
            time.sleep(1)  # Telegram allows about one message a second per chat
    if env("DISCORD_WEBHOOK_URL"):
        sent["discord"] = [deliver("discord", env("DISCORD_WEBHOOK_URL"), discord_message(d))]

    for name, results in sent.items():
        print(f"{name}: {sum(results)}/{len(results)} delivered")
    dead = [name for name, results in sent.items() if not any(results)]
    if dead:
        print(f"::error::nothing was delivered on: {', '.join(dead)}")
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a") as f:
                f.write(f"note=the edition is live, but nothing was delivered on: {', '.join(dead)}\n")
    return 1 if dead else 0


if __name__ == "__main__":
    sys.exit(main())
