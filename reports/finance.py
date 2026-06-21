"""Finance.xlsx — professional finance workbook.

Sheets: Dashboard • Transactions • Accounts • Savings Goals •
        Monthly Summary • Yearly Summary
All money is converted to the base currency for aggregates.
"""
import datetime as dt
from collections import defaultdict, OrderedDict

import config
import database as db
import money
from . import common as cm

INCOME_CATEGORIES = ["Salary", "Business", "Freelance", "Gift", "P2P", "Other"]
EXPENSE_CATEGORIES = ["Food", "Transport", "Shopping", "Health", "Education",
                      "Family", "Entertainment", "Other"]


def build(path=None):
    from openpyxl import Workbook
    from openpyxl.chart import PieChart, LineChart, BarChart, Reference

    st = cm.styles()
    base = money.base_currency()
    sym = money.SYMBOL.get(base, base)
    if path is None:
        path = cm.default_path("Finance")

    txs = db.all_transactions()
    inc_all = [t for t in txs if t["type"] == "income"]
    exp_all = [t for t in txs if t["type"] == "expense"]
    accounts = db.list_accounts(include_archived=True)
    acc_name = {a["id"]: a["name"] for a in accounts}

    wb = Workbook()

    _dashboard(wb, st, base, sym, inc_all, exp_all, PieChart, BarChart, Reference)
    _calendar(wb, st, base, sym, inc_all, exp_all)
    _transactions(wb, st, base, sym, txs, acc_name)
    _accounts(wb, st, base, sym, accounts)
    _savings(wb, st, base, sym, BarChart, Reference)
    _monthly(wb, st, base, sym, inc_all, exp_all, BarChart, LineChart, Reference)
    _yearly(wb, st, base, sym, inc_all, exp_all)

    wb.save(path)
    return str(path)


def _calendar(wb, st, base, sym, inc_all, exp_all):
    """Дневной календарь за год: каждая дата — зелёный доход, красный расход, итог.
    Сразу видно, в какой день сколько заработано/потрачено."""
    from openpyxl.utils import get_column_letter
    ws = wb.create_sheet("Календарь")
    cm.title_block(ws, "📅 КАЛЕНДАРЬ ДОХОДОВ И РАСХОДОВ",
                   f"Каждый день по дате  •  🟢 доход  🔴 расход  •  валюта: {base} ({sym})",
                   st, "1B5E20")

    # суммы по дням (в базовой валюте)
    inc_by_day = defaultdict(float)
    exp_by_day = defaultdict(float)
    for r in inc_all:
        inc_by_day[r["ts"][:10]] += money.to_base(r["amount"], r["currency"])
    for r in exp_all:
        exp_by_day[r["ts"][:10]] += money.to_base(r["amount"], r["currency"])

    today = config.today()
    # диапазон: от первой операции (но не больше года назад) до сегодня
    all_days = sorted(set(inc_by_day) | set(exp_by_day))
    start = today - dt.timedelta(days=365)
    if all_days:
        try:
            f = dt.date.fromisoformat(all_days[0])
            if f > start:
                start = f
        except ValueError:
            pass

    hrow = 4
    cm.header_row(ws, hrow, ["Сана (дата)", "День недели", "🟢 Доход", "🔴 Расход", "Итог за день"], st)
    WD = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
    row = hrow + 1
    d = start
    tot_inc = tot_exp = 0.0
    while d <= today:
        iso = d.isoformat()
        inc = inc_by_day.get(iso, 0.0)
        exp = exp_by_day.get(iso, 0.0)
        net = inc - exp
        tot_inc += inc
        tot_exp += exp
        ws.cell(row=row, column=1, value=iso).border = st["border"]
        ws.cell(row=row, column=2, value=WD[d.weekday()]).border = st["border"]
        ci = ws.cell(row=row, column=3, value=round(inc))
        ce = ws.cell(row=row, column=4, value=round(exp))
        cn = ws.cell(row=row, column=5, value=round(net))
        for c in (ci, ce, cn):
            cm.money_fmt(c)
            c.border = st["border"]
        if inc:
            ci.fill = st["green"]
        if exp:
            ce.fill = st["red"]
        cn.fill = st["green"] if net >= 0 else st["red"]
        d += dt.timedelta(days=1)
        row += 1

    # строка итогов
    ws.cell(row=row, column=1, value="ИТОГО").font = st["bold"]
    for col, val in ((3, tot_inc), (4, tot_exp), (5, tot_inc - tot_exp)):
        c = ws.cell(row=row, column=col, value=round(val))
        cm.money_fmt(c)
        c.font = st["bold"]
        c.fill = st["yellow"]

    cm.widths(ws, [16, 12, 14, 14, 16])
    ws.freeze_panes = f"A{hrow + 1}"
    if row - 1 > hrow:
        cm.add_table(ws, f"A{hrow}:E{row - 1}", "CalendarTbl", "TableStyleMedium9")


def _sum_base(rows, ym=None):
    s = 0.0
    for r in rows:
        if ym and r["ts"][:7] != ym:
            continue
        s += money.to_base(r["amount"], r["currency"])
    return s


# ───────────────────────── Dashboard ─────────────────────────
def _dashboard(wb, st, base, sym, inc_all, exp_all, PieChart, BarChart, Reference):
    ws = wb.active
    ws.title = "Dashboard"
    cm.title_block(ws, "📊 МОЛИЯ — DASHBOARD",
                   "Сохта: " + dt.datetime.now(config.TZ).strftime("%Y-%m-%d %H:%M")
                   + f"  •  Валютаи асосӣ: {base} ({sym})", st, "2E7D32")

    today = config.today()
    cur_month = today.strftime("%Y-%m")
    prev_month = (today.replace(day=1) - dt.timedelta(days=1)).strftime("%Y-%m")

    inc_month = _sum_base(inc_all, cur_month)
    exp_month = _sum_base(exp_all, cur_month)
    inc_total = _sum_base(inc_all)
    exp_total = _sum_base(exp_all)
    savings = sum(money.account_balance(a["id"]) for a in db.list_accounts())

    cm.header_row(ws, 4, ["Нишондиҳанда", f"Қиймат ({sym})"], st)
    kpis = [
        ("📈 Total Income (ин моҳ)", inc_month),
        ("📉 Total Expense (ин моҳ)", exp_month),
        ("💰 Net Profit (ин моҳ)", inc_month - exp_month),
        ("— Даромади моҳи гузашта", _sum_base(inc_all, prev_month)),
        ("— Харочоти моҳи гузашта", _sum_base(exp_all, prev_month)),
        ("💵 Total Income (ҳама)", inc_total),
        ("💳 Total Expense (ҳама)", exp_total),
        ("🏦 Net (ҳама)", inc_total - exp_total),
        ("🐖 Savings (счётҳо)", savings),
    ]
    r = 5
    for a, b in kpis:
        ws.cell(row=r, column=1, value=a)
        cm.money_fmt(ws.cell(row=r, column=2, value=round(b)))
        r += 1

    # account balances mini-table
    bs = r + 1
    ws.cell(row=bs, column=1, value="🏦 Баланси счётҳо").font = st["bold"]
    cm.header_row(ws, bs + 1, ["Счёт", f"Баланс ({sym})", "Ҳадаф"], st)
    bi = bs + 2
    for acc, bal in money.account_balances():
        ws.cell(row=bi, column=1, value=acc["name"])
        cm.money_fmt(ws.cell(row=bi, column=2, value=round(bal)))
        if acc["goal"]:
            cm.money_fmt(ws.cell(row=bi, column=3,
                                 value=round(money.convert(acc["goal"], acc["currency"], base))))
        bi += 1
    if bi == bs + 2:
        ws.cell(row=bi, column=1, value="(счёт нест)").font = st["sub"]

    # category analysis (pie) — build a small helper table to the right
    by_cat = defaultdict(float)
    for x in exp_all:
        by_cat[x["category"] or "—"] += money.to_base(x["amount"], x["currency"])
    if by_cat:
        ws.cell(row=4, column=5, value="Харочот аз рӯи категория").font = st["bold"]
        cm.header_row(ws, 5, ["Категория", "Ҷамъ"], st, start_col=5)
        ci = 6
        for k, v in sorted(by_cat.items(), key=lambda z: -z[1]):
            ws.cell(row=ci, column=5, value=k)
            cm.money_fmt(ws.cell(row=ci, column=6, value=round(v)))
            ci += 1
        pie = PieChart()
        pie.title = "Category Analysis"
        data = Reference(ws, min_col=6, min_row=5, max_row=ci - 1)
        cats = Reference(ws, min_col=5, min_row=6, max_row=ci - 1)
        pie.add_data(data, titles_from_data=True)
        pie.set_categories(cats)
        pie.height, pie.width = 8, 13
        ws.add_chart(pie, "E20")

    ws.freeze_panes = "A4"
    cm.widths(ws, [30, 18, 4, 22, 14])


# ───────────────────────── Transactions ─────────────────────────
def _transactions(wb, st, base, sym, txs, acc_name):
    ws = wb.create_sheet("Transactions")
    cm.title_block(ws, "💳 Transactions — ҳамаи амалиётҳо", "", st, "1565C0")
    cols = ["Date", "Time", "Type", "Amount", "Currency", f"Бо {sym}",
            "Category", "Account", "Description", "Tags", "Created By"]
    cm.header_row(ws, 3, cols, st)
    ws.freeze_panes = "A4"
    r = 4
    for x in txs:
        ts = x["ts"]
        ws.cell(row=r, column=1, value=ts[:10])
        ws.cell(row=r, column=2, value=ts[11:16] if len(ts) >= 16 else "")
        tc = ws.cell(row=r, column=3, value=x["type"])
        tc.fill = st["green"] if x["type"] == "income" else st["red"]
        tc.alignment = st["center"]
        cm.money_fmt(ws.cell(row=r, column=4, value=round(x["amount"], 2)))
        ws.cell(row=r, column=5, value=x["currency"])
        cm.money_fmt(ws.cell(row=r, column=6,
                             value=round(money.to_base(x["amount"], x["currency"]))))
        ws.cell(row=r, column=7, value=x["category"])
        ws.cell(row=r, column=8, value=acc_name.get(x["account_id"], ""))
        ws.cell(row=r, column=9, value=x["description"])
        ws.cell(row=r, column=10, value=x["tags"] if "tags" in x.keys() else "")
        ws.cell(row=r, column=11, value=x["created_by"] if "created_by" in x.keys() else "")
        r += 1
    last = r - 1
    if last >= 4:
        cm.add_table(ws, f"A3:K{last}", "TxTable")
        cm.cf_equal(ws, f"C4:C{last}", "income", st["green"])
        cm.cf_equal(ws, f"C4:C{last}", "expense", st["red"])
        cm.dropdown(ws, f"C4:C{last}", ["income", "expense"])
        cm.dropdown(ws, f"G4:G{last}", INCOME_CATEGORIES + EXPENSE_CATEGORIES)
    else:
        ws.cell(row=4, column=1, value="(амалиёт нест)").font = st["sub"]
    cm.widths(ws, [12, 7, 9, 12, 9, 12, 14, 16, 26, 14, 12])


# ───────────────────────── Accounts ─────────────────────────
def _accounts(wb, st, base, sym, accounts):
    ws = wb.create_sheet("Accounts")
    cm.title_block(ws, "🏦 Accounts — счётҳо ва баланс", "", st, "00838F")
    cm.header_row(ws, 3, ["Account", "Навъ", "Currency", f"Balance ({sym})",
                          "Goal", "Progress %"], st)
    row = 4
    for acc in accounts:
        bal = money.account_balance(acc["id"])
        ws.cell(row=row, column=1, value=acc["name"] + (" 🗄" if acc["archived"] else ""))
        ws.cell(row=row, column=2, value=acc["kind"])
        ws.cell(row=row, column=3, value=acc["currency"])
        cm.money_fmt(ws.cell(row=row, column=4, value=round(bal)))
        goal_base = money.convert(acc["goal"], acc["currency"], base) if acc["goal"] else 0
        if goal_base:
            cm.money_fmt(ws.cell(row=row, column=5, value=round(goal_base)))
            pct = round(100 * bal / goal_base) if goal_base else 0
            pc = ws.cell(row=row, column=6, value=pct)
            cm.pct_fmt(pc)
            pc.fill = st["green"] if pct >= 100 else (st["yellow"] if pct >= 50 else st["red"])
        row += 1
    last = row - 1
    if last >= 4:
        ws.auto_filter.ref = f"A3:F{last}"
        ws.freeze_panes = "A4"
    else:
        ws.cell(row=4, column=1, value="(счёт нест — /account_new созед)").font = st["sub"]
    cm.widths(ws, [22, 12, 10, 16, 14, 12])

    # per-account ledger
    detail = row + 2
    for acc in accounts:
        led = db.account_ledger(acc["id"])
        if not led:
            continue
        ws.cell(row=detail, column=1, value=f"📒 {acc['name']} — ҳаракатҳо").font = st["bold"]
        detail += 1
        cm.header_row(ws, detail, ["Date", "Kind", "Amount", "Currency", "Note"], st)
        detail += 1
        for m in led:
            ws.cell(row=detail, column=1, value=m["ts"][:10])
            ws.cell(row=detail, column=2, value=m["kind"])
            mc = ws.cell(row=detail, column=3, value=round(m["amount"], 2))
            cm.money_fmt(mc)
            mc.font = st["Font"](color="1B5E20" if m["amount"] >= 0 else "C62828")
            ws.cell(row=detail, column=4, value=m["currency"])
            ws.cell(row=detail, column=5, value=m["note"])
            detail += 1
        detail += 2


# ───────────────────────── Savings Goals ─────────────────────────
def _savings(wb, st, base, sym, BarChart, Reference):
    ws = wb.create_sheet("Savings Goals")
    cm.title_block(ws, "🎯 Savings Goals — ҳадафҳои ҷамъоварӣ", "", st, "6A1B9A")
    cm.header_row(ws, 3, ["Goal", "Target", "Saved", "Currency",
                          "Progress %", "Remaining"], st)
    goals = db.list_savings_goals()
    row = 4
    for g in goals:
        target = g["target"] or 0
        saved = g["saved"] or 0
        pct = round(100 * saved / target) if target else 0
        ws.cell(row=row, column=1, value=g["name"])
        cm.money_fmt(ws.cell(row=row, column=2, value=round(target, 2)))
        cm.money_fmt(ws.cell(row=row, column=3, value=round(saved, 2)))
        ws.cell(row=row, column=4, value=g["currency"])
        pc = ws.cell(row=row, column=5, value=pct)
        cm.pct_fmt(pc)
        pc.fill = st["green"] if pct >= 100 else (st["yellow"] if pct >= 50 else st["red"])
        cm.money_fmt(ws.cell(row=row, column=6, value=round(max(target - saved, 0), 2)))
        row += 1
    last = row - 1
    if last >= 4:
        cm.add_table(ws, f"A3:F{last}", "GoalsTable", style="TableStyleMedium4")
        ws.freeze_panes = "A4"
        bar = BarChart()
        bar.title = "Progress aз рӯи ҳадаф"
        bar.type = "bar"
        data = Reference(ws, min_col=5, min_row=3, max_row=last)
        cats = Reference(ws, min_col=1, min_row=4, max_row=last)
        bar.add_data(data, titles_from_data=True)
        bar.set_categories(cats)
        bar.height, bar.width = 8, 16
        ws.add_chart(bar, "H3")
    else:
        ws.cell(row=4, column=1, value="(ҳадаф нест — /goal созед)").font = st["sub"]
    cm.widths(ws, [24, 14, 14, 10, 12, 14])


# ───────────────────────── Monthly Summary ─────────────────────────
def _monthly(wb, st, base, sym, inc_all, exp_all, BarChart, LineChart, Reference):
    ws = wb.create_sheet("Monthly Summary")
    cm.title_block(ws, f"📅 Monthly Summary (бо {sym})", "", st, "1565C0")
    cm.header_row(ws, 3, ["Year", "Month", "Income", "Expense", "Net", "Savings %"], st)

    months = OrderedDict()
    for r in inc_all:
        months.setdefault(r["ts"][:7], [0.0, 0.0])[0] += money.to_base(r["amount"], r["currency"])
    for r in exp_all:
        months.setdefault(r["ts"][:7], [0.0, 0.0])[1] += money.to_base(r["amount"], r["currency"])

    row = 4
    first = row
    for ym in sorted(months):
        y, m = ym.split("-")
        inc, exp = months[ym]
        net = inc - exp
        save_pct = round(100 * net / inc) if inc > 0 else 0
        ws.cell(row=row, column=1, value=int(y))
        ws.cell(row=row, column=2, value=cm.MONTHS_TJ[int(m)])
        for col, val in ((3, inc), (4, exp), (5, net)):
            cc = ws.cell(row=row, column=col, value=round(val))
            cm.money_fmt(cc)
            if col == 5:
                cc.font = st["Font"](bold=True, color="1B5E20" if net >= 0 else "C62828")
        cm.pct_fmt(ws.cell(row=row, column=6, value=save_pct))
        row += 1
    last = row - 1
    if last >= first:
        ws.freeze_panes = "A4"
        ws.auto_filter.ref = f"A3:F{last}"
        bar = BarChart()
        bar.title = "Income vs Expense"
        bar.type = "col"
        bar.style = 10
        data = Reference(ws, min_col=3, max_col=4, min_row=3, max_row=last)
        cats = Reference(ws, min_col=2, min_row=first, max_row=last)
        bar.add_data(data, titles_from_data=True)
        bar.set_categories(cats)
        bar.height, bar.width = 9, 22
        ws.add_chart(bar, "H3")
        line = LineChart()
        line.title = "Net (соф) аз рӯи моҳ"
        ld = Reference(ws, min_col=5, min_row=3, max_row=last)
        line.add_data(ld, titles_from_data=True)
        line.set_categories(cats)
        line.height, line.width = 8, 22
        ws.add_chart(line, "H22")
    cm.widths(ws, [8, 12, 14, 14, 14, 12])


# ───────────────────────── Yearly Summary ─────────────────────────
def _yearly(wb, st, base, sym, inc_all, exp_all):
    ws = wb.create_sheet("Yearly Summary")
    cm.title_block(ws, f"📆 Yearly Summary (бо {sym})", "", st, "2E7D32")
    cm.header_row(ws, 3, ["Year", "Income", "Expense", "Net", "Savings %"], st)
    year_tot = defaultdict(lambda: [0.0, 0.0])
    for r in inc_all:
        year_tot[r["ts"][:4]][0] += money.to_base(r["amount"], r["currency"])
    for r in exp_all:
        year_tot[r["ts"][:4]][1] += money.to_base(r["amount"], r["currency"])
    row = 4
    for y in sorted(year_tot):
        inc, exp = year_tot[y]
        net = inc - exp
        ws.cell(row=row, column=1, value=int(y))
        for col, val in ((2, inc), (3, exp), (4, net)):
            cm.money_fmt(ws.cell(row=row, column=col, value=round(val)))
        cm.pct_fmt(ws.cell(row=row, column=5, value=round(100 * net / inc) if inc > 0 else 0))
        row += 1
    last = row - 1
    if last >= 4:
        ws.freeze_panes = "A4"
        ws.auto_filter.ref = f"A3:E{last}"
    else:
        ws.cell(row=4, column=1, value="(маълумот нест)").font = st["sub"]
    cm.widths(ws, [10, 16, 16, 16, 12])
