import re
import asyncio
import logging
import tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import yt_dlp
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)
from telegram.constants import ChatAction
from telegram.error import TimedOut, NetworkError, RetryAfter

# ===================== SOZLAMALAR =====================
BOT_TOKEN        = "8334309136:AAFzyvBptaXaYIh1SUvAD-4pxgzv7lLJ_gI"
MAX_FILE_SIZE_MB = 49
SEND_TIMEOUT     = 120
DOWNLOAD_TIMEOUT = 180

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

TEMP_DIR = Path(tempfile.gettempdir()) / "tg_video_bot"
TEMP_DIR.mkdir(exist_ok=True)

EXECUTOR = ThreadPoolExecutor(max_workers=4)

URL_PATTERN = re.compile(r"https?://[^\s]+", re.IGNORECASE)
SUPPORTED = ["youtube.com", "youtu.be", "instagram.com", "tiktok.com", "vm.tiktok.com"]

QUALITY_OPTIONS = {
    "360":  "best[ext=mp4][height<=360]/best[height<=360]/best",
    "720":  "best[ext=mp4][height<=720][filesize<?50M]/bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720]/best",
    "1080": "best[ext=mp4][height<=1080][filesize<?50M]/bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080]/best",
}


# ===================== KEYBOARDS =====================

def main_menu_keyboard():
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("💡 Taklif yuborish"), KeyboardButton("🌐 TARMOQLARIMIZ")],
            [KeyboardButton("🔄 Qayta boshlash")],
        ],
        resize_keyboard=True
    )

def social_media_keyboard():
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("📸 Instagram", url="https://instagram.com/tohir_y6k/"),
        InlineKeyboardButton("✈️ Telegram",  url="https://t.me/uzbtrendTOHIRBEK"),
    ]])

def video_action_keyboard():
    return [
        [
            InlineKeyboardButton("📋 Tavsif",        callback_data="description"),
            InlineKeyboardButton("🖼 Muqova",          callback_data="thumbnail"),
        ],
        [
            InlineKeyboardButton("📊 Sifat tanlash", callback_data="quality_menu"),
        ],
    ]

def quality_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("📱 360p  (kichik)",  callback_data="quality_360"),
            InlineKeyboardButton("📺 720p  (HD)",      callback_data="quality_720"),
        ],
        [
            InlineKeyboardButton("🖥 1080p (Full HD)", callback_data="quality_1080"),
        ],
        [
            InlineKeyboardButton("◀️ Orqaga", callback_data="quality_back"),
        ],
    ])


# ===================== YORDAMCHI =====================

def is_supported(url: str) -> bool:
    return any(s in url.lower() for s in SUPPORTED)

def detect_platform(url: str) -> str:
    u = url.lower()
    if "youtube.com" in u or "youtu.be" in u: return "YouTube 🎬"
    if "instagram.com" in u:                   return "Instagram 📸"
    if "tiktok.com" in u:                      return "TikTok 🎵"
    return "Video"

def clean_dir(path: Path):
    try:
        for f in path.glob("*"):
            f.unlink(missing_ok=True)
    except Exception:
        pass

def find_video_file(directory: Path) -> Path | None:
    for ext in ["mp4", "webm", "mkv", "mov", "avi"]:
        files = list(directory.glob(f"*.{ext}"))
        if files:
            return files[0]
    all_files = [f for f in directory.glob("*.*") if f.suffix.lower() != ".json"]
    return all_files[0] if all_files else None

def find_image_file(directory: Path) -> Path | None:
    for ext in ["jpg", "jpeg", "png", "webp"]:
        files = list(directory.glob(f"*.{ext}"))
        if files:
            return files[0]
    return None

def get_thumbnail_url(info: dict) -> str | None:
    thumbnails = info.get("thumbnails") or []
    best = None
    best_res = 0
    for t in thumbnails:
        w = t.get("width") or 0
        h = t.get("height") or 0
        res = w * h
        if res > best_res and t.get("url"):
            best_res = res
            best = t["url"]
    if best:
        return best
    return info.get("thumbnail")

def is_youtube(url: str) -> bool:
    return "youtube.com" in url.lower() or "youtu.be" in url.lower()

def is_instagram(url: str) -> bool:
    return "instagram.com" in url.lower()

def is_tiktok(url: str) -> bool:
    return "tiktok.com" in url.lower()

def format_description(info: dict) -> str:
    parts = []

    title = info.get("title", "").strip()
    if title:
        parts.append(f"🎬 <b>Sarlavha:</b>\n{title}")

    uploader = info.get("uploader") or info.get("channel") or ""
    if uploader:
        parts.append(f"👤 <b>Kanal/Muallif:</b> {uploader}")

    upload_date = info.get("upload_date", "")
    if upload_date and len(upload_date) == 8:
        formatted_date = f"{upload_date[6:8]}.{upload_date[4:6]}.{upload_date[:4]}"
        parts.append(f"📅 <b>Sana:</b> {formatted_date}")

    duration = info.get("duration")
    if duration:
        mins, secs = divmod(int(duration), 60)
        hours, mins = divmod(mins, 60)
        if hours:
            parts.append(f"⏱ <b>Davomiyligi:</b> {hours}:{mins:02d}:{secs:02d}")
        else:
            parts.append(f"⏱ <b>Davomiyligi:</b> {mins}:{secs:02d}")

    view_count = info.get("view_count")
    if view_count:
        parts.append(f"👁 <b>Ko'rishlar:</b> {view_count:,}")

    like_count = info.get("like_count")
    if like_count:
        parts.append(f"❤️ <b>Yoqtirishlar:</b> {like_count:,}")

    description = info.get("description", "").strip()
    if description:
        max_len = 800
        if len(description) > max_len:
            description = description[:max_len] + "...\n<i>(qisqartirildi)</i>"
        parts.append(f"\n📝 <b>Tavsif:</b>\n{description}")

    tags = info.get("tags", [])
    if tags:
        tag_str = " ".join(f"#{t.replace(' ', '_')}" for t in tags[:20])
        parts.append(f"\n🏷 <b>Teglar:</b>\n{tag_str}")

    if not parts:
        return "ℹ️ Bu video haqida ma'lumot topilmadi."

    return "\n\n".join(parts)


# ===================== YT-DLP OPTS =====================

COMMON_OPTS = {
    "merge_output_format":   "mp4",
    "noplaylist":            True,
    "no_warnings":           False,
    "quiet":                 False,
    "concurrent_fragment_downloads": 4,
    "buffersize":            1024 * 1024,
    "http_chunk_size":       10 * 1024 * 1024,
    "socket_timeout":        20,
    "retries":               3,
    "fragment_retries":      3,
    "max_filesize":          MAX_FILE_SIZE_MB * 1024 * 1024,
    "postprocessor_args": {
        "merger+ffmpeg": ["-c", "copy"],
    },
}

def youtube_opts(out_dir: Path, quality: str = "720") -> dict:
    return {
        **COMMON_OPTS,
        "outtmpl": str(out_dir / "video.%(ext)s"),
        "format":  QUALITY_OPTIONS.get(quality, QUALITY_OPTIONS["720"]),
        "extractor_args": {
            "youtube": {
                "player_client": ["android_embedded", "ios", "web"],
                "skip": ["dash", "hls"],
            }
        },
        "http_headers": {
            "User-Agent": "com.google.android.youtube/19.09.37 (Linux; U; Android 11) gzip",
        },
    }

def instagram_opts(out_dir: Path, quality: str = "720") -> dict:
    opts = {
        **COMMON_OPTS,
        "outtmpl": str(out_dir / "video.%(ext)s"),
        "format":  "best[ext=mp4]/best",
        "http_headers": {
            "User-Agent": (
                "Instagram 269.0.0.18.75 Android "
                "(26/8.0.0; 480dpi; 1080x1920; OnePlus; OnePlus3; OnePlus3; qcom; en_US; 314665256)"
            ),
            "Accept-Language": "en-US,en;q=0.9",
            "X-IG-App-ID":     "936619743392459",
        },
    }
    cookies_file = Path("instagram_cookies.txt")
    if cookies_file.exists():
        opts["cookiefile"] = str(cookies_file)
    return opts

def tiktok_opts(out_dir: Path, quality: str = "720") -> dict:
    return {
        **COMMON_OPTS,
        "outtmpl": str(out_dir / "video.%(ext)s"),
        "format":  "best[ext=mp4]/best",
        "http_headers": {
            "User-Agent": "TikTok 26.1.3 rv:261303 (iPhone; iOS 14.4.2; en_US) Cronet",
            "Referer":    "https://www.tiktok.com/",
        },
        "extractor_args": {
            "tiktok": {"api_hostname": "api22-normal-c-useast1a.tiktokv.com"}
        },
    }

def default_opts(out_dir: Path, quality: str = "720") -> dict:
    return {
        **COMMON_OPTS,
        "outtmpl": str(out_dir / "video.%(ext)s"),
        "format":  QUALITY_OPTIONS.get(quality, QUALITY_OPTIONS["720"]),
        "http_headers": {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36"
            ),
        },
    }

def get_opts(url: str, out_dir: Path, quality: str = "720") -> dict:
    if is_youtube(url):   return youtube_opts(out_dir, quality)
    if is_instagram(url): return instagram_opts(out_dir, quality)
    if is_tiktok(url):    return tiktok_opts(out_dir, quality)
    return default_opts(out_dir, quality)


# ===================== YUKLASH =====================

async def download_video(url: str, user_dir: Path, quality: str = "720") -> dict:
    loop = asyncio.get_event_loop()
    opts = get_opts(url, user_dir, quality)

    def _run():
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=True)

    return await asyncio.wait_for(
        loop.run_in_executor(EXECUTOR, _run),
        timeout=DOWNLOAD_TIMEOUT
    )


# ===================== YUBORISH =====================

async def keep_typing(context, chat_id: int, stop: asyncio.Event):
    while not stop.is_set():
        try:
            await context.bot.send_chat_action(chat_id=chat_id, action=ChatAction.UPLOAD_VIDEO)
        except Exception:
            pass
        await asyncio.sleep(4)

async def send_video_safe(message, video_path: Path, title: str, keyboard) -> bool:
    caption = f"🎬 <b>{title[:200]}</b>"
    for attempt in range(2):
        try:
            with open(video_path, "rb") as vf:
                await message.reply_video(
                    video=vf,
                    caption=caption,
                    parse_mode="HTML",
                    reply_markup=InlineKeyboardMarkup(keyboard),
                    supports_streaming=True,
                    read_timeout=SEND_TIMEOUT,
                    write_timeout=SEND_TIMEOUT,
                    connect_timeout=30,
                    pool_timeout=30,
                )
            return True
        except RetryAfter as e:
            await asyncio.sleep(e.retry_after + 1)
        except (TimedOut, NetworkError) as e:
            if attempt == 0:
                await asyncio.sleep(3)
            else:
                raise
    return False


# ===================== HANDLERS =====================

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    context.user_data.clear()

    await update.message.reply_text(
        f"👋 Salom, <b>{user.first_name}</b>!\n\n"
        "🤖 <b>Video Yuklovchi Bot</b>ga xush kelibsiz!\n\n"
        "📌 <b>Qo'llab-quvvatlanadigan platformalar:</b>\n"
        "  • 🎬 YouTube | 📸 Instagram | 🎵 TikTok\n\n"
        "📖 <b>Qanday ishlatiladi?</b>\n"
        "  1️⃣ Video havolasini menga yuboring\n"
        "🚀 Boshlash uchun havola yuboring!",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard()
    )


async def restart_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user    = update.effective_user
    chat_id = update.message.chat_id

    context.user_data.clear()

    info_msg = await update.message.reply_text("🔄 <b>Tozalanmoqda...</b>", parse_mode="HTML")
    current_msg_id = update.message.message_id

    for msg_id in range(current_msg_id - 1, max(current_msg_id - 51, 0), -1):
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=msg_id)
        except Exception:
            pass

    for m in (info_msg, update.message):
        try:
            await m.delete()
        except Exception:
            pass

    await context.bot.send_message(
        chat_id=chat_id,
        text=(
            f"✅ Suhbat tozalandi!\n\n"
            f"👋 Salom, <b>{user.first_name}</b>!\n\n"
            "🤖 <b>Video Yuklovchi Bot</b>ga xush kelibsiz!\n\n"
            "📌 <b>Qo'llab-quvvatlanadigan platformalar:</b>\n"
            "  • 🎬 YouTube | 📸 Instagram | 🎵 TikTok\n\n"
            "📖 <b>Qanday ishlatiladi?</b>\n"
            "  1️⃣ Video havolasini menga yuboring\n"
            "🚀 Boshlash uchun havola yuboring!"
        ),
        parse_mode="HTML",
        reply_markup=main_menu_keyboard()
    )


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.message
    text    = message.text.strip()

    if text == "💡 Taklif yuborish":
        await message.reply_text("Takliflaringizni yaratuvchiga bering — @DEXTRuzb profiliga yozing:")
        return

    if text == "🌐 TARMOQLARIMIZ":
        await message.reply_text("Bizni ijtimoiy tarmoqlarda kuzatib boring:", reply_markup=social_media_keyboard())
        return

    if text == "🔄 Qayta boshlash":
        await restart_command(update, context)
        return

    match = URL_PATTERN.search(text)
    if not match:
        await message.reply_text("❌ Havola topilmadi! YouTube, Instagram yoki TikTok havolasini yuboring.")
        return

    url = match.group().rstrip(".,;)")
    if not is_supported(url):
        await message.reply_text("❌ Bu platforma qo'llab-quvvatlanmaydi!")
        return

    platform   = detect_platform(url)
    status_msg = await message.reply_text(
        f"⏳ <b>{platform}</b> dan video yuklanmoqda...", parse_mode="HTML"
    )

    user_dir = TEMP_DIR / str(message.from_user.id)
    user_dir.mkdir(exist_ok=True)
    clean_dir(user_dir)

    stop_typing = asyncio.Event()
    typing_task = asyncio.create_task(keep_typing(context, message.chat_id, stop_typing))
    video_file  = None

    try:
        info = await download_video(url, user_dir, quality="720")
        video_file = find_video_file(user_dir)

        if not video_file or not video_file.exists():
            raise FileNotFoundError("Fayl yaratilmadi")

        size_mb = video_file.stat().st_size / (1024 * 1024)
        if size_mb > MAX_FILE_SIZE_MB:
            await status_msg.edit_text(
                f"❌ Video hajmi {size_mb:.1f} MB — Telegram {MAX_FILE_SIZE_MB} MB gacha qabul qiladi."
            )
            return

        title = info.get("title") or "Video"
        context.user_data["video_info"] = info
        context.user_data["video_url"]  = url

        await status_msg.edit_text(f"📤 Video yuborilmoqda... ({size_mb:.1f} MB)")
        ok = await send_video_safe(message, video_file, title, video_action_keyboard())

        if ok:
            await status_msg.delete()
        else:
            await status_msg.edit_text("❌ Video yuborishda muammo yuz berdi.")

    except asyncio.TimeoutError:
        await status_msg.edit_text(
            f"❌ Yuklash {DOWNLOAD_TIMEOUT}s dan oshdi. Video juda uzun yoki internet sust."
        )
    except FileNotFoundError:
        await status_msg.edit_text("❌ Video faylini topib bo'lmadi.")
    except Exception as e:
        err = str(e).lower()
        logger.error(f"Xato [{url}]: {type(e).__name__}: {e}", exc_info=True)

        if any(k in err for k in ("private", "login", "sign in", "authenticate", "age")):
            msg = "❌ Bu video shaxsiy yoki yoshga cheklov qo'yilgan."
        elif any(k in err for k in ("not available", "unavailable", "removed", "deleted", "does not exist")):
            msg = "❌ Video mavjud emas yoki o'chirilgan."
        elif "max_filesize" in err or "too large" in err or "filesize" in err:
            msg = f"❌ Video {MAX_FILE_SIZE_MB} MB dan katta."
        elif any(k in err for k in ("timed out", "timeout", "network")):
            msg = "❌ Tarmoq xatosi. Keyinroq urinib ko'ring."
        elif "unsupported url" in err:
            msg = "❌ Bu havola qo'llab-quvvatlanmaydi."
        elif "http error 429" in err:
            msg = "❌ Platforma so'rovlarni chekladi. Biroz kutib, qayta urinib ko'ring."
        elif "video unavailable" in err or "precondition" in err:
            msg = "❌ Bu video yuklab bo'lmaydi (cheklangan hudud yoki copyright)."
        else:
            msg = f"❌ Xato: {str(e)[:200]}"

        await status_msg.edit_text(msg)

    finally:
        stop_typing.set()
        typing_task.cancel()
        if video_file and video_file.exists():
            try:
                video_file.unlink(missing_ok=True)
            except Exception:
                pass


async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    # ── 📋 Tavsif ──────────────────────────────────────────────────────────────
    if data == "description":
        info = context.user_data.get("video_info")
        if not info:
            await query.message.reply_text("ℹ️ Ma'lumot topilmadi. Videoni qayta yuboring.")
            return
        text = format_description(info)
        if len(text) > 4096:
            text = text[:4090] + "\n..."
        await query.message.reply_text(text, parse_mode="HTML")

    # ── 🖼 Muqova (Thumbnail) ──────────────────────────────────────────────────
    elif data == "thumbnail":
        info = context.user_data.get("video_info")
        if not info:
            await query.message.reply_text("ℹ️ Ma'lumot topilmadi. Videoni qayta yuboring.")
            return

        thumb_url = get_thumbnail_url(info)
        if not thumb_url:
            await query.message.reply_text("❌ Bu video uchun muqova topilmadi.")
            return

        title = info.get("title") or "Video"
        platform = detect_platform(context.user_data.get("video_url", ""))

        try:
            await query.message.reply_photo(
                photo=thumb_url,
                caption=f"🖼 <b>{title[:200]}</b>\n\n📌 {platform}",
                parse_mode="HTML",
            )
        except Exception as e:
            logger.error(f"Thumbnail xato: {e}", exc_info=True)
            await query.message.reply_text("❌ Muqovani yuborib bo'lmadi.")

    # ── 📊 Sifat menyusi ───────────────────────────────────────────────────────
    elif data == "quality_menu":
        url = context.user_data.get("video_url")
        if not url:
            await query.message.reply_text("ℹ️ Havola topilmadi. Videoni qayta yuboring.")
            return
        await query.message.reply_text(
            "📊 <b>Qaysi sifatda yuklamoqchisiz?</b>\n\n"
            "• 📱 <b>360p</b> — kichik hajm, past sifat\n"
            "• 📺 <b>720p</b> — o'rtacha hajm, yaxshi sifat\n"
            "• 🖥 <b>1080p</b> — katta hajm, eng yuqori sifat",
            parse_mode="HTML",
            reply_markup=quality_keyboard()
        )

    # ── 📊 Tanlangan sifatda qayta yuklash ─────────────────────────────────────
    elif data in ("quality_360", "quality_720", "quality_1080"):
        quality = data.split("_")[1]
        url     = context.user_data.get("video_url")
        if not url:
            await query.message.reply_text("ℹ️ Havola topilmadi. Videoni qayta yuboring.")
            return

        info   = context.user_data.get("video_info", {})
        title  = info.get("title") or "Video"
        chat_id = query.message.chat_id

        labels = {"360": "📱 360p", "720": "📺 720p", "1080": "🖥 1080p"}
        label  = labels[quality]

        status_msg = await query.message.reply_text(
            f"⏳ <b>{label}</b> sifatida yuklanmoqda...", parse_mode="HTML"
        )

        user_dir = TEMP_DIR / f"{query.from_user.id}_q{quality}"
        user_dir.mkdir(exist_ok=True)
        clean_dir(user_dir)

        stop_ev     = asyncio.Event()
        typing_task = asyncio.create_task(keep_typing(context, chat_id, stop_ev))
        video_file  = None

        try:
            new_info   = await download_video(url, user_dir, quality=quality)
            video_file = find_video_file(user_dir)

            if not video_file or not video_file.exists():
                raise FileNotFoundError("Fayl yaratilmadi")

            size_mb = video_file.stat().st_size / (1024 * 1024)
            if size_mb > MAX_FILE_SIZE_MB:
                await status_msg.edit_text(
                    f"❌ {label} hajmi {size_mb:.1f} MB — juda katta.\nPastroq sifat tanlang."
                )
                return

            context.user_data["video_info"] = new_info
            await status_msg.edit_text(f"📤 {label} video yuborilmoqda... ({size_mb:.1f} MB)")
            ok = await send_video_safe(query.message, video_file, title, video_action_keyboard())

            if ok:
                await status_msg.delete()
            else:
                await status_msg.edit_text("❌ Video yuborishda muammo yuz berdi.")

        except asyncio.TimeoutError:
            await status_msg.edit_text("❌ Yuklash vaqti tugadi. Keyinroq urinib ko'ring.")
        except FileNotFoundError:
            await status_msg.edit_text("❌ Video faylini topib bo'lmadi.")
        except Exception as e:
            err = str(e).lower()
            logger.error(f"Sifat yuklash xato: {e}", exc_info=True)
            if "max_filesize" in err or "too large" in err:
                msg = f"❌ {label} juda katta. Pastroq sifat tanlang."
            elif any(k in err for k in ("timed out", "timeout", "network")):
                msg = "❌ Tarmoq xatosi. Keyinroq urinib ko'ring."
            else:
                msg = f"❌ Xato: {str(e)[:200]}"
            await status_msg.edit_text(msg)
        finally:
            stop_ev.set()
            typing_task.cancel()
            if video_file and video_file.exists():
                try:
                    video_file.unlink(missing_ok=True)
                except Exception:
                    pass

    # ── ◀️ Orqaga ──────────────────────────────────────────────────────────────
    elif data == "quality_back":
        try:
            await query.message.delete()
        except Exception:
            pass


# ===================== MAIN =====================

def main():
    try:
        import importlib.metadata
        ver = importlib.metadata.version("yt-dlp")
        print(f"🤖 Bot ishga tushdi | yt-dlp v{ver}")
        year = int(ver.split(".")[0])
        if year < 2024:
            print("⚠️  DIQQAT: yt-dlp eskirgan! Yangilang: pip install -U yt-dlp")
    except Exception:
        print("🤖 Bot ishladiz")

    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .connect_timeout(30)
        .read_timeout(SEND_TIMEOUT)
        .write_timeout(SEND_TIMEOUT)
        .pool_timeout(30)
        .build()
    )
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("restart", restart_command))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    app.add_handler(CallbackQueryHandler(callback_handler))
    app.run_polling(allowed_updates=["message", "callback_query"])


if __name__ == "__main__":
    main()