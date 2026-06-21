#!/usr/bin/env python3
"""Quick self-test for HayotBot components (no Telegram polling).

Runs against an isolated TEMP database + export dir so it never touches the
real `hayot.db`. Usage: python selftest.py [--ai]"""
import sys
import datetime as dt

import config

# ── isolate: redirect storage to a throwaway location BEFORE importing db ──
_tmp = config.DATA_DIR / "_selftest"
_tmp.mkdir(exist_ok=True)
config.DB_PATH = _tmp / "selftest.db"
config.EXPORT_DIR = _tmp / "exports"
config.EXPORT_DIR.mkdir(exist_ok=True)
if config.DB_PATH.exists():
    config.DB_PATH.unlink()

import database as db  # noqa: E402


def main():
    print("== config ==")
    miss = config.missing_secrets()
    print("missing secrets:", miss or "none")
    print("TZ:", config.TZ_NAME, "| vault exists:", config.VAULT_PATH.exists())

    print("\n== db (unified transactions) ==")
    db.init()
    today = config.today().isoformat()
    db.add_expense(50, "Food", "нон", currency="TJS", tags="groceries")
    db.add_income(100, "Salary", currency="USD", tags="work")
    db.add_income(250, "P2P")
    db.log_prayer(today, "Fajr", "prayed")
    db.log_weight(today, 73)
    db.log_habit(today, "quran", 1)
    tid = db.add_task("Тести вазифа", priority="high")
    print("transactions:", len(db.all_transactions()))
    print("expenses today:", db.expenses_sum_today(), "| income today:", db.income_sum_today())
    print("finance month:", db.finance_summary("month"))

    print("\n== accounts + transfer + goals ==")
    a = db.add_account("Cash", "general", "USD")
    b = db.add_account("Savings", "savings", "USD", 1000)
    db.add_account_tx(a, 300, "USD", "deposit")
    db.transfer_between(a, b, 100, "USD")
    import money
    print("Cash:", round(money.account_balance(a), 2), "| Savings:", round(money.account_balance(b), 2))
    db.rename_account(a, "Wallet")
    g = db.add_savings_goal("New Laptop", 2000, "USD", 850)
    print("goal saved ->", db.add_to_goal(g, 150), "| goals:", len(db.list_savings_goals()))

    print("\n== tasks status ==")
    print("cycle:", db.cycle_task_status(tid), "->", db.cycle_task_status(tid))

    print("\n== analytics ==")
    import analytics
    for i in range(5):
        d = (config.today() - dt.timedelta(days=i)).isoformat()
        db.log_habit(d, "quran", 1)
    print("tracker quran:", analytics.tracker_stats("quran"))
    print("prayer week:", analytics.prayer_completion("week"))
    print("task stats:", analytics.task_stats())

    print("\n== excel (4 workbooks) ==")
    import reports
    from openpyxl import load_workbook
    for p in reports.build_all():
        wb = load_workbook(p)
        print(" ", p.split("\\")[-1].split("/")[-1], "->", wb.sheetnames)

    print("\n== prayer (Aladhan) ==")
    import prayer
    print("next:", prayer.next_prayer())

    print("\n== telegram imports (bot/keyboards/jobs) ==")
    import keyboards, scheduler_jobs, bot, plugins_loader  # noqa
    keyboards.main_menu(); keyboards.prayer_all_buttons({}); keyboards.tracker_buttons({}, {})
    keyboards.income_categories(); keyboards.export_menu()
    print("handlers defined:",
          all(hasattr(bot, n) for n in ("cmd_transfer", "cmd_goal", "cmd_analytics",
                                        "on_callback", "on_text", "main")))

    if "--ai" in sys.argv:
        print("\n== openai (plain) ==")
        import ai
        print("AI:", ai.chat("Бо як ҷумла салом гӯй.", include_history=False, save=False)[:200])

    print("\n[OK] SELFTEST DONE")


if __name__ == "__main__":
    main()
