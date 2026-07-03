import logging

from dotenv import load_dotenv

load_dotenv()

if not logging.root.handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )

import appsignal

from __appsignal__ import log_status

appsignal.start()
log_status(started=True)

from app.appsignal_bridge import setup_logging_bridge

setup_logging_bridge()

from app import create_app

app = create_app()
