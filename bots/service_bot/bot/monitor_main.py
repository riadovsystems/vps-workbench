"""The monitor as a process of its own: `python -m bot.monitor_main`.

It sends to Telegram directly, not through the api and the bot, because it has to tell you when they are the ones that
do not work. It does not read updates, so it does not get in the way of the bot, which has the same token.
"""

from __future__ import annotations

import logging
import sys
import threading

from telebot import TeleBot, apihelper

from bot import config, logs, monitor, texts
from bot.delivery import Delivery
from bot.topics import TopicRouter, TopicStore

logger = logging.getLogger("service_bot.monitor_main")


def main() -> int:
    try:
        settings = config.load()
    except config.ConfigError as problem:
        print(f"ERROR: {problem}", file=sys.stderr)
        return 1
    texts.use(settings.language)
    apihelper.API_URL = settings.telegram_url + "/bot{0}/{1}"
    bot = TeleBot(settings.token, threaded=False)
    delivery = Delivery(TopicRouter(bot, TopicStore(settings.db_path), settings.owner_id, tell_owner=False))
    logs.setup(settings.secrets, settings.log_level, delivery.log, source="service_bot_monitor")

    stop = threading.Event()
    path = monitor.targets_file()
    try:
        targets = monitor.load(path)
    except (OSError, ValueError) as problem:
        logger.error("The monitor does not work, there is a mistake in %s: %s", path.name, problem)
        stop.wait()  # to leave now would mean a restart and the same message again and again
        return 1
    logger.info("Watching %s services from %s", len(targets), path.name)
    monitor.Monitor(targets, delivery.monitor).run(stop)
    return 0


if __name__ == "__main__":
    sys.exit(main())
