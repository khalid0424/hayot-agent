"""Small helpers: safe send/edit that fall back to plain text on Markdown errors."""
import logging
from telegram.error import BadRequest, TelegramError

log = logging.getLogger("util")


async def safe_reply(message, text, **kw):
    try:
        return await message.reply_text(text, **kw)
    except BadRequest:
        kw.pop("parse_mode", None)
        return await message.reply_text(text, **kw)
    except TelegramError as e:
        log.warning("reply failed: %s", e)


async def safe_send(bot, chat_id, text, **kw):
    try:
        return await bot.send_message(chat_id, text, **kw)
    except BadRequest:
        kw.pop("parse_mode", None)
        return await bot.send_message(chat_id, text, **kw)
    except TelegramError as e:
        log.warning("send failed: %s", e)


async def safe_edit(message, text, **kw):
    try:
        return await message.edit_text(text, **kw)
    except BadRequest as e:
        if "not modified" in str(e).lower():
            return
        kw.pop("parse_mode", None)
        try:
            return await message.edit_text(text, **kw)
        except TelegramError:
            return
    except TelegramError:
        return


def owner_id():
    import database as db
    oid = db.get_setting("owner_chat_id")
    return int(oid) if oid else None
