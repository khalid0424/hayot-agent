"""SQLite data layer for HayotBot. Thread-safe-ish single-connection with WAL."""
import sqlite3
import threading
from datetime import datetime, date
from contextlib import contextmanager

import config

_lock = threading.RLock()
_conn = None


def _connect():
    global _conn
    _conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
    _conn.row_factory = sqlite3.Row
    _conn.execute("PRAGMA journal_mode=WAL")
    _conn.execute("PRAGMA foreign_keys=ON")
    return _conn


@contextmanager
def cursor():
    with _lock:
        cur = _conn.cursor()
        try:
            yield cur
            _conn.commit()
        finally:
            cur.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    amount REAL NOT NULL,
    currency TEXT DEFAULT 'TJS',
    category TEXT DEFAULT 'дигар',
    note TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS income (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    amount REAL NOT NULL,
    currency TEXT DEFAULT 'USD',
    source TEXT DEFAULT '',
    note TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    category TEXT DEFAULT '',
    due_ts TEXT,
    repeat TEXT DEFAULT 'none',
    done INTEGER DEFAULT 0,
    priority TEXT DEFAULT 'normal',
    status TEXT DEFAULT 'pending',
    created_ts TEXT NOT NULL,
    done_ts TEXT
);
CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    fire_ts TEXT NOT NULL,
    repeat TEXT DEFAULT 'none',
    active INTEGER DEFAULT 1,
    created_ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS prayer_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    day TEXT NOT NULL,
    prayer TEXT NOT NULL,
    status TEXT NOT NULL,
    logged_ts TEXT NOT NULL,
    UNIQUE(day, prayer)
);
CREATE TABLE IF NOT EXISTS weight_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    day TEXT NOT NULL UNIQUE,
    weight REAL NOT NULL,
    logged_ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS habit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    day TEXT NOT NULL,
    habit TEXT NOT NULL,
    done INTEGER DEFAULT 1,
    logged_ts TEXT NOT NULL,
    UNIQUE(day, habit)
);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_memory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS counters (
    name TEXT PRIMARY KEY,
    value INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS custom_habits (
    key TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    created_ts TEXT
);
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    kind TEXT DEFAULT 'general',
    currency TEXT DEFAULT 'RUB',
    goal REAL DEFAULT 0,
    archived INTEGER DEFAULT 0,
    created_ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS account_tx (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    account_id INTEGER NOT NULL,
    amount REAL NOT NULL,
    currency TEXT DEFAULT 'RUB',
    kind TEXT DEFAULT 'deposit',
    note TEXT DEFAULT '',
    FOREIGN KEY(account_id) REFERENCES accounts(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    type TEXT NOT NULL,
    amount REAL NOT NULL,
    currency TEXT DEFAULT 'TJS',
    category TEXT DEFAULT '',
    account_id INTEGER,
    description TEXT DEFAULT '',
    tags TEXT DEFAULT '',
    created_by TEXT DEFAULT 'Khalid',
    created_ts TEXT NOT NULL,
    FOREIGN KEY(account_id) REFERENCES accounts(id) ON DELETE SET NULL
);
CREATE TABLE IF NOT EXISTS savings_goals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    target REAL NOT NULL,
    currency TEXT DEFAULT 'USD',
    saved REAL DEFAULT 0,
    account_id INTEGER,
    archived INTEGER DEFAULT 0,
    created_ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS profile (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    kind TEXT DEFAULT 'text',
    content TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reminder_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reminder_id INTEGER,
    text TEXT NOT NULL,
    status TEXT NOT NULL,
    fire_ts TEXT,
    logged_ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS health (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    category TEXT DEFAULT 'other',   -- doctor | analysis | hormones | medication | other
    content TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recurring_income (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    amount REAL NOT NULL,
    currency TEXT NOT NULL,
    source TEXT DEFAULT '',
    day INTEGER DEFAULT 1,           -- день месяца, когда начислять
    account_id INTEGER,
    active INTEGER DEFAULT 1,
    last_ym TEXT DEFAULT '',         -- 'YYYY-MM' последнего начисления
    created_ts TEXT
);
"""


def _migrate():
    """Idempotent schema upgrades for already-existing databases."""
    with cursor() as c:
        # legacy: account_id on the old split tables
        for table in ("expenses", "income"):
            cols = {r["name"] for r in c.execute(f"PRAGMA table_info({table})").fetchall()}
            if "account_id" not in cols:
                c.execute(f"ALTER TABLE {table} ADD COLUMN account_id INTEGER")
        # tasks: priority + status columns
        tcols = {r["name"] for r in c.execute("PRAGMA table_info(tasks)").fetchall()}
        if "priority" not in tcols:
            c.execute("ALTER TABLE tasks ADD COLUMN priority TEXT DEFAULT 'normal'")
        if "status" not in tcols:
            c.execute("ALTER TABLE tasks ADD COLUMN status TEXT DEFAULT 'pending'")
            c.execute("UPDATE tasks SET status='completed' WHERE done=1")
            c.execute("UPDATE tasks SET status='pending' WHERE done=0")
    _migrate_transactions()


def _migrate_transactions():
    """One-time copy of the old `income`/`expenses` rows into the unified
    `transactions` table. Guarded by a settings flag so it never double-runs.
    The old tables are kept intact for safety."""
    if get_setting("schema_v2_migrated") == "1":
        return
    with cursor() as c:
        # only migrate if there is actually something to copy and dest is empty
        dest = c.execute("SELECT COUNT(*) n FROM transactions").fetchone()["n"]
        if dest == 0:
            exp = c.execute("SELECT * FROM expenses ORDER BY ts").fetchall()
            for x in exp:
                c.execute(
                    "INSERT INTO transactions(ts,type,amount,currency,category,"
                    "account_id,description,tags,created_by,created_ts) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (x["ts"], "expense", x["amount"], x["currency"], x["category"],
                     x["account_id"] if "account_id" in x.keys() else None,
                     x["note"] or "", "", "Khalid", x["ts"]),
                )
            inc = c.execute("SELECT * FROM income ORDER BY ts").fetchall()
            for x in inc:
                c.execute(
                    "INSERT INTO transactions(ts,type,amount,currency,category,"
                    "account_id,description,tags,created_by,created_ts) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (x["ts"], "income", x["amount"], x["currency"], x["source"],
                     x["account_id"] if "account_id" in x.keys() else None,
                     x["note"] or "", "", "Khalid", x["ts"]),
                )
    set_setting("schema_v2_migrated", "1")


def init():
    _connect()
    with cursor() as c:
        c.executescript(SCHEMA)
    _migrate()


# ---------- settings ----------
def get_setting(key, default=None):
    with cursor() as c:
        row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default


def set_setting(key, value):
    with cursor() as c:
        c.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )


# ---------- transactions (unified income + expense) ----------
def add_transaction(type, amount, category="", description="", currency="TJS",
                    ts=None, account_id=None, tags="", created_by="Khalid"):
    now = datetime.now(config.TZ).isoformat()
    ts = ts or now
    with cursor() as c:
        c.execute(
            "INSERT INTO transactions(ts,type,amount,currency,category,account_id,"
            "description,tags,created_by,created_ts) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (ts, type, amount, currency, category, account_id, description,
             tags, created_by, now),
        )
        return c.lastrowid


def add_expense(amount, category="дигар", note="", currency="TJS", ts=None,
                account_id=None, tags="", created_by="Khalid"):
    return add_transaction("expense", amount, category=category, description=note,
                           currency=currency, ts=ts, account_id=account_id,
                           tags=tags, created_by=created_by)


def add_income(amount, source="", note="", currency="USD", ts=None,
               account_id=None, tags="", created_by="Khalid"):
    return add_transaction("income", amount, category=source, description=note,
                           currency=currency, ts=ts, account_id=account_id,
                           tags=tags, created_by=created_by)


def all_transactions():
    with cursor() as c:
        return c.execute("SELECT * FROM transactions ORDER BY ts").fetchall()


# ---------- recurring income (чтобы не вводить доход каждый раз) ----------
def add_recurring_income(amount, currency, source="", day=1, account_id=None):
    now = datetime.now(config.TZ).isoformat()
    with cursor() as c:
        c.execute(
            "INSERT INTO recurring_income(amount,currency,source,day,account_id,"
            "active,last_ym,created_ts) VALUES(?,?,?,?,?,1,'',?)",
            (float(amount), currency, source, int(day), account_id, now),
        )
        return c.lastrowid


def list_recurring_income(active_only=True):
    q = "SELECT * FROM recurring_income"
    if active_only:
        q += " WHERE active=1"
    q += " ORDER BY day, id"
    with cursor() as c:
        return c.execute(q).fetchall()


def delete_recurring_income(rid):
    with cursor() as c:
        c.execute("DELETE FROM recurring_income WHERE id=?", (rid,))


def mark_recurring_added(rid, ym):
    with cursor() as c:
        c.execute("UPDATE recurring_income SET last_ym=? WHERE id=?", (ym, rid))


def due_recurring_income(today=None):
    """Список повторяющихся доходов, которые пора начислить в этом месяце
    (день месяца наступил и в этом месяце ещё не начисляли)."""
    today = today or config.today()
    ym = today.strftime("%Y-%m")
    out = []
    for r in list_recurring_income(active_only=True):
        if today.day >= r["day"] and r["last_ym"] != ym:
            out.append(r)
    return out


def expenses_between(start_iso, end_iso):
    with cursor() as c:
        return c.execute(
            "SELECT *, description AS note FROM transactions "
            "WHERE type='expense' AND ts>=? AND ts<=? ORDER BY ts",
            (start_iso, end_iso),
        ).fetchall()


def expenses_sum_today():
    today = config.today().isoformat()
    with cursor() as c:
        row = c.execute(
            "SELECT COALESCE(SUM(amount),0) s FROM transactions "
            "WHERE type='expense' AND ts LIKE ?",
            (today + "%",),
        ).fetchone()
        return row["s"]


def expenses_by_category(start_iso, end_iso):
    with cursor() as c:
        return c.execute(
            "SELECT category, SUM(amount) total FROM transactions "
            "WHERE type='expense' AND ts>=? AND ts<=? GROUP BY category ORDER BY total DESC",
            (start_iso, end_iso),
        ).fetchall()


def all_expenses():
    """Compat: expense rows with `note` alias for old callers."""
    with cursor() as c:
        return c.execute(
            "SELECT *, description AS note FROM transactions "
            "WHERE type='expense' ORDER BY ts"
        ).fetchall()


def all_income():
    """Compat: income rows with `source`/`note` aliases for old callers."""
    with cursor() as c:
        return c.execute(
            "SELECT *, category AS source, description AS note FROM transactions "
            "WHERE type='income' ORDER BY ts"
        ).fetchall()


# ---------- tasks ----------
def add_task(title, category="", due_ts=None, repeat="none", priority="normal"):
    now = datetime.now(config.TZ).isoformat()
    with cursor() as c:
        c.execute(
            "INSERT INTO tasks(title,category,due_ts,repeat,priority,status,created_ts) "
            "VALUES(?,?,?,?,?,'pending',?)",
            (title, category, due_ts, repeat, priority, now),
        )
        return c.lastrowid


TASK_STATUSES = ["pending", "in_progress", "completed", "cancelled"]
TASK_STATUS_TJ = {
    "pending": "⬜ Кушод",
    "in_progress": "🔄 Дар ҷараён",
    "completed": "✅ Иҷро",
    "cancelled": "🚫 Бекор",
}
TASK_PRIORITY_TJ = {"high": "🔴 Баланд", "normal": "🟡 Миёна", "low": "🟢 Паст"}


def set_task_status(tid, status):
    """Set status and keep the legacy `done` flag + `done_ts` in sync."""
    now = datetime.now(config.TZ).isoformat()
    done = 1 if status == "completed" else 0
    done_ts = now if status == "completed" else None
    with cursor() as c:
        c.execute(
            "UPDATE tasks SET status=?, done=?, done_ts=? WHERE id=?",
            (status, done, done_ts, tid),
        )


def set_task_priority(tid, priority):
    with cursor() as c:
        c.execute("UPDATE tasks SET priority=? WHERE id=?", (priority, tid))


def cycle_task_status(tid):
    """Advance a task to the next status in the cycle; returns the new status."""
    t = get_task(tid)
    if not t:
        return None
    cur = t["status"] if "status" in t.keys() and t["status"] else "pending"
    nxt = TASK_STATUSES[(TASK_STATUSES.index(cur) + 1) % len(TASK_STATUSES)] \
        if cur in TASK_STATUSES else "pending"
    set_task_status(tid, nxt)
    return nxt


def tasks_between(start_iso, end_iso):
    with cursor() as c:
        return c.execute(
            "SELECT * FROM tasks WHERE created_ts>=? AND created_ts<=? ORDER BY created_ts",
            (start_iso, end_iso),
        ).fetchall()


def all_tasks():
    with cursor() as c:
        return c.execute("SELECT * FROM tasks ORDER BY created_ts").fetchall()


def list_tasks(include_done=False):
    q = "SELECT * FROM tasks"
    if not include_done:
        q += " WHERE done=0"
    q += " ORDER BY done, COALESCE(due_ts,'9999'), id"
    with cursor() as c:
        return c.execute(q).fetchall()


def get_task(tid):
    with cursor() as c:
        return c.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()


def complete_task(tid):
    now = datetime.now(config.TZ).isoformat()
    with cursor() as c:
        c.execute("UPDATE tasks SET done=1, status='completed', done_ts=? WHERE id=?",
                  (now, tid))


def delete_task(tid):
    with cursor() as c:
        c.execute("DELETE FROM tasks WHERE id=?", (tid,))


def reset_daily_tasks():
    """Reopen repeating daily tasks for a new day."""
    with cursor() as c:
        c.execute("UPDATE tasks SET done=0, status='pending', done_ts=NULL "
                  "WHERE repeat='daily'")


# ---------- reminders ----------
def add_reminder(text, fire_ts, repeat="none"):
    now = datetime.now(config.TZ).isoformat()
    with cursor() as c:
        c.execute(
            "INSERT INTO reminders(text,fire_ts,repeat,created_ts) VALUES(?,?,?,?)",
            (text, fire_ts, repeat, now),
        )
        return c.lastrowid


def active_reminders():
    with cursor() as c:
        return c.execute("SELECT * FROM reminders WHERE active=1 ORDER BY fire_ts").fetchall()


def deactivate_reminder(rid):
    with cursor() as c:
        c.execute("UPDATE reminders SET active=0 WHERE id=?", (rid,))


def update_reminder_fire(rid, fire_ts):
    with cursor() as c:
        c.execute("UPDATE reminders SET fire_ts=? WHERE id=?", (fire_ts, rid))


# ---------- prayer ----------
def log_prayer(day, prayer, status):
    now = datetime.now(config.TZ).isoformat()
    with cursor() as c:
        c.execute(
            "INSERT INTO prayer_log(day,prayer,status,logged_ts) VALUES(?,?,?,?) "
            "ON CONFLICT(day,prayer) DO UPDATE SET status=excluded.status, logged_ts=excluded.logged_ts",
            (day, prayer, status, now),
        )


def prayer_status_today(day):
    with cursor() as c:
        rows = c.execute("SELECT prayer,status FROM prayer_log WHERE day=?", (day,)).fetchall()
        return {r["prayer"]: r["status"] for r in rows}


def prayer_stats(start_day, end_day):
    with cursor() as c:
        return c.execute(
            "SELECT day, SUM(CASE WHEN status='prayed' THEN 1 ELSE 0 END) prayed, COUNT(*) total "
            "FROM prayer_log WHERE day>=? AND day<=? GROUP BY day ORDER BY day",
            (start_day, end_day),
        ).fetchall()


def all_prayer_log():
    with cursor() as c:
        return c.execute("SELECT * FROM prayer_log ORDER BY day, prayer").fetchall()


# ---------- weight ----------
def log_weight(day, weight):
    now = datetime.now(config.TZ).isoformat()
    with cursor() as c:
        c.execute(
            "INSERT INTO weight_log(day,weight,logged_ts) VALUES(?,?,?) "
            "ON CONFLICT(day) DO UPDATE SET weight=excluded.weight, logged_ts=excluded.logged_ts",
            (day, weight, now),
        )


def all_weight():
    with cursor() as c:
        return c.execute("SELECT * FROM weight_log ORDER BY day").fetchall()


# ---------- habits ----------
def log_habit(day, habit, done=1):
    now = datetime.now(config.TZ).isoformat()
    with cursor() as c:
        c.execute(
            "INSERT INTO habit_log(day,habit,done,logged_ts) VALUES(?,?,?,?) "
            "ON CONFLICT(day,habit) DO UPDATE SET done=excluded.done, logged_ts=excluded.logged_ts",
            (day, habit, done, now),
        )


def habits_today(day):
    with cursor() as c:
        rows = c.execute("SELECT habit,done FROM habit_log WHERE day=?", (day,)).fetchall()
        return {r["habit"]: r["done"] for r in rows}


def all_habits():
    with cursor() as c:
        return c.execute("SELECT * FROM habit_log ORDER BY day").fetchall()


# ---------- notes ----------
def add_note(text):
    now = datetime.now(config.TZ).isoformat()
    with cursor() as c:
        c.execute("INSERT INTO notes(ts,text) VALUES(?,?)", (now, text))


def recent_notes(limit=20):
    with cursor() as c:
        return c.execute("SELECT * FROM notes ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


# ---------- ai memory ----------
def add_ai_message(role, content):
    now = datetime.now(config.TZ).isoformat()
    with cursor() as c:
        c.execute("INSERT INTO ai_memory(ts,role,content) VALUES(?,?,?)", (now, role, content))
        # keep only last 40
        c.execute(
            "DELETE FROM ai_memory WHERE id NOT IN "
            "(SELECT id FROM ai_memory ORDER BY id DESC LIMIT 40)"
        )


def ai_history(limit=20):
    with cursor() as c:
        rows = c.execute(
            "SELECT role,content FROM ai_memory ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return list(reversed([{"role": r["role"], "content": r["content"]} for r in rows]))


# ---------- counters (nag tracking) ----------
def counter_get(name):
    with cursor() as c:
        row = c.execute("SELECT value FROM counters WHERE name=?", (name,)).fetchone()
        return row["value"] if row else 0


def counter_inc(name, by=1):
    with cursor() as c:
        c.execute(
            "INSERT INTO counters(name,value) VALUES(?,?) "
            "ON CONFLICT(name) DO UPDATE SET value=value+?",
            (name, by, by),
        )
        return c.execute("SELECT value FROM counters WHERE name=?", (name,)).fetchone()["value"]


def counter_reset(name):
    with cursor() as c:
        c.execute("DELETE FROM counters WHERE name=?", (name,))


def clear_counters():
    with cursor() as c:
        c.execute("DELETE FROM counters")


# ---------- finance summaries (live access) ----------
def income_sum_today():
    today = config.today().isoformat()
    with cursor() as c:
        row = c.execute(
            "SELECT COALESCE(SUM(amount),0) s FROM transactions "
            "WHERE type='income' AND ts LIKE ?", (today + "%",)
        ).fetchone()
        return row["s"]


def _period_start(period):
    today = config.today()
    if period == "today":
        return today.isoformat()
    if period == "week":
        return (today - __import__("datetime").timedelta(days=7)).isoformat()
    if period == "month":
        return today.replace(day=1).isoformat()
    return "0000"


def finance_summary(period="month"):
    """Live finance snapshot for the AI / reports. period: today|week|month|all."""
    start = _period_start(period)
    with cursor() as c:
        inc = c.execute(
            "SELECT COALESCE(SUM(amount),0) t, COUNT(*) n FROM transactions "
            "WHERE type='income' AND substr(ts,1,10)>=?",
            (start,),
        ).fetchone()
        exp = c.execute(
            "SELECT COALESCE(SUM(amount),0) t, COUNT(*) n FROM transactions "
            "WHERE type='expense' AND substr(ts,1,10)>=?",
            (start,),
        ).fetchone()
        cats = c.execute(
            "SELECT category, SUM(amount) total FROM transactions "
            "WHERE type='expense' AND substr(ts,1,10)>=? "
            "GROUP BY category ORDER BY total DESC LIMIT 10",
            (start,),
        ).fetchall()
        srcs = c.execute(
            "SELECT category AS source, SUM(amount) total FROM transactions "
            "WHERE type='income' AND substr(ts,1,10)>=? "
            "GROUP BY category ORDER BY total DESC LIMIT 10",
            (start,),
        ).fetchall()
    return {
        "period": period,
        "income_total": round(inc["t"], 2),
        "income_count": inc["n"],
        "expense_total": round(exp["t"], 2),
        "expense_count": exp["n"],
        "expense_by_category": [{"category": r["category"], "total": round(r["total"], 2)} for r in cats],
        "income_by_source": [{"source": r["source"], "total": round(r["total"], 2)} for r in srcs],
    }


# ---------- custom habits / trackers ----------
def add_custom_habit(key, label):
    now = datetime.now(config.TZ).isoformat()
    with cursor() as c:
        c.execute(
            "INSERT INTO custom_habits(key,label,created_ts) VALUES(?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET label=excluded.label",
            (key, label, now),
        )


def list_custom_habits():
    with cursor() as c:
        rows = c.execute("SELECT key,label FROM custom_habits ORDER BY created_ts").fetchall()
        return {r["key"]: r["label"] for r in rows}


def remove_custom_habit(key):
    with cursor() as c:
        c.execute("DELETE FROM custom_habits WHERE key=?", (key,))


# ---------- hidden built-in trackers ----------
# Встроенные привычки нельзя «удалить» (это константы в config), поэтому мы
# просто прячем их через настройку. Их можно вернуть позже.
def _hidden_set():
    import json
    raw = get_setting("hidden_habits")
    if not raw:
        return set()
    try:
        return set(json.loads(raw))
    except Exception:
        return set()


def hidden_habits():
    return _hidden_set()


def hide_habit(key):
    import json
    s = _hidden_set()
    s.add(key)
    set_setting("hidden_habits", json.dumps(sorted(s)))


def unhide_habit(key):
    import json
    s = _hidden_set()
    s.discard(key)
    set_setting("hidden_habits", json.dumps(sorted(s)))


def delete_tracker(key):
    """Удалить трекер: пользовательский — насовсем, встроенный — спрятать."""
    if key in config.HABITS:
        hide_habit(key)
    else:
        remove_custom_habit(key)


# ---------- profile (Шохина рассказывает о себе) ----------
def add_profile_entry(content, kind="text"):
    now = datetime.now(config.TZ).isoformat()
    with cursor() as c:
        c.execute("INSERT INTO profile(ts,kind,content) VALUES(?,?,?)",
                  (now, kind, content))
        return c.lastrowid


def profile_entries(limit=100):
    with cursor() as c:
        return c.execute(
            "SELECT * FROM profile ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()


def profile_text(max_chars=2500):
    """Собранный профиль для контекста ИИ (от старых к новым записям)."""
    rows = list(reversed(profile_entries(100)))
    txt = "\n".join(f"- {r['content']}" for r in rows)
    if len(txt) > max_chars:
        txt = txt[-max_chars:]
    return txt


def clear_profile():
    with cursor() as c:
        c.execute("DELETE FROM profile")


# ---------- health (медицинские данные: врач, анализы, гормоны и т.д.) ----------
HEALTH_CATEGORIES = {
    "doctor": "🩺 Врач / приёмы",
    "analysis": "🧪 Анализы",
    "hormones": "🧬 Гормоны",
    "medication": "💊 Лекарства",
    "other": "📋 Другое",
}


def add_health_entry(content, category="other"):
    now = datetime.now(config.TZ).isoformat()
    with cursor() as c:
        c.execute("INSERT INTO health(ts,category,content) VALUES(?,?,?)",
                  (now, category, content))
        return c.lastrowid


def health_entries(limit=200, category=None):
    q = "SELECT * FROM health"
    params = []
    if category:
        q += " WHERE category=?"
        params.append(category)
    q += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    with cursor() as c:
        return c.execute(q, tuple(params)).fetchall()


def health_text(max_chars=4000):
    """Все медданные для контекста ИИ (от старых к новым, с категориями)."""
    rows = list(reversed(health_entries(200)))
    lines = []
    for r in rows:
        cat = HEALTH_CATEGORIES.get(r["category"], r["category"])
        lines.append(f"[{cat}] {r['content']}")
    txt = "\n".join(lines)
    if len(txt) > max_chars:
        txt = txt[-max_chars:]
    return txt


def delete_health_entry(hid):
    with cursor() as c:
        c.execute("DELETE FROM health WHERE id=?", (hid,))


def clear_health():
    with cursor() as c:
        c.execute("DELETE FROM health")


# ---------- reminder status log (выполнено / не выполнено) ----------
def log_reminder_status(reminder_id, text, status, fire_ts=None):
    now = datetime.now(config.TZ).isoformat()
    with cursor() as c:
        c.execute(
            "INSERT INTO reminder_log(reminder_id,text,status,fire_ts,logged_ts) "
            "VALUES(?,?,?,?,?)",
            (reminder_id, text, status, fire_ts, now),
        )


# ---------- accounts (счёт) ----------
def add_account(name, kind="general", currency="RUB", goal=0):
    now = datetime.now(config.TZ).isoformat()
    with cursor() as c:
        c.execute(
            "INSERT INTO accounts(name,kind,currency,goal,created_ts) VALUES(?,?,?,?,?)",
            (name, kind, currency, goal, now),
        )
        return c.lastrowid


def list_accounts(include_archived=False):
    q = "SELECT * FROM accounts"
    if not include_archived:
        q += " WHERE archived=0"
    q += " ORDER BY id"
    with cursor() as c:
        return c.execute(q).fetchall()


def get_account(aid):
    with cursor() as c:
        return c.execute("SELECT * FROM accounts WHERE id=?", (aid,)).fetchone()


def get_account_by_name(name):
    with cursor() as c:
        return c.execute(
            "SELECT * FROM accounts WHERE name=? COLLATE NOCASE", (name,)
        ).fetchone()


def archive_account(aid, archived=1):
    with cursor() as c:
        c.execute("UPDATE accounts SET archived=? WHERE id=?", (archived, aid))


def rename_account(aid, new_name):
    with cursor() as c:
        c.execute("UPDATE accounts SET name=? WHERE id=?", (new_name, aid))


def delete_account(aid):
    """Hard-delete an account and its deposits/withdrawals. Linked
    transactions keep their history but lose the account link (SET NULL)."""
    with cursor() as c:
        c.execute("DELETE FROM accounts WHERE id=?", (aid,))


def transfer_between(from_id, to_id, amount, currency="RUB", note=""):
    """Move money between two accounts as a pair of account_tx rows."""
    now = datetime.now(config.TZ).isoformat()
    fa = get_account(from_id)
    ta = get_account(to_id)
    fnote = note or f"→ {ta['name']}" if ta else note
    tnote = note or f"← {fa['name']}" if fa else note
    with cursor() as c:
        c.execute(
            "INSERT INTO account_tx(ts,account_id,amount,currency,kind,note) "
            "VALUES(?,?,?,?,?,?)",
            (now, from_id, -abs(amount), currency, "transfer", fnote),
        )
        c.execute(
            "INSERT INTO account_tx(ts,account_id,amount,currency,kind,note) "
            "VALUES(?,?,?,?,?,?)",
            (now, to_id, abs(amount), currency, "transfer", tnote),
        )


def set_account_goal(aid, goal):
    with cursor() as c:
        c.execute("UPDATE accounts SET goal=? WHERE id=?", (goal, aid))


def add_account_tx(account_id, amount, currency="RUB", kind="deposit", note="", ts=None):
    """Signed amount: positive = deposit/in, negative = withdraw/out."""
    ts = ts or datetime.now(config.TZ).isoformat()
    with cursor() as c:
        c.execute(
            "INSERT INTO account_tx(ts,account_id,amount,currency,kind,note) VALUES(?,?,?,?,?,?)",
            (ts, account_id, amount, currency, kind, note),
        )
        return c.lastrowid


def account_tx_for(account_id):
    with cursor() as c:
        return c.execute(
            "SELECT * FROM account_tx WHERE account_id=? ORDER BY ts", (account_id,)
        ).fetchall()


def account_ledger(account_id):
    """All money movements for an account: deposits, linked income (+), linked expenses (-).
    Returns rows with: ts, amount (signed, in its own currency), currency, kind, note."""
    with cursor() as c:
        tx = c.execute(
            "SELECT ts, amount, currency, kind, note FROM account_tx WHERE account_id=?",
            (account_id,),
        ).fetchall()
        inc = c.execute(
            "SELECT ts, amount, currency, category FROM transactions "
            "WHERE type='income' AND account_id=?",
            (account_id,),
        ).fetchall()
        exp = c.execute(
            "SELECT ts, amount, currency, category, description FROM transactions "
            "WHERE type='expense' AND account_id=?",
            (account_id,),
        ).fetchall()
    rows = []
    for r in tx:
        rows.append({"ts": r["ts"], "amount": r["amount"], "currency": r["currency"],
                     "kind": r["kind"], "note": r["note"]})
    for r in inc:
        rows.append({"ts": r["ts"], "amount": r["amount"], "currency": r["currency"],
                     "kind": "income", "note": r["category"]})
    for r in exp:
        rows.append({"ts": r["ts"], "amount": -r["amount"], "currency": r["currency"],
                     "kind": "expense", "note": r["category"] + " " + (r["description"] or "")})
    rows.sort(key=lambda x: x["ts"])
    return rows


def all_account_tx():
    with cursor() as c:
        return c.execute("SELECT * FROM account_tx ORDER BY ts").fetchall()


# ---------- savings goals ----------
def add_savings_goal(name, target, currency="USD", saved=0, account_id=None):
    now = datetime.now(config.TZ).isoformat()
    with cursor() as c:
        c.execute(
            "INSERT INTO savings_goals(name,target,currency,saved,account_id,created_ts) "
            "VALUES(?,?,?,?,?,?)",
            (name, target, currency, saved, account_id, now),
        )
        return c.lastrowid


def list_savings_goals(include_archived=False):
    q = "SELECT * FROM savings_goals"
    if not include_archived:
        q += " WHERE archived=0"
    q += " ORDER BY id"
    with cursor() as c:
        return c.execute(q).fetchall()


def get_goal(gid):
    with cursor() as c:
        return c.execute("SELECT * FROM savings_goals WHERE id=?", (gid,)).fetchone()


def get_goal_by_name(name):
    with cursor() as c:
        return c.execute(
            "SELECT * FROM savings_goals WHERE name=? COLLATE NOCASE AND archived=0",
            (name,),
        ).fetchone()


def add_to_goal(gid, amount):
    """Add (or subtract, if negative) to a goal's saved amount; returns new total."""
    with cursor() as c:
        c.execute("UPDATE savings_goals SET saved=saved+? WHERE id=?", (amount, gid))
        return c.execute("SELECT saved FROM savings_goals WHERE id=?", (gid,)).fetchone()["saved"]


def set_goal_saved(gid, saved):
    with cursor() as c:
        c.execute("UPDATE savings_goals SET saved=? WHERE id=?", (saved, gid))


def archive_goal(gid, archived=1):
    with cursor() as c:
        c.execute("UPDATE savings_goals SET archived=? WHERE id=?", (archived, gid))
