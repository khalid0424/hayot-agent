"""Tasks.xlsx — daily tasks / to-do workbook.

Sheets: Dashboard • Tasks • Monthly Summary • Statistics
"""
from collections import defaultdict

import database as db
import analytics
from . import common as cm

STATUS_TJ = {"pending": "Pending", "in_progress": "In Progress",
             "completed": "Completed", "cancelled": "Cancelled"}
PRIORITY_TJ = {"high": "High", "normal": "Normal", "low": "Low"}
STATUS_FILL = {"completed": "green", "cancelled": "grey",
               "in_progress": "blue", "pending": "yellow"}


def _status(t):
    return t["status"] if "status" in t.keys() and t["status"] else (
        "completed" if t["done"] else "pending")


def build(path=None):
    from openpyxl import Workbook
    from openpyxl.chart import PieChart, BarChart, Reference

    st = cm.styles()
    if path is None:
        path = cm.default_path("Tasks")

    tasks = db.all_tasks()
    wb = Workbook()
    _dashboard(wb, st, tasks, PieChart, Reference)
    _calendar(wb, st, tasks)
    _tasks(wb, st, tasks)
    _monthly(wb, st, tasks, BarChart, Reference)
    _statistics(wb, st)
    wb.save(path)
    return str(path)


def _calendar(wb, st, tasks):
    """Календарь по дням: создано и выполнено задач каждый день."""
    import datetime as dt
    import config
    ws = wb.create_sheet("Календарь")
    cm.title_block(ws, "📅 ЗАДАЧИ ПО ДНЯМ",
                   "Каждая дата — сколько создано и выполнено", st, "455A64")
    created = defaultdict(int)
    done = defaultdict(int)
    for t in tasks:
        if "created_ts" in t.keys() and t["created_ts"]:
            created[t["created_ts"][:10]] += 1
        dts = t["done_ts"] if "done_ts" in t.keys() else None
        if dts:
            done[dts[:10]] += 1
    today = config.today()
    days = sorted(set(created) | set(done))
    start = today - dt.timedelta(days=365)
    if days:
        try:
            f = dt.date.fromisoformat(days[0])
            if f > start:
                start = f
        except ValueError:
            pass
    hrow = 4
    cm.header_row(ws, hrow, ["Сана (дата)", "Создано", "✅ Выполнено"], st)
    row = hrow + 1
    d = start
    while d <= today:
        iso = d.isoformat()
        ws.cell(row=row, column=1, value=iso).border = st["border"]
        cc = ws.cell(row=row, column=2, value=created.get(iso, 0))
        cd = ws.cell(row=row, column=3, value=done.get(iso, 0))
        cc.border = st["border"]
        cd.border = st["border"]
        if done.get(iso):
            cd.fill = st["green"]
        d += dt.timedelta(days=1)
        row += 1
    cm.widths(ws, [16, 12, 14])
    ws.freeze_panes = f"A{hrow + 1}"
    if row - 1 > hrow:
        cm.add_table(ws, f"A{hrow}:C{row - 1}", "TaskCalendarTbl", "TableStyleMedium7")


# ───────────────────────── Dashboard ─────────────────────────
def _dashboard(wb, st, tasks, PieChart, Reference):
    ws = wb.active
    ws.title = "Dashboard"
    cm.title_block(ws, "✅ TASKS — DASHBOARD", "Completion rate ва productivity", st, "455A64")
    s = analytics.task_stats()
    cm.header_row(ws, 4, ["Нишондиҳанда", "Қиймат"], st)
    kpis = [
        ("📋 Total Tasks", s["total"]),
        ("✅ Completed", s["completed"]),
        ("⬜ Pending", s["pending"]),
        ("🔄 In Progress", s["in_progress"]),
        ("🚫 Cancelled", s["cancelled"]),
        ("📈 Completion Rate %", s["completion_rate"]),
        ("📊 Average Daily Tasks", s["avg_daily"]),
    ]
    row = 5
    for a, b in kpis:
        ws.cell(row=row, column=1, value=a)
        ws.cell(row=row, column=2, value=b).alignment = st["center"]
        row += 1

    # status breakdown table + pie
    counts = defaultdict(int)
    for t in tasks:
        counts[_status(t)] += 1
    ws.cell(row=4, column=4, value="Status breakdown").font = st["bold"]
    cm.header_row(ws, 5, ["Status", "Count"], st, start_col=4)
    ci = 6
    first = ci
    for key in ("pending", "in_progress", "completed", "cancelled"):
        ws.cell(row=ci, column=4, value=STATUS_TJ[key])
        ws.cell(row=ci, column=5, value=counts.get(key, 0)).alignment = st["center"]
        ci += 1
    pie = PieChart()
    pie.title = "Tasks аз рӯи Status"
    data = Reference(ws, min_col=5, min_row=5, max_row=ci - 1)
    cats = Reference(ws, min_col=4, min_row=first, max_row=ci - 1)
    pie.add_data(data, titles_from_data=True)
    pie.set_categories(cats)
    pie.height, pie.width = 8, 13
    ws.add_chart(pie, "D14")
    ws.freeze_panes = "A4"
    cm.widths(ws, [26, 12, 4, 16, 10])


# ───────────────────────── Tasks list ─────────────────────────
def _tasks(wb, st, tasks):
    ws = wb.create_sheet("Tasks")
    cm.title_block(ws, "✅ Tasks — рӯйхати пурра", "", st, "37474F")
    cm.header_row(ws, 3, ["Date", "Task", "Category", "Priority", "Status",
                          "Repeat", "Due", "Completed Time", "Notes"], st)
    row = 4
    for t in tasks:
        ws.cell(row=row, column=1, value=(t["created_ts"] or "")[:10])
        ws.cell(row=row, column=2, value=t["title"])
        ws.cell(row=row, column=3, value=t["category"])
        prio = t["priority"] if "priority" in t.keys() and t["priority"] else "normal"
        ws.cell(row=row, column=4, value=PRIORITY_TJ.get(prio, prio))
        stt = _status(t)
        sc = ws.cell(row=row, column=5, value=STATUS_TJ.get(stt, stt))
        sc.fill = st[STATUS_FILL.get(stt, "yellow")]
        ws.cell(row=row, column=6, value=t["repeat"])
        ws.cell(row=row, column=7, value=(t["due_ts"] or "")[:16])
        ws.cell(row=row, column=8, value=(t["done_ts"] or "")[:16])
        ws.cell(row=row, column=9, value="")
        row += 1
    last = row - 1
    if last >= 4:
        cm.add_table(ws, f"A3:I{last}", "TasksTable")
        cm.dropdown(ws, f"E4:E{last}", list(STATUS_TJ.values()))
        cm.dropdown(ws, f"D4:D{last}", list(PRIORITY_TJ.values()))
        ws.freeze_panes = "A4"
    else:
        ws.cell(row=4, column=1, value="(вазифа нест)").font = st["sub"]
    cm.widths(ws, [12, 36, 14, 10, 12, 10, 16, 16, 20])


# ───────────────────────── Monthly Summary ─────────────────────────
def _monthly(wb, st, tasks, BarChart, Reference):
    ws = wb.create_sheet("Monthly Summary")
    cm.title_block(ws, "📅 Monthly Summary — вазифаҳо аз рӯи моҳ", "", st, "546E7A")
    data = defaultdict(lambda: [0, 0])  # ym → [created, completed]
    for t in tasks:
        ym = (t["created_ts"] or "")[:7]
        if not ym:
            continue
        data[ym][0] += 1
        if _status(t) == "completed":
            data[ym][1] += 1
    cm.header_row(ws, 3, ["Month", "Created", "Completed", "Completion %"], st)
    row = 4
    first = row
    for ym in sorted(data):
        y, m = ym.split("-")
        created, completed = data[ym]
        ws.cell(row=row, column=1, value=f"{cm.MONTHS_TJ[int(m)]} {y}")
        ws.cell(row=row, column=2, value=created).alignment = st["center"]
        ws.cell(row=row, column=3, value=completed).alignment = st["center"]
        pc = ws.cell(row=row, column=4, value=round(100 * completed / created) if created else 0)
        cm.pct_fmt(pc)
        row += 1
    last = row - 1
    if last >= first:
        ws.freeze_panes = "A4"
        ws.auto_filter.ref = f"A3:D{last}"
        bar = BarChart()
        bar.title = "Created vs Completed"
        bar.type = "col"
        data_ref = Reference(ws, min_col=2, max_col=3, min_row=3, max_row=last)
        cats = Reference(ws, min_col=1, min_row=first, max_row=last)
        bar.add_data(data_ref, titles_from_data=True)
        bar.set_categories(cats)
        bar.height, bar.width = 9, 20
        ws.add_chart(bar, "F3")
    else:
        ws.cell(row=4, column=1, value="(маълумот нест)").font = st["sub"]
    cm.widths(ws, [16, 12, 12, 14])


# ───────────────────────── Statistics ─────────────────────────
def _statistics(wb, st):
    ws = wb.create_sheet("Statistics")
    cm.title_block(ws, "📈 Statistics", "", st, "263238")
    s = analytics.task_stats()
    cm.header_row(ws, 3, ["Нишондиҳанда", "Қиймат"], st)
    rows = [
        ("Total Tasks", s["total"]),
        ("Completed", s["completed"]),
        ("Pending", s["pending"]),
        ("In Progress", s["in_progress"]),
        ("Cancelled", s["cancelled"]),
        ("Completion Rate %", s["completion_rate"]),
        ("Average Daily Tasks", s["avg_daily"]),
    ]
    row = 4
    for a, b in rows:
        ws.cell(row=row, column=1, value=a)
        ws.cell(row=row, column=2, value=b).alignment = st["center"]
        row += 1
    ws.freeze_panes = "A4"
    cm.widths(ws, [26, 14])
