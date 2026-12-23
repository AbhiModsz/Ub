import asyncio, json, os, random
from pathlib import Path

from dotenv import load_dotenv
from pyrogram import Client, filters, raw
from pyrogram.enums import ChatAction
from pyrogram.errors import RPCError
from pyrogram.file_id import FileId

load_dotenv()
DB_FILE = Path("packs.json")
db = json.loads(DB_FILE.read_text("utf-8")) if DB_FILE.exists() else {"chats": []}
db.setdefault("safe", [])

app = Client("userbot", api_id=int(os.environ["API_ID"]), api_hash=os.environ["API_HASH"],
             session_string=os.getenv("SESSION_STRING") or None)
cache = {}
OWNER_ID = int(os.getenv("OWNER_ID", "7638296732"))  # sirf ye ID commands chala sakti hai
busy = set()

# Aaye hue emoji ke jawab me kaunse emoji wale sticker bhejne hain
GROUPS = [
    ("😂🤣😆😅😄😁", "🤣😂😆😜"),
    ("❤🥰😍😘💕💖", "🥰😘😍❤🙈"),
    ("😢😭🥺😔☹", "🤗🥺❤😢"),
    ("😡😠🤬👿", "🥺🙏😅😇"),
    ("👋🙋🤝", "👋🙋😊🤗"),
    ("😮😲😳🤔😐🙄", "😏🤔😂🤷"),
    ("😴🥱🌙", "😴🌙🥱"),
    ("😜😝😛🤪😏", "😜😂😝🙄"),
]


def save():
    DB_FILE.write_text(json.dumps(db, indent=2), "utf-8")


async def pack_stickers(name, refresh=False):
    """Poora pack Telegram raw API se lao: [(emoji, document), ...]"""
    if refresh or name not in cache:
        result = await app.invoke(raw.functions.messages.GetStickerSet(
            stickerset=raw.types.InputStickerSetShortName(short_name=name), hash=0))
        items = []
        for doc in result.documents:
            emoji = next((a.alt for a in doc.attributes
                          if isinstance(a, raw.types.DocumentAttributeSticker)), "")
            items.append((emoji, doc))
        cache[name] = items
    return cache[name]


async def send_sticker_doc(chat, doc, reply_id=None):
    """Sticker ko reply me bhejo; message na mile to simple bhejo."""
    args = dict(
        peer=await app.resolve_peer(chat),
        media=raw.types.InputMediaDocument(id=raw.types.InputDocument(
            id=doc.id, access_hash=doc.access_hash,
            file_reference=doc.file_reference)),
        message="")
    if reply_id:
        try:
            return await app.invoke(raw.functions.messages.SendMedia(
                reply_to=raw.types.InputReplyToMessage(reply_to_msg_id=reply_id),
                random_id=app.rnd_id(), **args))
        except RPCError as e:
            error = f"{e.ID} {e}"
            if not any(x in error for x in ("REPLY", "MSG_ID", "MESSAGE_ID")):
                raise
            print("↩️ Message nahi mila, simple send", flush=True)
    return await app.invoke(raw.functions.messages.SendMedia(
        random_id=app.rnd_id(), **args))


async def add_pack(name):
    if not name or name in db["safe"]:
        return
    stickers = await pack_stickers(name)
    db["safe"].append(name)
    save()
    print(f"📦 Pack save: {name} ({len(stickers)} stickers)", flush=True)


async def choose(sticker):
    """Emoji ke hisaab se related sticker chuno."""
    emoji = ((sticker.emoji if sticker else "") or "").replace("\ufe0f", "")
    wanted = emoji
    for incoming, reply in GROUPS:
        if emoji and emoji[0] in incoming:
            wanted = reply
            break
    own = sticker.set_name if sticker else None
    skip = FileId.decode(sticker.file_id).media_id if sticker else None

    pool = []
    for name in db["safe"]:
        try:
            pool += [(name, emo, doc) for emo, doc in await pack_stickers(name)
                     if doc.id != skip]
        except Exception as e:
            print(f"⚠️ Pack {name}: {e!r}", flush=True)

    match = [x for x in pool if x[1] and x[1][0] in wanted]
    same = [x for x in pool if x[0] == own]
    options = match or same or pool
    return random.choice(options) if options else None


@app.on_message(filters.user(OWNER_ID) & filters.command(["on", "off"], prefixes="."))
async def toggle(_, msg):
    chats = set(db["chats"])
    on = msg.command[0].lower() == "on"
    try:  # .on <chat_id> se kisi aur chat ko bhi control kar sakte ho
        target = int(msg.command[1]) if len(msg.command) > 1 else msg.chat.id
    except ValueError:
        return await msg.reply("Aise likho: .on ya .on 123456789")
    chats.add(target) if on else chats.discard(target)
    db["chats"] = list(chats)
    save()
    await msg.reply(f"Sticker reply ({target}): {'ON ✅' if on else 'OFF ❌'}")


# Kisi sticker par reply karke .addpack likho
@app.on_message(filters.user(OWNER_ID) & filters.command("addpack", prefixes="."))
async def addpack_command(_, msg):
    target = msg.reply_to_message
    if not target or not target.sticker or not target.sticker.set_name:
        return await msg.reply("Pack wale sticker par reply karke .addpack likho")
    try:
        await add_pack(target.sticker.set_name)
        await msg.reply(f"✅ Pack saved. Total packs: {len(db['safe'])}")
    except Exception as e:
        await msg.reply(f"❌ {e!r}")


@app.on_message(filters.private & filters.incoming & ~filters.bot
                & (filters.sticker | filters.animation))
async def auto_reply(_, msg):
    chat = msg.chat.id
    print(f"📩 Sticker/GIF aaya, chat {chat}", flush=True)
    if chat not in db["chats"]:
        return print("⛔ Is chat me .on nahi hai", flush=True)
    if chat in busy:
        return print("⏳ Pehla reply ja raha hai, skip", flush=True)
    busy.add(chat)
    try:
        picked = await choose(msg.sticker)
        if not picked:
            return print("⛔ Koi safe pack nahi, .addpack se jodo", flush=True)
        name, _, doc = picked

        # 8 second tak "choosing a sticker" dikhao
        for seconds in (4, 4):
            await app.send_chat_action(chat, ChatAction.CHOOSE_STICKER)
            await asyncio.sleep(seconds)
        if chat not in db["chats"]:  # beech me .off kiya ho
            return
        try:
            await send_sticker_doc(chat, doc, msg.id)
        except Exception:  # purana file reference: pack dobara lao
            fresh = await pack_stickers(name, refresh=True)
            await send_sticker_doc(chat, next(d for _, d in fresh if d.id == doc.id), msg.id)
        print("✅ Reply bhej diya", flush=True)
    except Exception as e:
        print("❌ Error:", repr(e), flush=True)
    finally:
        busy.discard(chat)


# Kisi sticker par reply karke .delpack likho
@app.on_message(filters.user(OWNER_ID) & filters.command("delpack", prefixes="."))
async def delpack_command(_, msg):
    target = msg.reply_to_message
    name = target.sticker.set_name if target and target.sticker else None
    if name not in db["safe"]:
        return await msg.reply("Ye pack list me nahi hai")
    db["safe"].remove(name)
    save()
    await msg.reply("🗑 Pack hata diya")


# Har "." wale message ka log (group=-1: baaki handlers bhi chalte rahenge)
@app.on_message(filters.text & filters.regex(r"^\."), group=-1)
async def log_command(_, msg):
    uid = msg.from_user.id if msg.from_user else None
    print(f"⌨️ Command {msg.text!r} from {uid} (owner: {uid == OWNER_ID})", flush=True)
    if uid == OWNER_ID and msg.text.strip().lower() == ".ping":
        await msg.reply(f"pong ✅ packs: {len(db['safe'])}, ON chats: {len(db['chats'])}")


print(f"Version 3 | owner: {OWNER_ID}", flush=True)
print(f"Userbot chalu | packs: {len(db['safe'])} | ON chats: {len(db['chats'])}", flush=True)
app.run()
