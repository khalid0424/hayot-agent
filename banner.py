"""Кибер-баннер «hayot_agent» с подписью by KHALID и ссылкой на GitHub.

Используется и при старте бота, и в мастере установки (через `python banner.py`).
Неоновый градиент (cyan → magenta) включается только в настоящем терминале.
"""
import sys

GITHUB = "github.com/khalid0424"
TELEGRAM = "t.me/tectoj"
AUTHOR = "KHALID"

# Логотип HAYOT (font ANSI Shadow). Под ним — идентификатор hayot_agent.
ART = r"""
 ██╗  ██╗ █████╗ ██╗   ██╗ ██████╗ ████████╗
 ██║  ██║██╔══██╗╚██╗ ██╔╝██╔═══██╗╚══██╔══╝
 ███████║███████║ ╚████╔╝ ██║   ██║   ██║
 ██╔══██║██╔══██║  ╚██╔╝  ██║   ██║   ██║
 ██║  ██║██║  ██║   ██║   ╚██████╔╝   ██║
 ╚═╝  ╚═╝╚═╝  ╚═╝   ╚═╝    ╚═════╝    ╚═╝
"""

WIDTH = 44

# Неоновый градиент по строкам: cyan → azure → violet → magenta.
_GRADIENT = [51, 45, 39, 129, 165, 201]
_NEON = 51       # cyan
_PINK = 201      # magenta
_DIM = 240       # серый
_RESET = "\033[0m"


def _supports_color():
    return sys.stdout.isatty()


def _c(text, code, bold=False):
    if not _supports_color():
        return text
    b = "1;" if bold else ""
    return f"\033[{b}38;5;{code}m{text}{_RESET}"


def render(status=""):
    lines = ART.strip("\n").split("\n")
    out = []

    # верхняя неоновая линия
    out.append("  " + _c("▄" * WIDTH, _NEON, bold=True))
    out.append("")

    # логотип с градиентом
    for i, line in enumerate(lines):
        code = _GRADIENT[min(i, len(_GRADIENT) - 1)]
        out.append("  " + _c(line, code, bold=True))
    out.append("")

    # подпись-идентификатор + автор
    tag = (
        "   "
        + _c("›", _NEON, bold=True)
        + " "
        + _c("hayot_agent", _NEON, bold=True)
        + _c("  ::  ", _DIM)
        + _c("by ", _DIM)
        + _c(AUTHOR, _PINK, bold=True)
    )
    out.append(tag)
    out.append("   " + _c("⌁ " + GITHUB, _NEON) + _c("   ✈ " + TELEGRAM, _PINK))

    # нижняя неоновая линия
    out.append("")
    out.append("  " + _c("▀" * WIDTH, _PINK, bold=True))

    if status:
        out.append("")
        out.append("   " + _c(status, _NEON, bold=True))

    return "\n" + "\n".join(out) + "\n"


def print_banner(status=""):
    # На Windows-консоли (cp1251) блоки/эмодзи могут не кодироваться —
    # переключаем поток на UTF-8, чтобы баннер не падал.
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    try:
        print(render(status))
    except UnicodeEncodeError:
        print(render(status).encode("utf-8", "replace").decode("ascii", "replace"))


if __name__ == "__main__":
    print_banner(sys.argv[1] if len(sys.argv) > 1 else "")
