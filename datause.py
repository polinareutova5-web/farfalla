import os
import queue
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from tkinter import Tk, StringVar, Label, Entry, Button, filedialog, messagebox
from tkinter.ttk import Progressbar, Frame

LOG_FILE = "log.txt"
DEFAULT_SOURCE_DIR = "C:\\"
DEFAULT_TARGET_DIR = "E:\\"

# A small number of workers is usually best for copying to a USB drive:
# it allows independent copies to overlap without overwhelming the drive.
COPY_WORKERS = 3
UI_POLL_MS = 100


def log(message):
    with open(LOG_FILE, "a", encoding="utf-8") as file:
        file.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {message}\n")


def is_same_or_inside(path, parent):
    """Return True when path is parent or is located inside parent."""
    try:
        return os.path.commonpath(
            [os.path.abspath(path), os.path.abspath(parent)]
        ).casefold() == os.path.abspath(parent).casefold()
    except (ValueError, OSError):
        return False


def find_matching_files(source_dir, keywords, destination_dir, events):
    """Find files whose names contain at least one keyword."""
    matches = []
    scanned = 0
    walk_errors = []

    def on_walk_error(error):
        walk_errors.append(str(error))
        log(f"Не удалось прочитать папку {getattr(error, 'filename', '')}: {error}")

    for current_dir, dirs, filenames in os.walk(
        source_dir, topdown=True, onerror=on_walk_error, followlinks=False
    ):
        # Do not scan the destination if it happens to be inside the source.
        dirs[:] = [
            folder for folder in dirs
            if not is_same_or_inside(os.path.join(current_dir, folder), destination_dir)
        ]

        for filename in filenames:
            scanned += 1
            if scanned % 250 == 0:
                events.put(("scan", scanned, len(matches)))

            lowered_name = filename.casefold()
            if any(keyword in lowered_name for keyword in keywords):
                full_path = os.path.join(current_dir, filename)
                matches.append(full_path)

    events.put(("scan", scanned, len(matches)))
    return matches, scanned, walk_errors


def copy_one_file(source_path, source_root, destination_root):
    """Copy a match and preserve its relative folders to avoid name collisions."""
    relative_path = os.path.relpath(source_path, source_root)
    destination_path = os.path.join(destination_root, relative_path)
    os.makedirs(os.path.dirname(destination_path), exist_ok=True)
    shutil.copy2(source_path, destination_path)
    return destination_path


class FileCollectorApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Поиск и копирование файлов")
        self.root.geometry("560x330")
        self.root.minsize(500, 300)
        self.root.attributes("-topmost", True)

        self.source_dir = StringVar(value=DEFAULT_SOURCE_DIR)
        self.destination_dir = StringVar(value=DEFAULT_TARGET_DIR)
        self.keyword = StringVar()
        self.status = StringVar(value="Укажите ключевое слово и нажмите «Найти и скопировать».")
        self.progress_text = StringVar(value="Ожидание")
        self.events = queue.Queue()
        self.running = False

        Label(root, text="Ключевое слово в названии файла:", font=("Arial", 11, "bold")).pack(
            anchor="w", padx=18, pady=(16, 4)
        )
        Entry(root, textvariable=self.keyword, font=("Arial", 12)).pack(
            fill="x", padx=18
        )

        self._add_folder_picker("Искать в папке:", self.source_dir, DEFAULT_SOURCE_DIR)
        self._add_folder_picker("Копировать на флешку:", self.destination_dir, DEFAULT_TARGET_DIR)

        self.progress = Progressbar(root, orient="horizontal", mode="determinate", maximum=100)
        self.progress.pack(fill="x", padx=18, pady=(18, 4))
        Label(root, textvariable=self.progress_text).pack(anchor="e", padx=18)
        Label(root, textvariable=self.status, wraplength=520, justify="left").pack(
            fill="x", padx=18, pady=8
        )

        self.start_button = Button(
            root, text="Найти и скопировать", font=("Arial", 11, "bold"),
            command=self.start
        )
        self.start_button.pack(pady=(4, 12))
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(UI_POLL_MS, self.process_events)

    def _add_folder_picker(self, caption, variable, initial_dir):
        frame = Frame(self.root)
        frame.pack(fill="x", padx=18, pady=(9, 0))
        Label(frame, text=caption).pack(anchor="w")
        line = Frame(frame)
        line.pack(fill="x")
        Entry(line, textvariable=variable).pack(side="left", fill="x", expand=True)
        Button(
            line, text="Обзор…",
            command=lambda: self.choose_folder(variable, initial_dir)
        ).pack(side="left", padx=(6, 0))

    def choose_folder(self, variable, initial_dir):
        start_dir = variable.get().strip() or initial_dir
        selected = filedialog.askdirectory(initialdir=start_dir, mustexist=True)
        if selected:
            variable.set(selected)

    def start(self):
        if self.running:
            return

        keyword_text = self.keyword.get().strip()
        source_dir = self.source_dir.get().strip()
        destination_dir = self.destination_dir.get().strip()

        if not keyword_text:
            messagebox.showwarning("Нужно ключевое слово", "Введите слово или часть названия файла.")
            return
        if not os.path.isdir(source_dir):
            messagebox.showerror("Папка не найдена", "Выберите существующую папку для поиска.")
            return
        if not destination_dir or not os.path.isdir(destination_dir):
            messagebox.showerror("Флешка не найдена", "Подключите флешку и выберите папку назначения.")
            return
        if os.path.abspath(source_dir).casefold() == os.path.abspath(destination_dir).casefold():
            messagebox.showerror("Неверные папки", "Папка поиска и папка назначения должны различаться.")
            return

        # Commas and semicolons allow several alternatives; a match for any is copied.
        keywords = [
            item.strip().casefold()
            for item in keyword_text.replace(";", ",").split(",")
            if item.strip()
        ]
        if not keywords:
            messagebox.showwarning("Нужно ключевое слово", "Введите непустое ключевое слово.")
            return

        self.running = True
        self.start_button.config(state="disabled")
        self.progress["value"] = 0
        self.progress_text.set("Поиск…")
        self.status.set("Ищу совпадения по названию файла. Во время поиска процент не показывается, потому что общее число файлов заранее неизвестно.")

        worker = threading.Thread(
            target=self.run_collection,
            args=(source_dir, destination_dir, keywords),
            daemon=True
        )
        worker.start()

    def run_collection(self, source_dir, destination_dir, keywords):
        try:
            matches, scanned, walk_errors = find_matching_files(
                source_dir, keywords, destination_dir, self.events
            )
            total = len(matches)
            self.events.put(("found", scanned, total, len(walk_errors)))

            if not matches:
                self.events.put(("done", 0, 0, scanned, len(walk_errors)))
                return

            copied = 0
            failed = 0
            with ThreadPoolExecutor(max_workers=COPY_WORKERS) as executor:
                futures = [
                    executor.submit(copy_one_file, path, source_dir, destination_dir)
                    for path in matches
                ]
                for future in as_completed(futures):
                    try:
                        destination_path = future.result()
                        copied += 1
                        self.events.put(("copied", copied, total, destination_path, None))
                    except Exception as error:
                        failed += 1
                        log(f"Ошибка копирования: {error}")
                        self.events.put(("copied", copied + failed, total, None, str(error)))

            log(
                f"Поиск по {keywords}: проверено {scanned}, найдено {total}, "
                f"скопировано {copied}, ошибок {failed}"
            )
            self.events.put(("done", copied, failed, scanned, len(walk_errors)))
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
                    self.status.set(f"Поиск… Проверено файлов: {scanned}. Совпадений: {found}.")
                elif kind == "found":
                    _, scanned, total, errors = event
                    self.progress["value"] = 0
                    self.progress_text.set("0%")
                    self.status.set(
                        f"Поиск завершён: проверено {scanned}, найдено {total}. "
                        f"Перехожу к копированию. Ошибок чтения папок: {errors}."
                    )
                elif kind == "copied":
                    _, completed, total, destination_path, error = event
                    percent = min(100, int(completed * 100 / total)) if total else 100
                    self.progress["value"] = percent
                    self.progress_text.set(f"{percent}% ({completed} из {total})")
                    if error:
                        self.status.set(f"Не удалось скопировать один из файлов: {error}")
                    elif destination_path:
                        self.status.set(f"Скопировано: {os.path.basename(destination_path)}")
                elif kind == "done":
                    _, copied, failed, scanned, walk_errors = event
                    self.progress["value"] = 100 if copied + failed else 0
                    self.progress_text.set("100%" if copied + failed else "0%")
                    self.status.set(
                        f"Готово. Проверено файлов: {scanned}. "
                        f"Скопировано: {copied}. Ошибок копирования: {failed}. "
                        f"Ошибок чтения папок: {walk_errors}."
                    )
                    self.running = False
                    self.start_button.config(state="normal")
                    messagebox.showinfo(
                        "Поиск завершён",
                        f"Скопировано файлов: {copied}\nОшибок копирования: {failed}\n"
                        f"Ошибок чтения папок: {walk_errors}"
                    )
                elif kind == "fatal":
                    self.running = False
                    self.start_button.config(state="normal")
                    self.status.set("Произошла ошибка. Подробности записаны в log.txt.")
                    messagebox.showerror("Ошибка", event[1])
        except queue.Empty:
            pass

        self.root.after(UI_POLL_MS, self.process_events)

    def close(self):
        if self.running:
            if not messagebox.askyesno(
                "Выполняется поиск",
                "Операция ещё выполняется. Закрыть окно? Копирование может прерваться."
            ):
                return
        self.root.destroy()


if __name__ == "__main__":
    app_root = Tk()
    app = FileCollectorApp(app_root)
    app_root.mainloop()
