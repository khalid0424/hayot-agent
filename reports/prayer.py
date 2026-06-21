"""Prayer.xlsx — prayer tracking workbook.

Sheets: Prayer Dashboard • Daily Prayer Log • Monthly Summary • Yearly Summary
"""
from collections import defaultdict

import config
import database as db
import analytics
from . import common as cm

SHORT = {"Fajr": "Бомдод", "Dhuhr": "Пешин", "Asr": "Аср",
         "Maghrib": "Шом", "Isha": "Хуфтан"}


def build(path=None):
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference

    st = cm.styles()
    if path is None:
        path = cm.default_path("Prayer")

    logs = db.all_prayer_log()
    by = {(r["day"], r["prayer"]): r["status"] for r in logs}
    first = logs[0]["day"] if logs else None
    days = cm.date_range(first)

    wb = Workbook()
    _dashboard(wb, st, BarChart, Reference)
    _daily(wb, st, by, days)
    _monthly(wb, st, logs, BarChart, Reference)
    _yearly(wb, st, logs)
    wb.save(path)
    return str(path)


# ───────────────────────── Dashboard ─────────────────────────
def _dashboard(wb, st, BarChart, Reference):
    ws = wb.active
    ws.title = "Prayer Dashboard"
    cm.title_block(ws, "🕌 PRAYER — DASHBOARD", "Completion % ва heatmap", st, "00695C")

    cm.header_row(ws, 4, ["Давра", "Prayed", "Total", "Completion %"], st)
    row = 5
    for label, period in (("Ҳафта", "week"), ("Моҳ", "month"),
                          ("Сол", "year"), ("Ҳама", "all")):
        c = analytics.prayer_completion(period)
        ws.cell(row=row, column=1, value=label)
        ws.cell(row=row, column=2, value=c["prayed"]).alignment = st["center"]
        ws.cell(row=row, column=3, value=c["total"]).alignment = st["center"]
        pc = ws.cell(row=row, column=4, value=c["pct"])
        cm.pct_fmt(pc)
        pc.fill = st["green"] if c["pct"] >= 80 else (st["yellow"] if c["pct"] >= 50 else st["red"])
        row += 1

    # per-prayer (all time) + chart
    base = row + 1
    ws.cell(row=base, column=1, value="Аз рӯи намоз (ҳама вақт)").font = st["bold"]
    cm.header_row(ws, base + 1, ["Намоз", "Prayed", "Total", "%"], st)
    by = analytics.prayer_by_name("all")
    pr = base + 2
    first = pr
    for p in config.PRAYERS:
        prayed, total = by[p]
        ws.cell(row=pr, column=1, value=SHORT[p])
        ws.cell(row=pr, column=2, value=prayed).alignment = st["center"]
        ws.cell(row=pr, column=3, value=total).alignment = st["center"]
        pc = ws.cell(row=pr, column=4, value=round(100 * prayed / total) if total else 0)
        cm.pct_fmt(pc)
        pr += 1
    last = pr - 1
    if last >= first:
        bar = BarChart()
        bar.title = "Намоз % аз рӯи навъ"
        bar.type = "col"
        data = Reference(ws, min_col=4, min_row=base + 1, max_row=last)
        cats = Reference(ws, min_col=1, min_row=first, max_row=last)
        bar.add_data(data, titles_from_data=True)
        bar.set_categories(cats)
        bar.height, bar.width = 8, 14
        ws.add_chart(bar, "F4")
    ws.freeze_panes = "A4"
    cm.widths(ws, [14, 10, 10, 14])


# ───────────────────────── Daily Prayer Log (heatmap) ─────────────────────────
def _daily(wb, st, by, days):
    ws = wb.create_sheet("Daily Prayer Log")
    cm.title_block(ws, "🗓 Daily Prayer Log — ✅/❌", "", st, "00897B")
    cm.header_row(ws, 3, ["Date"] + [SHORT[p] for p in config.PRAYERS] + ["Done %"], st)
    row = 4
    col_done = defaultdict(int)
    for day in days:
        ws.cell(row=row, column=1, value=day)
        done = marked = 0
        for j, p in enumerate(config.PRAYERS, start=2):
            stat = by.get((day, p))
            if stat is None:
                continue
            marked += 1
            cc = ws.cell(row=row, column=j, value="✅" if stat == "prayed" else "❌")
            cc.alignment = st["center"]
            if stat == "prayed":
                done += 1
                col_done[p] += 1
        if marked:
            pc = ws.cell(row=row, column=7, value=round(100 * done / marked))
            cm.pct_fmt(pc)
            pc.alignment = st["center"]
        row += 1
    last = row - 1
    ws.cell(row=row, column=1, value="Ҷамъ ✅").font = st["bold"]
    for j, p in enumerate(config.PRAYERS, start=2):
        cc = ws.cell(row=row, column=j, value=col_done[p])
        cc.alignment = st["center"]
        cc.font = st["bold"]
    if last >= 4:
        cm.cf_equal(ws, f"B4:F{last}", "✅", st["green"])
        cm.cf_equal(ws, f"B4:F{last}", "❌", st["red"])
    ws.freeze_panes = "B4"
    cm.widths(ws, [12, 9, 9, 8, 8, 9, 9])


# ───────────────────────── Monthly Summary ─────────────────────────
def _monthly(wb, st, logs, BarChart, Reference):
    ws = wb.create_sheet("Monthly Summary")
    cm.title_block(ws, "📅 Monthly Summary — намоз аз рӯи моҳ", "", st, "00695C")
    data = defaultdict(lambda: [0, 0])  # ym → [prayed, total]
    for r in logs:
        d = data[r["day"][:7]]
        d[1] += 1
        if r["status"] == "prayed":
            d[0] += 1
    cm.header_row(ws, 3, ["Month", "Prayed", "Total", "Completion %"], st)
    row = 4
    first = row
    for ym in sorted(data):
        y, m = ym.split("-")
        prayed, total = data[ym]
        ws.cell(row=row, column=1, value=f"{cm.MONTHS_TJ[int(m)]} {y}")
        ws.cell(row=row, column=2, value=prayed).alignment = st["center"]
        ws.cell(row=row, column=3, value=total).alignment = st["center"]
        pc = ws.cell(row=row, column=4, value=round(100 * prayed / total) if total else 0)
        cm.pct_fmt(pc)
        row += 1
    last = row - 1
    if last >= first:
        cm.cf_scale(ws, f"D4:D{last}")
        ws.freeze_panes = "A4"
        ws.auto_filter.ref = f"A3:D{last}"
        bar = BarChart()
        bar.title = "Completion % аз рӯи моҳ"
        bar.type = "col"
        data_ref = Reference(ws, min_col=4, min_row=3, max_row=last)
        cats = Reference(ws, min_col=1, min_row=first, max_row=last)
        bar.add_data(data_ref, titles_from_data=True)
        bar.set_categories(cats)
        bar.height, bar.width = 9, 20
        ws.add_chart(bar, "F3")
    else:
        ws.cell(row=4, column=1, value="(маълумот нест)").font = st["sub"]
    cm.widths(ws, [16, 10, 10, 14])


# ───────────────────────── Yearly Summary ─────────────────────────
def _yearly(wb, st, logs):
    ws = wb.create_sheet("Yearly Summary")
    cm.title_block(ws, "📆 Yearly Summary — намоз аз рӯи сол", "", st, "004D40")
    data = defaultdict(lambda: [0, 0])
    for r in logs:
        d = data[r["day"][:4]]
        d[1] += 1
        if r["status"] == "prayed":
            d[0] += 1
    cm.header_row(ws, 3, ["Year", "Prayed", "Total", "Completion %"], st)
    row = 4
    for y in sorted(data):
        prayed, total = data[y]
        ws.cell(row=row, column=1, value=int(y))
        ws.cell(row=row, column=2, value=prayed).alignment = st["center"]
        ws.cell(row=row, column=3, value=total).alignment = st["center"]
        pc = ws.cell(row=row, column=4, value=round(100 * prayed / total) if total else 0)
        cm.pct_fmt(pc)
        row += 1
    last = row - 1
    if last >= 4:
        cm.cf_scale(ws, f"D4:D{last}")
        ws.freeze_panes = "A4"
    else:
        ws.cell(row=4, column=1, value="(маълумот нест)").font = st["sub"]
    cm.widths(ws, [10, 10, 10, 14])
