# ============================================================================
#  KHALID Bot — мастер установки для Windows (PowerShell)
#  Аналог setup.sh: спрашивает имя, провайдера, модель и ключи,
#  ставит зависимости и запускает бота в отдельном окне.
#  Автор: github.com/khalid0424  ·  t.me/tectoj
#
#  Запуск:  powershell -ExecutionPolicy Bypass -File .\setup.ps1
#       или: .\setup.ps1   (если разрешена политика выполнения)
# ============================================================================
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
$DIR = (Get-Location).Path

function Ok($m)   { Write-Host "[OK] $m" -ForegroundColor Green }
function Warn($m) { Write-Host "[!]  $m" -ForegroundColor Yellow }
function Err($m)  { Write-Host "[X]  $m" -ForegroundColor Red }

function Show-Banner {
    $art = @(
        " ██╗  ██╗ █████╗ ██╗   ██╗ ██████╗ ████████╗",
        " ██║  ██║██╔══██╗╚██╗ ██╔╝██╔═══██╗╚══██╔══╝",
        " ███████║███████║ ╚████╔╝ ██║   ██║   ██║",
        " ██╔══██║██╔══██║  ╚██╔╝  ██║   ██║   ██║",
        " ██║  ██║██║  ██║   ██║   ╚██████╔╝   ██║",
        " ╚═╝  ╚═╝╚═╝  ╚═╝   ╚═╝    ╚═════╝    ╚═╝"
    )
    $colors = @("Cyan","Cyan","DarkCyan","Blue","DarkMagenta","Magenta")
    Write-Host ""
    Write-Host ("  " + ("▄" * 44)) -ForegroundColor Cyan
    Write-Host ""
    for ($i = 0; $i -lt $art.Count; $i++) {
        Write-Host ("  " + $art[$i]) -ForegroundColor $colors[$i]
    }
    Write-Host ""
    Write-Host "   > " -ForegroundColor Cyan -NoNewline
    Write-Host "hayot_agent" -ForegroundColor Cyan -NoNewline
    Write-Host "  ::  by " -ForegroundColor DarkGray -NoNewline
    Write-Host "KHALID" -ForegroundColor Magenta
    Write-Host "   github.com/khalid0424" -ForegroundColor Cyan -NoNewline
    Write-Host "   t.me/tectoj" -ForegroundColor Magenta
    Write-Host ""
    Write-Host ("  " + ("▀" * 44)) -ForegroundColor Magenta
    Write-Host ""
}

function Find-Python {
    foreach ($cand in @("python", "py")) {
        $cmd = Get-Command $cand -ErrorAction SilentlyContinue
        if ($cmd) { return $cmd.Source }
    }
    return $null
}

function Ask-NonEmpty($prompt) {
    while ($true) {
        $v = Read-Host $prompt
        if ($v -and $v.Trim().Length -gt 0) { return $v.Trim() }
        Warn "Поле не может быть пустым."
    }
}

# ----------------------------------------------------------------------------
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
Show-Banner
Write-Host "Папка проекта: $DIR" -ForegroundColor DarkGray
Write-Host ""

$PY = Find-Python
if (-not $PY) {
    Err "Python не найден. Установи Python 3 с https://www.python.org/downloads/ (отметь 'Add to PATH')."
    exit 1
}

# ---- 1. имя владельца ----
$OWNER_NAME = Read-Host "Как тебя зовут (имя владельца бота)?"
if (-not $OWNER_NAME -or $OWNER_NAME.Trim().Length -eq 0) { $OWNER_NAME = "Друг" }
$OWNER_NAME = $OWNER_NAME.Trim()

# ---- 2. провайдер ----
Write-Host ""
Write-Host "Выбери AI-провайдера:" -ForegroundColor White
Write-Host "  1) OpenAI        (gpt-4o, gpt-4o-mini ...)" -ForegroundColor Gray
Write-Host "  2) OpenRouter    (модели OpenAI/Anthropic/Google ...)" -ForegroundColor Gray
Write-Host "  3) Gemini        (gemini-1.5-flash, gemini-1.5-pro)" -ForegroundColor Gray
$P = Read-Host "Номер [1-3]"
switch ($P) {
    "2" { $PROVIDER = "openrouter"; $DEF_MODEL = "openai/gpt-4o-mini";
          $KEY_HINT = "ключ OpenRouter (sk-or-...)"; $KEY_URL = "https://openrouter.ai/keys" }
    "3" { $PROVIDER = "gemini"; $DEF_MODEL = "gemini-1.5-flash";
          $KEY_HINT = "ключ Google AI Studio (AIza...)"; $KEY_URL = "https://aistudio.google.com/apikey" }
    default { $PROVIDER = "openai"; $DEF_MODEL = "gpt-4o-mini";
              $KEY_HINT = "ключ OpenAI (sk-...)"; $KEY_URL = "https://platform.openai.com/api-keys" }
}
Ok "Провайдер: $PROVIDER"

# ---- 3. модель ----
Write-Host ""
$AI_MODEL = Read-Host "Модель [$DEF_MODEL]"
if (-not $AI_MODEL -or $AI_MODEL.Trim().Length -eq 0) { $AI_MODEL = $DEF_MODEL }
$AI_MODEL = $AI_MODEL.Trim()

# ---- 4. ключ AI ----
Write-Host ""
Write-Host "Где взять ключ: $KEY_URL" -ForegroundColor DarkGray
$AI_API_KEY = Ask-NonEmpty "Вставь $KEY_HINT"

# ---- 5. токен Telegram ----
Write-Host ""
Write-Host "Токен берётся у @BotFather в Telegram." -ForegroundColor DarkGray
$BOT_TOKEN = Ask-NonEmpty "Вставь токен Telegram-бота"

# ---- 6. часовой пояс ----
Write-Host ""
$DEF_TZ = "Europe/Istanbul"
$TZ_IN = Read-Host "Часовой пояс [$DEF_TZ]"
if (-not $TZ_IN -or $TZ_IN.Trim().Length -eq 0) { $TZ_IN = $DEF_TZ }
$TZ_IN = $TZ_IN.Trim()

# ---- запись .env (UTF-8 без BOM) ----
Write-Host ""
$ENV_FILE = Join-Path $DIR ".env"
if (Test-Path $ENV_FILE) {
    Copy-Item $ENV_FILE "$ENV_FILE.bak" -Force
    Warn "Старый .env сохранён как .env.bak"
}
$envContent = @"
# ===== Конфигурация бота (создано setup.ps1) =====
BOT_TOKEN=$BOT_TOKEN

# AI: провайдер, ключ и модель (меняются прямо в боте: меню Настройки)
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
"@
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($ENV_FILE, $envContent, $utf8NoBom)
Ok ".env записан"

# ---- venv + зависимости ----
Write-Host ""
Write-Host "Готовлю окружение и ставлю зависимости..." -ForegroundColor White
$VENV_PY = Join-Path $DIR "venv\Scripts\python.exe"
if (-not (Test-Path $VENV_PY)) {
    & $PY -m venv venv
}
& $VENV_PY -m pip install --upgrade pip | Out-Null
& $VENV_PY -m pip install -r requirements.txt
Ok "Зависимости установлены"

# ---- проверка ----
Write-Host ""
Write-Host "Быстрая проверка компонентов..." -ForegroundColor White
& $VENV_PY selftest.py
if ($LASTEXITCODE -eq 0) { Ok "Самопроверка пройдена" } else { Warn "Самопроверка завершилась с предупреждениями (это не критично)." }

# ---- запуск ----
Write-Host ""
$run = Read-Host "Запустить бота сейчас в отдельном окне? [Y/n]"
if ($run -match '^(n|no|нет)$') {
    Write-Host ""
    Write-Host "Готово! Запусти бота вручную:" -ForegroundColor Cyan
    Write-Host "  .\venv\Scripts\python bot.py" -ForegroundColor Gray
} else {
    Start-Process -FilePath "powershell" -ArgumentList @(
        "-NoExit", "-Command",
        "Set-Location -LiteralPath '$DIR'; & '$VENV_PY' bot.py"
    )
    Ok "Бот запущен в отдельном окне PowerShell"
    Write-Host ""
    Write-Host "Готово! Напиши боту в Telegram /start." -ForegroundColor Cyan
    Write-Host "Чтобы остановить бота — просто закрой то окно." -ForegroundColor Gray
    Write-Host "Перенастроить заново:  .\setup.ps1" -ForegroundColor Gray
}
Write-Host ""
