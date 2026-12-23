import asyncio, base64, json, os, tempfile, time
from pathlib import Path

import cv2
import httpx
import numpy as np
from dotenv import load_dotenv
from pyrogram import Client, filters
from pyrogram.enums import ChatAction

load_dotenv()
MODEL = os.getenv("OLLAMA_MODEL", "gemma4:e4b")
URL = "http://localhost:11434/api/chat"
DB_FILE = Path("library.json")

db = json.loads(DB_FILE.read_text("utf-8")) if DB_FILE.exists() else {"items": {}, "chats": []}
app = Client("userbot", api_id=int(os.environ["API_ID"]), api_hash=os.environ["API_HASH"],
             session_string=os.getenv("SESSION_STRING") or None)
ai_lock = asyncio.Lock()
last_reply = {}


def save():
    DB_FILE.write_text(json.dumps(db, ensure_ascii=False, indent=2), "utf-8")


async def ask_ai(parts):
    """Local Ollama model se JSON jawab lo. Koi request limit nahi."""
    text = "\n".join(p["text"] for p in parts if "text" in p)
    images = [i for p in parts for i in p.get("images", [])]
    body = {"model": MODEL, "stream": False, "format": "json", "think": False,
            "options": {"num_ctx": 16384},
            "messages": [{"role": "user", "content": text, "images": images}]}
    async with ai_lock, httpx.AsyncClient(timeout=600) as http:
        r = await http.post(URL, json=body)
        r.raise_for_status()
        return json.loads(r.json()["message"]["content"])


def to_jpegs(raw, is_video):
    """Sticker ko JPEG banao; video/GIF se 3 frames lo."""
    if is_video:
        frames = []
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "media"
            path.write_bytes(raw)
            cap = cv2.VideoCapture(str(path))
            while len(frames) < 300:
                ok, frame = cap.read()
                if not ok:
                    break
                frames.append(frame)
            cap.release()
        if frames:
            frames = [frames[0], frames[len(frames) // 2], frames[-1]]
    else:
        img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        frames = [] if img is None else [img]
    return [base64.b64encode(cv2.imencode(".jpg", f)[1].tobytes()).decode()
            for f in frames]


async def media_part(msg):
    """Sticker/GIF ko images me badlo."""
    is_video = True
    if msg.animation:
        file_id = msg.animation.file_id
    else:
        s = msg.sticker
        if s.is_animated:  # .tgs ke liye thumbnail
            if not s.thumbs:
                return None
            file_id, is_video = s.thumbs[-1].file_id, False
        else:
            file_id, is_video = s.file_id, s.is_video
    buf = await app.download_media(file_id, in_memory=True)
    images = to_jpegs(buf.getvalue(), is_video)
    return {"images": images} if images else None


async def analyze(part):
    return await ask_ai([part, {"text":
        "Is sticker/GIF ko dekho. Likha hua text padho (Hindi/Hinglish/English), "
        "expression aur animation samjho. JSON do: "
        '{"text": "", "emotion": "", "meaning": "", "safe": true}. '
        "safe=false agar adult, gaali ya nafrat wala ho."}])


# ---------- Library: Saved Messages me sticker/GIF bhejo ----------
@app.on_message(filters.chat("me") & (filters.sticker | filters.animation))
async def index_media(_, msg):
    media = msg.sticker or msg.animation
    try:
        part = await media_part(msg)
        if not part:
            return await msg.reply("❌ Is sticker ka preview nahi mila")
        info = await analyze(part)
        if not info.get("safe", False):
            return await msg.reply("⚠️ Skip kiya (safe nahi)")
        db["items"][media.file_unique_id] = {"msg_id": msg.id, **info}
        save()
        await msg.reply(f"✅ Added ({len(db['items'])}): {info.get('emotion')}")
    except Exception as e:
        await msg.reply(f"❌ {type(e).__name__}: {e}")


@app.on_message(filters.me & filters.command(["on", "off"], prefixes="."))
async def toggle(_, msg):
    chats = set(db["chats"])
    on = msg.command[0].lower() == "on"
    chats.add(msg.chat.id) if on else chats.discard(msg.chat.id)
    db["chats"] = list(chats)
    save()
    await msg.edit(f"Sticker AI: {'ON ✅' if on else 'OFF ❌'}")


# ---------- Auto reply ----------
@app.on_message(filters.private & filters.incoming & ~filters.bot
                & (filters.sticker | filters.animation))
async def auto_reply(_, msg):
    chat = msg.chat.id
    print(f"📩 Sticker/GIF aaya, chat {chat}", flush=True)
    if chat not in db["chats"]:
        return print("⛔ Is chat me .on nahi hai", flush=True)
    if not db["items"]:
        return print("⛔ Library khaali hai, Saved Messages me stickers bhejo", flush=True)
    if time.time() - last_reply.get(chat, 0) < 15:
        return print("⏳ 15 second gap, skip", flush=True)
    last_reply[chat] = time.time()
    try:
        part = await media_part(msg)
        if not part:
            return print("⛔ Sticker padh nahi paya", flush=True)
        print("🧠 AI sticker padh raha hai...", flush=True)
        got = await analyze(part)
        print("AI:", got, flush=True)

        # Step 1: library se 3 best candidates
        catalog = [{"id": k, "text": v.get("text"), "emotion": v.get("emotion"),
                    "meaning": v.get("meaning")} for k, v in db["items"].items()]
        pick = await ask_ai([{"text":
            f"Dost ne ye sticker bheja: {json.dumps(got, ensure_ascii=False)}\n"
            f"Library: {json.dumps(catalog, ensure_ascii=False)}\n"
            "Mazedar aur sahi reply ke liye 3 best id do, best pehle. "
            'JSON: {"ids": []}'}])

        # Step 2: bhejne se pehle asli sticker dekh kar check karo
        for uid in pick.get("ids", [])[:3]:
            item = db["items"].get(uid)
            if not item:
                continue
            saved = await app.get_messages("me", item["msg_id"])
            if saved.empty or not (saved.sticker or saved.animation):
                continue
            reply_part = await media_part(saved)
            n = len(part["images"])
            check = await ask_ai([part, reply_part, {"text":
                f"Pehli {n} image(s) dost ka sticker hain, baaki mera reply. "
                'Kya reply fit aur respectful hai? JSON: {"ok": true}'}])
            print("🔍 Check:", check, flush=True)
            if check.get("ok") is True:
                await app.send_chat_action(chat, ChatAction.CHOOSE_STICKER)
                await asyncio.sleep(2)
                media = saved.sticker or saved.animation
                await app.send_cached_media(chat, media.file_id)
                return print("✅ Reply bhej diya", flush=True)
        print("🤷 Koi sticker fit nahi hua", flush=True)
    except Exception as e:
        print("Error:", type(e).__name__, e)


print(f"Userbot chalu | library: {len(db['items'])} | ON chats: {len(db['chats'])}", flush=True)
app.run()
