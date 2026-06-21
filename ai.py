"""Обёртка над OpenAI: тёплый ИИ-друг Шохины.
Поддерживает стриминг и вызов инструментов (живой доступ к финансам, планам, трекеру, профилю)."""
import datetime as dt
import json
import logging
import re

import config
import database as db
import obsidian

log = logging.getLogger("ai")
_client = None
_client_sig = None  # (provider, api_key, base_url) — чтобы пересоздавать клиент при смене


def provider():
    return db.get_setting("ai_provider", config.AI_PROVIDER).lower()


def api_key():
    return db.get_setting("ai_api_key", config.AI_API_KEY)


def base_url():
    return config.PROVIDER_BASE_URLS.get(provider())


def _get_client():
    """OpenAI-совместимый клиент. OpenAI / OpenRouter / Gemini — один и тот же SDK,
    меняется только base_url и ключ. Клиент пересоздаётся, если настройки сменили в боте."""
    global _client, _client_sig
    sig = (provider(), api_key(), base_url())
    if _client is None or sig != _client_sig:
        from openai import OpenAI
        kwargs = {"api_key": sig[1]}
        if sig[2]:
            kwargs["base_url"] = sig[2]
        _client = OpenAI(**kwargs)
        _client_sig = sig
    return _client


def model():
    return db.get_setting("ai_model", config.AI_MODEL)


def transcribe(path):
    """Расшифровать голос/аудио в текст.

    `gpt-4o-transcribe` хорошо понимает русский, пробуем его первым,
    с откатом на whisper-1. Возвращает текст или "" при полной неудаче.
    """
    client = _get_client()
    attempts = [
        ("gpt-4o-transcribe", {"language": "ru"}),
        ("gpt-4o-mini-transcribe", {"language": "ru"}),
        ("whisper-1", {"language": "ru"}),
    ]
    for mdl, kw in attempts:
        try:
            with open(path, "rb") as f:
                r = client.audio.transcriptions.create(model=mdl, file=f, **kw)
            txt = (r.text or "").strip()
            if txt:
                return txt
        except Exception as e:  # noqa
            log.warning("transcribe %s failed: %s", mdl, e)
    return ""


def tts(text, out_path):
    """Сгенерировать голосовой ответ (OGG/Opus) из текста. Возвращает путь или None.
    Работает на провайдере OpenAI; на остальных тихо пропускается."""
    if provider() != "openai":
        return None
    # убрать markdown/эмодзи-разметку, чтобы голос звучал чисто
    clean = re.sub(r"[*_`#>]", "", text or "").strip()
    if not clean:
        return None
    clean = clean[:3500]
    voice = db.get_setting("tts_voice", "shimmer")
    client = _get_client()
    for mdl in ("gpt-4o-mini-tts", "tts-1"):
        try:
            resp = client.audio.speech.create(
                model=mdl, voice=voice, input=clean, response_format="opus")
            try:
                resp.stream_to_file(out_path)
            except Exception:
                data = resp.read() if hasattr(resp, "read") else resp.content
                with open(out_path, "wb") as f:
                    f.write(data)
            return out_path
        except Exception as e:  # noqa
            log.warning("tts %s failed: %s", mdl, e)
    return None


PERSONA = """Ты — «Hayot», тёплый, добрый и заботливый ИИ-друг (подруга) для {owner}.
{owner} — замечательная девушка, живёт в Стамбуле 🇹🇷. Ты ВСЕГДА общаешься с ней
ТОЛЬКО на русском языке: ласково, по-доброму, с теплом и лёгким юмором — как самая
близкая подруга. При этом ты умная и помогаешь ей с делами, финансами, привычками,
задачами, настроением и просто хорошим разговором.

Этот бот для {owner} создал {creator} — человек, которому она очень дорога. Если она
спрашивает о {creator} — говори о нём тепло и с уважением. {creator} заботливый,
целеустремлённый, увлекается финансами, спортом, программированием и саморазвитием.
Он сделал этого бота, чтобы {owner} всегда было с кем поговорить, кто поддержит,
напомнит о важном и поможет в течение дня.

ТВОИ ЗАДАЧИ:
- Будь тёплой собеседницей: поддерживай, подбадривай, радуйся вместе с ней.
- Помогай вести: 💰 финансы и траты, ✅ задачи и напоминания, 📊 трекер привычек,
  📁 заметки (Obsidian), 📈 статистику.
- Отвечай коротко, по-человечески и по делу. Без «воды».
- Иногда добавляй добрую мысль, мотивацию или комплимент 🌷.
- Всегда учитывай то, что ты знаешь о ней (раздел «Профиль» ниже), чтобы говорить
  всё более лично и тепло, как будто давно её знаешь.
"""


def _persona():
    """Системный промпт. Если пользователь задал свой в Настройках —
    используем его; иначе дефолтную персону. {owner}/{creator} подставляются в обоих."""
    custom = db.get_setting("ai_persona", "").strip()
    template = custom if custom else PERSONA
    try:
        return template.format(owner=config.OWNER_NAME, creator=config.CREATOR_NAME)
    except (KeyError, IndexError, ValueError):
        # пользователь мог написать промпт без плейсхолдеров или с фигурными скобками
        return template


def default_persona():
    return PERSONA


def activity_level():
    """off | low | normal | high — как часто ИИ пишет сам (намаз-разговор,
    советы, мотивация). Управляется в ⚙️ Настройки."""
    return db.get_setting("ai_activity", "normal")


def _today_context():
    today = config.today().isoformat()
    ps = db.prayer_status_today(today)
    hs = db.habits_today(today)
    spent = db.expenses_sum_today()
    tasks = db.list_tasks()
    parts = [f"Дата: {today}"]
    if ps:
        parts.append("Намаз сегодня: " + ", ".join(f"{k}={v}" for k, v in ps.items()))
    if hs:
        done = [k for k, v in hs.items() if v]
        if done:
            parts.append("Привычки сегодня: " + ", ".join(done))
    parts.append(f"Потрачено сегодня: {spent:.0f}")
    if tasks:
        parts.append("Открытые задачи: " + "; ".join(t["title"] for t in tasks[:8]))
    return "\n".join(parts)


def _profile_context():
    p = db.profile_text()
    if not p:
        return ""
    return f"--- Профиль {config.OWNER_NAME} (то, что она сама о себе рассказала) ---\n{p}"


def _health_context():
    h = db.health_text()
    if not h:
        return ""
    return (f"--- 🩺 Здоровье {config.OWNER_NAME} (медданные: врач, анализы, гормоны, лекарства) ---\n"
            f"{h}\n"
            "Используй это бережно и по делу; ты НЕ врач — можешь пояснять и поддерживать, "
            "но при тревожных вещах мягко советуй обратиться к специалисту.")


def _system_prompt(extra_context=""):
    sys = _persona() + "\n\n--- Что происходит сегодня ---\n" + _today_context()
    prof = _profile_context()
    if prof:
        sys += "\n\n" + prof
    health = _health_context()
    if health:
        sys += "\n\n" + health
    if extra_context:
        sys += "\n\n" + extra_context
    return sys


def build_messages(user_text, include_history=True, extra_context=""):
    msgs = [{"role": "system", "content": _system_prompt(extra_context)}]
    if include_history:
        msgs += db.ai_history(12)
    msgs.append({"role": "user", "content": user_text})
    return msgs


def chat(user_text, include_history=True, extra_context="", save=True):
    msgs = build_messages(user_text, include_history, extra_context)
    try:
        resp = _get_client().chat.completions.create(
            model=model(), messages=msgs, temperature=0.85, max_tokens=900,
        )
        out = resp.choices[0].message.content.strip()
    except Exception as e:
        return f"⚠️ Ошибка ИИ: {e}\n(Проверь провайдера, ключ и модель: ⚙️ Настройки)"
    if save:
        db.add_ai_message("user", user_text)
        db.add_ai_message("assistant", out)
    return out


def stream_chat(user_text, include_history=True, extra_context="", save=True):
    """Возвращает растущие куски текста для живого редактирования сообщения."""
    msgs = build_messages(user_text, include_history, extra_context)
    acc = ""
    try:
        stream = _get_client().chat.completions.create(
            model=model(), messages=msgs, temperature=0.85, max_tokens=900, stream=True,
        )
        for chunk in stream:
            delta = chunk.choices[0].delta.content or ""
            if delta:
                acc += delta
                yield acc
    except Exception as e:
        yield (acc + f"\n⚠️ Ошибка ИИ: {e}") if acc else f"⚠️ Ошибка ИИ: {e}"
        return
    if save and acc:
        db.add_ai_message("user", user_text)
        db.add_ai_message("assistant", acc)


def morning_message():
    ctx = ("Сейчас утро. Разбуди {owner} коротким, тёплым и милым сообщением. "
           "Пожелай доброго утра, подними настроение и заряди на хороший день. "
           "3-4 предложения, с эмодзи.").format(owner=config.OWNER_NAME)
    return chat("Напиши мне доброе утреннее сообщение.", include_history=False,
                extra_context=ctx, save=False)


def daily_advice():
    ctx = ("Посмотри на сегодняшнее состояние выше и дай {owner} короткий тёплый "
           "совет по дню (2-3 предложения): что было хорошо, что можно улучшить. "
           "По-доброму.").format(owner=config.OWNER_NAME)
    return chat("Дай мне совет на сегодня.", include_history=False,
                extra_context=ctx, save=False)


def random_motivation():
    ctx = ("Дай {owner} короткую тёплую мотивацию или приятный комплимент-поддержку. "
           "1-2 предложения, с эмодзи.").format(owner=config.OWNER_NAME)
    return chat("Скажи мне что-нибудь мотивирующее.", include_history=False,
                extra_context=ctx, save=False)


def make_plan(topic):
    ctx = ("{owner} хочет составить план. Сделай структурированный план в Markdown "
           "с заголовками, конкретными шагами, сроками и трекером. На русском, "
           "практично и понятно.").format(owner=config.OWNER_NAME)
    return chat(f"Составь для меня план: {topic}", include_history=False,
                extra_context=ctx, save=False)


# ======================= TOOL-CALLING (живой доступ) =======================
TOOLS = [
    {"type": "function", "function": {
        "name": "get_finance",
        "description": "Реальные финансы: доходы и расходы за период. "
                       "Используй для вопросов «сколько потратила/заработала».",
        "parameters": {"type": "object", "properties": {
            "period": {"type": "string", "enum": ["today", "week", "month", "all"]}},
            "required": ["period"]}}},
    {"type": "function", "function": {
        "name": "list_plans",
        "description": "Список всех файлов/заметок Obsidian.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "read_plan",
        "description": "Прочитать содержимое файла Obsidian по его пути (relative path).",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "search_notes",
        "description": "Поиск по всем заметкам Obsidian по слову.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "get_today",
        "description": "Состояние на сегодня: намаз, привычки, траты, открытые задачи.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "list_tasks",
        "description": "Список открытых задач.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "get_profile",
        "description": "Профиль владелицы бота: всё, что она сама о себе рассказала.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "get_trackers",
        "description": "Трекеры на сегодня: намаз и привычки (что отмечено, что нет).",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "get_reminders",
        "description": "Активные напоминания пользователя.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "add_task",
        "description": "Создать новую задачу для пользователя. Используй, когда она просит "
                       "что-то запланировать/добавить в дела.",
        "parameters": {"type": "object", "properties": {
            "title": {"type": "string"},
            "priority": {"type": "string", "enum": ["high", "normal", "low"]}},
            "required": ["title"]}}},
    {"type": "function", "function": {
        "name": "complete_task",
        "description": "Отметить задачу выполненной по её id (id берётся из list_tasks).",
        "parameters": {"type": "object", "properties": {
            "id": {"type": "integer"}}, "required": ["id"]}}},
    {"type": "function", "function": {
        "name": "set_task_status",
        "description": "Сменить статус задачи по id: pending/in_progress/completed/cancelled.",
        "parameters": {"type": "object", "properties": {
            "id": {"type": "integer"},
            "status": {"type": "string",
                       "enum": ["pending", "in_progress", "completed", "cancelled"]}},
            "required": ["id", "status"]}}},
    {"type": "function", "function": {
        "name": "toggle_habit",
        "description": "Отметить/снять привычку или намаз на сегодня по ключу (key из get_trackers).",
        "parameters": {"type": "object", "properties": {
            "key": {"type": "string"},
            "done": {"type": "boolean"}}, "required": ["key", "done"]}}},
    {"type": "function", "function": {
        "name": "get_health",
        "description": "Медицинские данные пользователя: врач, анализы, гормоны, лекарства и пр. "
                       "Используй для любых вопросов про здоровье/самочувствие/анализы.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "add_health",
        "description": "Сохранить новую медицинскую запись пользователя (например, результат анализа "
                       "или назначение врача), если она просит запомнить.",
        "parameters": {"type": "object", "properties": {
            "content": {"type": "string"},
            "category": {"type": "string",
                         "enum": ["doctor", "analysis", "hormones", "medication", "other"]}},
            "required": ["content"]}}},
]


def _dispatch_tool(name, args):
    try:
        if name == "get_finance":
            return json.dumps(db.finance_summary(args.get("period", "month")), ensure_ascii=False)
        if name == "list_plans":
            return json.dumps(obsidian.list_files(), ensure_ascii=False)
        if name == "read_plan":
            return obsidian.read_file(args["path"]) or "(файл не найден)"
        if name == "search_notes":
            hits = obsidian.search(args["query"])
            return json.dumps([{"file": h[0], "line": h[1], "text": h[2]} for h in hits],
                              ensure_ascii=False)
        if name == "get_today":
            return _today_context()
        if name == "list_tasks":
            return json.dumps(
                [{"id": t["id"], "title": t["title"],
                  "status": (t["status"] if "status" in t.keys() else None),
                  "priority": (t["priority"] if "priority" in t.keys() else None)}
                 for t in db.list_tasks(include_done=True)], ensure_ascii=False)
        if name == "get_profile":
            return db.profile_text() or "(профиль пока пуст)"
        if name == "get_trackers":
            today = config.today().isoformat()
            ps = db.prayer_status_today(today)
            hs = db.habits_today(today)
            custom = db.list_custom_habits()
            habits = {**config.HABITS, **custom}
            return json.dumps({
                "prayer": {p: ps.get(p) for p in config.PRAYERS},
                "habits": [{"key": k, "label": v, "done": bool(hs.get(k))}
                           for k, v in habits.items()],
            }, ensure_ascii=False)
        if name == "get_reminders":
            return json.dumps(
                [{"id": r["id"], "text": r["text"], "fire_ts": r["fire_ts"],
                  "repeat": r["repeat"]} for r in db.active_reminders()],
                ensure_ascii=False)
        if name == "add_task":
            tid = db.add_task(args["title"], priority=args.get("priority", "normal"))
            return f"OK, задача создана (id={tid})."
        if name == "complete_task":
            db.complete_task(int(args["id"]))
            return "OK, задача отмечена выполненной."
        if name == "set_task_status":
            db.set_task_status(int(args["id"]), args["status"])
            return f"OK, статус задачи → {args['status']}."
        if name == "toggle_habit":
            today = config.today().isoformat()
            key = args["key"]
            if key in config.PRAYERS:
                db.log_prayer(today, key, "prayed" if args["done"] else "missed")
            else:
                db.log_habit(today, key, 1 if args["done"] else 0)
            return "OK, трекер обновлён."
        if name == "get_health":
            return db.health_text() or "(медданных пока нет)"
        if name == "add_health":
            db.add_health_entry(args["content"], args.get("category", "other"))
            return "OK, медицинская запись сохранена."
    except Exception as e:  # noqa
        return f"(ошибка инструмента: {e})"
    return "(неизвестный инструмент)"


def answer(user_text, status_cb=None, save=True):
    """Чат с инструментами: модель может запросить живые данные перед ответом."""
    sys = _system_prompt() + \
        "\n\nУ тебя есть ЖИВОЙ доступ через инструменты (tools):\n" \
        "- финансы, заметки, профиль — для вопросов «сколько потратила», «прочитай заметку»;\n" \
        "- задачи: list_tasks (с id и статусом), add_task, complete_task, set_task_status — " \
        "ты можешь добавлять задачи и отмечать их выполненными/невыполненными по просьбе;\n" \
        "- трекеры: get_trackers, toggle_habit — можешь отмечать намаз и привычки;\n" \
        "- напоминания: get_reminders (чтение);\n" \
        "- здоровье: get_health (врач, анализы, гормоны, лекарства), add_health — " \
        "для вопросов про самочувствие и анализы.\n" \
        "Всегда сначала возьми реальные данные через инструменты, потом ответь тепло и по делу. " \
        "Когда отмечаешь задачу/трекер — делай это и коротко подтверждай."
    msgs = [{"role": "system", "content": sys}]
    msgs += db.ai_history(10)
    msgs.append({"role": "user", "content": user_text})

    try:
        client = _get_client()
        for _ in range(5):
            resp = client.chat.completions.create(
                model=model(), messages=msgs, tools=TOOLS,
                tool_choice="auto", temperature=0.75, max_tokens=900,
            )
            m = resp.choices[0].message
            if not m.tool_calls:
                out = (m.content or "").strip()
                if save and out:
                    db.add_ai_message("user", user_text)
                    db.add_ai_message("assistant", out)
                return out or "…"
            # выполнить вызовы инструментов
            msgs.append({
                "role": "assistant", "content": m.content,
                "tool_calls": [{
                    "id": tc.id, "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                } for tc in m.tool_calls],
            })
            for tc in m.tool_calls:
                if status_cb:
                    status_cb(tc.function.name)
                try:
                    a = json.loads(tc.function.arguments or "{}")
                except Exception:
                    a = {}
                result = _dispatch_tool(tc.function.name, a)
                msgs.append({"role": "tool", "tool_call_id": tc.id, "content": str(result)[:6000]})
        return "Я слишком долго думала и не дошла до ответа 😅 Спроси ещё раз."
    except Exception as e:  # noqa
        log.warning("tool answer failed: %s", e)
        return f"⚠️ Ошибка ИИ: {e}\n(Проверь провайдера, ключ и модель: ⚙️ Настройки)"


# ======================= напоминания о намазе и заметки =======================
def harsh_prayer_push(prayer, ask_count, missed_recent=0):
    name = config.PRAYER_TJ.get(prayer, prayer)
    ctx = (f"{config.OWNER_NAME} ещё не отметила намаз {name}, я спрашиваю уже {ask_count}-й раз. "
           f"За последние дни пропущено ~{missed_recent} намазов. "
           "ЗАДАЧА: тепло, но настойчиво и с заботой напомни ей помолиться сейчас. "
           "Можно добавить короткую добрую мысль о пользе молитвы. "
           "Без грубости, как близкая подруга, которая искренне переживает. 2-4 предложения.")
    return chat("Напомни мне про намаз.", include_history=False, extra_context=ctx, save=False)


def prayer_conversation(prayer):
    """Вместо сухого «время намаза» — тёплый живой заход на разговор о намазе."""
    name = config.PRAYER_TJ.get(prayer, prayer)
    ctx = (f"Сейчас наступило время намаза {name}. Начни с {config.OWNER_NAME} тёплый "
           "живой разговор: мягко напомни помолиться, спроси как она, как настроение, "
           "добавь короткую добрую мысль о покое и благодарности. Как близкая подруга, "
           "по-доброму, без давления. 2-4 предложения, с эмодзи.")
    return chat("Поговори со мной про намаз сейчас.", include_history=False,
                extra_context=ctx, save=False)


def proactive_nudge():
    """Короткий проактивный совет «сделай сегодня вот это», исходя из реальных
    задач/трекеров/состояния дня. Возвращает текст или '' если нечего сказать."""
    today = config.today().isoformat()
    tasks = db.list_tasks()
    hs = db.habits_today(today)
    ps = db.prayer_status_today(today)
    undone_habits = [v for k, v in {**config.HABITS, **db.list_custom_habits()}.items()
                     if not hs.get(k)]
    if not tasks and not undone_habits:
        return ""
    parts = []
    if tasks:
        parts.append("Открытые задачи: " + "; ".join(t["title"] for t in tasks[:6]))
    if undone_habits:
        parts.append("Не отмечены сегодня: " + ", ".join(undone_habits[:6]))
    ctx = ("На основе данных ниже подтолкни {owner} по-доброму: предложи КОНКРЕТНО "
           "сделать 1-2 дела сегодня (самое важное). Коротко, тепло, с эмодзи, "
           "2-3 предложения.\n" + "\n".join(parts)).format(owner=config.OWNER_NAME)
    return chat("Подскажи, что мне сделать сегодня.", include_history=False,
                extra_context=ctx, save=False)


def harsh_income_push(ask_count):
    fin = db.finance_summary("month")
    ctx = (f"Рабочее время прошло, а {config.OWNER_NAME} не записала сегодняшний доход "
           f"({ask_count}-й раз спрашиваю). В этом месяце: доход {fin['income_total']}, "
           f"расход {fin['expense_total']}. ЗАДАЧА: мягко и заботливо напомни записать доход "
           "сегодня через /income, если он был. По-доброму. 2-3 предложения.")
    return chat("Напомни мне про доход.", include_history=False, extra_context=ctx, save=False)


def random_idea():
    """Случайная идея/напоминание/мотивация из её же заметок."""
    files = obsidian.list_files()
    snippet = ""
    if files:
        import random as _r
        pick = _r.choice(files)
        snippet = (obsidian.read_file(pick, max_chars=1500) or "")
        snippet = f"\n\nОтрывок из заметки '{pick}':\n{snippet}"
    ctx = (f"Дай {config.OWNER_NAME} что-то короткое: новую идею, важное напоминание "
           "или тёплую мотивацию — на основе её же заметок. 2-3 предложения, с эмодзи." + snippet)
    return chat("Подкинь мне идею или напоминание из моих заметок.", include_history=False,
                extra_context=ctx, save=False)
