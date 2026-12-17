import os
import queue
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from tkinter import (
    Tk, StringVar, Label, Entry, Button, Listbox, Scrollbar,
    filedialog, messagebox, EXTENDED, END, RIGHT, Y, BOTH, LEFT, X
)
from tkinter.ttk import Progressbar, Frame

LOG_FILE = "log.txt"
DEFAULT_SOURCE_DIR = "C:\\"
DEFAULT_TARGET_DIR = "E:\\"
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


def find_matching_files(source_dir, keywords, destination_dir, events):
    """Search by filename only. No files are copied during this stage."""
    matches = []
    scanned = 0
    walk_errors = []

    def on_walk_error(error):
        walk_errors.append(str(error))
        log(f"Не удалось прочитать папку {getattr(error, 'filename', '')}: {error}")

    for current_dir, dirs, filenames in os.walk(
        source_dir, topdown=True, onerror=on_walk_error, followlinks=False
    ):
        dirs[:] = [
            folder for folder in dirs
            if not is_same_or_inside(os.path.join(current_dir, folder), destination_dir)
        ]

        for filename in filenames:
            scanned += 1
            lowered_name = filename.casefold()
            if any(keyword in lowered_name for keyword in keywords):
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
        self.root.title("Поиск и копирование файлов")
        self.root.geometry("760x570")
        self.root.minsize(600, 450)
        self.root.attributes("-topmost", True)

        self.source_dir = StringVar(value=DEFAULT_SOURCE_DIR)
        self.destination_dir = StringVar(value=DEFAULT_TARGET_DIR)
        self.keyword = StringVar()
        self.status = StringVar(value="Введите часть названия файла и нажмите «Найти».")
        self.progress_text = StringVar(value="Ожидание")
        self.events = queue.Queue()
        self.running = False
        self.matches = []

        Label(root, text="Ключевое слово или часть названия файла:", font=("Arial", 11, "bold")).pack(
            anchor="w", padx=18, pady=(14, 4)
        )
        Entry(root, textvariable=self.keyword, font=("Arial", 12)).pack(fill="x", padx=18)

        self._add_folder_picker("Искать в папке:", self.source_dir, DEFAULT_SOURCE_DIR)
        self._add_folder_picker("Копировать на флешку:", self.destination_dir, DEFAULT_TARGET_DIR)

        actions = Frame(root)
        actions.pack(fill="x", padx=18, pady=10)
        self.search_button = Button(
            actions, text="Найти файлы", font=("Arial", 10, "bold"), command=self.start_search
        )
        self.search_button.pack(side=LEFT)
        self.copy_button = Button(
            actions, text="Скопировать выбранные", font=("Arial", 10, "bold"),
            command=self.start_copy, state="disabled"
        )
        self.copy_button.pack(side=LEFT, padx=8)
        Button(actions, text="Выбрать все", command=self.select_all).pack(side=LEFT)

        Label(
            root, text="Результаты поиска (можно выбрать один или несколько файлов):",
            font=("Arial", 10, "bold")
        ).pack(anchor="w", padx=18, pady=(4, 4))

        results_frame = Frame(root)
        results_frame.pack(fill=BOTH, expand=True, padx=18)
        scrollbar = Scrollbar(results_frame)
        scrollbar.pack(side=RIGHT, fill=Y)
        self.results_list = Listbox(
            results_frame, selectmode=EXTENDED, yscrollcommand=scrollbar.set,
            font=("Arial", 10), height=12
        )
        self.results_list.pack(side=LEFT, fill=BOTH, expand=True)
        scrollbar.config(command=self.results_list.yview)

        self.progress = Progressbar(root, orient="horizontal", mode="determinate", maximum=100)
        self.progress.pack(fill=X, padx=18, pady=(12, 3))
        Label(root, textvariable=self.progress_text).pack(anchor="e", padx=18)
        Label(root, textvariable=self.status, wraplength=720, justify="left").pack(
            fill=X, padx=18, pady=8
        )

        root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(UI_POLL_MS, self.process_events)

    def _add_folder_picker(self, caption, variable, initial_dir):
        frame = Frame(self.root)
        frame.pack(fill=X, padx=18, pady=(8, 0))
        Label(frame, text=caption).pack(anchor="w")
        line = Frame(frame)
        line.pack(fill=X)
        Entry(line, textvariable=variable).pack(side=LEFT, fill=X, expand=True)
        Button(
            line, text="Обзор…",
            command=lambda: self.choose_folder(variable, initial_dir)
        ).pack(side=LEFT, padx=(6, 0))

    def choose_folder(self, variable, initial_dir):
        selected = filedialog.askdirectory(
            initialdir=variable.get().strip() or initial_dir, mustexist=True
        )
        if selected:
            variable.set(selected)

    def validate_folders(self):
        source_dir = self.source_dir.get().strip()
        destination_dir = self.destination_dir.get().strip()
        if not os.path.isdir(source_dir):
            messagebox.showerror("Папка не найдена", "Выберите существующую папку для поиска.")
            return None
        if not destination_dir or not os.path.isdir(destination_dir):
            messagebox.showerror("Флешка не найдена", "Подключите флешку и выберите папку назначения.")
            return None
        if os.path.abspath(source_dir).casefold() == os.path.abspath(destination_dir).casefold():
            messagebox.showerror("Неверные папки", "Папка поиска и папка назначения должны различаться.")
            return None
        return source_dir, destination_dir

    def set_busy(self, busy):
        self.running = busy
        self.search_button.config(state="disabled" if busy else "normal")
        self.copy_button.config(
            state="disabled" if busy or not self.matches else "normal"
        )

    def start_search(self):
        if self.running:
            return
        keyword_text = self.keyword.get().strip()
        if not keyword_text:
            messagebox.showwarning("Нужно ключевое слово", "Введите слово или часть названия файла.")
            return

        folders = self.validate_folders()
        if not folders:
            return
        source_dir, destination_dir = folders
        keywords = [
            part.strip().casefold()
            for part in keyword_text.replace(";", ",").split(",")
            if part.strip()
        ]

        self.matches = []
        self.results_list.delete(0, END)
        self.copy_button.config(state="disabled")
        self.progress["value"] = 0
        self.progress_text.set("Поиск…")
        self.status.set(
            "Ищу совпадения только в названиях файлов. Ничего не копируется, пока вы не выберете результат."
        )
        self.set_busy(True)

        threading.Thread(
            target=self.run_search,
            args=(source_dir, destination_dir, keywords),
            daemon=True
        ).start()

    def run_search(self, source_dir, destination_dir, keywords):
        try:
            matches, scanned, errors = find_matching_files(
                source_dir, keywords, destination_dir, self.events
            )
            self.events.put(("search_done", matches, scanned, len(errors)))
        except Exception as error:
            log(f"Ошибка поиска: {error}")
            self.events.put(("fatal", str(error)))

    def select_all(self):
        if self.matches:
            self.results_list.select_set(0, END)

    def start_copy(self):
        if self.running:
            return
        folders = self.validate_folders()
        if not folders:
            return
        source_dir, destination_dir = folders
        selected = list(self.results_list.curselection())
        if not selected:
            messagebox.showwarning("Файлы не выбраны", "Выберите нужный файл или несколько файлов из списка.")
            return

        paths = [self.matches[index] for index in selected]
        self.progress["value"] = 0
        self.progress_text.set("0%")
        self.status.set(f"Копирую выбранные файлы: 0 из {len(paths)}.")
        self.set_busy(True)

        threading.Thread(
            target=self.run_copy,
            args=(paths, source_dir, destination_dir),
            daemon=True
        ).start()

    def run_copy(self, paths, source_dir, destination_dir):
        copied = 0
        failed = 0
        try:
            with ThreadPoolExecutor(max_workers=min(COPY_WORKERS, len(paths))) as executor:
                futures = [
                    executor.submit(copy_one_file, path, source_dir, destination_dir)
                    for path in paths
                ]
                for future in as_completed(futures):
                    try:
                        destination = future.result()
                        copied += 1
                        self.events.put(("copy_progress", copied + failed, len(paths), destination, None))
                    except Exception as error:
                        failed += 1
                        log(f"Ошибка копирования: {error}")
                        self.events.put(("copy_progress", copied + failed, len(paths), None, str(error)))

            log(
                f"Выбрано {len(paths)}, скопировано {copied}, "
                f"ошибок копирования {failed}"
            )
            self.events.put(("copy_done", copied, failed, len(paths)))
        except Exception as error:
            log(f"Ошибка операции копирования: {error}")
            self.events.put(("fatal", str(error)))

    def process_events(self):
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]

                if kind == "scan":
                    _, scanned, found = event
                    self.status.set(f"Поиск… Проверено файлов: {scanned}. Найдено совпадений: {found}.")
                elif kind == "search_done":
                    _, matches, scanned, errors = event
                    self.matches = matches
                    self.results_list.delete(0, END)
                    for path in matches:
                        self.results_list.insert(END, path)
                    self.progress["value"] = 0
                    self.progress_text.set("Поиск завершён")
                    self.status.set(
                        f"Поиск завершён. Проверено файлов: {scanned}. "
                        f"Найдено совпадений: {len(matches)}. Ошибок чтения папок: {errors}. "
                        "Выберите нужные файлы и нажмите «Скопировать выбранные»."
                    )
                    self.set_busy(False)
                    if not matches:
                        messagebox.showinfo("Ничего не найдено", "Файлы с таким словом в названии не найдены.")
                elif kind == "copy_progress":
                    _, completed, total, destination, error = event
                    percent = min(100, int(completed * 100 / total)) if total else 100
                    self.progress["value"] = percent
                    self.progress_text.set(f"{percent}% ({completed} из {total})")
                    if error:
                        self.status.set(f"Ошибка копирования: {error}")
                    elif destination:
                        self.status.set(f"Скопировано: {destination}")
                elif kind == "copy_done":
                    _, copied, failed, total = event
                    self.progress["value"] = 100 if total else 0
                    self.progress_text.set("100%" if total else "0%")
                    self.status.set(
                        f"Готово. Выбрано: {total}. Скопировано: {copied}. Ошибок: {failed}."
                    )
                    self.set_busy(False)
                    messagebox.showinfo(
                        "Копирование завершено",
                        f"Скопировано файлов: {copied}\nОшибок копирования: {failed}"
                    )
                elif kind == "fatal":
                    self.set_busy(False)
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
