"""Trackers.xlsx — habit tracking workbook.

Sheets: Dashboard • Daily Records • Monthly Summary • Tracker Statistics
"""
from collections import OrderedDict, defaultdict

import config
import database as db
import analytics
from . import common as cm


def build(path=None):
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference

    st = cm.styles()
    if path is None:
        path = cm.default_path("Trackers")

    habits = OrderedDict(config.HABITS)
    habits.update(db.list_custom_habits())
    logs = db.all_habits()
    by = {(r["day"], r["habit"]): int(r["done"]) for r in logs}
    first = logs[0]["day"] if logs else None
    days = cm.date_range(first)

    wb = Workbook()
    _dashboard(wb, st, BarChart, Reference)
    _daily(wb, st, habits, by, days)
    _monthly(wb, st, habits, logs)
    _statistics(wb, st)
    wb.save(path)
    return str(path)


# ───────────────────────── Dashboard ─────────────────────────
def _dashboard(wb, st, BarChart, Reference):
    ws = wb.active
    ws.title = "Dashboard"
    cm.title_block(ws, "📊 TRACKERS — DASHBOARD",
                   "Completion %, streaks ва heatmap", st, "EF6C00")
    stats = analytics.all_tracker_stats()
    cm.header_row(ws, 4, ["Tracker", "Completion %", "Current Streak",
                          "Longest Streak", "30d", "60d", "90d"], st)
    row = 5
    first = row
    for key, (label, s) in stats.items():
        ws.cell(row=row, column=1, value=label)
        pc = ws.cell(row=row, column=2, value=s["completion_rate"])
        cm.pct_fmt(pc)
        ws.cell(row=row, column=3, value=s["current_streak"]).alignment = st["center"]
        ws.cell(row=row, column=4, value=s["longest_streak"]).alignment = st["center"]
        ws.cell(row=row, column=5, value=f"{s['done30']}/{s['seen30']}").alignment = st["center"]
        ws.cell(row=row, column=6, value=f"{s['done60']}/{s['seen60']}").alignment = st["center"]
        ws.cell(row=row, column=7, value=f"{s['done90']}/{s['seen90']}").alignment = st["center"]
        row += 1
    last = row - 1
    if last >= first:
        cm.cf_scale(ws, f"B{first}:B{last}")
        ws.freeze_panes = "A5"
        bar = BarChart()
        bar.title = "Completion % аз рӯи tracker"
        bar.type = "bar"
        data = Reference(ws, min_col=2, min_row=4, max_row=last)
        cats = Reference(ws, min_col=1, min_row=first, max_row=last)
        bar.add_data(data, titles_from_data=True)
        bar.set_categories(cats)
        bar.height, bar.width = 10, 18
        ws.add_chart(bar, "I4")
    else:
        ws.cell(row=5, column=1, value="(трекер нест)").font = st["sub"]
    cm.widths(ws, [28, 13, 14, 14, 9, 9, 9])


# ───────────────────────── Daily Records (matrix/heatmap) ─────────────────────────
def _daily(wb, st, habits, by, days):
    from openpyxl.utils import get_column_letter
    ws = wb.create_sheet("Daily Records")
    cm.title_block(ws, "🗓 Daily Records — heatmap (✅/❌)", "", st, "EF6C00")
    header = ["Date"] + [habits[k][:16] for k in habits] + ["Done %"]
    cm.header_row(ws, 3, header, st)
    for j in range(2, len(habits) + 2):
        ws.cell(row=3, column=j).alignment = st["Alignment"](
            text_rotation=60, horizontal="center")

    row = 4
    col_done = defaultdict(int)
    col_seen = defaultdict(int)
    for day in days:
        ws.cell(row=row, column=1, value=day)
        done_cnt = tot_cnt = 0
        for j, k in enumerate(habits, start=2):
            v = by.get((day, k))
            if v is None:
                continue
            cc = ws.cell(row=row, column=j, value="✅" if v else "❌")
            cc.alignment = st["center"]
            tot_cnt += 1
            col_seen[k] += 1
            if v:
                done_cnt += 1
                col_done[k] += 1
        if tot_cnt:
            pc = ws.cell(row=row, column=len(habits) + 2, value=round(100 * done_cnt / tot_cnt))
            cm.pct_fmt(pc)
            pc.alignment = st["center"]
        row += 1
    last = row - 1

    ws.cell(row=row, column=1, value="Ҷамъ ✅").font = st["bold"]
    for j, k in enumerate(habits, start=2):
        seen = col_seen[k]
        cc = ws.cell(row=row, column=j, value=(f"{col_done[k]}/{seen}" if seen else "—"))
        cc.alignment = st["center"]
        cc.font = st["bold"]

    if last >= 4:
        rng = f"B4:{get_column_letter(len(habits) + 1)}{last}"
        cm.cf_equal(ws, rng, "✅", st["green"])
        cm.cf_equal(ws, rng, "❌", st["red"])
    ws.freeze_panes = "B4"
    cm.widths(ws, [12] + [5] * len(habits) + [8])


# ───────────────────────── Monthly Summary ─────────────────────────
def _monthly(wb, st, habits, logs):
    ws = wb.create_sheet("Monthly Summary")
    cm.title_block(ws, "📅 Monthly Summary — иҷро аз рӯи моҳ", "", st, "F57F17")
    # month → habit → [done, seen]
    data = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    for r in logs:
        ym = r["day"][:7]
        d = data[ym][r["habit"]]
        d[1] += 1
        if r["done"]:
            d[0] += 1
    header = ["Month"] + [habits.get(k, k)[:14] for k in habits] + ["Total %"]
    cm.header_row(ws, 3, header, st)
    row = 4
    for ym in sorted(data):
        y, m = ym.split("-")
        ws.cell(row=row, column=1, value=f"{cm.MONTHS_TJ[int(m)]} {y}")
        tot_done = tot_seen = 0
        for j, k in enumerate(habits, start=2):
            done, seen = data[ym].get(k, [0, 0])
            if seen:
                pc = ws.cell(row=row, column=j, value=round(100 * done / seen))
                cm.pct_fmt(pc)
                pc.alignment = st["center"]
                tot_done += done
                tot_seen += seen
        if tot_seen:
            pc = ws.cell(row=row, column=len(habits) + 2,
                         value=round(100 * tot_done / tot_seen))
            cm.pct_fmt(pc)
            pc.font = st["bold"]
        row += 1
    last = row - 1
    if last >= 4:
        from openpyxl.utils import get_column_letter
        cm.cf_scale(ws, f"B4:{get_column_letter(len(habits) + 2)}{last}")
        ws.freeze_panes = "B4"
    else:
        ws.cell(row=4, column=1, value="(маълумот нест)").font = st["sub"]
    cm.widths(ws, [16] + [8] * len(habits) + [9])


# ───────────────────────── Tracker Statistics ─────────────────────────
def _statistics(wb, st):
    ws = wb.create_sheet("Tracker Statistics")
    cm.title_block(ws, "📈 Tracker Statistics — 30/60/90 рӯз, streaks", "", st, "E65100")
    cm.header_row(ws, 3, ["Tracker", "Last 30", "Last 60", "Last 90",
                          "Current Streak", "Longest Streak", "Completion %"], st)
    row = 4
    for key, (label, s) in analytics.all_tracker_stats().items():
        ws.cell(row=row, column=1, value=label)
        ws.cell(row=row, column=2, value=f"{s['done30']}/{s['seen30']}").alignment = st["center"]
        ws.cell(row=row, column=3, value=f"{s['done60']}/{s['seen60']}").alignment = st["center"]
        ws.cell(row=row, column=4, value=f"{s['done90']}/{s['seen90']}").alignment = st["center"]
        ws.cell(row=row, column=5, value=s["current_streak"]).alignment = st["center"]
        ws.cell(row=row, column=6, value=s["longest_streak"]).alignment = st["center"]
        pc = ws.cell(row=row, column=7, value=s["completion_rate"])
        cm.pct_fmt(pc)
        row += 1
    last = row - 1
    if last >= 4:
        cm.cf_scale(ws, f"G4:G{last}")
        ws.auto_filter.ref = f"A3:G{last}"
        ws.freeze_panes = "A4"
    else:
        ws.cell(row=4, column=1, value="(трекер нест)").font = st["sub"]
    cm.widths(ws, [28, 10, 10, 10, 14, 14, 13])
