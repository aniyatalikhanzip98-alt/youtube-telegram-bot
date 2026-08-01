"""Личный Telegram-бот для загрузки YouTube-видео, MP3 и плейлистов."""

import asyncio
import html
import logging
import os
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message
from dotenv import load_dotenv
from yt_dlp import YoutubeDL

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN")
if not TOKEN:
    raise RuntimeError("Не найден BOT_TOKEN. Добавьте его в файл .env.")

router = Router()
# Данные живут только до перезапуска бота.
requests: dict[str, dict[str, Any]] = {}
active_playlist_users: set[int] = set()
cancelled_playlist_users: set[int] = set()
TELEGRAM_LIMIT_BYTES = 50 * 1024 * 1024
VIDEO_BITRATES_KBPS = {"360": 650, "480": 1100, "720": 2500, "1080": 4500}


def is_youtube_url(text: str) -> bool:
    host = urlparse(text).netloc.lower().removeprefix("www.")
    return host == "youtu.be" or host.endswith(".youtube.com") or host == "youtube.com"


def extract_youtube_url(message: Message) -> str:
    """Извлекает обычную ссылку или URL, скрытый за кликабельным текстом."""
    text = message.text or ""
    if is_youtube_url(text):
        return text
    for entity in message.entities or []:
        if entity.type == "text_link" and entity.url and is_youtube_url(entity.url):
            return entity.url
        if entity.type == "url":
            url = entity.extract_from(text)
            if is_youtube_url(url):
                return url
    return ""


def is_playlist_url(url: str) -> bool:
    """YouTube Mix (list=RD...) не считаем плейлистом, чтобы не скачивать бесконечное радио."""
    query = parse_qs(urlparse(url).query)
    playlist_id = query.get("list", [""])[0]
    return bool(playlist_id) and not playlist_id.startswith("RD")


def is_mix_url(url: str) -> bool:
    query = parse_qs(urlparse(url).query)
    # Обычные ссылки иногда содержат list=RD из рекомендаций. Mix определяем
    # только по явному признаку запуска радио, который есть в ссылке «Джем».
    return query.get("start_radio", [""])[0] == "1"


def ydl_options(**extra: Any) -> dict[str, Any]:
    options: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "socket_timeout": 30,
        "retries": 2,
        "extractor_retries": 2,
    }
    options.update(extra)
    return options


def get_video_info(url: str) -> dict[str, Any]:
    # На этом этапе нужны только название и длительность. Не даём yt-dlp
    # выбирать формат заранее: у некоторых роликов это вызывает ошибку ещё
    # до того, как пользователь успеет выбрать качество в боте.
    with YoutubeDL(ydl_options(skip_download=True, noplaylist=True, ignore_no_formats_error=True)) as ydl:
        return ydl.extract_info(url, download=False, process=False)


def get_playlist_info(url: str, limit: int | None = None) -> dict[str, Any]:
    options = ydl_options(skip_download=True, extract_flat="in_playlist", noplaylist=False, ignoreerrors=True)
    if limit:
        options["playlistend"] = limit
    with YoutubeDL(options) as ydl:
        return ydl.extract_info(url, download=False)


def download_media(url: str, kind: str, quality: str, folder: str) -> Path:
    output = str(Path(folder) / "%(title).120B [%(id)s].%(ext)s")
    options = ydl_options(
        outtmpl=output,
        noplaylist=True,
        restrictfilenames=True,
    )
    if kind == "audio":
        options.update({
            "format": "bestaudio/best",
            "postprocessors": [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": quality}],
        })
    else:
        options.update({
            # Никогда не выбираем разрешение выше Full HD.
            # Не ограничиваем исходные потоки MP4/M4A: YouTube нередко отдаёт
            # WebM, а FFmpeg сам объединит доступные видео и аудио в MP4.
            "format": f"bestvideo[height<={quality}]+bestaudio/best[height<={quality}]/best",
            "merge_output_format": "mp4",
        })

    with YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True)
        requested = info.get("requested_downloads", [])
        if requested and requested[0].get("filepath"):
            source = Path(requested[0]["filepath"])
            return source.with_suffix(".mp3" if kind == "audio" else ".mp4")
        return Path(ydl.prepare_filename(info)).with_suffix(".mp3" if kind == "audio" else ".mp4")


def format_duration(seconds: int | float | None) -> str:
    if not seconds:
        return "длительность неизвестна"
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes // 60}:{minutes % 60:02d}:{seconds:02d}" if minutes >= 60 else f"{minutes}:{seconds:02d}"


def estimate_size_mb(duration: int | float | None, bitrate_kbps: int) -> int | None:
    if not duration:
        return None
    return max(1, round(float(duration) * bitrate_kbps / 8 / 1024))


def video_button(key: str, quality: str, duration: int | float | None) -> InlineKeyboardButton:
    estimated = estimate_size_mb(duration, VIDEO_BITRATES_KBPS[quality])
    label = f"🎬 {quality}p"
    if estimated is not None:
        label += f" · ≈{estimated} МБ"
    if estimated is not None and estimated >= 50:
        label += " ⚠️"
        return InlineKeyboardButton(text=label, callback_data=f"{key}:too_large:{quality}")
    return InlineKeyboardButton(text=label, callback_data=f"{key}:video:{quality}")


def video_keyboard(key: str, duration: int | float | None) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [video_button(key, "360", duration), video_button(key, "480", duration)],
        [video_button(key, "720", duration), video_button(key, "1080", duration)],
        [InlineKeyboardButton(text="🎵 MP3 128 kbps", callback_data=f"{key}:audio:128"), InlineKeyboardButton(text="🎵 MP3 192 kbps", callback_data=f"{key}:audio:192")],
        [InlineKeyboardButton(text="🎵 MP3 320 kbps", callback_data=f"{key}:audio:320")],
    ])


def playlist_keyboard(key: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎵 Скачать все MP3 · 128 kbps", callback_data=f"{key}:playlist:128")],
        [InlineKeyboardButton(text="🎵 Скачать все MP3 · 192 kbps", callback_data=f"{key}:playlist:192")],
        [InlineKeyboardButton(text="🎵 Скачать все MP3 · 320 kbps", callback_data=f"{key}:playlist:320")],
    ])


def mix_keyboard(key: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎵 Только первая песня", callback_data=f"{key}:mixcount:1")],
        [InlineKeyboardButton(text="🎵 Первые 3 песни", callback_data=f"{key}:mixcount:3"), InlineKeyboardButton(text="🎵 Первые 5 песен", callback_data=f"{key}:mixcount:5")],
        [InlineKeyboardButton(text="🎵 Первые 10 песен", callback_data=f"{key}:mixcount:10")],
    ])


HELP_TEXT = (
    "<b>YouTube Downloader</b>\n\n"
    "Отправьте ссылку YouTube или кликабельный текст со ссылкой.\n\n"
    "• Для одного ролика выберите видео 360p, 480p, 720p или максимум 1080p (Full HD), либо MP3.\n"
    "• На кнопках видео указана примерная величина файла. ⚠️ означает, что файл, вероятно, больше лимита Telegram 50 МБ — выберите качество ниже.\n"
    "• Для обычного плейлиста бот предложит скачать MP3 всех доступных песен по очереди.\n\n"
    "• Для YouTube Mix/«Джем» выберите 1, 3, 5 или 10 первых песен, затем качество MP3.\n\n"
    "• Команда /stop останавливает текущую загрузку плейлиста или Mix.\n\n"
    "Используйте только контент, который вам разрешено скачивать."
)


@router.message(CommandStart())
@router.message(Command("help"))
async def help_command(message: Message) -> None:
    await message.answer(HELP_TEXT)


@router.message(Command("stop"))
async def stop_command(message: Message) -> None:
    user_id = message.from_user.id if message.from_user else None
    if user_id is not None and user_id in active_playlist_users:
        cancelled_playlist_users.add(user_id)
        await message.answer("Останавливаю загрузку: текущая песня завершится, остальные не будут скачиваться.")
    else:
        await message.answer("Сейчас нет активной загрузки плейлиста или Mix.")


@router.message(F.text)
async def receive_link(message: Message) -> None:
    url = extract_youtube_url(message)
    if not url:
        await message.answer("Пришлите ссылку или кликабельный текст со ссылкой YouTube (youtube.com или youtu.be).")
        return
    status = await message.answer("Проверяю ссылку…")
    key = uuid.uuid4().hex[:12]
    try:
        if is_mix_url(url):
            requests[key] = {"type": "mix", "url": url}
            await status.edit_text(
                "Это YouTube Mix/«Джем». Он автоматически меняется, поэтому выберите, сколько первых песен скачать:",
                reply_markup=mix_keyboard(key),
            )
            return
        if is_playlist_url(url):
            info = await asyncio.to_thread(get_playlist_info, url)
            entries = []
            for entry in info.get("entries") or []:
                if not entry:
                    continue
                entry_url = entry.get("url")
                if entry_url and not entry_url.startswith("http"):
                    entry_url = f"https://www.youtube.com/watch?v={entry_url}"
                if entry_url:
                    entries.append(entry_url)
            if not entries:
                raise ValueError("в плейлисте не найдено доступных видео")
            requests[key] = {"type": "playlist", "entries": entries}
            title = html.escape(info.get("title", "Плейлист"))
            await status.edit_text(f"<b>{title}</b>\nПесен: {len(entries)}\n\nВыберите качество MP3:", reply_markup=playlist_keyboard(key))
            return

        info = await asyncio.to_thread(get_video_info, url)
        duration = info.get("duration")
        requests[key] = {"type": "video", "url": url, "duration": duration}
        title = html.escape(info.get("title", "Без названия"))
        await status.edit_text(
            f"<b>{title}</b>\nДлительность: {format_duration(duration)}\n\nВыберите формат:",
            reply_markup=video_keyboard(key, duration),
        )
    except Exception as exc:
        logging.exception("Не удалось прочитать YouTube-ссылку")
        await status.edit_text(f"Не удалось открыть ссылку: {str(exc)[:250]}")


async def send_playlist(callback: CallbackQuery, entries: list[str], quality: str) -> None:
    workdir = tempfile.mkdtemp(prefix="youtube_playlist_")
    sent, failed = 0, 0
    user_id = callback.from_user.id
    active_playlist_users.add(user_id)
    cancelled_playlist_users.discard(user_id)
    try:
        for index, url in enumerate(entries, start=1):
            if user_id in cancelled_playlist_users:
                break
            await callback.message.edit_text(f"Скачиваю песню {index}/{len(entries)}…")
            try:
                path = await asyncio.to_thread(download_media, url, "audio", quality, workdir)
                await callback.message.answer_audio(FSInputFile(path), caption=f"🎵 {index}/{len(entries)} · MP3 {quality} kbps")
                path.unlink(missing_ok=True)
                sent += 1
            except Exception:
                logging.exception("Не удалось скачать песню %s", index)
                failed += 1
            await asyncio.sleep(0.2)
        result = f"Остановлено. Отправлено песен: {sent}." if user_id in cancelled_playlist_users else f"Готово. Отправлено песен: {sent}."
        if failed:
            result += f" Не удалось скачать: {failed}."
        await callback.message.edit_text(result)
    finally:
        active_playlist_users.discard(user_id)
        cancelled_playlist_users.discard(user_id)
        shutil.rmtree(workdir, ignore_errors=True)


@router.callback_query()
async def download_choice(callback: CallbackQuery) -> None:
    if not callback.data or not callback.message:
        return
    try:
        key, kind, quality = callback.data.split(":")
        request = requests[key]
    except (ValueError, KeyError):
        await callback.answer("Сессия устарела — пришлите ссылку ещё раз.", show_alert=True)
        return
    if kind == "too_large":
        await callback.answer("Этот вариант, вероятно, больше 50 МБ. Выберите разрешение ниже.", show_alert=True)
        return
    await callback.answer()
    if kind == "mixcount":
        count = int(quality)
        try:
            await callback.message.edit_text(f"Собираю первые {count} песен из Mix…")
            info = await asyncio.to_thread(get_playlist_info, request["url"], count)
            entries = []
            for entry in info.get("entries") or []:
                if not entry:
                    continue
                entry_url = entry.get("url")
                if entry_url and not entry_url.startswith("http"):
                    entry_url = f"https://www.youtube.com/watch?v={entry_url}"
                if entry_url:
                    entries.append(entry_url)
            if not entries:
                raise ValueError("в Mix не найдено доступных песен")
            requests[key] = {"type": "playlist", "entries": entries}
            await callback.message.edit_text(f"Найдено песен: {len(entries)}. Выберите качество MP3:", reply_markup=playlist_keyboard(key))
        except Exception as exc:
            logging.exception("Не удалось прочитать YouTube Mix")
            await callback.message.edit_text(f"Не удалось открыть Mix: {str(exc)[:250]}")
        return
    if kind == "playlist":
        await send_playlist(callback, request["entries"], quality)
        requests.pop(key, None)
        return

    workdir = tempfile.mkdtemp(prefix="youtube_video_")
    try:
        await callback.message.edit_text("Скачиваю и подготавливаю файл…")
        path = await asyncio.to_thread(download_media, request["url"], kind, quality, workdir)
        if not path.exists():
            raise FileNotFoundError("итоговый файл не создан")
        if kind == "video" and path.stat().st_size >= TELEGRAM_LIMIT_BYTES:
            await callback.message.edit_text(
                "Этот файл оказался больше 50 МБ. Выберите качество ниже.",
                reply_markup=video_keyboard(key, request.get("duration")),
            )
            return
        caption = f"🎵 MP3 {quality} kbps" if kind == "audio" else f"🎬 Видео {quality}p"
        if kind == "audio":
            await callback.message.answer_audio(FSInputFile(path), caption=caption)
        else:
            await callback.message.answer_video(FSInputFile(path), caption=caption, supports_streaming=True)
        requests.pop(key, None)
        await callback.message.delete()
    except Exception as exc:
        logging.exception("Ошибка загрузки")
        await callback.message.edit_text(f"Не удалось скачать или отправить файл: {str(exc)[:300]}")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    bot = Bot(TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
    dispatcher = Dispatcher()
    dispatcher.include_router(router)
    await dispatcher.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
