"""
VC Chat Userbot  (Kurigram + PyTgCalls + custom AI API)

Commands (apni hi ID se, kisi bhi group me):
  .join   -> VC join + VC chat me AI se baat
  .leave  -> VC chhod do

Install:
  pip install -U kurigram py-tgcalls aiohttp python-dotenv tgcrypto

.env file:
  API_ID=1234567
  API_HASH=abcdef...
  SESSION_STRING=BQ...
"""

import asyncio
import os
import random

import aiohttp
from dotenv import load_dotenv

load_dotenv()

from pyrogram import Client, filters, raw, idle
from pyrogram.handlers import RawUpdateHandler, MessageHandler
from pytgcalls import PyTgCalls

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
SESSION_STRING = os.environ["SESSION_STRING"]

AI_API_URL = "https://aiapi-ov65.onrender.com/api.php"

app = Client("vc_userbot", api_id=API_ID, api_hash=API_HASH,
             session_string=SESSION_STRING)
calls = PyTgCalls(app)

# call_id -> {"chat_id": int, "input_call": InputGroupCall}
active = {}
ME = None


# ---------------------------------------------------------------- helpers
async def get_input_call(chat_id):
    peer = await app.resolve_peer(chat_id)
    if isinstance(peer, raw.types.InputPeerChannel):
        full = await app.invoke(raw.functions.channels.GetFullChannel(channel=peer))
    else:
        full = await app.invoke(raw.functions.messages.GetFullChat(chat_id=peer.chat_id))
    return full.full_chat.call  # InputGroupCall ya None


async def send_vc_message(input_call, text):
    await app.invoke(
        raw.functions.phone.SendGroupCallMessage(
            call=input_call,
            random_id=random.randint(1, 2**63 - 1),
            message=raw.types.TextWithEntities(text=text[:400], entities=[]),
        )
    )


async def ask_ai(text):
    try:
        timeout = aiohttp.ClientTimeout(total=60)  # render free server late uthta hai
        async with aiohttp.ClientSession(timeout=timeout) as s:
            async with s.get(AI_API_URL, params={"message": text}) as r:
                data = await r.json(content_type=None)
        return (data.get("response") or "").strip()
    except Exception as e:
        print("AI API error:", e)
        return ""


# ---------------------------------------------------------------- commands
async def join_cmd(client, message):
    chat_id = message.chat.id
    try:
        await calls.play(chat_id)  # bina stream ke = sirf VC join
        input_call = await get_input_call(chat_id)
        if input_call is None:
            return await message.edit("VC active nahi hai, pehle VC start karo.")
        active[input_call.id] = {"chat_id": chat_id, "input_call": input_call}
        await message.edit("Joined VC. Ab VC chat me baat karo")
        await send_vc_message(input_call, "Hii sabko! 👋")
    except Exception as e:
        await message.edit(f"Join failed: `{e}`")


async def leave_cmd(client, message):
    chat_id = message.chat.id
    try:
        await calls.leave_call(chat_id)
    except Exception:
        pass
    for cid in [k for k, v in active.items() if v["chat_id"] == chat_id]:
        active.pop(cid, None)
    await message.edit("Left VC.")


# ---------------------------------------------------------------- VC messages
async def raw_handler(client, update, users, chats):
    if not isinstance(update, raw.types.UpdateGroupCallMessage):
        return

    info = active.get(update.call.id)
    if not info:
        return  # ye call humne join nahi kiya

    msg = update.message
    from_peer = getattr(msg, "from_id", None)
    tw = getattr(msg, "message", None)
    text = getattr(tw, "text", None) if tw is not None else None
    if not text or not text.strip():
        return  # reaction / donation / empty

    sender_id = getattr(from_peer, "user_id", None)
    if sender_id is None or sender_id == ME.id:
        return  # apne hi message ka reply nahi

    reply = await ask_ai(text)
    if not reply:
        return
    try:
        await send_vc_message(info["input_call"], reply)
    except Exception as e:
        print("Send error:", e)


# ---------------------------------------------------------------- main
async def main():
    global ME
    app.add_handler(MessageHandler(
        join_cmd, filters.me & filters.group & filters.command("join", prefixes=".")))
    app.add_handler(MessageHandler(
        leave_cmd, filters.me & filters.group & filters.command("leave", prefixes=".")))
    app.add_handler(RawUpdateHandler(raw_handler))

    await app.start()
    await calls.start()
    ME = await app.get_me()
    print(f"Userbot running as {ME.first_name}")

    await idle()
    await app.stop()


if __name__ == "__main__":
    loop = asyncio.get_event_loop()
    loop.run_until_complete(main())
