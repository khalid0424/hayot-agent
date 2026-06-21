"""Инлайн- и reply-клавиатуры (русский интерфейс)."""
from telegram import (
    InlineKeyboardButton as B,
    InlineKeyboardMarkup as M,
    ReplyKeyboardMarkup,
    KeyboardButton,
)
import config


def location_request():
    """Reply-клавиатура для онбординга: отправить геолокацию или ввести город."""
    return ReplyKeyboardMarkup(
        [[KeyboardButton("📍 Отправить мою локацию", request_location=True)],
         ["✍️ Ввести город вручную"]],
        resize_keyboard=True, one_time_keyboard=True,
    )


def settings_menu():
    return M([
        [B("🤖 Провайдер ИИ", callback_data="set:provider"),
         B("🧠 Модель", callback_data="set:model")],
        [B("🔑 API-ключ ИИ", callback_data="set:key")],
        [B("✍️ Характер ИИ (промпт)", callback_data="set:persona")],
        [B("🔆 Активность ИИ", callback_data="set:activity")],
        [B("📍 Город / локация намаза", callback_data="set:location")],
        [B("💵 Регулярный доход", callback_data="set:recurring"),
         B("💱 Валюта", callback_data="set:currency")],
        [B("🏠 Меню", callback_data="m:home")],
    ])


def activity_menu(current="normal"):
    labels = {"off": "🔇 Выкл", "low": "🌙 Мало",
              "normal": "⚖️ Средне", "high": "🔥 Часто"}
    rows = []
    for key, lbl in labels.items():
        mark = " ✅" if key == current else ""
        rows.append([B(lbl + mark, callback_data=f"act:{key}")])
    rows.append([B("⬅️ Назад", callback_data="m:settings")])
    return M(rows)


def currency_picker(prefix):
    """prefix: 'inc' (доход), 'acc' (счёт). Вызывает callback '<prefix>cur:<CUR>'."""
    import money
    rows, cur = [], []
    for code in money.CURRENCIES:
        sym = money.SYMBOL.get(code, code)
        cur.append(B(f"{sym} {code}", callback_data=f"{prefix}cur:{code}"))
        if len(cur) == 2:
            rows.append(cur)
            cur = []
    if cur:
        rows.append(cur)
    return M(rows)


def income_extra(has_last=False):
    """Кнопки под выбором категории дохода."""
    rows = []
    if has_last:
        rows.append([B("↻ Повторить последний доход", callback_data="inc:repeat")])
    return M(rows) if rows else None


def recurring_menu(items):
    rows = []
    for r in items:
        import money
        rows.append([
            B(f"{money.fmt(r['amount'], r['currency'])} • {r['source'] or 'доход'} (день {r['day']})",
              callback_data="noop"),
            B("🗑", callback_data=f"rec:del:{r['id']}"),
        ])
    rows.append([B("➕ Добавить регулярный доход", callback_data="rec:new")])
    rows.append([B("⬅️ Назад", callback_data="m:settings")])
    return M(rows)


def account_create_button():
    return M([[B("➕ Новый счёт", callback_data="acc:new")],
              [B("🏠 Меню", callback_data="m:home")]])


def provider_choice():
    return M([
        [B("OpenAI", callback_data="prov:openai")],
        [B("OpenRouter", callback_data="prov:openrouter")],
        [B("Gemini (Google)", callback_data="prov:gemini")],
        [B("⬅️ Назад", callback_data="m:settings")],
    ])


def main_menu():
    kb = [
        [B("➕ Расходы", callback_data="m:exp"), B("✅ Задачи", callback_data="m:tasks")],
        [B("🕌 Намаз", callback_data="m:prayer"), B("📊 Трекер дня", callback_data="m:tracker")],
        [B("⏰ Напоминания", callback_data="m:remind"), B("⚖️ Вес", callback_data="m:weight")],
        [B("🧠 ИИ-совет", callback_data="m:ai"), B("📈 Статистика", callback_data="m:stats")],
        [B("📁 Obsidian", callback_data="m:obs"), B("📥 Экспорт/Бэкап", callback_data="m:export")],
        [B("👤 Обо мне", callback_data="m:profile"), B("🩺 Здоровье", callback_data="m:health")],
        [B("🆕 Новый план", callback_data="m:plan"), B("⚙️ Настройки", callback_data="m:settings")],
    ]
    return M(kb)


def reply_menu():
    return ReplyKeyboardMarkup(
        [["➕ Расходы", "✅ Задачи", "🕌 Намаз"],
         ["📊 Трекер дня", "🧠 ИИ", "📈 Статистика"],
         ["👤 Обо мне", "📁 Obsidian", "🏠 Меню"]],
        resize_keyboard=True,
    )


def prayer_buttons(prayer):
    return M([[
        B("✅ Прочитала", callback_data=f"pray:{prayer}:prayed"),
        B("❌ Не прочитала", callback_data=f"pray:{prayer}:missed"),
    ]])


def prayer_all_buttons(status):
    rows = []
    for p in config.PRAYERS:
        mark = ""
        if status.get(p) == "prayed":
            mark = " ✅"
        elif status.get(p) == "missed":
            mark = " ❌"
        rows.append([
            B(f"{config.PRAYER_TJ[p]}{mark}", callback_data="noop"),
            B("✅", callback_data=f"pray:{p}:prayed"),
            B("❌", callback_data=f"pray:{p}:missed"),
        ])
    return M(rows)


def expense_categories():
    cats = ["🍔 Еда", "🚕 Транспорт", "🛍 Покупки", "💊 Здоровье",
            "💄 Красота", "👨‍👩‍👧 Семья", "🎮 Развлечения", "🔧 Другое"]
    rows, cur = [], []
    for c in cats:
        cur.append(B(c, callback_data=f"expcat:{c}"))
        if len(cur) == 2:
            rows.append(cur)
            cur = []
    if cur:
        rows.append(cur)
    return M(rows)


def income_categories():
    cats = ["💼 Зарплата", "🏢 Бизнес", "💻 Фриланс", "🎁 Подарок",
            "💱 P2P", "➕ Другое"]
    rows, cur = [], []
    for c in cats:
        cur.append(B(c, callback_data=f"inccat:{c}"))
        if len(cur) == 2:
            rows.append(cur)
            cur = []
    if cur:
        rows.append(cur)
    return M(rows)


_STATUS_ICON = {"pending": "⬜", "in_progress": "🔄", "completed": "✅",
                "cancelled": "🚫"}
_PRIO_ICON = {"high": "🔴", "normal": "", "low": "🟢"}


def task_buttons(tasks):
    rows = []
    for t in tasks[:20]:
        status = t["status"] if "status" in t.keys() and t["status"] else (
            "completed" if t["done"] else "pending")
        prio = t["priority"] if "priority" in t.keys() and t["priority"] else "normal"
        icon = _STATUS_ICON.get(status, "⬜")
        pico = _PRIO_ICON.get(prio, "")
        rows.append([
            B(f"{icon}{pico} {t['title'][:38]}", callback_data=f"task:status:{t['id']}"),
            B("🗑", callback_data=f"task:del:{t['id']}"),
        ])
    rows.append([B("➕ Новая задача", callback_data="task:new"), B("🏠", callback_data="m:home")])
    return M(rows)


def _merged_habits(custom=None, hidden=None):
    hidden = hidden or set()
    all_habits = {k: v for k, v in config.HABITS.items() if k not in hidden}
    if custom:
        all_habits.update(custom)
    return all_habits


def tracker_buttons(habits_done, prayer_status, custom=None, hidden=None):
    rows = []
    for p in config.PRAYERS:
        on = prayer_status.get(p) == "prayed"
        rows.append([B(("✅ " if on else "⬜ ") + config.PRAYER_TJ[p],
                       callback_data=f"pray:{p}:{'missed' if on else 'prayed'}")])
    for key, label in _merged_habits(custom, hidden).items():
        on = habits_done.get(key)
        rows.append([B(("✅ " if on else "⬜ ") + label, callback_data=f"habit:{key}")])
    rows.append([B("➕ Новый трекер", callback_data="habit:add"),
                 B("🗑 Удалить трекер", callback_data="habit:delmenu")])
    rows.append([B("⚖️ Вес", callback_data="m:weight"),
                 B("🏠 Меню", callback_data="m:home")])
    return M(rows)


def tracker_delete_buttons(custom=None, hidden=None):
    """Список всех трекеров с кнопкой удаления у каждого."""
    rows = []
    for key, label in _merged_habits(custom, hidden).items():
        rows.append([B(f"🗑 {label}", callback_data=f"habit:del:{key}")])
    rows.append([B("⬅️ Назад к трекеру", callback_data="m:tracker"),
                 B("🏠 Меню", callback_data="m:home")])
    return M(rows)


def reminder_done_buttons(rid):
    """Кнопки «выполнено / не выполнено» на сработавшем напоминании."""
    return M([[
        B("✅ Выполнено", callback_data=f"rem:done:{rid}"),
        B("❌ Не выполнено", callback_data=f"rem:miss:{rid}"),
    ]])


def profile_menu(has_profile=False):
    rows = [[B("✍️ Рассказать о себе", callback_data="prof:add")]]
    if has_profile:
        rows.append([B("👁 Показать профиль", callback_data="prof:show"),
                     B("🗑 Очистить", callback_data="prof:clear")])
    rows.append([B("🏠 Меню", callback_data="m:home")])
    return M(rows)


def health_menu(has_data=False):
    rows = [[B("➕ Добавить запись", callback_data="health:add")]]
    if has_data:
        rows.append([B("👁 Показать всё", callback_data="health:show"),
                     B("🗑 Очистить", callback_data="health:clear")])
    rows.append([B("🏠 Меню", callback_data="m:home")])
    return M(rows)


def health_categories():
    import database as db
    rows = []
    for key, label in db.HEALTH_CATEGORIES.items():
        rows.append([B(label, callback_data=f"healthcat:{key}")])
    rows.append([B("⬅️ Назад", callback_data="m:health")])
    return M(rows)


def export_menu():
    return M([
        [B("💰 Финансы", callback_data="exp:finance"),
         B("📊 Трекеры", callback_data="exp:trackers")],
        [B("🕌 Намаз", callback_data="exp:prayer"),
         B("✅ Задачи", callback_data="exp:tasks")],
        [B("📦 Всё (4 файла)", callback_data="exp:all")],
        [B("💾 Полный бэкап (zip)", callback_data="exp:backup")],
        [B("🏠 Меню", callback_data="m:home")],
    ])


def confirm_code():
    return M([[
        B("✅ Применить + рестарт", callback_data="code:apply"),
        B("❌ Отклонить", callback_data="code:reject"),
    ]])


def back_home():
    return M([[B("🏠 Меню", callback_data="m:home")]])
