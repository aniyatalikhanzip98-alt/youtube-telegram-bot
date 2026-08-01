# YouTube Downloader Telegram Bot

Личный Telegram-бот для скачивания разрешённого контента с YouTube.

Возможности:

- видео в 360p, 480p, 720p или 1080p;
- MP3 в 128, 192 или 320 kbps;
- MP3 всех треков обычного плейлиста;
- первые 1, 3, 5 или 10 песен из YouTube Mix/«Джем»;
- `/stop` для остановки загрузки плейлиста;
- примерный размер видео перед скачиванием и предупреждение о лимите Telegram в 50 МБ.

## Установка

1. Установите [Python 3.11+](https://www.python.org/downloads/) и [FFmpeg](https://ffmpeg.org/download.html). Убедитесь, что команды `python --version` и `ffmpeg -version` работают в терминале.
2. Создайте окружение и установите зависимости:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   ```

3. Скопируйте `.env.example` в `.env` и укажите токен от `@BotFather`:

   ```powershell
   Copy-Item .env.example .env
   notepad .env
   ```

4. Запустите бота:

   ```powershell
   python main.py
   ```

Отправьте боту ссылку `youtube.com` или `youtu.be`, затем выберите формат кнопкой.

> Соблюдайте правила YouTube и авторские права. Используйте бот только для контента, который вам разрешено скачивать.
