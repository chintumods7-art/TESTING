#!/usr/bin/env python3
"""
File-to-Link Telegram Bot
- Polling mode; no webhook or database required.
- Uploads permitted media/documents to Catbox and returns a public link.
- Set BOT_TOKEN in your hosting provider's environment variables.
"""

import json
import mimetypes
import os
import time
import urllib.error
import urllib.parse
import urllib.request

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
TG_API = f"https://api.telegram.org/bot{BOT_TOKEN}"
TG_FILE_API = f"https://api.telegram.org/file/bot{BOT_TOKEN}"
CATBOX_API = "https://catbox.moe/user/api.php"

# Telegram's standard Bot API currently limits bot downloads to 20 MB.
MAX_FILE_SIZE = 19 * 1024 * 1024

# Keep the demo focused on ordinary media and documents.
ALLOWED_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp",
    ".mp4", ".mov", ".webm", ".mp3", ".m4a",
    ".ogg", ".wav", ".pdf", ".txt", ".csv"
}


def http_request(url, data=None, headers=None, timeout=90):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()


def telegram(method, payload=None):
    body = json.dumps(payload or {}).encode("utf-8")
    raw = http_request(
        f"{TG_API}/{method}",
        data=body,
        headers={"Content-Type": "application/json"}
    )
    result = json.loads(raw.decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram API error"))
    return result["result"]


def send_message(chat_id, text, reply_to=None):
    payload = {"chat_id": chat_id, "text": text}
    if reply_to:
        payload["reply_to_message_id"] = reply_to
    telegram("sendMessage", payload)


def get_file_details(message):
    """Return Telegram file_id, original filename, and size."""
    for key in ("document", "video", "audio", "animation", "voice"):
        item = message.get(key)
        if item:
            name = item.get("file_name") or f"{key}_{item.get('file_unique_id', 'upload')}"
            return item.get("file_id"), name, item.get("file_size", 0)

    photos = message.get("photo")
    if photos:
        item = photos[-1]  # highest-resolution Telegram photo
        return item["file_id"], f"telegram_photo_{item['file_unique_id']}.jpg", item.get("file_size", 0)

    return None, None, 0


def make_multipart(fields, file_field, filename, content, content_type):
    boundary = "----TGFileLinkBotBoundary7MA4YWxkTrZu0gW"
    chunks = []

    for key, value in fields.items():
        chunks.append(f"--{boundary}\r\n".encode())
        chunks.append(
            f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode()
        )
        chunks.append(str(value).encode())
        chunks.append(b"\r\n")

    chunks.append(f"--{boundary}\r\n".encode())
    safe_name = filename.replace('"', "_").replace("\r", "_").replace("\n", "_")
    chunks.append(
        f'Content-Disposition: form-data; name="{file_field}"; filename="{safe_name}"\r\n'.encode()
    )
    chunks.append(f"Content-Type: {content_type}\r\n\r\n".encode())
    chunks.append(content)
    chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())

    body = b"".join(chunks)
    return body, f"multipart/form-data; boundary={boundary}"


def upload_to_catbox(filename, content):
    ext = os.path.splitext(filename.lower())[1]
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(
            "This demo only accepts common images, videos, audio, PDF, TXT and CSV files."
        )

    mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    body, content_type = make_multipart(
        {"reqtype": "fileupload"},
        "fileToUpload",
        filename,
        content,
        mime
    )
    raw = http_request(
        CATBOX_API,
        data=body,
        headers={"Content-Type": content_type, "User-Agent": "FileToLinkTelegramBot/1.0"},
        timeout=180
    )
    link = raw.decode("utf-8", errors="replace").strip()
    if not link.startswith("https://files.catbox.moe/"):
        raise RuntimeError(f"Upload service rejected the file: {link[:250]}")
    return link


def process_file(chat_id, message):
    file_id, filename, declared_size = get_file_details(message)
    if not file_id:
        send_message(chat_id, "Please send a photo, video, audio file, or supported document.")
        return

    if declared_size and declared_size > MAX_FILE_SIZE:
        send_message(chat_id, "File is too large. This demo supports files up to 19 MB.")
        return

    ext = os.path.splitext(filename.lower())[1]
    if ext not in ALLOWED_EXTENSIONS:
        send_message(chat_id, "Unsupported file type. Try an image, video, audio, PDF, TXT or CSV.")
        return

    send_message(chat_id, "⏳ Downloading your file...")

    details = telegram("getFile", {"file_id": file_id})
    file_path = details.get("file_path")
    if not file_path:
        raise RuntimeError("Telegram did not return a file path.")

    file_url = f"{TG_FILE_API}/{file_path}"
    content = http_request(file_url, timeout=120)

    if len(content) > MAX_FILE_SIZE:
        send_message(chat_id, "File is too large. This demo supports files up to 19 MB.")
        return

    send_message(chat_id, "☁️ Uploading file and generating your link...")
    link = upload_to_catbox(filename, content)

    safe_name = filename.replace("<", "").replace(">", "")
    size_mb = len(content) / (1024 * 1024)
    send_message(
        chat_id,
        f"✅ Upload complete!\n\n"
        f"📄 File: {safe_name}\n"
        f"📦 Size: {size_mb:.2f} MB\n\n"
        f"🔗 Download link:\n{link}\n\n"
        f"⚠️ Anyone with this link may be able to access the file."
    )


def handle_update(update):
    message = update.get("message") or update.get("edited_message")
    if not message:
        return

    chat_id = message["chat"]["id"]
    text = (message.get("text") or "").strip()

    if text.startswith("/start"):
        send_message(
            chat_id,
            "👋 Welcome to File-to-Link Bot!\n\n"
            "Send a supported file and I'll upload it and return a shareable link.\n\n"
            "Commands:\n/start - Start bot\n/help - Help\n/about - About\n\n"
            "Supported: JPG, PNG, GIF, WEBP, MP4, MOV, WEBM, MP3, M4A, OGG, WAV, PDF, TXT, CSV\n"
            "Maximum size: 19 MB"
        )
    elif text.startswith("/help"):
        send_message(
            chat_id,
            "📌 How to use:\n"
            "1. Send a supported file.\n"
            "2. Wait while it uploads.\n"
            "3. Copy the generated link.\n\n"
            "Do not upload private, sensitive, copyrighted, or confidential files."
        )
    elif text.startswith("/about"):
        send_message(chat_id, "File-to-Link Bot | Python + Telegram Bot API + Catbox")
    elif text.startswith("/"):
        send_message(chat_id, "Unknown command. Use /help.")
    else:
        process_file(chat_id, message)


def main():
    if not BOT_TOKEN:
        raise SystemExit(
            "BOT_TOKEN is missing. Add your Telegram bot token as an environment variable."
        )

    print("File-to-Link Bot is running in polling mode.")
    offset = None

    while True:
        try:
            payload = {"timeout": 50, "allowed_updates": ["message"]}
            if offset is not None:
                payload["offset"] = offset

            updates = telegram("getUpdates", payload)
            for update in updates:
                offset = update["update_id"] + 1
                try:
                    handle_update(update)
                except Exception as exc:
                    chat = (update.get("message") or {}).get("chat", {})
                    if chat.get("id"):
                        try:
                            send_message(chat["id"], f"❌ Could not process file: {str(exc)[:250]}")
                        except Exception:
                            pass
                    print(f"Update error: {exc}")

        except KeyboardInterrupt:
            print("Bot stopped.")
            break
        except (urllib.error.URLError, TimeoutError, OSError, RuntimeError) as exc:
            print(f"Polling/network error: {exc}")
            time.sleep(5)


if __name__ == "__main__":
    main()
