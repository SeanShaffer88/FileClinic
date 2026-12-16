"""FileClinic graphical window (tkinter, ships with Windows Python).

Drag-drop is enabled when the optional ``tkinterdnd2`` package is installed;
otherwise the Open dialog is always available.

Diagnosis and copying hash the whole file, so they run on worker threads;
results are dispatched back to the Tk main thread with ``root.after``.
"""

from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .actions import show_in_folder
from .diagnosis import Diagnosis, Verdict, diagnose
from .safe_copy import propose_destination, save_copy

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD

    _HAS_DND = True
except ImportError:
    _HAS_DND = False
    TkinterDnD = None


def parse_drop_paths(data: str) -> list[str]:
    """Split tkinterdnd2 drop data into individual file paths.

    Paths arrive space-separated; any path containing spaces (or braces) is
    wrapped in ``{...}``. Nested braces are kept literally.
    """
    paths: list[str] = []
    buffer: list[str] = []
    depth = 0
    for char in data:
        if char == "{":
            depth += 1
            if depth == 1:
                continue  # outer brace of a braced path
        elif char == "}":
            if depth > 0:
                depth -= 1
                if depth == 0:
                    continue  # outer brace of a braced path
        elif char.isspace() and depth == 0:
            if buffer:
                paths.append("".join(buffer))
                buffer = []
            continue
        buffer.append(char)
    if buffer:
        paths.append("".join(buffer))
    return paths


class FileClinicApp:
    def __init__(self, root: tk.Tk, initial_file: str | None = None) -> None:
        self.root = root
        self.root.title("FileClinic")
        self.root.minsize(520, 360)

        self.current_file: Path | None = None
        self.current_diagnosis: Diagnosis | None = None
        self._load_seq = 0
        self._copy_running = False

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

        self.diagnosis_text = tk.Text(root, height=6, wrap="word", state="disabled")
        self.diagnosis_text.pack(fill="both", expand=True, padx=12, pady=6)

        self.destination_var = tk.StringVar(value="")
        self.destination_label = tk.Label(root, textvariable=self.destination_var, wraplength=480, justify="left")
        self.destination_label.pack(fill="x", padx=12, pady=2, anchor="w")

        button_row = tk.Frame(root)
        button_row.pack(padx=12, pady=(6, 12), anchor="w")
        self.action_button = ttk.Button(button_row, text="", command=self.run_safe_action, state="disabled")
        self.action_button.pack(side="left")
        self.show_button = ttk.Button(
            button_row, text="Show in folder", command=self.run_show_in_folder, state="disabled"
        )
        self.show_button.pack(side="left", padx=(8, 0))

        if _HAS_DND:
            self.drop_label.drop_target_register(DND_FILES)
            self.drop_label.dnd_bind("<<Drop>>", self.on_drop)

        if initial_file:
            # Defer until the mainloop is running so worker results can be
            # dispatched through root.after().
            self.root.after(0, lambda: self.load_file(initial_file))

    def set_diagnosis_text(self, text: str) -> None:
        self.diagnosis_text.configure(state="normal")
        self.diagnosis_text.delete("1.0", "end")
        self.diagnosis_text.insert("1.0", text)
        self.diagnosis_text.configure(state="disabled")

    def _dispatch(self, callback) -> None:
        """Run ``callback`` on the Tk main thread."""
        try:
            self.root.after(0, callback)
        except (RuntimeError, tk.TclError):
            # Mainloop not running (shutdown, headless tests): run inline.
            callback()

    def load_file(self, path: str | Path) -> threading.Thread | None:
        """Diagnose ``path`` on a worker thread.

        Returns the worker thread (``None`` when the path is not a file) so
        callers — chiefly tests — can wait for completion.
        """
        file_path = Path(path)
        if file_path.is_dir():
            messagebox.showerror("FileClinic", f"That is a folder, not a file: {file_path}")
            return None
        if not file_path.is_file():
            messagebox.showerror("FileClinic", f"No such file: {file_path}")
            return None
        self.set_diagnosis_text("Diagnosing…")
        self._load_seq += 1
        seq = self._load_seq
        worker = threading.Thread(target=self._diagnose_worker, args=(file_path, seq), daemon=True)
        worker.start()
        return worker

    def _diagnose_worker(self, file_path: Path, seq: int) -> None:
        try:
            diagnosis = diagnose(file_path)
        except OSError as exc:
            # Capture now: `exc` is unbound once the except block exits, and
            # the callback runs later on the Tk thread.
            self._dispatch(lambda error=exc: self._finish_load(seq, file_path, None, error))
        else:
            self._dispatch(lambda: self._finish_load(seq, file_path, diagnosis, None))

    def _finish_load(self, seq: int, file_path: Path, diagnosis: Diagnosis | None, error: OSError | None) -> None:
        if seq != self._load_seq:
            return  # superseded by a newer drop/open: ignore the stale result
        if error is not None:
            messagebox.showerror("FileClinic", f"Could not read file: {error}")
            self.set_diagnosis_text(f"Could not read the file: {error}")
            return
        self.current_file = file_path
        self.current_diagnosis = diagnosis
        info = f"{diagnosis.message}\nSize: {diagnosis.file_size} bytes\nSHA-256: {diagnosis.sha256}"
        self.set_diagnosis_text(info)
        self.show_button.configure(state="normal")

        if diagnosis.verdict is Verdict.MISMATCH and diagnosis.safe_action:
            proposed = propose_destination(file_path, diagnosis.actual_format.extension)
            self.destination_var.set(f"Destination: {proposed}")
            self.action_button.configure(text=diagnosis.safe_action, state="normal")
        else:
            self.destination_var.set("")
            self.action_button.configure(text="", state="disabled")

    def on_drop(self, event) -> None:
        paths = parse_drop_paths(event.data)
        if not paths:
            return
        if len(paths) > 1:
            messagebox.showinfo(
                "FileClinic",
                "FileClinic diagnoses one file at a time. Please drop a single file.",
            )
            return
        self.load_file(paths[0])

    def open_dialog(self) -> None:
        chosen = filedialog.askopenfilename(title="Choose a file to diagnose")
        if chosen:
            self.load_file(chosen)

    def run_show_in_folder(self) -> None:
        if self.current_file is None:
            return
        try:
            show_in_folder(self.current_file)
        except OSError as exc:
            messagebox.showerror("FileClinic", f"Could not show in folder: {exc}")

    def run_safe_action(self) -> threading.Thread | None:
        if self.current_file is None or self.current_diagnosis is None:
            return None
        if self.current_diagnosis.verdict is not Verdict.MISMATCH:
            return None
        if self._copy_running:
            return None
        destination = propose_destination(self.current_file, self.current_diagnosis.actual_format.extension)
        self.destination_var.set(f"Destination: {destination}")
        if not messagebox.askyesno(
            "Confirm safe copy",
            f"Save a verified copy to:\n{destination}\n\nThe original will not be modified.",
        ):
            return None
        source = self.current_file
        diagnosis = self.current_diagnosis
        self._copy_running = True
        self.action_button.configure(state="disabled")
        self.show_button.configure(state="disabled")
        worker = threading.Thread(target=self._copy_worker, args=(source, destination, diagnosis), daemon=True)
        worker.start()
        return worker

    def _copy_worker(self, source: Path, destination: Path, diagnosis: Diagnosis) -> None:
        try:
            outcome = save_copy(source, destination)
        except (FileExistsError, ValueError, OSError) as exc:
            self._dispatch(lambda error=exc: self._finish_copy(diagnosis, None, error))
        else:
            self._dispatch(lambda: self._finish_copy(diagnosis, outcome, None))

    def _finish_copy(self, diagnosis: Diagnosis, outcome, error: OSError | None) -> None:
        self._copy_running = False
        self.show_button.configure(state="normal")
        if error is not None:
            messagebox.showerror("FileClinic", f"Copy not completed: {error}")
            self.action_button.configure(state="normal")
            return
        self.set_diagnosis_text(
            f"{diagnosis.message}\n\n"
            f"Verified copy saved (SHA-256 match).\n"
            f"New file: {outcome.destination}\nOriginal untouched."
        )
        self.action_button.configure(state="disabled")


def run_app(initial_file: str | None = None) -> None:
    if _HAS_DND:
        root = TkinterDnD.Tk()
    else:
        root = tk.Tk()
    FileClinicApp(root, initial_file)
    root.mainloop()
