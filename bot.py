#!/usr/bin/env python3
"""Telegram chat for agent.py. Start it and leave it running:

    .venv/bin/python bot.py

It asks Telegram for new messages, so no open port or public address is needed. It answers only the
Telegram account this project is logged in with, in a private chat, and ignores everyone else.
"""

import asyncio
import fcntl
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

import games
import summarize_telegram as reader
from agent import AgentError, make_agent

HELP = ("告訴我哪天、什麼程度就可以，例如：\n「週五晚上想打 LI，不要太貴」\n「這週六下午，從 Clementi 出發不要太遠」\n我會先推薦 3 場；想看完整清單就說「全部列出來」。\n\n"
        "第一次查某一天約要 1 到 2 分鐘。我只會找球局，不會幫你聯絡主揪。\n/new 重新開始")


class BotError(Exception):
    pass


class Telegram:
    def __init__(self, token):
        self.token = token

    def __call__(self, method, wait=20, **data):
        """The result of one Bot API call. Errors never include the address, because it contains the token."""
        request = urllib.request.Request(f"https://api.telegram.org/bot{self.token}/{method}",
                                         data=json.dumps(data).encode(), headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=wait) as response:
                return json.load(response)["result"]
        except urllib.error.HTTPError as error:
            if error.code in (401, 404):
                raise BotError("Telegram does not accept TELEGRAM_BOT_TOKEN.") from None
            if error.code == 409:
                raise BotError("This bot is already running somewhere else.") from None
            raise ConnectionError(f"{method}: HTTP {error.code}") from None
        except (urllib.error.URLError, OSError, ValueError, KeyError) as error:
            raise ConnectionError(f"{method}: {type(error).__name__}") from None

    def send(self, chat, text):
        for part in split(text):
            self("sendMessage", chat_id=chat, text=part, link_preview_options={"is_disabled": True})


def split(text, limit=3800):
    """Telegram takes 4096 characters a message: break a long list between games, never inside one."""
    parts = [""]
    for block in text.split("\n\n"):
        for piece in [block[i:i + limit] for i in range(0, len(block), limit)] or [""]:
            if parts[-1] and len(parts[-1]) + len(piece) + 2 > limit:
                parts.append("")
            parts[-1] += ("\n\n" if parts[-1] else "") + piece
    return parts


def log(message):
    print(f"{time.strftime('%m-%d %H:%M:%S')} {message}", flush=True)


def handle(update, owner, telegram, agent):
    """Answer one update. What people write is never logged."""
    message = update.get("message") or {}
    chat = message.get("chat") or {}
    if (message.get("from") or {}).get("id") != owner or chat.get("type") != "private":
        log("ignored a message from someone else")
        return
    text = (message.get("text") or "").strip()
    if not text or text.startswith(("/start", "/help")):
        telegram.send(chat["id"], HELP)
        return
    if text.startswith("/new"):
        agent.reset()
        telegram.send(chat["id"], "好，重新開始。想找哪天的球局？")
        return
    started = time.monotonic()
    try:
        telegram("sendChatAction", chat_id=chat["id"], action="typing")
        answer = agent.reply(text, lambda note: telegram.send(chat["id"], note))
    except AgentError as error:
        log(f"no answer: {error}")
        answer = "這次沒有找到答案，請換個說法，例如「12/26 晚上的 LI」。"
    except games.GamesError as error:
        log(f"failed: {error}")
        answer = "查詢失敗，可能是 Gemini 暫時超過用量，請過幾分鐘再試。"
    except (Exception, SystemExit) as error:  # the bot has to survive one bad request
        log(f"failed: {type(error).__name__}")
        answer = "查詢失敗，請過幾分鐘再試。如果一直失敗，請看 Mac 上 bot.py 的紀錄。"
    telegram.send(chat["id"], answer)
    log(f"answered in {time.monotonic() - started:.0f} s")


async def account_id():
    """Telegram id of the account that this project reads the groups with."""
    from telethon import TelegramClient

    client = TelegramClient(reader.SESSION_NAME, int(reader.read_required_env("TELEGRAM_API_ID")), reader.read_required_env("TELEGRAM_API_HASH"))
    await client.connect()
    try:
        if not await client.is_user_authorized():
            raise BotError("The Telegram login has expired. Run games.py once in a terminal to log in again.")
        return (await client.get_me()).id
    finally:
        await client.disconnect()


def main():
    os.chdir(games.ROOT)  # the Telegram login file is found relative to the project folder
    lock = open(games.ROOT / "output" / "bot.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("bot.py is already running on this Mac.", file=sys.stderr)
        return 1
    try:
        agent = make_agent()  # also loads .env
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not re.fullmatch(r"\d+:[\w-]{30,}", token):
            raise BotError("TELEGRAM_BOT_TOKEN is missing or incomplete in .env.")
        telegram = Telegram(token)
        name, offset = telegram("getMe")["username"], 0
        with reader.session_lock():
            owner = asyncio.run(account_id())
        log(f"@{name} is ready. Stop with Ctrl+C.")
        while True:
            try:
                for update in telegram("getUpdates", wait=60, offset=offset, timeout=50, allowed_updates=["message"]):
                    offset = update["update_id"] + 1
                    handle(update, owner, telegram, agent)
            except ConnectionError as error:
                log(f"connection problem, trying again: {error}")
                time.sleep(5)
    except KeyboardInterrupt:
        return 0
    except (BotError, games.GamesError, ConnectionError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
