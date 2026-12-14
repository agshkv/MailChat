"""Entry point for the Windows desktop launcher. No external Python packages."""
import os
from pathlib import Path
import socket
import sys
import threading

ROOT = Path(__file__).resolve().parent


def open_browser(url):
    try:
        os.startfile(url)
    except OSError:
        print("Не удалось открыть браузер. Откройте адрес вручную:", url)


def main():
    # The batch file uses isolated Python, so add only our server modules.
    sys.path.append(str(ROOT))
    try:
        import sqlite3
        import local_test as web
    except ImportError as error:
        print("Отсутствует модуль:", error.name)
        print("Распакуйте архив полностью и проверьте установку Python с SSL и SQLite.")
        return 1
    except (OSError, ValueError):
        print("Не удалось прочитать VERSION. Распакуйте свежую копию MailChat.")
        return 1

    print(f"MailChat {web.VERSION}")
    for path in ["docs/index.html", "docs/app.js", "docs/language.js", "docs/chat.js",
                 "server/offline-worker.js", "server/setup.html"]:
        if not (ROOT.parent / path).is_file():
            print("Отсутствует файл:", path, "Распакуйте весь архив заново.")
            return 1

    class Desktop(web.Bridge):
        allow_reuse_address = False

        def server_bind(self):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()

    try:
        server = Desktop((web.HOST, web.PORT), web.Handler)
    except OSError:
        print(f"Порт {web.PORT} занят или недоступен. Закройте предыдущий экземпляр MailChat.")
        return 1
    with server:
        try:
            directory = Path.home() / ".mailchat"
            directory.mkdir(exist_ok=True)
            server.chat = web.Chat(directory / f"history-{web.PORT}.sqlite")
        except (OSError, sqlite3.Error):
            print("Не удалось открыть историю в %USERPROFILE%\\.mailchat.")
            print("Проверьте права записи и свободное место. Не удаляйте файлы истории.")
            return 1
        print("MailChat готов:", web.ORIGIN + "/")
        print("Оставьте окно открытым. Для остановки нажмите Ctrl+C.")
        threading.Thread(target=open_browser, args=(web.ORIGIN + "/",), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
