"""Analytics for HayotBot — trackers, prayer and tasks.

Pure read-only computations over the database. Kept separate from the data
layer so both the bot (text replies) and the Excel reports can reuse them.
"""
import datetime as dt
from collections import defaultdict

import config
import database as db


# ───────────────────────── trackers ─────────────────────────
def _habit_days(habit_key):
    """Sorted list of (date, done) for a habit, oldest→newest."""
    rows = [r for r in db.all_habits() if r["habit"] == habit_key]
    return [(dt.date.fromisoformat(r["day"]), int(r["done"])) for r in
            sorted(rows, key=lambda r: r["day"])]


def _streaks(done_days):
    """Given a set of dates that were 'done', return (current, longest).

    current = consecutive done-days ending today (or yesterday if today blank).
    longest = longest run of consecutive calendar days marked done.
    """
    if not done_days:
        return 0, 0
    s = set(done_days)
    today = config.today()
    # current streak: walk back from today (allow today to be unmarked yet)
    cur = 0
    d = today if today in s else today - dt.timedelta(days=1)
    while d in s:
        cur += 1
        d -= dt.timedelta(days=1)
    # longest streak
    longest = 0
    for day in s:
        if (day - dt.timedelta(days=1)) not in s:   # start of a run
            run, n = day, 0
            while run in s:
                n += 1
                run += dt.timedelta(days=1)
            longest = max(longest, n)
    return cur, longest


def tracker_stats(habit_key):
    """Counts over 30/60/90 days, streaks and completion rate for one habit."""
    days = _habit_days(habit_key)
    today = config.today()
    out = {"done30": 0, "done60": 0, "done90": 0,
           "seen30": 0, "seen60": 0, "seen90": 0,
           "total_done": 0, "total_seen": 0,
           "current_streak": 0, "longest_streak": 0, "completion_rate": 0}
    done_dates = []
    for day, done in days:
        out["total_seen"] += 1
        age = (today - day).days
        if done:
            out["total_done"] += 1
            done_dates.append(day)
        for win in (30, 60, 90):
            if age < win:
                out[f"seen{win}"] += 1
                if done:
                    out[f"done{win}"] += 1
    out["current_streak"], out["longest_streak"] = _streaks(done_dates)
    if out["total_seen"]:
        out["completion_rate"] = round(100 * out["total_done"] / out["total_seen"])
    return out


def all_tracker_stats():
    """{key: (label, stats)} for built-in + custom habits that have data."""
    labels = dict(config.HABITS)
    labels.update(db.list_custom_habits())
    seen = {r["habit"] for r in db.all_habits()}
    out = {}
    for key in list(labels) + [k for k in seen if k not in labels]:
        if key in seen:
            out[key] = (labels.get(key, key), tracker_stats(key))
    return out


# ───────────────────────── prayer ─────────────────────────
def prayer_completion(period="month"):
    """Return {prayed, total, pct} for the given period (week/month/year/all)."""
    today = config.today()
    if period == "week":
        start = (today - dt.timedelta(days=6)).isoformat()
    elif period == "month":
        start = today.replace(day=1).isoformat()
    elif period == "year":
        start = today.replace(month=1, day=1).isoformat()
    else:
        start = "0000-00-00"
    stats = db.prayer_stats(start, today.isoformat())
    prayed = sum(s["prayed"] for s in stats)
    total = sum(s["total"] for s in stats)
    pct = round(100 * prayed / total) if total else 0
    return {"prayed": prayed, "total": total, "pct": pct}


def prayer_by_name(period="all"):
    """Per-prayer prayed/total over a period — for dashboards."""
    today = config.today()
    if period == "week":
        start = (today - dt.timedelta(days=6)).isoformat()
    elif period == "month":
        start = today.replace(day=1).isoformat()
    elif period == "year":
        start = today.replace(month=1, day=1).isoformat()
    else:
        start = "0000-00-00"
    out = {p: [0, 0] for p in config.PRAYERS}
    for r in db.all_prayer_log():
        if r["day"] < start:
            continue
        if r["prayer"] in out:
            out[r["prayer"]][1] += 1
            if r["status"] == "prayed":
                out[r["prayer"]][0] += 1
    return out


# ───────────────────────── tasks ─────────────────────────
def task_stats():
    """Completed / pending / cancelled / in-progress counts, rates, avg daily."""
    tasks = db.all_tasks()
    by_status = defaultdict(int)
    for t in tasks:
        st = t["status"] if "status" in t.keys() and t["status"] else (
            "completed" if t["done"] else "pending")
        by_status[st] += 1
    total = len(tasks)
    completed = by_status["completed"]
    finished = completed + by_status["cancelled"]
    rate = round(100 * completed / finished) if finished else 0
    # average tasks created per active day
    days = {(t["created_ts"] or "")[:10] for t in tasks if t["created_ts"]}
    avg_daily = round(total / len(days), 1) if days else 0
    return {
        "total": total,
        "completed": completed,
        "pending": by_status["pending"],
        "in_progress": by_status["in_progress"],
        "cancelled": by_status["cancelled"],
        "completion_rate": rate,
        "avg_daily": avg_daily,
    }
