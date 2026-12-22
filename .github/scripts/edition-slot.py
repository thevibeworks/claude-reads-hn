#!/usr/bin/env python3
"""Decide which contracted edition slot, if any, this run should publish.

The repo promises four editions a day at fixed hours. Two things dispatch this
workflow: a Cloudflare Worker that fires on time, and GitHub's own `schedule:`,
which on this repo runs a median 4 hours late (28 scheduled runs, 2026-09-03..09,
min 0h19m, max 4h54m). The old gate deduped on "an edition already exists for
this UTC hour" plus a cap of four a day, and a 4-hour-late run collides with
neither: it lands in an empty hour, the count is still under the cap, so it
publishes. The two triggers then spent the day's four editions between 01:00 and
11:00 UTC and the evening slot got nothing -- zero editions after 11:00 UTC on
five consecutive days, while every run stayed green.

So identity moves from "when did this run happen" to "which slot is it filling".
Whoever arrives first fills a slot and everyone else for that slot is a no-op.

A scheduled run serves the slot its own cron line names (GitHub passes the line
as `github.event.schedule`), and falls back to the latest slot at or before now
only if its own is filled or forfeit. Flooring alone is not enough once the cron
is the only trigger: the Worker went silent after 2026-12-15 11:00Z, and from
then on a 06:00 cron that started at 11:41 claimed 11:00, the 11:00 cron then
found its slot taken, and 06:00 was never published -- three editions a day on
three of the next four days, every run green. A manual dispatch, or the Worker,
names no slot and serves the latest one.

A slot stays open until the end of its own UTC day, so no edition is ever filed
under the previous day: a 00:30 run must not fill yesterday's 16:00 slot with
today's front page. The bound was a flat 8 hours until 2026-12-21, when the 06:00
cron started 8.7h late and the 11:00 cron 9.1h late: each forfeited its own slot
and took the next one, and the 16:00 cron found nothing left to fill. Four green
runs, three editions.
"""

import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Keep in step with the `schedule:` block in hn-digest.yml and with the
# Cloudflare Worker's dispatch times: these hours are the published contract
# ("4x daily", 09:00/14:00/19:00/00:00 +8), and a trigger that fires for an hour
# no slot claims is a run that does nothing.
SLOTS = [int(h) for h in os.environ.get("EDITION_SLOTS", "1,6,11,16").split(",")]
DIGESTS = Path("digests")


def slot_for(now: datetime) -> datetime:
    """The latest contracted slot at or before `now`, wrapping to yesterday."""
    today = now.replace(minute=0, second=0, microsecond=0)
    candidates = [today.replace(hour=h) for h in SLOTS]
    candidates += [c - timedelta(days=1) for c in candidates]
    return max(c for c in candidates if c <= now)


def cron_slot(now: datetime, cron: str) -> datetime | None:
    """The slot named by the cron line that fired this run ("0 6 * * *"), if any."""
    fields = cron.split()
    if len(fields) != 5 or not fields[1].isdigit() or int(fields[1]) not in SLOTS:
        return None
    slot = now.replace(hour=int(fields[1]), minute=0, second=0, microsecond=0)
    return slot if slot <= now else slot - timedelta(days=1)


def published_slots(day: datetime) -> set[datetime]:
    """Slots already filled on `day`, by floor-assigning each edition's stamp.

    New editions are named for their slot, so the name alone would answer this.
    Editions written before this gate carry their wall-clock minute (0543, 1055),
    and a legacy file has to count against the slot it actually served or the
    cutover day publishes an extra edition.
    """
    filled = set()
    for path in sorted(DIGESTS.glob(f"{day:%Y/%m}/{day:%d}-*.org")):
        m = re.fullmatch(r"(\d{2})-(\d{2})(\d{2})", path.stem)
        if not m:
            continue
        stamp = day.replace(hour=int(m.group(2)), minute=int(m.group(3)))
        filled.add(slot_for(stamp))
    return filled


def choose(now: datetime, cron: str) -> datetime | None:
    """The first slot still open today: the cron's own, then the latest one."""
    candidates = [cron_slot(now, cron), slot_for(now)]
    for slot in dict.fromkeys(c for c in candidates if c):
        hours = (now - slot).total_seconds() / 3600
        if now.date() != slot.date():
            print(f"::warning::slot {slot:%Y-%m-%dT%H:%MZ} is forfeit: "
                  f"{hours:.1f}h late, its day is over")
        elif slot in published_slots(slot) | published_slots(slot + timedelta(days=1)):
            print(f"slot {slot:%Y-%m-%dT%H:%MZ} already published")
        else:
            print(f"slot {slot:%Y-%m-%dT%H:%MZ} is open ({hours:.1f}h late), publishing")
            return slot
    return None


def main() -> int:
    now = datetime.now(timezone.utc)
    cron = os.environ.get("SCHEDULE", "")
    print(f"now {now:%Y-%m-%dT%H:%MZ}; cron {cron or '(none)'}; slots {SLOTS}")
    slot = choose(now, cron)

    if slot is None:
        print("nothing to do")
        out = ["skip=true"]
    else:
        out = [
            "skip=false",
            f"digest_date={slot:%Y-%m-%dT%H:%M:00Z}",
            f"digest_path=digests/{slot:%Y/%m/%d-%H%M}.org",
            f"page_path=e/{slot:%Y/%m/%d-%H%M}.html",
            f"anchor={slot:%m%d%H%M}",
            f"display={slot:%Y-%m-%d %H:%M}",
        ]

    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a") as fh:
            fh.write("\n".join(out) + "\n")
    else:
        print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
