"""Scheduled jobs: morning wake-up, prayer notifications, daily summary,
random motivation, reminders, daily reset. Uses PTB JobQueue."""
import asyncio
import datetime as dt
import logging
import random

from telegram.constants import ParseMode

import config
import database as db
import prayer
import ai
import keyboards as kb
from util import safe_send, owner_id

log = logging.getLogger("jobs")


def _time(hhmm):
    h, m = map(int, hhmm.split(":"))
    return dt.time(hour=h, minute=m, tzinfo=config.TZ)


def _activity():
    """off | low | normal | high — насколько часто ИИ пишет сам."""
    return ai.activity_level()


# ---------------- job callbacks ----------------
async def morning_job(context):
    oid = owner_id()
    if not oid:
        return
    msg = await asyncio.to_thread(ai.morning_message)
    times = await asyncio.to_thread(prayer.format_times)
    text = f"🌅 *Доброе утро, {config.OWNER_NAME}!*\n\n" + msg + "\n\n" + times
    tasks = db.list_tasks()
    if tasks:
        text += "\n\n📋 *Сегодня:*\n" + "\n".join(f"• {t['title']}" for t in tasks[:7])
    await safe_send(context.bot, oid, text, parse_mode=ParseMode.MARKDOWN)
    schedule_today_prayers(context)
    schedule_random_motivation(context)


async def summary_job(context):
    oid = owner_id()
    if not oid:
        return
    today = config.today().isoformat()
    ps = db.prayer_status_today(today)
    prayed = sum(1 for v in ps.values() if v == "prayed")
    spent = db.expenses_sum_today()
    hs = db.habits_today(today)
    done_habits = sum(1 for v in hs.values() if v)
    tasks = db.list_tasks()
    done_tasks = [t for t in db.list_tasks(include_done=True) if t["done"]]
    advice = await asyncio.to_thread(ai.daily_advice)
    text = (
        f"📊 *Итоги дня — {today}*\n\n"
        f"🕌 Намаз: *{prayed}/5*\n"
        f"💪 Привычки: *{done_habits}/{len(config.HABITS)}*\n"
        f"💸 Потрачено: *{spent:.0f}*\n"
        f"✅ Открытых задач: *{len(tasks)}*\n\n"
        f"🧠 {advice}\n\n"
        f"_Заполни трекер: /tracker_"
    )
    await safe_send(context.bot, oid, text, parse_mode=ParseMode.MARKDOWN,
                    disable_notification=True)


async def prayer_notify_job(context):
    oid = owner_id()
    if not oid:
        return
    p = context.job.data
    times = await asyncio.to_thread(prayer.get_times)
    # При активности normal/high — ИИ сам заводит тёплый разговор про намаз
    if _activity() in ("normal", "high"):
        try:
            convo = await asyncio.to_thread(ai.prayer_conversation, p)
            if convo:
                await safe_send(context.bot, oid, "🕌 " + convo, parse_mode=ParseMode.MARKDOWN)
        except Exception as e:  # noqa
            log.warning("prayer convo failed: %s", e)
    text = (f"🕌 *Время намаза {config.PRAYER_TJ[p]}* настало!\n"
            f"`{times.get(p,'')}` — {prayer.location_label()}\n\nТы помолилась?")
    await safe_send(context.bot, oid, text, parse_mode=ParseMode.MARKDOWN,
                    reply_markup=kb.prayer_buttons(p))


async def random_motivation_job(context):
    oid = owner_id()
    if not oid:
        return
    motiv = await asyncio.to_thread(ai.random_motivation)
    await safe_send(context.bot, oid, "💡 " + motiv)


async def random_idea_job(context):
    oid = owner_id()
    if not oid:
        return
    idea = await asyncio.to_thread(ai.random_idea)
    await safe_send(context.bot, oid, "🌱 " + idea)


async def proactive_nudge_job(context):
    """Проактивно: «сделай сегодня вот это», исходя из задач/трекеров."""
    oid = owner_id()
    if not oid:
        return
    try:
        nudge = await asyncio.to_thread(ai.proactive_nudge)
    except Exception as e:  # noqa
        log.warning("nudge failed: %s", e)
        return
    if nudge:
        await safe_send(context.bot, oid, "📌 " + nudge)


# ---- prayer nag: ask 10 min after each prayer, repeat until next prayer ----
def _nag_boundary(p, now):
    """Datetime until which we keep nagging for prayer p."""
    idx = config.PRAYERS.index(p)
    times = prayer.get_times(now.date())
    if idx < len(config.PRAYERS) - 1:
        nxt = config.PRAYERS[idx + 1]
        hh, mm = map(int, times[nxt].split(":"))
        return now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    return now.replace(hour=23, minute=50, second=0, microsecond=0)


async def prayer_nag_job(context):
    oid = owner_id()
    if not oid:
        return
    p = context.job.data
    today = config.today().isoformat()
    status = db.prayer_status_today(today)
    if status.get(p):           # already answered → stop
        return
    now = dt.datetime.now(config.TZ)
    boundary = _nag_boundary(p, now)
    if now >= boundary:
        return
    cnt = db.counter_inc(f"praynag:{today}:{p}")
    if cnt > 3:
        # escalate: harsh, manly, amr-bil-maruf
        stats = db.prayer_stats((now.date() - dt.timedelta(days=2)).isoformat(), today)
        missed = sum((s["total"] - s["prayed"]) for s in stats)
        text = await asyncio.to_thread(ai.harsh_prayer_push, p, cnt, missed)
        text = "🔥 " + text
    else:
        text = f"🕌 Намаз *{config.PRAYER_TJ[p]}* уже прочитала? ({cnt}/...)"
    await safe_send(context.bot, oid, text, parse_mode=ParseMode.MARKDOWN,
                    reply_markup=kb.prayer_buttons(p))
    # reschedule in 15 min if still before boundary
    nxt = now + dt.timedelta(minutes=15)
    if nxt < boundary:
        context.job_queue.run_once(prayer_nag_job, nxt, data=p, name=f"praynag_{p}")


# ---- income demand: 18:00, repeat every 20 min until 23:50 if not added ----
async def income_demand_job(context):
    oid = owner_id()
    if not oid:
        return
    if db.income_sum_today() > 0:       # already logged today → stop
        return
    now = dt.datetime.now(config.TZ)
    end = now.replace(hour=23, minute=50, second=0, microsecond=0)
    if now >= end:
        return
    today = config.today().isoformat()
    cnt = db.counter_inc(f"incnag:{today}")
    if cnt > 2:
        text = "🔥 " + await asyncio.to_thread(ai.harsh_income_push, cnt)
    else:
        text = ("💰 *Запиши сегодняшний доход!*\n"
                "Сколько получилось? Например: `/income 100 P2P`\n"
                "Если дохода пока не было — ничего страшного 💛")
    await safe_send(context.bot, oid, text, parse_mode=ParseMode.MARKDOWN)
    nxt = now + dt.timedelta(minutes=20)
    if nxt < end:
        context.job_queue.run_once(income_demand_job, nxt, name="income_demand")


async def reminder_job(context):
    oid = owner_id()
    if not oid:
        return
    data = context.job.data
    rid = data["id"]
    await safe_send(context.bot, oid, f"⏰ *Напоминание:* {data['text']}",
                    parse_mode=ParseMode.MARKDOWN,
                    reply_markup=kb.reminder_done_buttons(rid))
    rep = data.get("repeat", "none")
    if rep == "none":
        db.deactivate_reminder(rid)
    else:
        delta = dt.timedelta(days=1 if rep == "daily" else 7)
        nxt = dt.datetime.fromisoformat(data["fire_ts"]) + delta
        db.update_reminder_fire(rid, nxt.isoformat())
        schedule_reminder(context.job_queue, rid, data["text"], nxt, rep)


async def process_recurring_income(context):
    """Начислить повторяющиеся доходы, которым пришёл срок в этом месяце."""
    oid = owner_id()
    today = config.today()
    ym = today.strftime("%Y-%m")
    added = []
    for r in db.due_recurring_income(today):
        db.add_income(r["amount"], source=r["source"] or "Регулярный доход",
                      currency=r["currency"], account_id=r["account_id"],
                      created_by="auto")
        db.mark_recurring_added(r["id"], ym)
        added.append(r)
    if added and oid:
        import money
        lines = ["💰 *Регулярный доход начислен автоматически:*"]
        for r in added:
            lines.append(f"• {money.fmt(r['amount'], r['currency'])} — {r['source'] or 'доход'}")
        await safe_send(context.bot, oid, "\n".join(lines), parse_mode=ParseMode.MARKDOWN)


async def daily_reset_job(context):
    db.reset_daily_tasks()
    db.clear_counters()
    await process_recurring_income(context)
    schedule_today_prayers(context)
    schedule_random_motivation(context)


# ---------------- scheduling helpers ----------------
def schedule_today_prayers(context):
    jq = context.job_queue
    for j in jq.get_jobs_by_name("prayer_notify"):
        j.schedule_removal()
    now = dt.datetime.now(config.TZ)
    today = now.date().isoformat()
    status = db.prayer_status_today(today)
    times = prayer.get_times(now.date())
    for p in config.PRAYERS:
        for j in jq.get_jobs_by_name(f"praynag_{p}"):
            j.schedule_removal()
        try:
            hh, mm = map(int, times[p].split(":"))
        except Exception:
            continue
        when = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if when > now:
            jq.run_once(prayer_notify_job, when, data=p, name="prayer_notify")
        # nag check 10 min after prayer time, until next prayer
        nag_start = when + dt.timedelta(minutes=10)
        if nag_start <= now:
            boundary = _nag_boundary(p, now)
            nag_start = now + dt.timedelta(minutes=1) if (now < boundary and not status.get(p)) else None
        if nag_start:
            jq.run_once(prayer_nag_job, nag_start, data=p, name=f"praynag_{p}")


def schedule_random_motivation(context):
    jq = context.job_queue
    for nm in ("random_motiv", "random_idea", "nudge", "nudge2"):
        for j in jq.get_jobs_by_name(nm):
            j.schedule_removal()
    level = _activity()
    if level == "off":
        return
    now = dt.datetime.now(config.TZ)
    # набор проактивных сообщений зависит от уровня активности
    plan = {
        "low":    [(random_motivation_job, "random_motiv", 11, 13)],
        "normal": [(random_motivation_job, "random_motiv", 10, 14),
                   (random_idea_job, "random_idea", 15, 19),
                   (proactive_nudge_job, "nudge", 16, 18)],
        "high":   [(random_motivation_job, "random_motiv", 9, 12),
                   (random_idea_job, "random_idea", 13, 16),
                   (proactive_nudge_job, "nudge", 11, 13),
                   (proactive_nudge_job, "nudge2", 17, 20)],
    }.get(level, [])
    for cb, nm, lo, hi in plan:
        when = now.replace(hour=random.randint(lo, hi), minute=random.randint(0, 59),
                           second=0, microsecond=0)
        if when > now:
            jq.run_once(cb, when, name=nm)


def schedule_reminder(jq, rid, text, fire_dt, repeat="none"):
    if fire_dt.tzinfo is None:
        fire_dt = fire_dt.replace(tzinfo=config.TZ)
    jq.run_once(reminder_job, fire_dt,
                data={"id": rid, "text": text, "repeat": repeat, "fire_ts": fire_dt.isoformat()},
                name=f"reminder_{rid}")


def restore_reminders(jq):
    now = dt.datetime.now(config.TZ)
    for r in db.active_reminders():
        fire = dt.datetime.fromisoformat(r["fire_ts"])
        if fire.tzinfo is None:
            fire = fire.replace(tzinfo=config.TZ)
        if fire <= now:
            if r["repeat"] == "none":
                continue
            # roll forward past times
            delta = dt.timedelta(days=1 if r["repeat"] == "daily" else 7)
            while fire <= now:
                fire += delta
            db.update_reminder_fire(r["id"], fire.isoformat())
        schedule_reminder(jq, r["id"], r["text"], fire, r["repeat"])


async def _boot_prayers(context):
    schedule_today_prayers(context)


async def _boot_motiv(context):
    schedule_random_motivation(context)


async def _boot_income(context):
    """If restarted inside the income-demand window and nothing logged, resume nagging."""
    now = dt.datetime.now(config.TZ)
    h, m = map(int, config.INCOME_TIME.split(":"))
    start = now.replace(hour=h, minute=m, second=0, microsecond=0)
    end = now.replace(hour=23, minute=50, second=0, microsecond=0)
    if start <= now < end and db.income_sum_today() <= 0:
        context.job_queue.run_once(income_demand_job, 5, name="income_demand")


def setup_jobs(application):
    jq = application.job_queue
    jq.run_daily(morning_job, _time(config.MORNING_TIME), name="morning")
    jq.run_daily(summary_job, _time(config.SUMMARY_TIME), name="summary")
    jq.run_daily(income_demand_job, _time(config.INCOME_TIME), name="income_demand")
    jq.run_daily(daily_reset_job, dt.time(0, 5, tzinfo=config.TZ), name="daily_reset")
    restore_reminders(jq)
    # schedule today's prayers + motivation immediately on startup
    jq.run_once(_boot_prayers, 2, name="boot_prayers")
    jq.run_once(_boot_motiv, 3, name="boot_motiv")
    jq.run_once(_boot_income, 4, name="boot_income")
    jq.run_once(process_recurring_income, 6, name="boot_recurring")
