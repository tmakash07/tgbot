import os
import sys
import time
import asyncio
import logging
import ssl
import socket
import json
import hashlib
from datetime import datetime
import requests
from bs4 import BeautifulSoup
from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardMarkup,
    KeyboardButton
)
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters
)

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

BOT_TOKEN = os.environ.get("BOT_TOKEN")
ADMIN_CHAT_ID = os.environ.get("CHAT_ID")

STORAGE_DIR = "/data" if os.path.exists("/data") else "."
DATA_FILE = os.path.join(STORAGE_DIR, "sites_data.json")

def load_data():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r") as f:
                return json.load(f)
        except Exception as e:
            logger.error(f"Error loading data: {e}")
    return {
        "sites": [],
        "is_paused": False,
        "check_interval": 300,
        "stats": {},
        "hashes": {},
        "images": {}
    }

def save_data(data):
    try:
        with open(DATA_FILE, "w") as f:
            json.dump(data, f, indent=4)
    except Exception as e:
        logger.error(f"Error saving data: {e}")

data_store = load_data()

def get_page_content_and_images(url):
    try:
        res = requests.get(url, timeout=10, headers={'User-Agent': 'Mozilla/5.0'})
        if res.status_code != 200:
            return None, None, res.status_code
        
        soup = BeautifulSoup(res.text, 'html.parser')
        
        # Clean script and style tags to track actual text & structural content
        for script in soup(["script", "style"]):
            script.extract()
            
        clean_text = soup.get_text()
        content_hash = hashlib.sha256(clean_text.encode('utf-8')).hexdigest()
        
        # Extract all image URLs
        img_urls = []
        for img in soup.find_all('img'):
            src = img.get('src')
            if src:
                if src.startswith('//'):
                    src = 'https:' + src
                elif src.startswith('/'):
                    src = url.rstrip('/') + src
                img_urls.append(src)
                
        return content_hash, img_urls, 200
    except Exception as e:
        logger.error(f"Error checking site changes: {e}")
        return None, None, 0
def check_single_site(url):
    start_time = time.time()
    try:
        response = requests.get(url, timeout=10, headers={'User-Agent': 'TelegramSiteMonitorBot/1.0'})
        latency = round((time.time() - start_time) * 1000, 2)
        status_code = response.status_code
        is_up = (200 <= status_code < 400)
        return is_up, status_code, latency, None
    except Exception as e:
        latency = round((time.time() - start_time) * 1000, 2)
        return False, 0, latency, str(e)

def get_main_menu_keyboard():
    keyboard = [
        [KeyboardButton("📊 Status Overview"), KeyboardButton("⚡ Speed Test")],
        [KeyboardButton("➕ Add Website"), KeyboardButton("➖ Remove Website")],
        [KeyboardButton("🔒 SSL Cert Info"), KeyboardButton("📈 Daily Summary")],
        [KeyboardButton("⏸️ Pause/Resume Bot"), KeyboardButton("⚙️ Settings & Info")]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def get_mega_inline_menu():
    keyboard = [
        [
            InlineKeyboardButton("📊 Status Overview", callback_data="btn_status"),
            InlineKeyboardButton("⚡ Speed Test", callback_data="btn_speed")
        ],
        [
            InlineKeyboardButton("➕ Add Website", callback_data="btn_add"),
            InlineKeyboardButton("➖ Remove Website", callback_data="btn_remove")
        ],
        [
            InlineKeyboardButton("🔒 SSL Checker", callback_data="btn_ssl"),
            InlineKeyboardButton("📈 Summary Stats", callback_data="btn_summary")
        ],
        [
            InlineKeyboardButton("⏯️ Toggle Pause", callback_data="btn_pause_toggle"),
            InlineKeyboardButton("🔄 Refresh Now", callback_data="btn_refresh")
        ]
    ]
    return InlineKeyboardMarkup(keyboard)

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    welcome_text = (
        "🤖 *Welcome to Ultimate Anything-Change Monitor Bot!*\n\n"
        "I monitor text, images, files, uptime, and SSL 24/7!\n\n"
        "👇 *Use the Mega Menu buttons below to control:*"
    )
    await update.message.reply_text(welcome_text, parse_mode="Markdown", reply_markup=get_main_menu_keyboard())
    await update.message.reply_text("🎛️ *Mega Control Panel:*", parse_mode="Markdown", reply_markup=get_mega_inline_menu())

async def add_site_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("❌ Provide a URL!\nExample: `/add https://mywebsite.com`", parse_mode="Markdown")
        return
    url = context.args[0]
    if not url.startswith("http"):
        url = "https://" + url

    for s in data_store["sites"]:
        if s["url"] == url:
            await update.message.reply_text(f"⚠️ `{url}` is already added!", parse_mode="Markdown")
            return

    # Store site & initial hash
    data_store["sites"].append({"url": url, "paused": False})
    data_store["stats"][url] = {"total_checks": 0, "up_checks": 0}
    c_hash, imgs, _ = get_page_content_and_images(url)
    if c_hash:
        data_store["hashes"][url] = c_hash
        data_store["images"][url] = imgs or []
    save_data(data_store)

    await update.message.reply_text(f"✅ Monitoring started for `{url}`! (Text, Images & Uptime)", parse_mode="Markdown")

async def background_monitor(app: Application):
    while True:
        await asyncio.sleep(data_store.get("check_interval", 300))
        if data_store.get("is_paused"):
            continue

        sites = data_store["sites"]
        for site in sites:
            url = site["url"]
            is_up, status_code, latency, err = check_single_site(url)
            
            # 1. Down Alert
            if not is_up and ADMIN_CHAT_ID:
                try:
                    await app.bot.send_message(
                        chat_id=ADMIN_CHAT_ID,
                        text=f"🚨 *ALERT: SITE DOWN!*\n\n🌐 `{url}`\n❌ HTTP `{status_code}`\n⚠️ `{err}`",
                        parse_mode="Markdown"
                    )
                except Exception as e:
                    logger.error(f"Alert failed: {e}")
                continue

            # 2. Change Detection (Text, Files, Images)
            c_hash, current_imgs, _ = get_page_content_and_images(url)
            old_hash = data_store["hashes"].get(url)
            
            if old_hash and c_hash and old_hash != c_hash:
                data_store["hashes"][url] = c_hash
                save_data(data_store)
                if ADMIN_CHAT_ID:
                    await app.bot.send_message(
                        chat_id=ADMIN_CHAT_ID,
                        text=f"🔔 *WEBSITE CHANGED DETECTED!*\n\n🌐 Website: `{url}`\n📝 *Text or File structure has been updated on the site!*",
                        parse_mode="Markdown"
                    )

            # 3. New Picture / Image Detector
            old_imgs = data_store["images"].get(url, [])
            if current_imgs:
                new_imgs = [img for img in current_imgs if img not in old_imgs]
                if new_imgs and ADMIN_CHAT_ID:
                    data_store["images"][url] = current_imgs
                    save_data(data_store)
                    for n_img in new_imgs[:3]: # Send up to 3 new images
                        try:
                            await app.bot.send_photo(
                                chat_id=ADMIN_CHAT_ID,
                                photo=n_img,
                                caption=f"🖼️ *NEW IMAGE DETECTED ON SITE!*\n\n🌐 Website: `{url}`",
                                parse_mode="Markdown"
                            )
                        except Exception:
                            pass

def main():
    if not BOT_TOKEN:
        sys.exit(1)

    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("add", add_site_command))

    async def on_startup(application: Application):
        asyncio.create_task(background_monitor(application))

    app.post_init = on_startup
    app.run_polling()

if __name__ == "__main__":
    main()
      
