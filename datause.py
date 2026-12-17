import os
import shutil
import time
from datetime import datetime
from tkinter import Tk, Label, StringVar, Canvas, HORIZONTAL
from tkinter.ttk import Progressbar

# ================== НАСТРОЙКИ (меняй здесь) ==================
LOG_FILE = "log.txt"
SOURCE_DIR = "C:\\"           # Ищем файлы ВЕЗДЕ
TARGET_DIR = "E:\\USBKeylogger"  # Куда копируем (D — буква флешки, проверь!)

#EXTENSIONS = [".pdf", ".doc", ".docx", ".xls", ".xlsx", ".txt"]
EXTENSIONS = None  # означает «все файлы» мржно его остовить вместо предыдущей строки
#FILENAME_KEY = "Реутова"       # Основное ключевое слово (меняй на своё!)
FILENAME_KEYS = ["Реутова", "отчёт", "2024"]
# ========================================================

def log(message):
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"[{datetime.now()}] {message}\n")

def create_progress_window():
    root = Tk()
    root.title("Сбор файлов")
    root.geometry("400x150")
    root.attributes("-topmost", True)  # всегда сверху

    # Прогресс-бар
    progress_var = StringVar(value="0%")
    progress_label = Label(root, textvariable=progress_var, font=("Arial", 14))
    progress_label.pack(pady=10)

    progress_bar = Progressbar(root, orient=HORIZONTAL, length=350, mode='determinate')
    progress_bar.pack(pady=10)

    canvas = Canvas(root, width=400, height=20, bg="white")
    canvas.pack(pady=10)

    def update_progress(current, total):
        percent = int((current / total) * 100) if total > 0 else 0
        progress_bar["value"] = percent
        progress_var.set(f"{percent}%")
        root.update()

    return root, progress_var, update_progress

def collect_files():
    root, progress_var, update_progress = create_progress_window()
    start_time = time.time()

    files_found = 0
    for root_dir, _, files in os.walk(SOURCE_DIR):
        for file in files:
            ext = os.path.splitext(file)[1].lower()
            name = file.lower()
            if ext in EXTENSIONS or FILENAME_KEY in name:
                src = os.path.join(root_dir, file)
                dst = os.path.join(TARGET_DIR, file)
                try:
                    shutil.copy2(src, dst)
                    files_found += 1
                    update_progress(files_found, 100)  # можно сделать реальный прогресс позже
                except:
                    pass

    duration = round(time.time() - start_time)
    log(f"Собрано {files_found} файлов за {duration} секунд")
    print(f"Собрано {files_found} файлов за {duration} секунд")

    # Финальный экран
    Label(root, text=f"Готово! Собрано {files_found} файлов", font=("Arial", 14)).pack(pady=20)
    Label(root, text=f"Время: {duration} сек", font=("Arial", 12)).pack()
    Label(root, text="Флешка исчезла", font=("Arial", 12)).pack(pady=10)
    Button(root, text="Закрыть", command=root.destroy).pack(pady=10)
    root.mainloop()

if __name__ == "__main__":
    if not os.path.exists(TARGET_DIR):
        os.makedirs(TARGET_DIR)
        log("Папка сбора создана")

    collect_files()
