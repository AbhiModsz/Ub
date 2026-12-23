import os

from dotenv import load_dotenv
from pyrogram import Client

load_dotenv()

with Client("gen", api_id=int(os.environ["API_ID"]),
            api_hash=os.environ["API_HASH"], in_memory=True) as app:
    app.send_message("me", app.export_session_string())
    print("Session string Saved Messages me bhej di hai ✅")
