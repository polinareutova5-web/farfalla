import os
import queue
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from tkinter import Tk, StringVar, Label, messagebox
from tkinter.ttk import Progressbar

# ============================================================
# НАСТРОЙКИ ПОИСКА — МЕНЯЙТЕ ЗНАЧЕНИЯ В ЭТОМ БЛОКЕ
#
# Логика:
#   - из каждой группы должно совпасть хотя бы одно слово;
#   - значит, ниже программа ищет "2024" И ("отчет" ИЛИ
#     "отчёт" ИЛИ "report") в названии одного файла.
#   - расширения перечислены отдельно и тоже легко меняются.
# ============================================================

PRESET_KEYWORD_GROUPS = [
    ["отчет", "отчёт", "report"],  # Любой из вариантов названия отчёта
    ["2024"],                     # Год обязательно должен быть в имени
]

ALLOWED_EXTENSIONS = {
    ".xlsx",
    ".xls",
    ".csv",
    ".ods",
}

# ПАПКИ ПОИСКА И КОПИРОВАНИЯ — при необходимости измените здесь.
SOURCE_DIR = "C:\\"
TARGET_DIR = "E:\\"

# Технические настройки программы.
LOG_FILE = "log.txt"
COPY_WORKERS = 3
UI_POLL_MS = 100


def log(message):
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as file:
            file.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {message}\n")
    except OSError:
        pass


def is_same_or_inside(path, parent):
    try:
        return os.path.commonpath(
            [os.path.abspath(path), os.path.abspath(parent)]
        ).casefold() == os.path.abspath(parent).casefold()
    except (ValueError, OSError):
        return False


def matches_preset(filename):
    """Check extension and at least one keyword from every keyword group."""
    name, extension = os.path.splitext(filename)
    if extension.casefold() not in ALLOWED_EXTENSIONS:
        return False

    lowered_name = name.casefold()
    return all(
        any(keyword.casefold() in lowered_name for keyword in group)
        for group in PRESET_KEYWORD_GROUPS
    )


def find_matching_files(source_dir, destination_dir, events):
    matches = []
    scanned = 0
    walk_errors = []

    def on_walk_error(error):
        walk_errors.append(str(error))
        log(f"Не удалось прочитать папку {getattr(error, 'filename', '')}: {error}")

    for current_dir, dirs, filenames in os.walk(
        source_dir, topdown=True, onerror=on_walk_error, followlinks=False
    ):
        # Не ищем внутри папки назначения, если она расположена в источнике.
        dirs[:] = [
            folder for folder in dirs
            if not is_same_or_inside(os.path.join(current_dir, folder), destination_dir)
        ]

        for filename in filenames:
            scanned += 1
            if matches_preset(filename):
                matches.append(os.path.join(current_dir, filename))

            if scanned % 250 == 0:
                events.put(("scan", scanned, len(matches)))

    events.put(("scan", scanned, len(matches)))
    return matches, scanned, walk_errors


def copy_one_file(source_path, source_root, destination_root):
    """Preserve relative folders so same-named files do not overwrite each other."""
    relative_path = os.path.relpath(source_path, source_root)
    destination_path = os.path.join(destination_root, relative_path)
    os.makedirs(os.path.dirname(destination_path), exist_ok=True)
    shutil.copy2(source_path, destination_path)
    return destination_path


class FileCollectorApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Поиск отчётов за 2024 год")
        self.root.geometry("570x250")
        self.root.minsize(500, 220)
        self.root.attributes("-topmost", True)

        self.status = StringVar(value="Подготовка к поиску…")
        self.progress_text = StringVar(value="Ожидание")
        self.events = queue.Queue()
        self.running = True

        Label(
            root,
            text="Автоматический поиск и копирование",
            font=("Arial", 13, "bold")
        ).pack(anchor="w", padx=18, pady=(18, 8))

        Label(
            root,
            text="Ищу таблицы с названием «отчет», «отчёт» или «report» "
                 "и годом «2024».\nФорматы: .xlsx, .xls, .csv, .ods",
            justify="left",
            wraplength=530
        ).pack(anchor="w", padx=18, pady=(0, 8))

        Label(
            root,
            text=f"Откуда: {SOURCE_DIR}\nКуда: {TARGET_DIR}",
            justify="left"
        ).pack(anchor="w", padx=18, pady=(0, 8))

        self.progress = Progressbar(
            root, orient="horizontal", mode="determinate", maximum=100
        )
        self.progress.pack(fill="x", padx=18, pady=(8, 3))
        Label(root, textvariable=self.progress_text).pack(anchor="e", padx=18)
        Label(
            root, textvariable=self.status, wraplength=530, justify="left"
        ).pack(fill="x", padx=18, pady=8)

        root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(UI_POLL_MS, self.process_events)

        # Небольшая задержка нужна, чтобы окно успело появиться до начала поиска.
        self.root.after(300, self.start_automatically)

    def start_automatically(self):
        if not os.path.isdir(SOURCE_DIR):
            self.running = False
            self.status.set("Папка-источник не найдена.")
            messagebox.showerror(
                "Папка не найдена",
                f"Не удалось найти папку для поиска:\n{SOURCE_DIR}\n\n"
                "Измените SOURCE_DIR в блоке настроек кода."
            )
            return

        if not os.path.isdir(TARGET_DIR):
            self.running = False
            self.status.set("Флешка не найдена. Подключите её и запустите программу снова.")
            messagebox.showerror(
                "Флешка не найдена",
                f"Не удалось найти папку назначения:\n{TARGET_DIR}\n\n"
                "Подключите флешку или измените TARGET_DIR в блоке настроек кода."
            )
            return

        if os.path.abspath(SOURCE_DIR).casefold() == os.path.abspath(TARGET_DIR).casefold():
            self.running = False
            messagebox.showerror(
                "Неверные папки",
                "Папки поиска и назначения должны различаться."
            )
            return

        self.status.set("Поиск запущен. Найденные файлы будут копироваться автоматически…")
        threading.Thread(
            target=self.run_collection,
            args=(SOURCE_DIR, TARGET_DIR),
            daemon=True
        ).start()

    def run_collection(self, source_dir, destination_dir):
        try:
            matches, scanned, walk_errors = find_matching_files(
                source_dir, destination_dir, self.events
            )
            total = len(matches)
            self.events.put(("found", scanned, total, len(walk_errors)))

            if not matches:
                self.events.put(("done", 0, 0, 0, scanned, len(walk_errors)))
                return

            copied = 0
            failed = 0
            with ThreadPoolExecutor(max_workers=min(COPY_WORKERS, total)) as executor:
                futures = [
                    executor.submit(copy_one_file, path, source_dir, destination_dir)
                    for path in matches
                ]
                for future in as_completed(futures):
                    try:
                        destination_path = future.result()
                        copied += 1
                        self.events.put(
                            ("copy_progress", copied + failed, total, destination_path, None)
                        )
                    except Exception as error:
                        failed += 1
                        log(f"Ошибка копирования: {error}")
                        self.events.put(
                            ("copy_progress", copied + failed, total, None, str(error))
                        )

            log(
                f"Автопоиск: проверено {scanned}, найдено {total}, "
                f"скопировано {copied}, ошибок копирования {failed}"
            )
            self.events.put(("done", copied, failed, total, scanned, len(walk_errors)))
        except Exception as error:
            log(f"Критическая ошибка: {error}")
            self.events.put(("fatal", str(error)))

    def process_events(self):
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]

                if kind == "scan":
                    _, scanned, found = event
                    self.status.set(
                        f"Поиск… Проверено файлов: {scanned}. Подходящих найдено: {found}."
                    )
                elif kind == "found":
                    _, scanned, total, errors = event
                    self.progress["value"] = 0
                    self.progress_text.set("0%")
                    if total:
                        self.status.set(
                            f"Найдено {total} файлов. Начинаю копирование… "
                            f"Ошибок чтения папок: {errors}."
                        )
                    else:
                        self.status.set(
                            f"Совпадений нет. Проверено файлов: {scanned}. "
                            f"Ошибок чтения папок: {errors}."
                        )
                elif kind == "copy_progress":
                    _, completed, total, destination_path, error = event
                    percent = min(100, int(completed * 100 / total)) if total else 100
                    self.progress["value"] = percent
                    self.progress_text.set(f"{percent}% ({completed} из {total})")
                    if error:
                        self.status.set(f"Не удалось скопировать один файл: {error}")
                    elif destination_path:
                        self.status.set(f"Копирую: {os.path.basename(destination_path)}")
                elif kind == "done":
                    _, copied, failed, total, scanned, walk_errors = event
                    self.progress["value"] = 100 if total else 0
                    self.progress_text.set("100%" if total else "0%")
                    self.status.set(
                        f"Готово. Проверено: {scanned}. Найдено: {total}. "
                        f"Скопировано: {copied}. Ошибок копирования: {failed}. "
                        f"Ошибок чтения папок: {walk_errors}."
                    )
                    self.running = False
                    messagebox.showinfo(
                        "Поиск завершён",
                        f"Найдено файлов: {total}\nСкопировано: {copied}\n"
                        f"Ошибок копирования: {failed}\n"
                        f"Ошибок чтения папок: {walk_errors}"
                    )
                elif kind == "fatal":
                    self.running = False
                    self.status.set("Произошла ошибка. Подробности записаны в log.txt.")
                    messagebox.showerror("Ошибка", event[1])
        except queue.Empty:
            pass

        self.root.after(UI_POLL_MS, self.process_events)

    def close(self):
        if self.running and not messagebox.askyesno(
            "Операция выполняется",
            "Поиск или копирование ещё не завершены. Закрыть окно?"
        ):
            return
        self.root.destroy()


if __name__ == "__main__":
    app_root = Tk()
    app = FileCollectorApp(app_root)
    app_root.mainloop()
