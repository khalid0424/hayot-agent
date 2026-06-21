"""Dynamic plugin loader — lets the bot extend itself with new command modules.

Each plugin file in plugins/ must define:
    def register(application):
        application.add_handler(...)
On startup every plugins/*.py (not starting with _ or 'pending_') is imported and
register() is called. The /code command (owner only) uses AI to generate new plugins.
"""
import importlib.util
import logging
import traceback
from pathlib import Path

import config

log = logging.getLogger("plugins")

PLUGIN_API_DOC = '''"""
PLUGIN INTERFACE for HayotBot. A plugin is a single .py file in the plugins/ folder.
It MUST define a function `register(application)` that adds python-telegram-bot
handlers to the application. Available imports: telegram, telegram.ext, config,
database as db, ai, obsidian, prayer. Keep handlers async. Owner chat id is in
db.get_setting('owner_chat_id'). Example:

from telegram.ext import CommandHandler

async def hello(update, context):
    await update.message.reply_text("Привет из плагина!")

def register(application):
    application.add_handler(CommandHandler("hello", hello))
"""
'''


def load_all(application):
    loaded = []
    for f in sorted(config.PLUGINS_DIR.glob("*.py")):
        if f.name.startswith("_") or f.name.startswith("pending_"):
            continue
        try:
            spec = importlib.util.spec_from_file_location(f"plugin_{f.stem}", f)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            if hasattr(mod, "register"):
                mod.register(application)
                loaded.append(f.name)
        except Exception:
            log.error("Плагин %s бор нашуд:\n%s", f.name, traceback.format_exc())
    return loaded


def validate_code(code):
    """Compile-check generated plugin code before saving."""
    try:
        compile(code, "<plugin>", "exec")
        return True, ""
    except SyntaxError as e:
        return False, f"{e}"
