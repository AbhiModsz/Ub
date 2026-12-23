import json, os, random, time
from pathlib import Path

from dotenv import load_dotenv
from pyrogram import Client, filters, raw
from pyrogram.file_id import FileId

load_dotenv()
DB_FILE = Path("packs.json")
db = json.loads(DB_FILE.read_text("utf-8")) if DB_FILE.exists() else {"packs": [], "chats": []}

app = Client("userbot", api_id=int(os.environ["API_ID"]), api_hash=os.environ["API_HASH"],
             session_string=os.getenv("SESSION_STRING") or None)
cache = {}
last_reply = {}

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


async def send_sticker_doc(chat, doc):
    await app.invoke(raw.functions.messages.SendMedia(
        peer=await app.resolve_peer(chat),
        media=raw.types.InputMediaDocument(id=raw.types.InputDocument(
            id=doc.id, access_hash=doc.access_hash,
            file_reference=doc.file_reference)),
        message="", random_id=app.rnd_id()))


async def add_pack(name):
    if not name or name in db["packs"]:
        return
    stickers = await pack_stickers(name)
    db["packs"].append(name)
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
    for name in db["packs"]:
        try:
            pool += [(name, emo, doc) for emo, doc in await pack_stickers(name)
                     if doc.id != skip]
        except Exception as e:
            print(f"⚠️ Pack {name}: {e!r}", flush=True)

    match = [x for x in pool if x[1] and x[1][0] in wanted]
    same = [x for x in pool if x[0] == own]
    options = match or same or pool
    return random.choice(options) if options else None


@app.on_message(filters.me & filters.command(["on", "off"], prefixes="."))
async def toggle(_, msg):
    chats = set(db["chats"])
    on = msg.command[0].lower() == "on"
    chats.add(msg.chat.id) if on else chats.discard(msg.chat.id)
    db["chats"] = list(chats)
    save()
    await msg.edit(f"Sticker reply: {'ON ✅' if on else 'OFF ❌'}")


# Kisi sticker par reply karke .addpack likho
@app.on_message(filters.me & filters.command("addpack", prefixes="."))
async def addpack_command(_, msg):
    target = msg.reply_to_message
    if not target or not target.sticker or not target.sticker.set_name:
        return await msg.edit("Pack wale sticker par reply karke .addpack likho")
    try:
        await add_pack(target.sticker.set_name)
        await msg.edit(f"✅ Pack saved. Total packs: {len(db['packs'])}")
    except Exception as e:
        await msg.edit(f"❌ {e!r}")


@app.on_message(filters.private & filters.incoming & ~filters.bot
                & (filters.sticker | filters.animation))
async def auto_reply(_, msg):
    chat = msg.chat.id
    print(f"📩 Sticker/GIF aaya, chat {chat}", flush=True)
    if chat not in db["chats"]:
        return print("⛔ Is chat me .on nahi hai", flush=True)
    if time.time() - last_reply.get(chat, 0) < 3:
        return print("⏳ 3 second gap, skip", flush=True)
    last_reply[chat] = time.time()
    try:
        if msg.sticker and msg.sticker.set_name:
            await add_pack(msg.sticker.set_name)
    except Exception as e:
        print("⚠️ Pack save nahi hua:", repr(e), flush=True)
    try:
        picked = await choose(msg.sticker)
        if not picked:
            return print("⛔ Koi pack saved nahi, pack wala sticker bhejo", flush=True)
        name, _, doc = picked
        try:
            await send_sticker_doc(chat, doc)
        except Exception:  # purana file reference: pack dobara lao
            fresh = await pack_stickers(name, refresh=True)
            await send_sticker_doc(chat, next(d for _, d in fresh if d.id == doc.id))
        print("✅ Reply bhej diya", flush=True)
    except Exception as e:
        print("❌ Error:", repr(e), flush=True)


print(f"Userbot chalu | packs: {len(db['packs'])} | ON chats: {len(db['chats'])}", flush=True)
app.run()
