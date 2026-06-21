#!/usr/bin/env bash
# ============================================================================
#  KHALID Bot — мастер установки (Linux / tmux)
#  Спрашивает имя, AI-провайдера, модель и ключи, ставит зависимости
#  и автоматически запускает бота в tmux.
#  Автор: https://github.com/khalid0424
# ============================================================================
set -euo pipefail

cd "$(dirname "$0")"
DIR="$(pwd)"
TMUX_SESSION="khalidbot"
PY="python3"

# ---- цвета ----
if [ -t 1 ]; then
  C_RESET="\033[0m"; C_DIM="\033[2m"; C_OK="\033[38;5;42m"
  C_WARN="\033[38;5;214m"; C_ERR="\033[38;5;196m"; C_ASK="\033[38;5;81m"
  C_HEAD="\033[38;5;207m"
else
  C_RESET=""; C_DIM=""; C_OK=""; C_WARN=""; C_ERR=""; C_ASK=""; C_HEAD=""
fi

say()  { printf "%b\n" "$1"; }
ok()   { printf "%b\n" "${C_OK}✔${C_RESET} $1"; }
warn() { printf "%b\n" "${C_WARN}!${C_RESET} $1"; }
err()  { printf "%b\n" "${C_ERR}✗${C_RESET} $1" >&2; }
ask()  { printf "%b" "${C_ASK}?${C_RESET} $1"; }

# ---- баннер ----
print_banner() {
  # печатаем через banner.py, если есть python; иначе ASCII напрямую
  if command -v "$PY" >/dev/null 2>&1; then
    "$PY" banner.py "Мастер установки бота" 2>/dev/null && return 0
  fi
  printf "%b" "${C_HEAD}"
  cat <<'EOF'

 ██╗  ██╗ █████╗ ██╗   ██╗ ██████╗ ████████╗
 ██║  ██║██╔══██╗╚██╗ ██╔╝██╔═══██╗╚══██╔══╝
 ███████║███████║ ╚████╔╝ ██║   ██║   ██║
 ██╔══██║██╔══██║  ╚██╔╝  ██║   ██║   ██║
 ██║  ██║██║  ██║   ██║   ╚██████╔╝   ██║
 ╚═╝  ╚═╝╚═╝  ╚═╝   ╚═╝    ╚═════╝    ╚═╝

   › hayot_agent  ::  by KHALID
   ⌁ github.com/khalid0424   ✈ t.me/tectoj
EOF
  printf "%b\n" "${C_RESET}"
}

require_python() {
  if ! command -v "$PY" >/dev/null 2>&1; then
    err "Не найден python3. Установи его: sudo apt install python3 python3-venv python3-pip"
    exit 1
  fi
}

# ============================================================================
print_banner
echo
say "${C_DIM}Папка проекта: ${DIR}${C_RESET}"
echo
require_python

# ---- 1. имя владельца ----
ask "Как тебя зовут (имя владельца бота)? "
read -r OWNER_NAME
OWNER_NAME="${OWNER_NAME:-Друг}"

# ---- 2. провайдер ----
echo
say "Выбери AI-провайдера:"
say "  ${C_HEAD}1${C_RESET}) OpenAI        ${C_DIM}(gpt-4o, gpt-4o-mini …)${C_RESET}"
say "  ${C_HEAD}2${C_RESET}) OpenRouter    ${C_DIM}(доступ к моделям OpenAI/Anthropic/Google …)${C_RESET}"
say "  ${C_HEAD}3${C_RESET}) Gemini        ${C_DIM}(gemini-1.5-flash, gemini-1.5-pro)${C_RESET}"
ask "Номер [1-3]: "
read -r P
case "$P" in
  2) PROVIDER="openrouter"; DEF_MODEL="openai/gpt-4o-mini";
     KEY_HINT="ключ OpenRouter (sk-or-...)"; KEY_URL="https://openrouter.ai/keys" ;;
  3) PROVIDER="gemini"; DEF_MODEL="gemini-1.5-flash";
     KEY_HINT="ключ Google AI Studio (AIza...)"; KEY_URL="https://aistudio.google.com/apikey" ;;
  *) PROVIDER="openai"; DEF_MODEL="gpt-4o-mini";
     KEY_HINT="ключ OpenAI (sk-...)"; KEY_URL="https://platform.openai.com/api-keys" ;;
esac
ok "Провайдер: ${PROVIDER}"

# ---- 3. модель ----
echo
ask "Модель [${DEF_MODEL}]: "
read -r AI_MODEL
AI_MODEL="${AI_MODEL:-$DEF_MODEL}"

# ---- 4. ключ AI ----
echo
say "${C_DIM}Где взять ключ: ${KEY_URL}${C_RESET}"
ask "Вставь ${KEY_HINT}: "
read -r AI_API_KEY
while [ -z "${AI_API_KEY// }" ]; do
  ask "Ключ не может быть пустым. Вставь ключ: "
  read -r AI_API_KEY
done

# ---- 5. токен Telegram ----
echo
say "${C_DIM}Токен берётся у @BotFather в Telegram.${C_RESET}"
ask "Вставь токен Telegram-бота: "
read -r BOT_TOKEN
while [ -z "${BOT_TOKEN// }" ]; do
  ask "Токен не может быть пустым. Вставь токен: "
  read -r BOT_TOKEN
done

# ---- 6. часовой пояс (необязательно) ----
echo
DEF_TZ="$(cat /etc/timezone 2>/dev/null || echo 'Europe/Istanbul')"
ask "Часовой пояс [${DEF_TZ}]: "
read -r TZ_IN
TZ_IN="${TZ_IN:-$DEF_TZ}"

# ---- запись .env ----
echo
ENV_FILE="$DIR/.env"
if [ -f "$ENV_FILE" ]; then
  cp "$ENV_FILE" "$ENV_FILE.bak"
  warn "Старый .env сохранён как .env.bak"
fi
cat > "$ENV_FILE" <<EOF
# ===== Конфигурация бота (создано setup.sh) =====
BOT_TOKEN=$BOT_TOKEN

# AI: провайдер, ключ и модель (меняются прямо в боте: ⚙️ Настройки)
AI_PROVIDER=$PROVIDER
AI_API_KEY=$AI_API_KEY
AI_MODEL=$AI_MODEL

OWNER_NAME=$OWNER_NAME
CREATOR_NAME=Khalid

TZ=$TZ_IN

# Город намаза задаётся в самом боте при первом /start (или /setcity).
PRAYER_CITY=Istanbul
PRAYER_COUNTRY=Turkey
PRAYER_METHOD=13

MORNING_TIME=07:30
SUMMARY_TIME=21:30
INCOME_TIME=18:00

OBSIDIAN_VAULT_PATH=./vault
EOF
chmod 600 "$ENV_FILE"
ok ".env записан"

# ---- venv + зависимости ----
echo
say "Готовлю окружение и ставлю зависимости…"
if [ ! -d "$DIR/venv" ]; then
  "$PY" -m venv venv
fi
VENV_PY="$DIR/venv/bin/python"
"$VENV_PY" -m pip install --upgrade pip >/dev/null
"$VENV_PY" -m pip install -r requirements.txt
ok "Зависимости установлены"

# ---- запуск в tmux ----
echo
if ! command -v tmux >/dev/null 2>&1; then
  warn "tmux не установлен. Установи: sudo apt install tmux"
  warn "Пока запусти вручную:  $VENV_PY bot.py"
  exit 0
fi

if tmux has-session -t "$TMUX_SESSION" 2>/dev/null; then
  warn "Старая сессия '$TMUX_SESSION' найдена — перезапускаю."
  tmux kill-session -t "$TMUX_SESSION"
fi
tmux new-session -d -s "$TMUX_SESSION" "cd '$DIR' && '$VENV_PY' bot.py"
ok "Бот запущен в tmux-сессии '${TMUX_SESSION}' 🚀"

echo
say "${C_HEAD}Готово!${C_RESET} Напиши боту в Telegram /start."
say "Полезные команды:"
say "  ${C_DIM}tmux attach -t ${TMUX_SESSION}${C_RESET}   — открыть логи бота (выйти: Ctrl+B, затем D)"
say "  ${C_DIM}tmux kill-session -t ${TMUX_SESSION}${C_RESET} — остановить бота"
say "  ${C_DIM}./setup.sh${C_RESET}                    — перенастроить заново"
echo
