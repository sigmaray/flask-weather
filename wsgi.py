from dotenv import load_dotenv

load_dotenv()

import appsignal

appsignal.start()

from app import create_app

app = create_app()
