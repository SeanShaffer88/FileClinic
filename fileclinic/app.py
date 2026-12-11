"""FileClinic graphical window (tkinter, ships with Windows Python).

Drag-drop is enabled when the optional ``tkinterdnd2`` package is installed;
otherwise the Open dialog is always available.
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .diagnosis import Diagnosis, Verdict, diagnose
from .safe_copy import propose_destination, save_copy

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD

    _HAS_DND = True
except ImportError:
    _HAS_DND = False
    TkinterDnD = None


class FileClinicApp:
    def __init__(self, root: tk.Tk, initial_file: str | None = None) -> None:
        self.root = root
        self.root.title("FileClinic")
        self.root.minsize(520, 320)

        self.current_file: Path | None = None
        self.current_diagnosis: Diagnosis | None = None

        self.drop_label = tk.Label(
            root,
            text="Drag a file here" if _HAS_DND else "Use Open to choose a file",
            relief="groove",
            borderwidth=2,
            height=4,
        )
        self.drop_label.pack(fill="x", padx=12, pady=(12, 6))

        open_button = ttk.Button(root, text="Open file…", command=self.open_dialog)
        open_button.pack(padx=12, pady=2, anchor="w")

        self.diagnosis_text = tk.Text(root, height=5, wrap="word", state="disabled")
        self.diagnosis_text.pack(fill="both", expand=True, padx=12, pady=6)

        self.destination_var = tk.StringVar(value="")
        self.destination_label = tk.Label(root, textvariable=self.destination_var, wraplength=480, justify="left")
        self.destination_label.pack(fill="x", padx=12, pady=2, anchor="w")

        self.action_button = ttk.Button(root, text="", command=self.run_safe_action, state="disabled")
        self.action_button.pack(padx=12, pady=(6, 12), anchor="w")

        if _HAS_DND:
            self.drop_label.drop_target_register(DND_FILES)
            self.drop_label.dnd_bind("<<Drop>>", self.on_drop)

        if initial_file:
            self.load_file(initial_file)

    def set_diagnosis_text(self, text: str) -> None:
        self.diagnosis_text.configure(state="normal")
        self.diagnosis_text.delete("1.0", "end")
        self.diagnosis_text.insert("1.0", text)
        self.diagnosis_text.configure(state="disabled")

    def load_file(self, path: str | Path) -> None:
        file_path = Path(path)
        if not file_path.is_file():
            messagebox.showerror("FileClinic", f"No such file: {file_path}")
            return
        self.current_file = file_path
        self.current_diagnosis = diagnose(file_path)
        self.set_diagnosis_text(self.current_diagnosis.message)

        if self.current_diagnosis.verdict is Verdict.MISMATCH and self.current_diagnosis.safe_action:
            proposed = propose_destination(file_path, self.current_diagnosis.actual_format.extension)
            self.destination_var.set(f"Destination: {proposed}")
            self.action_button.configure(text=self.current_diagnosis.safe_action, state="normal")
        else:
            self.destination_var.set("")
            self.action_button.configure(text="", state="disabled")

    def on_drop(self, event) -> None:
        raw = event.data.strip()
        if raw.startswith("{") and raw.endswith("}"):
            raw = raw[1:-1]
        self.load_file(raw)

    def open_dialog(self) -> None:
        chosen = filedialog.askopenfilename(title="Choose a file to diagnose")
        if chosen:
            self.load_file(chosen)

    def run_safe_action(self) -> None:
        if self.current_file is None or self.current_diagnosis is None:
            return
        if self.current_diagnosis.verdict is not Verdict.MISMATCH:
            return
        destination = propose_destination(self.current_file, self.current_diagnosis.actual_format.extension)
        self.destination_var.set(f"Destination: {destination}")
        if not messagebox.askyesno(
            "Confirm safe copy",
            f"Save a verified copy to:\n{destination}\n\nThe original will not be modified.",
        ):
            return
        try:
            outcome = save_copy(self.current_file, destination)
        except (FileExistsError, ValueError, OSError) as exc:
            messagebox.showerror("FileClinic", f"Copy not completed: {exc}")
            return
        self.set_diagnosis_text(
            f"{self.current_diagnosis.message}\n\n"
            f"Verified copy saved (SHA-256 match).\nNew file: {outcome.destination}\nOriginal untouched."
        )
        self.action_button.configure(state="disabled")


def run_app(initial_file: str | None = None) -> None:
    if _HAS_DND:
        root = TkinterDnD.Tk()
    else:
        root = tk.Tk()
    FileClinicApp(root, initial_file)
    root.mainloop()
