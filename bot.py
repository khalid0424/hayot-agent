#!/usr/bin/env python3
"""Бот Шохины — тёплый ИИ-друг и помощник.
Расходы • Намаз • Задачи • Напоминания • Трекер • ИИ • Obsidian • Excel • Профиль."""
import asyncio
import datetime as dt
import logging
import os
import re
import sys
import threading
import zipfile
from functools import wraps

from telegram import Update, BotCommand
from telegram.constants import ParseMode, ChatAction
from telegram.ext import (
    Application, ApplicationBuilder, CommandHandler, CallbackQueryHandler,
    MessageHandler, filters, ContextTypes,
)

import config
import database as db
import money
import ai
import prayer
import obsidian
import excel_report
import keyboards as kb
import scheduler_jobs
import plugins_loader
from util import safe_reply, safe_edit, safe_send

logging.basicConfig(
    format="%(asctime)s %(name)s %(levelname)s %(message)s", level=logging.INFO
)
log = logging.getLogger("hayot")


# ---------------- owner guard ----------------
def guard(update: Update) -> bool:
    oid = db.get_setting("owner_chat_id")
    cid = update.effective_chat.id
    if not oid:
        db.set_setting("owner_chat_id", cid)
        log.info("Owner set to %s", cid)
        return True
    return int(oid) == cid


def owner_only(func):
    @wraps(func)
    async def wrapper(update, context, *a, **k):
        if not guard(update):
            if update.callback_query:
                await update.callback_query.answer("⛔️ Личный бот", show_alert=True)
            elif update.message:
                await update.message.reply_text(f"⛔️ Это личный бот {config.OWNER_NAME}.")
            return
        return await func(update, context, *a, **k)
    return wrapper


# ---------------- streaming AI reply ----------------
async def stream_reply(message, user_text, extra_context=""):
    sent = await message.reply_text("✍️ …")
    queue: asyncio.Queue = asyncio.Queue()
    loop = asyncio.get_running_loop()

    def worker():
        try:
            for partial in ai.stream_chat(user_text, extra_context=extra_context):
                loop.call_soon_threadsafe(queue.put_nowait, ("p", partial))
        except Exception as e:  # noqa
            loop.call_soon_threadsafe(queue.put_nowait, ("e", str(e)))
        loop.call_soon_threadsafe(queue.put_nowait, ("done", None))

    threading.Thread(target=worker, daemon=True).start()
    final, last_edit = "", 0.0
    while True:
        kind, val = await queue.get()
        if kind == "done":
            break
        if kind == "e":
            final = (final + "\n⚠️ " + val) if final else "⚠️ Ошибка: " + val
            break
        final = val
        now = loop.time()
        if now - last_edit > 0.9:
            await safe_edit(sent, final)
            last_edit = now
    await safe_edit(sent, final or "…")


async def answer_reply(message, text, voice=False):
    """Ответ ИИ с живым доступом (финансы/планы/трекер/здоровье). Выполняется в потоке.
    Если voice=True (пользователь говорил голосом) — ИИ отвечает ещё и голосом."""
    sent = await message.reply_text("🧠 …")
    out = await asyncio.to_thread(ai.answer, text)
    await safe_edit(sent, out, parse_mode=ParseMode.MARKDOWN)
    if voice and out:
        try:
            path = config.DATA_DIR / f"reply_{message.message_id}.ogg"
            res = await asyncio.to_thread(ai.tts, out, str(path))
            if res:
                with open(res, "rb") as f:
                    await message.reply_voice(f)
                try:
                    path.unlink()
                except Exception:
                    pass
        except Exception as e:  # noqa
            log.warning("voice reply failed: %s", e)


# ---------------- commands ----------------
@owner_only
async def cmd_start(update, context):
    cid = update.effective_chat.id
    owner = db.get_setting("owner_chat_id")
    if owner and int(owner) != cid:
        await update.message.reply_text(f"⛔️ Это личный бот {config.OWNER_NAME}.")
        return
    if not owner:
        db.set_setting("owner_chat_id", cid)
        log.info("Owner set to %s", cid)
    name = config.OWNER_NAME or update.effective_user.first_name
    txt = (
        f"Привет, *{name}*! 🌷\n\n"
        "Я *Hayot* — твой тёплый ИИ-друг и помощник. Я умею:\n"
        "💰 Считать расходы и доходы\n"
        "🕌 Намаз (точное время по твоему городу) — кнопки *Прочитала/Не прочитала*\n"
        "✅ Задачи, планы и напоминания\n"
        "📊 Трекер привычек\n"
        "🧠 ИИ-совет и доброе утреннее сообщение\n"
        "📁 Obsidian — заметки и планы\n"
        "📥 Excel-отчёты и бэкап\n"
        "👤 «Обо мне» — расскажи о себе, и я буду понимать тебя лучше\n\n"
        "Каждое утро бужу тебя, говорю время намаза и вечером подвожу итоги."
    )
    await safe_reply(update.message, txt, parse_mode=ParseMode.MARKDOWN)

    # Первый запуск: сначала уточняем локацию для точного времени намаза
    if not prayer.is_configured():
        await _ask_location(update.message, context, first_time=True)
        return

    await update.message.reply_text("Выбирай меню или просто пиши/говори со мной — я живая 👇",
                                     reply_markup=kb.reply_menu())
    await update.message.reply_text("🏠 Главное меню:", reply_markup=kb.main_menu())


async def _ask_location(message, context, first_time=False):
    context.user_data["await"] = "set_location"
    intro = ("🕌 Чтобы я показывала *точное время намаза*, скажи, где ты находишься.\n\n"
             if first_time else
             "🕌 Хорошо, давай обновим локацию для времени намаза.\n\n")
    await safe_reply(
        message,
        intro +
        "📍 Нажми кнопку *«Отправить мою локацию»* (самый точный способ)\n"
        "или *✍️ напиши свой город* — например: `Стамбул` или `Душанбе, Таджикистан`.",
        parse_mode=ParseMode.MARKDOWN, reply_markup=kb.location_request(),
    )


async def _finish_onboarding(message, context):
    """После того как локация задана — показываем меню и зовём заполнить профиль."""
    await message.reply_text(
        "💛 Отлично! Теперь, чтобы я понимала тебя лучше и общалась теплее — "
        "загляни в *«Обо мне»* и расскажи о себе (можно голосом). Это по желанию 🌷",
        parse_mode=ParseMode.MARKDOWN, reply_markup=kb.reply_menu())
    await message.reply_text("🏠 Главное меню:", reply_markup=kb.main_menu())


async def _apply_city(message, context, text):
    """Пользователь ввёл город текстом. Формат: 'Город' или 'Город, Страна'."""
    parts = [p.strip() for p in text.split(",")]
    city = parts[0]
    country = parts[1] if len(parts) > 1 else ""
    prayer.set_city(city, country, label=text.strip())
    times = prayer.get_times()
    if times.get("_error") and not country:
        await safe_reply(
            message,
            f"🤔 Не нашла город «{city}». Попробуй уточнить страну: `{city}, Страна` "
            "или отправь локацию кнопкой.",
            parse_mode=ParseMode.MARKDOWN, reply_markup=kb.location_request())
        context.user_data["await"] = "set_location"
        return False
    await safe_reply(message, f"✅ Город намаза: *{prayer.location_label()}*\n\n" +
                     prayer.format_times(), parse_mode=ParseMode.MARKDOWN)
    return True


@owner_only
async def on_location(update, context):
    loc = update.message.location
    if not loc:
        return
    context.user_data.pop("await", None)
    prayer.set_coords(loc.latitude, loc.longitude)
    onboarding = not context.user_data.pop("loc_change", False)
    await safe_reply(update.message,
                     f"✅ Локация принята 📍\n\n" + prayer.format_times(),
                     parse_mode=ParseMode.MARKDOWN)
    if onboarding and not db.profile_entries(1):
        await _finish_onboarding(update.message, context)
    else:
        await update.message.reply_text("🏠 Меню:", reply_markup=kb.main_menu())


@owner_only
async def cmd_setcity(update, context):
    if context.args:
        ok = await _apply_city(update.message, context, " ".join(context.args))
        if ok:
            await update.message.reply_text("🏠 Меню:", reply_markup=kb.main_menu())
        return
    context.user_data["loc_change"] = True
    await _ask_location(update.message, context, first_time=False)


@owner_only
async def cmd_menu(update, context):
    await update.message.reply_text("🏠 Главное меню:", reply_markup=kb.main_menu())


@owner_only
async def cmd_help(update, context):
    txt = (
        "*Команды:*\n"
        "/menu — главное меню\n"
        "/expense 50 хлеб — записать расход\n"
        "/income 100 P2P — записать доход (например `/income 5000 руб зарплата @Копилка`)\n"
        "/accounts — счета и баланс\n"
        "/account_new Cash savings 2000 usd — новый счёт\n"
        "/account_rename старое новое • /account_del имя\n"
        "/deposit Cash 5000 руб — деньги на счёт\n"
        "/transfer Cash Savings 100 usd — перевод\n"
        "/goal New Laptop 2000 usd — цель накопления\n"
        "/goals — цели • /goal_add New Laptop 100\n"
        "/analytics — аналитика трекера/намаза/задач\n"
        "/setcurrency try — основная валюта (try/rub/usd/tjs)\n"
        "/setrate usd 95 — курс валюты\n"
        "/task текст !high #каждыйдень — новая задача\n"
        "/tasks — список задач\n"
        "/remind 18:30 позвонить маме — напоминание\n"
        "/prayer — время намаза\n"
        "/setcity Душанбе — сменить город намаза (или пришли локацию 📍)\n"
        "/tracker — трекер дня\n"
        "/weight 60 — записать вес\n"
        "/stats — статистика\n"
        "/plan тема — новый план (ИИ)\n"
        "/obsidian — файлы Obsidian\n"
        "/note текст — быстрая заметка\n"
        "/profile — рассказать о себе\n"
        "/export — Excel-отчёт\n"
        "/backup — полный бэкап\n"
        "/setmodel gpt-4o — модель ИИ\n"
        "⚙️ Настройки — характер ИИ, активность, провайдер, регулярный доход, город\n"
        "💰 Доход: выбери валюту кнопкой; регулярный доход — в Настройках (не вводить вручную)\n"
        "/addtracker 🏃 Бег — добавить трекер\n"
        "/code описание — добавить новую функцию (ИИ)\n\n"
        "💬 Просто пиши — я ИИ с ЖИВЫМ доступом:\n"
        "«сколько я потратила в этом месяце?», «прочитай мою заметку» — отвечу.\n\n"
        "🔔 Автоматически: утром бужу, напоминаю про намаз, вечером итоги."
    )
    await safe_reply(update.message, txt, parse_mode=ParseMode.MARKDOWN)


def _extract_tags(text):
    """Вытащить #теги из текста → (теги через запятую, остальной текст)."""
    tags = re.findall(r"#(\w+)", text)
    rest = re.sub(r"#\w+", "", text).strip()
    return ",".join(tags), rest


def _user_name(update):
    u = update.effective_user
    return (u.first_name if u else None) or config.OWNER_NAME


def _month_totals():
    """(доход, расход) за текущий месяц в основной валюте."""
    ym = config.today().strftime("%Y-%m")
    inc = sum(money.to_base(r["amount"], r["currency"])
              for r in db.all_income() if r["ts"][:7] == ym)
    exp = sum(money.to_base(r["amount"], r["currency"])
              for r in db.all_expenses() if r["ts"][:7] == ym)
    return inc, exp


@owner_only
async def cmd_expense(update, context):
    if context.args:
        await _save_expense(update, " ".join(context.args), "Другое")
    else:
        await update.message.reply_text("Выбери категорию расхода:",
                                        reply_markup=kb.expense_categories())


async def _save_expense(update, text, category):
    tags, text = _extract_tags(text)
    amount, currency, account, note = _parse_money(text, money.base_currency())
    if amount is None:
        await update.message.reply_text("Сумма не найдена. Например: 50 хлеб")
        return
    base = money.base_currency()
    aid = account["id"] if account else None
    db.add_expense(amount, category=category, note=note, currency=currency,
                   account_id=aid, tags=tags, created_by=_user_name(update))
    try:
        obsidian.append_daily(f"💸 Расход: {money.fmt(amount, currency)} — {category} {note}")
    except Exception:
        pass
    in_base = money.to_base(amount, currency)
    today_exp = sum(money.to_base(r["amount"], r["currency"])
                    for r in db.all_expenses() if r["ts"][:10] == config.today_iso())
    inc_m, exp_m = _month_totals()
    lines = [
        f"✅ *Расход добавлен:* {money.fmt(amount, currency)}"
        + (f" ≈ {money.fmt(in_base, base)}" if currency != base else ""),
        f"📂 Категория: {category}" + (f"  •  🏦 {account['name']}" if account else ""),
    ]
    if note:
        lines.append(f"📝 {note}")
    if tags:
        lines.append("🏷 " + " ".join("#" + t for t in tags.split(",")))
    lines += [
        "",
        f"💸 Потрачено сегодня: *{money.fmt(today_exp, base)}*",
        f"📅 За месяц: доход {money.fmt(inc_m, base)} • расход {money.fmt(exp_m, base)} • "
        f"итого *{money.fmt(inc_m - exp_m, base)}*",
    ]
    if account:
        bal = money.account_balance(account["id"])
        lines.append(f"💼 Баланс «{account['name']}»: *{money.fmt(bal, base)}*")
    await safe_reply(update.message, "\n".join(lines), parse_mode=ParseMode.MARKDOWN)


def _parse_money(text, default_cur):
    """Возвращает (сумма, валюта, счёт, остаток текста).
    Понимает необязательное слово-валюту (usd/руб/лира/$…) и @ИмяСчёта."""
    m = re.search(r"-?\d+[.,]?\d*", text)
    if not m:
        return None, default_cur, None, ""
    amount = float(m.group().replace(",", "."))
    rest = text.replace(m.group(), "", 1).strip()

    account = None
    am = re.search(r"@(\S+)", rest)
    if am:
        account = db.get_account_by_name(am.group(1))
        rest = rest.replace(am.group(0), "", 1).strip()

    currency = default_cur
    toks = rest.split()
    for i, tok in enumerate(toks):
        norm = money.normalize(tok)
        if norm:
            currency = norm
            toks.pop(i)
            break
    rest = " ".join(toks).strip()
    return amount, currency, account, rest


@owner_only
async def cmd_income(update, context):
    if context.args:
        await _save_income(update, " ".join(context.args))
    else:
        extra = kb.income_extra(has_last=bool(db.all_income()))
        if extra:
            await update.message.reply_text("💰 Быстрый повтор или новый доход:",
                                            reply_markup=extra)
        await update.message.reply_text("Выбери категорию дохода:",
                                        reply_markup=kb.income_categories())


async def _save_income(update, text, source=None, default_cur=None):
    tags, text = _extract_tags(text)
    amount, currency, account, rest = _parse_money(text, default_cur or "USD")
    if amount is None:
        await update.message.reply_text(
            "Например: `/income 100 Зарплата` или `/income 5000 руб зарплата @Копилка`",
            parse_mode=ParseMode.MARKDOWN)
        return
    if source:
        note = rest
    else:
        source, note = rest, ""
    aid = account["id"] if account else None
    db.add_income(amount, source=source, note=note, currency=currency,
                  account_id=aid, tags=tags, created_by=_user_name(update))
    try:
        obsidian.append_daily(f"💰 Доход: {money.fmt(amount, currency)} — {source}")
    except Exception:
        pass

    base = money.base_currency()
    in_base = money.to_base(amount, currency)
    inc_m, exp_m = _month_totals()
    today_inc = sum(money.to_base(r["amount"], r["currency"]) for r in db.all_income()
                    if r["ts"][:10] == config.today_iso())
    lines = [
        f"✅ *Доход добавлен:* {money.fmt(amount, currency)}"
        + (f" ≈ {money.fmt(in_base, base)}" if currency != base else ""),
        f"📂 Категория: {source or '—'}" + (f"  •  🏦 {account['name']}" if account else ""),
    ]
    if note:
        lines.append(f"📝 {note}")
    if tags:
        lines.append("🏷 " + " ".join("#" + t for t in tags.split(",")))
    lines += [
        "",
        f"📈 Доход сегодня: *{money.fmt(today_inc, base)}*",
        f"📅 За месяц: доход {money.fmt(inc_m, base)} • расход {money.fmt(exp_m, base)} • "
        f"итого *{money.fmt(inc_m - exp_m, base)}*",
    ]
    if account:
        bal = money.account_balance(account["id"])
        lines.append(f"💼 Баланс «{account['name']}»: *{money.fmt(bal, base)}*"
                     + (f" / цель {money.fmt(money.convert(account['goal'], account['currency'], base), base)}"
                        if account["goal"] else ""))
    await safe_reply(update.message, "\n".join(lines), parse_mode=ParseMode.MARKDOWN)


# ---------------- accounts & currency ----------------
async def _save_recurring(update, text):
    """Разбор 'сумма валюта день источник' → новый регулярный доход."""
    amount, currency, _account, rest = _parse_money(text, money.base_currency())
    if amount is None:
        await update.message.reply_text(
            "Не поняла сумму. Пример: `5000 usd 1 Зарплата`", parse_mode=ParseMode.MARKDOWN)
        return
    day = 1
    toks = rest.split()
    for i, tok in enumerate(toks):
        if tok.isdigit() and 1 <= int(tok) <= 28:
            day = int(tok)
            toks.pop(i)
            break
    source = " ".join(toks).strip() or "Регулярный доход"
    db.add_recurring_income(amount, currency, source=source, day=day)
    await safe_reply(
        update.message,
        f"✅ Регулярный доход: {money.fmt(amount, currency)} — {source}, "
        f"каждый месяц {day}-го числа.\nНачислится автоматически 💛",
        parse_mode=ParseMode.MARKDOWN, reply_markup=kb.recurring_menu(db.list_recurring_income()))


@owner_only
async def cmd_accounts(update, context):
    accs = db.list_accounts()
    base = money.base_currency()
    if not accs:
        await update.message.reply_text(
            "🏦 Счетов пока нет. Создай кнопкой 👇 или командой "
            "`/account_new Копилка savings 1000 usd`.",
            parse_mode=ParseMode.MARKDOWN, reply_markup=kb.account_create_button())
        return
    lines = ["🏦 *Счета:*"]
    for acc in accs:
        bal = money.account_balance(acc["id"])
        line = f"• *{acc['name']}* — {money.fmt(bal, base)}"
        if acc["goal"]:
            gb = money.convert(acc["goal"], acc["currency"], base)
            pct = round(100 * bal / gb) if gb else 0
            line += f"  ({pct}% из {money.fmt(gb, base)})"
        lines.append(line)
    lines.append("\nПоложить деньги: `/deposit Копилка 5000 руб`")
    await safe_reply(update.message, "\n".join(lines), parse_mode=ParseMode.MARKDOWN,
                     reply_markup=kb.account_create_button())


@owner_only
async def cmd_account_new(update, context):
    args = context.args
    if not args:
        await update.message.reply_text(
            "Формат: `/account_new <имя> [тип] [цель] [валюта]`\n"
            "Пример: `/account_new Копилка savings 2000 usd`",
            parse_mode=ParseMode.MARKDOWN)
        return
    name = args[0]
    if db.get_account_by_name(name):
        await update.message.reply_text("Такой счёт уже есть.")
        return
    kind = "general"
    goal = 0.0
    currency = money.base_currency()
    for tok in args[1:]:
        norm = money.normalize(tok)
        gm = re.fullmatch(r"\d+[.,]?\d*", tok)
        if norm:
            currency = norm
        elif gm:
            goal = float(tok.replace(",", "."))
        else:
            kind = tok
    db.add_account(name, kind=kind, currency=currency, goal=goal)
    msg = f"✅ Счёт создан: *{name}* ({kind}, {currency})"
    if goal:
        msg += f"\n🎯 Цель: {money.fmt(goal, currency)}"
    msg += f"\nПоложить деньги: `/deposit {name} 5000`"
    await safe_reply(update.message, msg, parse_mode=ParseMode.MARKDOWN)


@owner_only
async def cmd_deposit(update, context):
    args = context.args
    if len(args) < 2:
        await update.message.reply_text(
            "Формат: `/deposit <счёт> <сумма> [валюта] [заметка]`\n"
            "Пример: `/deposit Копилка 5000 руб зарплата` (чтобы снять — сумма с минусом)",
            parse_mode=ParseMode.MARKDOWN)
        return
    acc = db.get_account_by_name(args[0])
    if not acc:
        await update.message.reply_text("Такого счёта нет. Смотри `/accounts`.",
                                        parse_mode=ParseMode.MARKDOWN)
        return
    amount, currency, _, note = _parse_money(" ".join(args[1:]), acc["currency"])
    if amount is None:
        await update.message.reply_text("Сумма не найдена.")
        return
    kind = "deposit" if amount >= 0 else "withdraw"
    db.add_account_tx(acc["id"], amount, currency=currency, kind=kind, note=note)
    bal = money.account_balance(acc["id"])
    base = money.base_currency()
    verb = "добавлено" if amount >= 0 else "снято"
    msg = (f"✅ {money.fmt(abs(amount), currency)} на «{acc['name']}» — {verb}.\n"
           f"💼 Баланс: *{money.fmt(bal, base)}*")
    if acc["goal"]:
        gb = money.convert(acc["goal"], acc["currency"], base)
        pct = round(100 * bal / gb) if gb else 0
        msg += f"\n🎯 {pct}% от цели {money.fmt(gb, base)}"
        if pct >= 100:
            msg += "  🎉 Цель достигнута!"
    await safe_reply(update.message, msg, parse_mode=ParseMode.MARKDOWN)


@owner_only
async def cmd_transfer(update, context):
    args = context.args
    if len(args) < 3:
        await update.message.reply_text(
            "Формат: `/transfer <откуда> <куда> <сумма> [валюта]`\n"
            "Пример: `/transfer Cash Savings 100 usd`", parse_mode=ParseMode.MARKDOWN)
        return
    fa = db.get_account_by_name(args[0])
    ta = db.get_account_by_name(args[1])
    if not fa or not ta:
        await update.message.reply_text("Один из счетов не найден. Смотри `/accounts`.",
                                        parse_mode=ParseMode.MARKDOWN)
        return
    amount, currency, _, _ = _parse_money(" ".join(args[2:]), fa["currency"])
    if amount is None or amount <= 0:
        await update.message.reply_text("Укажи корректную сумму.")
        return
    db.transfer_between(fa["id"], ta["id"], amount, currency=currency)
    base = money.base_currency()
    msg = (f"🔁 *Перевод:* {money.fmt(amount, currency)}\n"
           f"{fa['name']} → {ta['name']}\n\n"
           f"💼 {fa['name']}: *{money.fmt(money.account_balance(fa['id']), base)}*\n"
           f"💼 {ta['name']}: *{money.fmt(money.account_balance(ta['id']), base)}*")
    await safe_reply(update.message, msg, parse_mode=ParseMode.MARKDOWN)


@owner_only
async def cmd_account_rename(update, context):
    args = context.args
    if len(args) < 2:
        await update.message.reply_text(
            "Формат: `/account_rename <старое> <новое>`", parse_mode=ParseMode.MARKDOWN)
        return
    acc = db.get_account_by_name(args[0])
    if not acc:
        await update.message.reply_text("Такого счёта нет.")
        return
    db.rename_account(acc["id"], args[1])
    await update.message.reply_text(f"✅ Счёт переименован: {args[0]} → *{args[1]}*",
                                    parse_mode=ParseMode.MARKDOWN)


@owner_only
async def cmd_account_del(update, context):
    if not context.args:
        await update.message.reply_text(
            "Формат: `/account_del <имя>`", parse_mode=ParseMode.MARKDOWN)
        return
    acc = db.get_account_by_name(context.args[0])
    if not acc:
        await update.message.reply_text("Такого счёта нет.")
        return
    db.delete_account(acc["id"])
    await update.message.reply_text(f"🗑 Счёт удалён: *{acc['name']}*",
                                    parse_mode=ParseMode.MARKDOWN)


@owner_only
async def cmd_goals(update, context):
    goals = db.list_savings_goals()
    if not goals:
        await update.message.reply_text(
            "🎯 Целей пока нет.\nНовая цель: `/goal New Laptop 2000 usd`",
            parse_mode=ParseMode.MARKDOWN)
        return
    lines = ["🎯 *Цели накопления:*"]
    for g in goals:
        pct = round(100 * (g["saved"] or 0) / g["target"]) if g["target"] else 0
        bar = "█" * (pct // 10) + "░" * (10 - pct // 10)
        lines.append(
            f"• *{g['name']}* — {money.fmt(g['saved'], g['currency'])} / "
            f"{money.fmt(g['target'], g['currency'])}\n  `{bar}` {pct}%")
    lines.append("\nПополнить: `/goal_add New Laptop 100`")
    await safe_reply(update.message, "\n".join(lines), parse_mode=ParseMode.MARKDOWN)


@owner_only
async def cmd_goal(update, context):
    args = context.args
    if len(args) < 2:
        await update.message.reply_text(
            "Формат: `/goal <имя> <цель> [валюта]`\n"
            "Пример: `/goal New Laptop 2000 usd`", parse_mode=ParseMode.MARKDOWN)
        return
    currency = money.base_currency()
    target = None
    name_parts = []
    for tok in args:
        norm = money.normalize(tok)
        gm = re.fullmatch(r"\d+[.,]?\d*", tok)
        if norm:
            currency = norm
        elif gm and target is None:
            target = float(tok.replace(",", "."))
        else:
            name_parts.append(tok)
    name = " ".join(name_parts)
    if not name or not target:
        await update.message.reply_text("Укажи имя и сумму цели.")
        return
    if db.get_goal_by_name(name):
        await update.message.reply_text("Такая цель уже есть.")
        return
    db.add_savings_goal(name, target, currency=currency)
    await safe_reply(update.message,
                     f"🎯 Новая цель: *{name}*\nЦель: {money.fmt(target, currency)}\n"
                     f"Пополнить: `/goal_add {name} 100`", parse_mode=ParseMode.MARKDOWN)


@owner_only
async def cmd_goal_add(update, context):
    args = context.args
    if len(args) < 2:
        await update.message.reply_text(
            "Формат: `/goal_add <имя> <сумма>`\nПример: `/goal_add New Laptop 100`",
            parse_mode=ParseMode.MARKDOWN)
        return
    m = re.search(r"-?\d+[.,]?\d*", " ".join(args))
    name = re.sub(r"-?\d+[.,]?\d*", "", " ".join(args)).strip()
    g = db.get_goal_by_name(name)
    if not g or not m:
        await update.message.reply_text("Цель не найдена или сумма неверная.")
        return
    amount = float(m.group().replace(",", "."))
    saved = db.add_to_goal(g["id"], amount)
    pct = round(100 * saved / g["target"]) if g["target"] else 0
    msg = (f"✅ {money.fmt(amount, g['currency'])} добавлено к «{g['name']}».\n"
           f"💰 Накоплено: *{money.fmt(saved, g['currency'])}* / {money.fmt(g['target'], g['currency'])}\n"
           f"📊 Прогресс: *{pct}%*")
    if pct >= 100:
        msg += "  🎉 Цель достигнута!"
    await safe_reply(update.message, msg, parse_mode=ParseMode.MARKDOWN)


@owner_only
async def cmd_analytics(update, context):
    await _analytics(update.message)


async def _analytics(message):
    import analytics
    lines = ["📈 *Аналитика*\n", "🕌 *Намаз:*"]
    for label, period in (("Неделя", "week"), ("Месяц", "month"), ("Год", "year")):
        c = analytics.prayer_completion(period)
        lines.append(f"  • {label}: {c['prayed']}/{c['total']} ({c['pct']}%)")
    lines.append("\n📊 *Трекеры (30/60/90 дней • серия • %):*")
    stats = analytics.all_tracker_stats()
    if stats:
        for key, (lbl, s) in list(stats.items())[:12]:
            lines.append(
                f"  • {lbl[:20]}: {s['done30']}/{s['seen30']} • {s['done60']}/{s['seen60']} • "
                f"{s['done90']}/{s['seen90']} • 🔥{s['current_streak']}"
                f"(макс {s['longest_streak']}) • {s['completion_rate']}%")
    else:
        lines.append("  (данных нет)")
    t = analytics.task_stats()
    lines += [
        "\n✅ *Задачи:*",
        f"  • Выполнено: {t['completed']} • Открыто: {t['pending']} • В работе: {t['in_progress']} • Отменено: {t['cancelled']}",
        f"  • Процент выполнения: {t['completion_rate']}% • В день ~{t['avg_daily']}",
    ]
    await safe_reply(message, "\n".join(lines), parse_mode=ParseMode.MARKDOWN)


@owner_only
async def cmd_setcurrency(update, context):
    if not context.args:
        await update.message.reply_text(
            f"Основная валюта сейчас: *{money.base_currency()}*\n"
            "Сменить: `/setcurrency try` (или rub / usd / tjs)", parse_mode=ParseMode.MARKDOWN)
        return
    norm = money.normalize(context.args[0])
    if not norm:
        await update.message.reply_text("Неизвестная валюта. Только: try, rub, usd, tjs")
        return
    money.set_base_currency(norm)
    await update.message.reply_text(
        f"✅ Основная валюта теперь: {norm} ({money.SYMBOL.get(norm, norm)}).\n"
        "Все расчёты и Excel будут в этой валюте.")


@owner_only
async def cmd_setrate(update, context):
    args = context.args
    if len(args) < 2:
        r = money.rates()
        cur = ", ".join(f"1 {c}={r[c]:.2f}₽" for c in money.CURRENCIES)
        await update.message.reply_text(
            f"Курсы (рублей за 1 единицу):\n{cur}\n\n"
            "Сменить: `/setrate usd 95` (т.е. 1$ = 95₽)", parse_mode=ParseMode.MARKDOWN)
        return
    norm = money.set_rate(args[0], args[1].replace(",", "."))
    if not norm:
        await update.message.reply_text("Неизвестная валюта.")
        return
    await update.message.reply_text(f"✅ Новый курс: 1 {norm} = {float(args[1].replace(',','.')):.2f}₽")


@owner_only
async def cmd_task(update, context):
    if not context.args:
        context.user_data["await"] = "task"
        await update.message.reply_text("Напиши задачу (для ежедневной добавь #каждыйдень):")
        return
    await _save_task(update, " ".join(context.args))


async def _save_task(update, text):
    repeat = "none"
    if "#каждыйдень" in text or "#ежедневно" in text or "#daily" in text.lower():
        repeat = "daily"
        for tok in ("#каждыйдень", "#ежедневно", "#daily", "#Daily"):
            text = text.replace(tok, "")
        text = text.strip()
    priority = "normal"
    pm = re.search(r"!(high|low|normal|важн\w*|низк\w*)", text, re.I)
    if pm:
        tok = pm.group(1).lower()
        priority = "high" if tok.startswith(("high", "важн")) else (
            "low" if tok.startswith(("low", "низк")) else "normal")
        text = text.replace(pm.group(0), "").strip()
    tid = db.add_task(text, repeat=repeat, priority=priority)
    extra = " (ежедневно 🔁)" if repeat == "daily" else ""
    if priority == "high":
        extra += " 🔴"
    await safe_reply(update.message, f"✅ Задача #{tid} добавлена: {text}{extra}",
                     reply_markup=kb.back_home())


@owner_only
async def cmd_tasks(update, context):
    tasks = db.list_tasks()
    if not tasks:
        await update.message.reply_text("Открытых задач нет. ➕ добавь:",
                                        reply_markup=kb.task_buttons([]))
        return
    await update.message.reply_text("✅ *Твои задачи:*", parse_mode=ParseMode.MARKDOWN,
                                    reply_markup=kb.task_buttons(tasks))


@owner_only
async def cmd_remind(update, context):
    if not context.args:
        context.user_data["await"] = "remind"
        await update.message.reply_text(
            "Напиши напоминание. Формат:\n"
            "`18:30 позвонить маме`\n"
            "`30m выпить чай`  (через 30 мин)\n"
            "`каждыйдень 09:00 витамины`", parse_mode=ParseMode.MARKDOWN)
        return
    await _save_reminder(update, context, " ".join(context.args))


async def _save_reminder(update, context, text):
    now = dt.datetime.now(config.TZ)
    repeat = "none"
    if text.lower().startswith(("каждыйдень", "ежедневно", "harruz", "daily", "ҳаруз")):
        repeat = "daily"
        text = re.sub(r"^\S+\s*", "", text)
    fire = None
    rel = re.match(r"(\d+)\s*(m|h|мин|час|ч)\s+(.*)", text, re.I)
    hm = re.match(r"(\d{1,2}):(\d{2})\s+(.*)", text)
    if rel:
        n = int(rel.group(1))
        unit = rel.group(2).lower()
        mins = n * (60 if unit in ("h", "час", "ч") else 1)
        fire = now + dt.timedelta(minutes=mins)
        body = rel.group(3)
    elif hm:
        h, m = int(hm.group(1)), int(hm.group(2))
        fire = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if fire <= now and repeat == "none":
            fire += dt.timedelta(days=1)
        body = hm.group(3)
    else:
        await update.message.reply_text("Неверный формат. Например: 18:30 позвонить маме")
        return
    rid = db.add_reminder(body, fire.isoformat(), repeat)
    scheduler_jobs.schedule_reminder(context.job_queue, rid, body, fire, repeat)
    rep = " 🔁 ежедневно" if repeat == "daily" else ""
    await safe_reply(update.message,
                     f"⏰ Напоминание поставлено: *{fire.strftime('%H:%M')}*{rep}\n{body}",
                     parse_mode=ParseMode.MARKDOWN)


@owner_only
async def cmd_prayer(update, context):
    today = config.today().isoformat()
    status = db.prayer_status_today(today)
    txt = prayer.format_times() + "\n\nТы помолилась? (кнопки)"
    await safe_reply(update.message, txt, parse_mode=ParseMode.MARKDOWN,
                     reply_markup=kb.prayer_all_buttons(status))


@owner_only
async def cmd_tracker(update, context):
    await _show_tracker(update.message, edit=False)


async def _show_tracker(message, edit=False):
    today = config.today().isoformat()
    ps = db.prayer_status_today(today)
    hs = db.habits_today(today)
    cu = db.list_custom_habits()
    hidden = db.hidden_habits()
    prayed = sum(1 for v in ps.values() if v == "prayed")
    all_keys = [k for k in config.HABITS if k not in hidden] + list(cu)
    done = sum(1 for k in all_keys if hs.get(k))
    txt = (f"📊 *Трекер дня — {today}*\n\n"
           f"🕌 Намаз: {prayed}/5   💪 Привычки: {done}/{len(all_keys)}\n\n"
           "Нажми, чтобы отметить:")
    markup = kb.tracker_buttons(hs, ps, cu, hidden)
    if edit:
        await safe_edit(message, txt, parse_mode=ParseMode.MARKDOWN, reply_markup=markup)
    else:
        await safe_reply(message, txt, parse_mode=ParseMode.MARKDOWN, reply_markup=markup)


@owner_only
async def cmd_weight(update, context):
    if not context.args:
        context.user_data["await"] = "weight"
        await update.message.reply_text("Напиши свой вес сегодня (кг), например: 60")
        return
    await _save_weight(update, context.args[0])


async def _save_weight(update, val):
    try:
        w = float(val.replace(",", "."))
    except ValueError:
        await update.message.reply_text("Неверное число. Например: 60")
        return
    today = config.today().isoformat()
    db.log_weight(today, w)
    await safe_reply(update.message,
                     f"⚖️ Вес записан: *{w} кг* 💛",
                     parse_mode=ParseMode.MARKDOWN)


@owner_only
async def cmd_stats(update, context):
    await _stats(update.message, context)


async def _stats(message, context):
    await message.chat.send_action(ChatAction.TYPING)
    today = config.today()
    week_ago = (today - dt.timedelta(days=7)).isoformat()
    start_iso = week_ago + "T00:00"
    end_iso = today.isoformat() + "T23:59"
    cats = db.expenses_by_category(start_iso, end_iso)
    base = money.base_currency()
    exp_total = sum(c["total"] for c in cats)
    pstats = db.prayer_stats(week_ago, today.isoformat())
    pr_total = sum(p["prayed"] for p in pstats)
    pr_all = sum(p["total"] for p in pstats)
    weights = db.all_weight()
    lines = ["📈 *Статистика за 7 дней*\n", f"💸 Расходы: *{exp_total:.0f} {money.SYMBOL.get(base, base)}*"]
    for c in cats[:6]:
        lines.append(f"   • {c['category']}: {c['total']:.0f}")
    lines.append(f"\n🕌 Намаз: *{pr_total}/{pr_all}*" if pr_all else "\n🕌 Намаз: данных нет")
    if weights:
        lines.append(f"⚖️ Последний вес: *{weights[-1]['weight']} кг*")
    lines.append("\n📥 Для Excel: /export")
    await safe_reply(message, "\n".join(lines), parse_mode=ParseMode.MARKDOWN)


@owner_only
async def cmd_export(update, context):
    await update.message.reply_text("Что хочешь?", reply_markup=kb.export_menu())


@owner_only
async def cmd_backup(update, context):
    await _do_backup(update.message, context)


_EXCEL_KINDS = {
    "finance": (excel_report.build_finance, "💰 Финансы — транзакции, счета, цели, dashboard"),
    "trackers": (excel_report.build_trackers, "📊 Трекеры — привычки, серии, аналитика"),
    "prayer": (excel_report.build_prayer, "🕌 Намаз — статистика, heatmap, %"),
    "tasks": (excel_report.build_tasks, "✅ Задачи — статусы, продуктивность"),
}


async def _do_excel(message, context):
    await _do_excel_kind(message, context, "finance")


async def _do_excel_kind(message, context, kind):
    await message.chat.send_action(ChatAction.UPLOAD_DOCUMENT)
    if kind == "all":
        paths = await asyncio.to_thread(excel_report.build_all)
        for p in paths:
            with open(p, "rb") as f:
                await context.bot.send_document(message.chat.id, f,
                                                filename=os.path.basename(p))
        return
    builder, caption = _EXCEL_KINDS.get(kind, _EXCEL_KINDS["finance"])
    path = await asyncio.to_thread(builder)
    with open(path, "rb") as f:
        await context.bot.send_document(message.chat.id, f,
                                        filename=os.path.basename(path), caption=caption)


async def _do_backup(message, context):
    await message.chat.send_action(ChatAction.UPLOAD_DOCUMENT)
    stamp = dt.datetime.now(config.TZ).strftime("%Y%m%d_%H%M")
    zpath = config.EXPORT_DIR / f"backup_{stamp}.zip"

    def make_zip():
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
            if config.DB_PATH.exists():
                z.write(config.DB_PATH, "hayot.db")
            if config.VAULT_PATH.exists():
                for p in config.VAULT_PATH.rglob("*"):
                    if p.is_file():
                        z.write(p, "vault/" + str(p.relative_to(config.VAULT_PATH)))
        return zpath

    await asyncio.to_thread(make_zip)
    with open(zpath, "rb") as f:
        await context.bot.send_document(message.chat.id, f, filename=zpath.name,
                                        caption="💾 Полный бэкап: база + Obsidian")


@owner_only
async def cmd_plan(update, context):
    if not context.args:
        context.user_data["await"] = "plan"
        await update.message.reply_text("О чём составить план? (напиши тему)")
        return
    await _make_plan(update, context, " ".join(context.args))


async def _make_plan(update, context, topic):
    msg = await update.message.reply_text("🧠 Составляю план…")
    content = await asyncio.to_thread(ai.make_plan, topic)
    try:
        rel = obsidian.write_plan(topic[:50], content)
        saved = f"\n\n💾 Сохранено в Obsidian: `{rel}`"
    except Exception as e:
        saved = f"\n\n⚠️ Не сохранилось: {e}"
    preview = content[:3500]
    await safe_edit(msg, preview + saved, parse_mode=ParseMode.MARKDOWN)


@owner_only
async def cmd_obsidian(update, context):
    await _obsidian_list(update.message, context)


async def _obsidian_list(message, context):
    files = obsidian.list_files()
    if not files:
        await message.reply_text("Хранилище пусто или не найдено.")
        return
    context.user_data["obs_files"] = files
    from telegram import InlineKeyboardButton as Bn, InlineKeyboardMarkup as Mk
    rows = [[Bn(f"📄 {f[:45]}", callback_data=f"obs:{i}")] for i, f in enumerate(files[:30])]
    rows.append([Bn("🔍 Поиск", callback_data="obs:search"), Bn("🏠", callback_data="m:home")])
    await message.reply_text(f"📁 *Obsidian* ({len(files)} файлов):",
                             parse_mode=ParseMode.MARKDOWN, reply_markup=Mk(rows))


@owner_only
async def cmd_note(update, context):
    if not context.args:
        context.user_data["await"] = "note"
        await update.message.reply_text("Напиши заметку:")
        return
    text = " ".join(context.args)
    db.add_note(text)
    try:
        obsidian.append_daily(f"📝 {text}")
    except Exception:
        pass
    await update.message.reply_text("📝 Сохранено (база + дневник Obsidian).")


@owner_only
async def cmd_profile(update, context):
    await _show_profile_menu(update.message, context, edit=False)


async def _show_profile_menu(message, context, edit=False):
    entries = db.profile_entries(1)
    has = bool(entries)
    txt = (
        "👤 *Обо мне*\n\n"
        "Здесь ты можешь рассказать мне о себе — голосом или текстом 🎙✍️\n"
        "Что любишь, чем занимаешься, как настроение, что важно. Я всё запомню "
        "и буду общаться с тобой теплее и понимать тебя лучше."
    )
    markup = kb.profile_menu(has)
    if edit:
        await safe_edit(message, txt, parse_mode=ParseMode.MARKDOWN, reply_markup=markup)
    else:
        await safe_reply(message, txt, parse_mode=ParseMode.MARKDOWN, reply_markup=markup)


@owner_only
async def cmd_addtracker(update, context):
    if not context.args:
        context.user_data["await"] = "addtracker"
        await update.message.reply_text(
            "➕ Новый трекер: напиши эмодзи и название. Например: 🏃 Бег 5км")
        return
    label = " ".join(context.args)[:40]
    key = "c_" + (re.sub(r"\W+", "_", label.lower()).strip("_")[:18] or "trk")
    db.add_custom_habit(key, label)
    await update.message.reply_text(f"✅ Новый трекер добавлен: {label}\nСмотри в /tracker.")


@owner_only
async def cmd_setmodel(update, context):
    if not context.args:
        await update.message.reply_text(f"Текущая модель: {ai.model()}\nНапример: /setmodel gpt-4o")
        return
    db.set_setting("ai_model", context.args[0])
    await update.message.reply_text(f"✅ Модель ИИ: {context.args[0]}")


@owner_only
async def cmd_id(update, context):
    await update.message.reply_text(f"Chat ID: {update.effective_chat.id}")


# ---------------- health (медицинский раздел) ----------------
@owner_only
async def cmd_health(update, context):
    await _show_health_menu(update.message, context, edit=False)


async def _show_health_menu(message, context, edit=False):
    has = bool(db.health_entries(1))
    txt = (
        "🩺 *Здоровье*\n\n"
        "Здесь храни свои медданные: 🩺 врач/приёмы, 🧪 анализы, 🧬 гормоны, "
        "💊 лекарства и другое. Можно текстом или голосом 🎙\n\n"
        "ИИ видит эти данные и поможет разобраться, напомнит и поддержит "
        "(но он не заменяет врача 💛)."
    )
    markup = kb.health_menu(has)
    if edit:
        await safe_edit(message, txt, parse_mode=ParseMode.MARKDOWN, reply_markup=markup)
    else:
        await safe_reply(message, txt, parse_mode=ParseMode.MARKDOWN, reply_markup=markup)


async def _health_callback(q, context, data):
    if data == "health:add":
        await q.edit_message_text("В какую категорию добавить запись?",
                                  reply_markup=kb.health_categories())
        return
    if data.startswith("healthcat:"):
        cat = data.split(":", 1)[1]
        context.user_data["health_cat"] = cat
        context.user_data["await"] = "health_add"
        label = db.HEALTH_CATEGORIES.get(cat, cat)
        await q.edit_message_text(
            f"{label}\nНапиши или наговори данные (например результат анализа, "
            "назначение врача, уровень гормона). Можно несколько сообщений.")
        return
    if data == "health:show":
        txt = db.health_text()
        if not txt:
            await q.edit_message_text("Пока нет медданных.", reply_markup=kb.health_menu(False))
            return
        await safe_edit(q.message, "🩺 *Твои медданные:*\n\n" + txt[:3500],
                        parse_mode=ParseMode.MARKDOWN, reply_markup=kb.health_menu(True))
        return
    if data == "health:clear":
        db.clear_health()
        await q.edit_message_text("🗑 Медданные очищены.", reply_markup=kb.health_menu(False))
        return


# ---------------- self-modify ----------------
@owner_only
async def cmd_code(update, context):
    if not context.args:
        context.user_data["await"] = "code"
        await update.message.reply_text(
            "✏️ Какую новую функцию добавить? Опиши.\n"
            "Пример: «команда /joke, которая присылает шутку»")
        return
    await _generate_code(update, context, " ".join(context.args))


async def _generate_code(update, context, desc):
    msg = await update.message.reply_text("🧠 Пишу код плагина…")
    prompt = (
        plugins_loader.PLUGIN_API_DOC +
        "\n\nТеперь напиши полный плагин на Python для этого запроса. "
        "ТОЛЬКО код Python, без пояснений, без ```. Запрос: " + desc
    )
    code = await asyncio.to_thread(ai.chat, prompt, False, "", False)
    code = re.sub(r"^```[a-zA-Z]*\n?", "", code.strip())
    code = re.sub(r"\n?```$", "", code).strip()
    ok, err = plugins_loader.validate_code(code)
    if not ok:
        await safe_edit(msg, f"⚠️ В сгенерированном коде ошибка:\n{err}")
        return
    slug = re.sub(r"\W+", "_", desc.lower())[:24].strip("_") or "feature"
    pending = config.PLUGINS_DIR / f"pending_{slug}.py"
    pending.write_text(code, encoding="utf-8")
    context.user_data["pending_plugin"] = str(pending)
    preview = code[:3000]
    await safe_edit(msg, f"```python\n{preview}\n```\n\nПрименить?",
                    parse_mode=ParseMode.MARKDOWN, reply_markup=kb.confirm_code())


# ---------------- callback router ----------------
@owner_only
async def on_callback(update, context):
    q = update.callback_query
    data = q.data
    await q.answer()

    if data == "noop":
        return
    if data == "m:home":
        await q.edit_message_text("🏠 Главное меню:", reply_markup=kb.main_menu())
        return

    if data.startswith("m:"):
        await _menu_route(q, context, data[2:])
        return

    if data.startswith("pray:"):
        _, p, status = data.split(":")
        today = config.today().isoformat()
        db.log_prayer(today, p, status)
        emoji = "✅" if status == "prayed" else "❌"
        if q.message and "Трекер" in (q.message.text or ""):
            ps = db.prayer_status_today(today)
            hs = db.habits_today(today)
            await q.edit_message_reply_markup(
                reply_markup=kb.tracker_buttons(hs, ps, db.list_custom_habits(), db.hidden_habits()))
        else:
            await q.edit_message_text(
                f"{emoji} Намаз {config.PRAYER_TJ[p]} — "
                f"{'молодец, прочитала!' if status=='prayed' else 'не пропусти!'}")
        return

    if data.startswith("habit:"):
        await _habit_callback(q, context, data)
        return

    if data.startswith("expcat:"):
        cat = data.split(":", 1)[1]
        context.user_data["exp_cat"] = cat.split(" ", 1)[-1]
        context.user_data["await"] = "expense"
        await q.edit_message_text(f"Категория: {cat}\nНапиши сумму и заметку (например: 50 хлеб):")
        return

    if data.startswith("inccat:"):
        cat = data.split(":", 1)[1]
        context.user_data["inc_cat"] = cat.split(" ", 1)[-1]
        await q.edit_message_text(
            f"Категория: {cat}\nВыбери валюту дохода:",
            reply_markup=kb.currency_picker("inc"))
        return

    if data.startswith("inccur:"):
        cur = data.split(":", 1)[1]
        context.user_data["inc_cur"] = cur
        context.user_data["await"] = "income"
        await q.edit_message_text(
            f"Валюта: {money.SYMBOL.get(cur, cur)} {cur}\n"
            "Напиши сумму и заметку (например: `100 зарплата`):",
            parse_mode=ParseMode.MARKDOWN)
        return

    if data == "inc:repeat":
        last = db.all_income()
        if not last:
            await q.edit_message_text("Пока нет ни одного дохода, чтобы повторить.")
            return
        r = last[-1]
        db.add_income(r["amount"], source=r["category"] if "category" in r.keys() else "",
                      currency=r["currency"], created_by=_user_name(update))
        await q.edit_message_text(
            f"✅ Повторил последний доход: {money.fmt(r['amount'], r['currency'])}"
            f" — {r['category'] if 'category' in r.keys() else ''}")
        return

    if data.startswith("task:"):
        await _task_callback(q, context, data)
        return

    if data.startswith("rem:"):
        await _reminder_callback(q, context, data)
        return

    if data.startswith("prof:"):
        await _profile_callback(q, context, data)
        return

    if data.startswith("exp:"):
        kind = data.split(":", 1)[1]
        if kind == "backup":
            await _do_backup(q.message, context)
        else:
            await _do_excel_kind(q.message, context, kind)
        return

    if data.startswith("obs:"):
        await _obs_callback(q, context, data)
        return

    if data.startswith("code:"):
        await _code_callback(q, context, data)
        return

    if data.startswith("health:") or data.startswith("healthcat:"):
        await _health_callback(q, context, data)
        return

    if data.startswith("set:"):
        await _settings_callback(q, context, data.split(":", 1)[1])
        return

    if data.startswith("act:"):
        level = data.split(":", 1)[1]
        db.set_setting("ai_activity", level)
        try:
            scheduler_jobs.schedule_random_motivation(context)
        except Exception:
            pass
        await q.edit_message_text(
            f"✅ Активность ИИ: *{level}*", parse_mode=ParseMode.MARKDOWN,
            reply_markup=kb.activity_menu(level))
        return

    if data.startswith("rec:"):
        await _recurring_callback(q, context, data)
        return

    if data.startswith("acc:") or data.startswith("acccur:"):
        await _account_callback(q, context, data)
        return

    if data.startswith("prov:"):
        prov = data.split(":", 1)[1]
        db.set_setting("ai_provider", prov)
        hint = {
            "openai": "Модель, например: `gpt-4o`, `gpt-4o-mini`",
            "openrouter": "Модель, например: `openai/gpt-4o-mini`, `anthropic/claude-3.5-sonnet`",
            "gemini": "Модель, например: `gemini-1.5-flash`, `gemini-1.5-pro`",
        }[prov]
        context.user_data["await"] = "set_key"
        await q.edit_message_text(
            f"✅ Провайдер: *{prov}*\n\n"
            f"Теперь пришли свой *API-ключ* для {prov}.\n"
            f"(Потом смени модель через ⚙️ Настройки → Модель. {hint})",
            parse_mode=ParseMode.MARKDOWN)
        return


async def _settings_callback(q, context, what):
    if what == "provider":
        await q.edit_message_text(
            f"🤖 Текущий провайдер: *{ai.provider()}*\nВыбери провайдера ИИ:",
            parse_mode=ParseMode.MARKDOWN, reply_markup=kb.provider_choice())
    elif what == "model":
        context.user_data["await"] = "set_model"
        await q.edit_message_text(
            f"🧠 Текущая модель: `{ai.model()}`\nПришли название новой модели:",
            parse_mode=ParseMode.MARKDOWN)
    elif what == "key":
        context.user_data["await"] = "set_key"
        await q.edit_message_text(
            f"🔑 Пришли API-ключ для провайдера *{ai.provider()}*:",
            parse_mode=ParseMode.MARKDOWN)
    elif what == "location":
        context.user_data["loc_change"] = True
        await _ask_location(q.message, context, first_time=False)
    elif what == "currency":
        await q.edit_message_text(
            "💱 Смени основную валюту командой `/setcurrency try` (try/rub/usd/tjs).",
            parse_mode=ParseMode.MARKDOWN, reply_markup=kb.back_home())
    elif what == "persona":
        cur = db.get_setting("ai_persona", "").strip()
        shown = cur if cur else "(сейчас стандартный характер)"
        context.user_data["await"] = "set_persona"
        await q.edit_message_text(
            "✍️ *Характер ИИ (системный промпт)*\n\n"
            "Опиши, КАК ИИ должен с тобой общаться (тон, роль, стиль). "
            "Можешь использовать `{owner}` (твоё имя) и `{creator}` (автор).\n\n"
            f"Сейчас:\n_{shown[:500]}_\n\n"
            "Пришли новый текст, или отправь `сброс`, чтобы вернуть стандартный.",
            parse_mode=ParseMode.MARKDOWN)
    elif what == "activity":
        await q.edit_message_text(
            "🔆 *Активность ИИ* — как часто ИИ пишет сам "
            "(разговор в намаз, советы «сделай сегодня», мотивация):",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=kb.activity_menu(ai.activity_level()))
    elif what == "recurring":
        await q.edit_message_text(
            "💵 *Регулярный доход* — начисляется автоматически каждый месяц, "
            "чтобы не вводить вручную.",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=kb.recurring_menu(db.list_recurring_income()))


async def _menu_route(q, context, what):
    m = q.message
    if what == "exp":
        await q.edit_message_text("Категория расхода:", reply_markup=kb.expense_categories())
    elif what == "tasks":
        tasks = db.list_tasks()
        await q.edit_message_text("✅ Задачи:", reply_markup=kb.task_buttons(tasks))
    elif what == "prayer":
        today = config.today().isoformat()
        status = db.prayer_status_today(today)
        await q.edit_message_text(prayer.format_times() + "\n\nТы помолилась?",
                                  parse_mode=ParseMode.MARKDOWN,
                                  reply_markup=kb.prayer_all_buttons(status))
    elif what == "tracker":
        await _show_tracker(m, edit=True)
    elif what == "weight":
        context.user_data["await"] = "weight"
        await q.edit_message_text("Напиши свой вес сегодня (кг):")
    elif what == "remind":
        context.user_data["await"] = "remind"
        await q.edit_message_text("Напоминание: `18:30 текст` или `30m текст` или `каждыйдень 09:00 текст`",
                                  parse_mode=ParseMode.MARKDOWN)
    elif what == "ai":
        context.user_data["await"] = "ai"
        await q.edit_message_text("🧠 Напиши свой вопрос — я помогу:")
    elif what == "stats":
        await _stats(q.message, context)
    elif what == "obs":
        await _obsidian_list(q.message, context)
    elif what == "export":
        await q.edit_message_text("Что хочешь?", reply_markup=kb.export_menu())
    elif what == "plan":
        context.user_data["await"] = "plan"
        await q.edit_message_text("О чём составить план?")
    elif what == "profile":
        await _show_profile_menu(m, context, edit=True)
    elif what == "health":
        await _show_health_menu(m, context, edit=True)
    elif what == "settings":
        await q.edit_message_text(
            f"⚙️ *Настройки*\n"
            f"🤖 Провайдер ИИ: `{ai.provider()}`\n"
            f"🧠 Модель: `{ai.model()}`\n"
            f"📍 Намаз: {prayer.location_label()} (метод {prayer.get_method()})\n"
            f"⏰ Утро: {config.MORNING_TIME} • Итоги: {config.SUMMARY_TIME}\n"
            f"💱 Валюта: {money.base_currency()}\n\n"
            "Меняй настройки кнопками ниже 👇",
            parse_mode=ParseMode.MARKDOWN, reply_markup=kb.settings_menu())


async def _recurring_callback(q, context, data):
    parts = data.split(":")
    action = parts[1]
    if action == "new":
        context.user_data["await"] = "rec_new"
        await q.edit_message_text(
            "➕ *Новый регулярный доход*\n\n"
            "Напиши: `сумма валюта день источник`\n"
            "Например: `5000 usd 1 Зарплата` — 5000$ 1-го числа каждый месяц.",
            parse_mode=ParseMode.MARKDOWN)
        return
    if action == "del":
        db.delete_recurring_income(int(parts[2]))
        await q.edit_message_text(
            "🗑 Удалено.", reply_markup=kb.recurring_menu(db.list_recurring_income()))
        return


async def _account_callback(q, context, data):
    if data == "acc:new":
        context.user_data["acc"] = {}
        context.user_data["await"] = "acc_name"
        await q.edit_message_text("🏦 Название нового счёта (например: Копилка, Cash, Карта):")
        return
    if data.startswith("acccur:"):
        cur = data.split(":", 1)[1]
        context.user_data.setdefault("acc", {})["currency"] = cur
        context.user_data["await"] = "acc_goal"
        await q.edit_message_text(
            f"Валюта: {money.SYMBOL.get(cur, cur)} {cur}\n"
            "Цель накопления (число) — или отправь `-`, если без цели:",
            parse_mode=ParseMode.MARKDOWN)
        return


async def _habit_callback(q, context, data):
    arg = data.split(":", 1)[1]
    today = config.today().isoformat()
    if arg == "add":
        context.user_data["await"] = "addtracker"
        await q.edit_message_text(
            "➕ Новый трекер: напиши эмодзи и название.\nНапример: `🏃 Бег 5км`",
            parse_mode=ParseMode.MARKDOWN)
        return
    if arg == "delmenu":
        await q.edit_message_text(
            "🗑 *Удалить трекер*\nВыбери, какой убрать:",
            parse_mode=ParseMode.MARKDOWN,
            reply_markup=kb.tracker_delete_buttons(db.list_custom_habits(), db.hidden_habits()))
        return
    if arg.startswith("del:"):
        key = arg.split(":", 1)[1]
        db.delete_tracker(key)
        await q.edit_message_text(
            "🗑 Трекер удалён.\nВыбери ещё или вернись назад:",
            reply_markup=kb.tracker_delete_buttons(db.list_custom_habits(), db.hidden_habits()))
        return
    # toggle a habit
    key = arg
    hs = db.habits_today(today)
    db.log_habit(today, key, 0 if hs.get(key) else 1)
    ps = db.prayer_status_today(today)
    hs = db.habits_today(today)
    await q.edit_message_reply_markup(
        reply_markup=kb.tracker_buttons(hs, ps, db.list_custom_habits(), db.hidden_habits()))


async def _task_callback(q, context, data):
    _, action, tid = data.split(":")
    if action == "new":
        context.user_data["await"] = "task"
        await q.edit_message_text("Напиши задачу:")
        return
    tid = int(tid)
    if action == "done":
        db.complete_task(tid)
    elif action == "status":
        db.cycle_task_status(tid)
    elif action == "del":
        db.delete_task(tid)
    tasks = db.list_tasks()
    try:
        await q.edit_message_reply_markup(reply_markup=kb.task_buttons(tasks))
    except Exception:
        await q.edit_message_text("✅ Задачи:", reply_markup=kb.task_buttons(tasks))


async def _reminder_callback(q, context, data):
    _, action, rid = data.split(":")
    rid = int(rid)
    text = (q.message.text or "").replace("⏰ Напоминание:", "").strip()
    status = "done" if action == "done" else "missed"
    db.log_reminder_status(rid, text, status)
    if action == "done":
        await safe_edit(q.message, f"✅ Выполнено: {text}\n_Умница! 🌷_",
                        parse_mode=ParseMode.MARKDOWN)
    else:
        await safe_edit(q.message, f"❌ Не выполнено: {text}\n_Ничего, в следующий раз получится 💛_",
                        parse_mode=ParseMode.MARKDOWN)


async def _profile_callback(q, context, data):
    action = data.split(":", 1)[1]
    if action == "add":
        context.user_data["await"] = "profile"
        await q.edit_message_text(
            "✍️🎙 Расскажи о себе — голосом или текстом.\n"
            "Например: что ты любишь, чем занимаешься, что для тебя важно, как настроение.\n"
            "Можешь отправлять сколько угодно сообщений — я всё запомню.")
        return
    if action == "show":
        txt = db.profile_text()
        if not txt:
            await q.edit_message_text("Профиль пока пуст.", reply_markup=kb.profile_menu(False))
            return
        await safe_edit(q.message, "👤 *Что я о тебе знаю:*\n\n" + txt[:3500],
                        parse_mode=ParseMode.MARKDOWN, reply_markup=kb.profile_menu(True))
        return
    if action == "clear":
        db.clear_profile()
        await q.edit_message_text("🗑 Профиль очищен.", reply_markup=kb.profile_menu(False))
        return


async def _obs_callback(q, context, data):
    arg = data.split(":", 1)[1]
    if arg == "search":
        context.user_data["await"] = "obs_search"
        await q.edit_message_text("🔍 Напиши слово для поиска:")
        return
    files = context.user_data.get("obs_files", [])
    try:
        idx = int(arg)
        rel = files[idx]
    except (ValueError, IndexError):
        await q.edit_message_text("Файл не найден.")
        return
    content = obsidian.read_file(rel)
    await safe_edit(q.message, f"📄 *{rel}*\n\n{content or '(пусто)'}",
                    parse_mode=ParseMode.MARKDOWN, reply_markup=kb.back_home())


async def _code_callback(q, context, data):
    action = data.split(":", 1)[1]
    pending = context.user_data.get("pending_plugin")
    if not pending or not os.path.exists(pending):
        await q.edit_message_text("Нет ожидающего плагина.")
        return
    if action == "reject":
        os.remove(pending)
        await q.edit_message_text("❌ Отклонено, удалено.")
        return
    import shutil
    final = os.path.join(str(config.PLUGINS_DIR), os.path.basename(pending).replace("pending_", ""))
    shutil.move(pending, final)
    try:
        import subprocess
        subprocess.run(["git", "-C", str(config.BASE_DIR), "add", "-A"], check=False)
        subprocess.run(["git", "-C", str(config.BASE_DIR), "commit", "-m",
                        f"plugin: {os.path.basename(final)}"], check=False)
    except Exception:
        pass
    await q.edit_message_text("✅ Применено! ♻️ Перезапускаюсь…")
    db.set_setting("restart_notify", str(q.message.chat.id))
    os.execv(sys.executable, [sys.executable] + sys.argv)


# ---------------- text dispatcher ----------------
MENU_MAP = {
    "➕ Расходы": "exp", "✅ Задачи": "tasks", "🕌 Намаз": "prayer",
    "📊 Трекер дня": "tracker", "🧠 ИИ": "ai", "📈 Статистика": "stats",
    "📁 Obsidian": "obs", "📥 Экспорт": "export", "👤 Обо мне": "profile",
    "🏠 Меню": "home",
}


@owner_only
async def on_text(update, context):
    await _dispatch_text(update, context, (update.message.text or "").strip())


@owner_only
async def on_voice(update, context):
    """Голос / аудио → расшифровка → тот же диспетчер текста."""
    msg = update.message
    voice = msg.voice or msg.audio
    if not voice:
        return
    note = await msg.reply_text("🎙 Слушаю…")
    try:
        tg_file = await context.bot.get_file(voice.file_id)
        suffix = ".ogg" if msg.voice else ".mp3"
        path = config.DATA_DIR / f"voice_{voice.file_unique_id}{suffix}"
        await tg_file.download_to_drive(str(path))
        text = await asyncio.to_thread(ai.transcribe, str(path))
        try:
            path.unlink()
        except Exception:
            pass
    except Exception as e:
        log.error("voice error: %s", e)
        await safe_edit(note, "⚠️ Не удалось распознать голос.")
        return
    if not text:
        await safe_edit(note, "🤔 Я ничего не расслышала — отправь ещё раз или напиши.")
        return
    await safe_edit(note, f"🗣 _{text}_", parse_mode=ParseMode.MARKDOWN)
    await _dispatch_text(update, context, text, voice=True)


async def _dispatch_text(update, context, text, voice=False):
    # reply-keyboard buttons
    if text in MENU_MAP:
        what = MENU_MAP[text]
        if what == "home":
            await update.message.reply_text("🏠 Меню:", reply_markup=kb.main_menu())
        elif what == "exp":
            await update.message.reply_text("Категория:", reply_markup=kb.expense_categories())
        elif what == "tasks":
            await cmd_tasks(update, context)
        elif what == "prayer":
            await cmd_prayer(update, context)
        elif what == "tracker":
            await cmd_tracker(update, context)
        elif what == "stats":
            await cmd_stats(update, context)
        elif what == "obs":
            await cmd_obsidian(update, context)
        elif what == "export":
            await cmd_export(update, context)
        elif what == "profile":
            await cmd_profile(update, context)
        elif what == "ai":
            await update.message.reply_text("🧠 Напиши свой вопрос:")
        return

    # awaiting input state
    state = context.user_data.pop("await", None)
    if state == "expense":
        await _save_expense(update, text, context.user_data.pop("exp_cat", "Другое"))
        return
    if state == "income":
        await _save_income(update, text, context.user_data.pop("inc_cat", None),
                           default_cur=context.user_data.pop("inc_cur", None))
        return
    if state == "task":
        await _save_task(update, text)
        return
    if state == "remind":
        await _save_reminder(update, context, text)
        return
    if state == "weight":
        await _save_weight(update, text)
        return
    if state == "note":
        db.add_note(text)
        try:
            obsidian.append_daily(f"📝 {text}")
        except Exception:
            pass
        await update.message.reply_text("📝 Сохранено.")
        return
    if state == "profile":
        db.add_profile_entry(text)
        # позволяем продолжать рассказывать дальше
        context.user_data["await"] = "profile"
        await update.message.reply_text(
            "💛 Запомнила! Можешь рассказать ещё или нажми /menu, когда закончишь.")
        return
    if state == "health_add":
        cat = context.user_data.get("health_cat", "other")
        db.add_health_entry(text, cat)
        context.user_data["await"] = "health_add"   # можно добавлять дальше
        await update.message.reply_text(
            "🩺 Записала! Добавь ещё или нажми /menu, когда закончишь.")
        return
    if state == "plan":
        await _make_plan(update, context, text)
        return
    if state == "code":
        await _generate_code(update, context, text)
        return
    if state == "obs_search":
        hits = obsidian.search(text)
        if not hits:
            await update.message.reply_text("Ничего не найдено.")
            return
        out = "\n".join(f"• `{h[0]}`:{h[1]} — {h[2]}" for h in hits)
        await safe_reply(update.message, "🔍 Результаты:\n" + out, parse_mode=ParseMode.MARKDOWN)
        return
    if state == "addtracker":
        label = text.strip()[:40]
        key = "c_" + (re.sub(r"\W+", "_", label.lower()).strip("_")[:18] or "trk")
        db.add_custom_habit(key, label)
        await update.message.reply_text(f"✅ Новый трекер добавлен: {label}\nСмотри в /tracker.")
        return
    if state == "set_location":
        if text == "✍️ Ввести город вручную":
            context.user_data["await"] = "set_location"
            await update.message.reply_text(
                "✍️ Напиши свой город (можно со страной):\nНапример: Стамбул  или  Душанбе, Таджикистан")
            return
        is_change = context.user_data.pop("loc_change", False)
        ok = await _apply_city(update.message, context, text)
        if ok:
            if not is_change and not db.profile_entries(1):
                await _finish_onboarding(update.message, context)
            else:
                await update.message.reply_text("🏠 Меню:", reply_markup=kb.main_menu())
        return
    if state == "set_key":
        db.set_setting("ai_api_key", text.strip())
        await update.message.reply_text(
            f"✅ API-ключ сохранён для провайдера *{ai.provider()}*.\n"
            "Проверь любым сообщением 🙂", parse_mode=ParseMode.MARKDOWN)
        return
    if state == "set_model":
        db.set_setting("ai_model", text.strip())
        await update.message.reply_text(f"✅ Модель ИИ: `{text.strip()}`",
                                        parse_mode=ParseMode.MARKDOWN)
        return
    if state == "set_persona":
        if text.strip().lower() in ("сброс", "reset", "-", "стандарт"):
            db.set_setting("ai_persona", "")
            await update.message.reply_text("✅ Вернула стандартный характер ИИ.")
        else:
            db.set_setting("ai_persona", text.strip())
            await update.message.reply_text(
                "✅ Характер ИИ обновлён. Проверь — напиши что-нибудь 🙂")
        return
    if state == "rec_new":
        await _save_recurring(update, text)
        return
    if state == "acc_name":
        name = text.strip()
        if db.get_account_by_name(name):
            await update.message.reply_text("Такой счёт уже есть. Введи другое имя:")
            context.user_data["await"] = "acc_name"
            return
        context.user_data.setdefault("acc", {})["name"] = name
        await update.message.reply_text("Выбери валюту счёта:",
                                        reply_markup=kb.currency_picker("acc"))
        return
    if state == "acc_goal":
        acc = context.user_data.pop("acc", {})
        goal = 0.0
        gm = re.search(r"\d+[.,]?\d*", text)
        if gm:
            goal = float(gm.group().replace(",", "."))
        name = acc.get("name", "Счёт")
        currency = acc.get("currency", money.base_currency())
        db.add_account(name, kind="general", currency=currency, goal=goal)
        msg = f"✅ Счёт создан: *{name}* ({currency})"
        if goal:
            msg += f"\n🎯 Цель: {money.fmt(goal, currency)}"
        msg += f"\nПоложить деньги: `/deposit {name} 5000`"
        await safe_reply(update.message, msg, parse_mode=ParseMode.MARKDOWN)
        return

    # default → AI with live tool access
    await update.message.chat.send_action(ChatAction.TYPING)
    await answer_reply(update.message, text, voice=voice)


# ---------------- error handler ----------------
async def on_error(update, context):
    log.error("Ошибка при обработке: %s", context.error, exc_info=context.error)


# ---------------- startup ----------------
async def post_init(application):
    cmds = [
        BotCommand("menu", "Главное меню"),
        BotCommand("expense", "Записать расход"),
        BotCommand("income", "Записать доход"),
        BotCommand("accounts", "Счета и баланс"),
        BotCommand("deposit", "Деньги на счёт"),
        BotCommand("transfer", "Перевод между счетами"),
        BotCommand("goals", "Цели накопления"),
        BotCommand("goal", "Новая цель"),
        BotCommand("analytics", "Аналитика (трекер/намаз/задачи)"),
        BotCommand("tasks", "Задачи"),
        BotCommand("task", "Новая задача"),
        BotCommand("remind", "Напоминание"),
        BotCommand("prayer", "Время намаза"),
        BotCommand("setcity", "Сменить город/локацию намаза"),
        BotCommand("tracker", "Трекер дня"),
        BotCommand("weight", "Записать вес"),
        BotCommand("stats", "Статистика"),
        BotCommand("plan", "Новый план (ИИ)"),
        BotCommand("obsidian", "Файлы Obsidian"),
        BotCommand("note", "Быстрая заметка"),
        BotCommand("profile", "Обо мне"),
        BotCommand("health", "🩺 Здоровье (медданные)"),
        BotCommand("export", "Excel-отчёт"),
        BotCommand("backup", "Полный бэкап"),
        BotCommand("addtracker", "Новый трекер"),
        BotCommand("code", "Новая функция (ИИ)"),
        BotCommand("help", "Помощь"),
    ]
    await application.bot.set_my_commands(cmds)
    rn = db.get_setting("restart_notify")
    if rn:
        db.set_setting("restart_notify", "")
        try:
            await application.bot.send_message(int(rn), "♻️ Бот перезапущен (новая функция активна).")
        except Exception:
            pass
    loaded = plugins_loader.load_all(application)
    if loaded:
        log.info("Плагины загружены: %s", loaded)


def main():
    try:
        import banner
        banner.print_banner()
    except Exception:
        pass
    miss = config.missing_secrets()
    if miss:
        print("❌ В .env не хватает:", ", ".join(miss))
        print("   Запусти мастер установки:  ./setup.sh")
        sys.exit(1)
    db.init()

    app = (
        ApplicationBuilder()
        .token(config.BOT_TOKEN)
        .post_init(post_init)
        .build()
    )

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("menu", cmd_menu))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("expense", cmd_expense))
    app.add_handler(CommandHandler("income", cmd_income))
    app.add_handler(CommandHandler("accounts", cmd_accounts))
    app.add_handler(CommandHandler("account_new", cmd_account_new))
    app.add_handler(CommandHandler("account_rename", cmd_account_rename))
    app.add_handler(CommandHandler("account_del", cmd_account_del))
    app.add_handler(CommandHandler("deposit", cmd_deposit))
    app.add_handler(CommandHandler("transfer", cmd_transfer))
    app.add_handler(CommandHandler("goal", cmd_goal))
    app.add_handler(CommandHandler("goals", cmd_goals))
    app.add_handler(CommandHandler("goal_add", cmd_goal_add))
    app.add_handler(CommandHandler("analytics", cmd_analytics))
    app.add_handler(CommandHandler("setcurrency", cmd_setcurrency))
    app.add_handler(CommandHandler("setrate", cmd_setrate))
    app.add_handler(CommandHandler("task", cmd_task))
    app.add_handler(CommandHandler("tasks", cmd_tasks))
    app.add_handler(CommandHandler("remind", cmd_remind))
    app.add_handler(CommandHandler("prayer", cmd_prayer))
    app.add_handler(CommandHandler("tracker", cmd_tracker))
    app.add_handler(CommandHandler("weight", cmd_weight))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CommandHandler("export", cmd_export))
    app.add_handler(CommandHandler("backup", cmd_backup))
    app.add_handler(CommandHandler("plan", cmd_plan))
    app.add_handler(CommandHandler("obsidian", cmd_obsidian))
    app.add_handler(CommandHandler("note", cmd_note))
    app.add_handler(CommandHandler("profile", cmd_profile))
    app.add_handler(CommandHandler("health", cmd_health))
    app.add_handler(CommandHandler("setmodel", cmd_setmodel))
    app.add_handler(CommandHandler("setcity", cmd_setcity))
    app.add_handler(CommandHandler("setlocation", cmd_setcity))
    app.add_handler(CommandHandler("addtracker", cmd_addtracker))
    app.add_handler(CommandHandler("id", cmd_id))
    app.add_handler(CommandHandler("code", cmd_code))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.LOCATION, on_location))
    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, on_voice))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(on_error)

    scheduler_jobs.setup_jobs(app)
    log.info("Бот Шохины запущен ✅")
    app.run_polling(allowed_updates=Update.ALL_TYPES, drop_pending_updates=True)


if __name__ == "__main__":
    main()
