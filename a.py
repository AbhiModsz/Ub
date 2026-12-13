"""
VC Chat Userbot  (Kurigram + PyTgCalls + Gemini FREE API)

Commands (apni hi ID se, kisi bhi group me):
  .join   -> userbot VC join karta hai aur VC chat me AI se baat shuru
  .leave  -> VC chhod deta hai

Install:
  pip install -U kurigram py-tgcalls google-genai tgcrypto

Env vars:
  API_ID, API_HASH, SESSION_STRING, GEMINI_API_KEY
  (optional) AI_MODEL  default: gemini-2.5-flash

GEMINI_API_KEY free: https://aistudio.google.com/apikey
SESSION_STRING banane ke liye: python gen_session.py
"""

import asyncio
import os
import random
from collections import defaultdict, deque

from google import genai
from google.genai import types
from pyrogram import Client, filters, raw
from pyrogram.handlers import RawUpdateHandler, MessageHandler
from pytgcalls import PyTgCalls

from dotenv import load_dotenv
load_dotenv()

API_ID = int(os.environ["API_ID"])
API_HASH = os.environ["API_HASH"]
SESSION_STRING = os.environ["SESSION_STRING"]
AI_MODEL = os.getenv("AI_MODEL", "gemini-2.5-flash")

SYSTEM_PROMPT = (
    "You are a friendly person chatting in a Telegram voice chat's text overlay. "
    "Reply in the same language as the user (Hinglish is fine). "
    "Keep replies SHORT (1-2 sentences), casual, no markdown."
)

app = Client("vc_userbot", api_id=API_ID, api_hash=API_HASH,
             session_string=SESSION_STRING)
calls = PyTgCalls(app)
ai = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

# call_id -> {"chat_id": int, "input_call": InputGroupCall}
active = {}
# call_id -> recent chat history
history = defaultdict(lambda: deque(maxlen=12))
ME = None


# ---------------------------------------------------------------- helpers
async def get_input_call(chat_id):
    peer = await app.resolve_peer(chat_id)
    if isinstance(peer, raw.types.InputPeerChannel):
        full = await app.invoke(raw.functions.channels.GetFullChannel(channel=peer))
    else:
        full = await app.invoke(raw.functions.messages.GetFullChat(chat_id=peer.chat_id))
    return full.full_chat.call  # InputGroupCall or None


async def send_vc_message(input_call, text):
    await app.invoke(
        raw.functions.phone.SendGroupCallMessage(
            call=input_call,
            random_id=random.randint(1, 2**63 - 1),
            message=raw.types.TextWithEntities(text=text[:400], entities=[]),
        )
    )


async def ask_ai(call_id, user_name, text):
    hist = history[call_id]
    hist.append({"role": "user", "parts": [{"text": f"{user_name}: {text}"}]})

    async def _gen(thinking_off):
        cfg = dict(system_instruction=SYSTEM_PROMPT, max_output_tokens=300)
        if thinking_off:
            cfg["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
        return await ai.aio.models.generate_content(
            model=AI_MODEL,
            contents=list(hist),
            config=types.GenerateContentConfig(**cfg),
        )

    try:
        resp = await _gen(True)
    except Exception:
        resp = await _gen(False)  # model thinking_config support na kare to

    reply = (resp.text or "").strip()
    if reply:
        hist.append({"role": "model", "parts": [{"text": reply}]})
    return reply


# ---------------------------------------------------------------- commands
async def join_cmd(client, message):
    chat_id = message.chat.id
    try:
        # stream ke bina = sirf VC join (listener), audio nahi chalega
        await calls.play(chat_id)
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
        history.pop(cid, None)
    await message.edit("Left VC.")


# ---------------------------------------------------------------- VC messages
async def raw_handler(client, update, users, chats):
    if not isinstance(update, raw.types.UpdateGroupCallMessage):
        return

    call_id = update.call.id
    info = active.get(call_id)
    if not info:
        return  # humne ye call join nahi kiya

    msg = update.message
    # layer ke hisab se fields thode alag ho sakte hain, isliye defensive
    from_peer = getattr(msg, "from_id", None)
    tw = getattr(msg, "message", None)
    text = getattr(tw, "text", None) if tw is not None else None
    if not text or not text.strip():
        return  # reaction / donation / empty

    sender_id = getattr(from_peer, "user_id", None)
    if sender_id is None or sender_id == ME.id:
        return  # apne hi message ka reply nahi

    user = users.get(sender_id)
    name = getattr(user, "first_name", None) or "User"

    try:
        reply = await ask_ai(call_id, name, text)
        if reply:
            await send_vc_message(info["input_call"], reply)
    except Exception as e:
        print("AI/send error:", e)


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

    from pyrogram import idle
    await idle()
    await app.stop()


if __name__ == "__main__":
    loop = asyncio.get_event_loop()
    loop.run_until_complete(main())
