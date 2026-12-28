from __future__ import annotations
#FP: [V3|ui:C] | Minimalistické grafické rozhranie lokálneho inštalátora CodeUp do %LOCALAPPDATA%.
#FD: id=ui.installer_gui | triggers=LocalInstallerWindow._start_install | inputs=InstallOptions | outputs=Result[InstallResult]

import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from installer.src.config import load_config
from src.domain.result import Result
from src.services.local_installer import (
    InstallOptions,
    InstallResult,
    default_install_dir,
    install_local,
)

_PROGRESS_STEPS: tuple[tuple[str, int], ...] = (
    ("Kopírujem", 25),
    ("Pripravujem", 55),
    ("Vytváram skratky", 85),
    ("dokončená", 100),
)


def map_progress_percent(message: str) -> int:
    """Namapuje stavovú správu z local_installer.install_local na percentuálny postup."""
    for needle, pct in _PROGRESS_STEPS:
        if needle in message:
            return pct
    return 10


class LocalInstallerWindow:
    def __init__(self) -> None:
        self.cfg = load_config()
        self.app_name = str(self.cfg.get("app_name", ROOT_DIR.name))
        self.root = tk.Tk()
        self.root.title(f"{self.app_name} — Inštalátor")
        self.root.geometry("520x250")
        self.root.minsize(460, 220)
        self.root.configure(bg="#18181b")
        self._center_window(520, 250)
        self._build_ui()

    def _center_window(self, w: int, h: int) -> None:
        self.root.update_idletasks()
        x = max(0, (self.root.winfo_screenwidth() - w) // 2)
        y = max(0, (self.root.winfo_screenheight() - h) // 2)
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _build_ui(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TProgressbar", thickness=10, troughcolor="#2a2a2e", background="#0e639c", borderwidth=0)

        tk.Label(
            self.root,
            text=f"Inštalácia aplikácie {self.app_name}",
            font=("Segoe UI", 11, "bold"),
            fg="#4fc1ff",
            bg="#18181b",
        ).pack(anchor="w", padx=16, pady=(14, 6))

        card = tk.Frame(
            self.root,
            bg="#222226",
            highlightbackground="#333337",
            highlightthickness=1,
            padx=12,
            pady=12,
        )
        card.pack(fill="both", expand=True, padx=16, pady=(0, 14))

        tk.Label(
            card,
            text=f"Cieľový priečinok:\n{default_install_dir()}",
            font=("Segoe UI", 8.5),
            fg="#c8c8d0",
            bg="#222226",
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 10))

        self.lbl_status = tk.Label(
            card,
            text="Pripravený na inštaláciu z lokálnych zdrojov.",
            font=("Segoe UI", 8.5),
            fg="#9cdcfe",
            bg="#222226",
            anchor="w",
        )
        self.lbl_status.pack(fill="x", pady=(0, 6))

        self.progress = ttk.Progressbar(card, orient="horizontal", mode="determinate")
        self.progress.pack(fill="x", pady=(0, 12))

        self.btn_install = tk.Button(
            card,
            text="Nainštalovať do AppData\\Local",
            command=self._start_install,
            bg="#0e639c",
            fg="#ffffff",
            activebackground="#1177bb",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            bd=0,
            padx=12,
            pady=6,
            cursor="hand2",
        )
        self.btn_install.pack(anchor="w")

    def _set_status(self, msg: str, pct: int, is_error: bool = False) -> None:
        def upd() -> None:
            self.lbl_status.configure(text=msg, fg="#f14c4c" if is_error else "#9cdcfe")
            self.progress.configure(value=pct)

        self.root.after(0, upd)

    def _start_install(self) -> None:
        self.btn_install.configure(state="disabled")
        threading.Thread(target=self._worker_install, daemon=True).start()

    def _on_progress(self, message: str) -> None:
        self._set_status(message, map_progress_percent(message))

    def _handle_install_result(self, res: Result[InstallResult]) -> None:
        if res.is_fail:
            err_msg = res.error or "Neznáma chyba inštalácie."
            self._set_status(f"Chyba: {err_msg}", 0, is_error=True)
            self.root.after(0, lambda msg=err_msg: messagebox.showerror("Chyba inštalácie", msg, parent=self.root))
            return
        install_res = res.unwrap()
        cmd = [str(install_res.venv_pythonw), str(install_res.launcher_path)]
        self.root.after(0, lambda c=cmd, d=install_res.install_dir: self._ask_launch(c, d))

    def _worker_install(self) -> None:
        try:
            options = InstallOptions(source_root=ROOT_DIR, install_dir=default_install_dir())
            res = install_local(options, on_progress=self._on_progress)
            self._handle_install_result(res)
        except Exception as ex:
            self._set_status(f"Chyba: {ex}", 0, is_error=True)
            self.root.after(0, lambda e=str(ex): messagebox.showerror("Chyba inštalácie", e, parent=self.root))
        finally:
            self.root.after(0, lambda: self.btn_install.configure(state="normal"))

    def _ask_launch(self, cmd: list[str], cwd: Path) -> None:
        if messagebox.askyesno("Inštalácia úspešná", f"Chcete aplikáciu {self.app_name} spustiť teraz?", parent=self.root):
            kwargs: dict = {
                "cwd": str(cwd),
                "stdin": subprocess.DEVNULL,
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
            }
            if sys.platform == "win32":
                is_py = Path(cmd[0]).name.lower() == "python.exe"
                flags = (
                    subprocess.CREATE_NO_WINDOW if is_py else subprocess.DETACHED_PROCESS
                ) | subprocess.CREATE_NEW_PROCESS_GROUP
                kwargs["creationflags"] = flags
                if is_py:
                    si = subprocess.STARTUPINFO()
                    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                    si.wShowWindow = subprocess.SW_HIDE
                    kwargs["startupinfo"] = si
            subprocess.Popen(cmd, **kwargs)


def main() -> None:
    app = LocalInstallerWindow()
    app.root.mainloop()


if __name__ == "__main__":
    main()
