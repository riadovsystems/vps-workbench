"""The bot: `python -m bot.main`. Receives events from the api and commands of the owner from Telegram.

Only one program at a time may read the updates of a bot. If two copies run with one token, Telegram answers 409.
"""

from __future__ import annotations

import logging
import sys

from telebot import TeleBot, apihelper
from telebot.types import BotCommand, BotCommandScopeChat

from bot import config, handlers, logs, server, texts
from bot.delivery import Delivery
from bot.jobs import Jobs
from bot.topics import AT_START, TopicRouter, TopicStore

logger = logging.getLogger("service_bot.main")


def with_pulse(bot: TeleBot, pulse: server.Pulse) -> None:
    """/health is about hearing Telegram: every successful request for updates counts."""
    original = bot.get_updates

    def get_updates(*args: object, **kwargs: object) -> list:
        updates = original(*args, **kwargs)
        pulse.beat()
        return updates

    bot.get_updates = get_updates


def publish_menu(bot: TeleBot, owner_id: int) -> None:
    """The command is seen only by the owner."""
    try:
        bot.set_my_commands([BotCommand("menu", texts.t("menu.command"))], scope=BotCommandScopeChat(owner_id))
    except Exception as error:
        logger.info("The menu of commands is not set: %s", type(error).__name__)


def main() -> int:
    try:
        settings = config.load()
    except config.ConfigError as problem:
        print(f"ERROR: {problem}", file=sys.stderr)
        return 1
    texts.use(settings.language)
    apihelper.API_URL = settings.telegram_url + "/bot{0}/{1}"
    bot = TeleBot(settings.token)
    router = TopicRouter(bot, TopicStore(settings.db_path), settings.owner_id)
    delivery = Delivery(router)
    logs.setup(settings.secrets, settings.log_level, delivery.log)

    pulse = server.Pulse()
    with_pulse(bot, pulse)
    handlers.register(bot, delivery, settings.owner_id)
    server.start(delivery, settings.internal_token, pulse, settings.port)

    # Makes the topics at the start and, if they were off, soon after you turn them on. Otherwise it only reads SQLite.
    Jobs().every("topics", 600, lambda: [router.ensure(topic) for topic in AT_START])
    publish_menu(bot, settings.owner_id)
    logger.info("The bot is started")
    bot.infinity_polling(timeout=30, long_polling_timeout=25, allowed_updates=["message", "callback_query"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
