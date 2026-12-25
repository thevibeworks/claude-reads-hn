#!/usr/bin/env python3
"""
Check a curated digest JSON before it is published.

The curator reads the open web, so its output is untrusted input to the job
that pushes and notifies. This is the gate between the two. The curator runs
it on its own draft; the publish job runs it again from a clean checkout.

The rules are the shape every edition has had since 2026-10-01 (337 editions,
1685 stories), plus the two things the site builder relies on without checking:
ids are integers and links are http(s).

  check-digest.py /tmp/digest.json      # prints every problem, exits 1 if any
"""

import json
import re
import sys
from urllib.parse import urlsplit

STORIES = 5
LANGS = ("de", "es", "ja", "ko", "zh")
HN_ITEM = "https://news.ycombinator.com/item?id="
USER = re.compile(r"[\w-]+")
TAG = re.compile(r"#?[\w.+#-]+")


def is_int(v, low=0) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= low


def is_text(v) -> bool:
    return isinstance(v, str) and bool(v.strip())


def is_link(v) -> bool:
    if not isinstance(v, str) or re.search(r"\s", v):
        return False
    try:
        parts = urlsplit(v)
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.netloc)


def check_story(s, where: str) -> list[str]:
    if not isinstance(s, dict):
        return [f"{where}: not an object"]
    bad = []
    if not is_int(s.get("id"), 1):
        bad.append(f"{where}.id: want a positive integer, got {s.get('id')!r}")
    elif s.get("hn_url") != f"{HN_ITEM}{s['id']}":
        bad.append(f"{where}.hn_url: want {HN_ITEM}{s['id']}, got {s.get('hn_url')!r}")
    if not is_link(s.get("url")):
        bad.append(f"{where}.url: want an http(s) link, got {s.get('url')!r}")
    for k in ("points", "comments_count"):
        if not is_int(s.get(k)):
            bad.append(f"{where}.{k}: want an integer, got {s.get(k)!r}")
    for k in ("title", "tldr", "take"):
        if not is_text(s.get(k)):
            bad.append(f"{where}.{k}: missing or empty")
    if not (isinstance(s.get("by"), str) and USER.fullmatch(s["by"])):
        bad.append(f"{where}.by: want an HN username, got {s.get('by')!r}")

    tags = s.get("tags")
    if not isinstance(tags, list) or not tags:
        bad.append(f"{where}.tags: want a non-empty list")
    else:
        bad += [f"{where}.tags: {t!r} is not one word" for t in tags
                if not (isinstance(t, str) and TAG.fullmatch(t))]

    comments = s.get("comments")
    if not isinstance(comments, list) or not comments:
        bad.append(f"{where}.comments: want a non-empty list")
        comments = []
    for i, c in enumerate(comments):
        at = f"{where}.comments[{i}]"
        if not isinstance(c, dict):
            bad.append(f"{at}: not an object")
            continue
        # An absent id is fine, the site links to the thread instead.
        if c.get("id") is not None and not is_int(c["id"], 1):
            bad.append(f"{at}.id: want a positive integer, got {c['id']!r}")
        if not (isinstance(c.get("by"), str) and USER.fullmatch(c["by"])):
            bad.append(f"{at}.by: want an HN username, got {c.get('by')!r}")
        if not is_text(c.get("text")):
            bad.append(f"{at}.text: missing or empty")

    i18n = s.get("i18n") if isinstance(s.get("i18n"), dict) else {}
    if set(i18n) != set(LANGS):
        bad.append(f"{where}.i18n: want exactly {', '.join(LANGS)}, got {', '.join(sorted(i18n)) or 'nothing'}")
    for lang in LANGS:
        t = i18n.get(lang)
        if not isinstance(t, dict):
            continue
        bad += [f"{where}.i18n.{lang}.{k}: missing or empty"
                for k in ("title", "tldr", "take") if not is_text(t.get(k))]
        tc = t.get("comments")
        if not isinstance(tc, list) or len(tc) != len(comments) or not all(map(is_text, tc)):
            bad.append(f"{where}.i18n.{lang}.comments: want {len(comments)} translated comments, in order")
    return bad


def check(d) -> list[str]:
    if not isinstance(d, dict):
        return ["digest: not an object"]
    bad = []
    if not is_text(d.get("vibe")):
        bad.append("vibe: missing or empty")
    highlights = d.get("highlights")
    if not isinstance(highlights, list) or not highlights or not all(map(is_text, highlights)):
        bad.append("highlights: want a non-empty list of strings")
    stories = d.get("stories")
    if not isinstance(stories, list) or len(stories) != STORIES:
        bad.append(f"stories: want {STORIES}, got {len(stories) if isinstance(stories, list) else 'no list'}")
        stories = stories if isinstance(stories, list) else []
    for i, s in enumerate(stories):
        bad += check_story(s, f"stories[{i}]")
    ids = [s.get("id") for s in stories if isinstance(s, dict)]
    if len(set(map(str, ids))) != len(ids):
        bad.append(f"stories: the same id appears twice: {ids}")
    return bad


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: check-digest.py digest.json", file=sys.stderr)
        return 2
    try:
        with open(sys.argv[1], encoding="utf-8") as f:
            digest = json.load(f)
    except (OSError, ValueError) as e:
        print(f"{sys.argv[1]}: {e}", file=sys.stderr)
        return 1
    problems = check(digest)
    for p in problems:
        print(p, file=sys.stderr)
    if problems:
        return 1
    print(f"digest ok: {len(digest['stories'])} stories")
    return 0


if __name__ == "__main__":
    sys.exit(main())
