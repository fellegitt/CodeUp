from __future__ import annotations
#FP: [V3|app:C] | Grafický aj CLI inštalátor aplikácie CodeUp do %LOCALAPPDATA%/CodeUp.

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.services.local_installer import (
    InstallOptions,
    default_install_dir,
    install_local,
    uninstall_local,
)


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Inštalátor aplikácie CodeUp do AppData/Local.")
    parser.add_argument("--silent", action="store_true", help="Spustí bezobslužnú inštaláciu bez GUI.")
    parser.add_argument("--uninstall", action="store_true", help="Odstráni lokálnu inštaláciu CodeUp.")
    parser.add_argument("--target", default="", help="Vlastný cieľový priečinok inštalácie.")
    parser.add_argument("--no-shortcuts", action="store_true", help="Nevytvárať skratky na Ploche a v Štart menu.")
    parser.add_argument("--skip-deps", action="store_true", help="Preskočiť inštaláciu závislostí cez pip.")
    return parser.parse_args(argv)


def _ensure_app_ico() -> Path | None:
    try:
        from src.gui.theme.app_icon import generate_app_ico

        return generate_app_ico(ROOT)
    except (ImportError, OSError, RuntimeError, ValueError):
        fallback = ROOT / "src" / "gui" / "icons" / "codeup_app.ico"
        return fallback if fallback.is_file() else None


def _run_silent(args: argparse.Namespace) -> int:
    target_dir = Path(args.target).resolve() if args.target else default_install_dir()
    if args.uninstall:
        res = uninstall_local(target_dir)
        return 0 if res.is_ok else 1
    _ensure_app_ico()
    options = InstallOptions(
        source_root=ROOT,
        install_dir=target_dir,
        create_desktop_shortcut=not args.no_shortcuts,
        create_start_menu_shortcut=not args.no_shortcuts,
        install_dependencies=not args.skip_deps,
    )
    res = install_local(options)
    return 0 if res.is_ok else 1


def _run_tkinter_gui(initial_dir: Path) -> int:
    import tkinter as tk
    from tkinter import filedialog, messagebox

    ico_path = _ensure_app_ico()
    win = tk.Tk()
    win.title("Inštalátor CodeUp")
    win.geometry("540x290")
    win.configure(bg="#1E222A")
    if os.name == "nt" and ico_path is not None and ico_path.is_file():
        try:
            win.iconbitmap(str(ico_path))
        except tk.TclError:
            pass

    dir_var = tk.StringVar(value=str(initial_dir))
    desktop_var = tk.BooleanVar(value=True)
    start_var = tk.BooleanVar(value=True)
    launch_var = tk.BooleanVar(value=True)
    status_var = tk.StringVar(value="Pripravené na inštaláciu do AppData/Local.")

    def browse() -> None:
        chosen = filedialog.askdirectory(initialdir=dir_var.get(), title="Vyberte priečinok inštalácie")
        if chosen:
            dir_var.set(chosen)

    def do_install() -> None:
        opts = InstallOptions(
            source_root=ROOT,
            install_dir=Path(dir_var.get()),
            create_desktop_shortcut=desktop_var.get(),
            create_start_menu_shortcut=start_var.get(),
        )
        res = install_local(opts, on_progress=lambda msg: (status_var.set(msg), win.update_idletasks()))
        if res.is_fail:
            messagebox.showerror("Chyba inštalácie", res.error or "Inštalácia zlyhala.")
            return
        installed = res.unwrap()
        messagebox.showinfo("Hotovo", f"CodeUp bol nainštalovaný do:\n{installed.install_dir}")
        if launch_var.get():
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            subprocess.Popen([str(installed.venv_pythonw), str(installed.launcher_path)], cwd=str(installed.install_dir), creationflags=flags)
        win.destroy()

    def do_uninstall() -> None:
        res = uninstall_local(Path(dir_var.get()))
        if res.is_fail:
            messagebox.showerror("Chyba odinštalácie", res.error or "Odinštalácia zlyhala.")
            return
        status_var.set("Inštalácia bola odstránená.")

    fg, bg = "#E6EAF2", "#1E222A"
    tk.Label(win, text="Cieľový priečinok inštalácie (AppData/Local):", fg=fg, bg=bg).pack(anchor="w", padx=14, pady=(14, 4))
    row = tk.Frame(win, bg=bg)
    row.pack(fill="x", padx=14)
    tk.Entry(row, textvariable=dir_var, bg="#171A21", fg=fg, insertbackground=fg).pack(side="left", fill="x", expand=True)
    tk.Button(row, text="Prehľadávať", command=browse, bg="#252A34", fg=fg).pack(side="left", padx=(6, 0))
    tk.Checkbutton(win, text="Vytvoriť skratku na Ploche", variable=desktop_var, fg=fg, bg=bg, selectcolor="#171A21").pack(anchor="w", padx=14, pady=(10, 0))
    tk.Checkbutton(win, text="Vytvoriť skratku v Štart menu", variable=start_var, fg=fg, bg=bg, selectcolor="#171A21").pack(anchor="w", padx=14)
    tk.Checkbutton(win, text="Spustiť CodeUp po dokončení", variable=launch_var, fg=fg, bg=bg, selectcolor="#171A21").pack(anchor="w", padx=14)
    tk.Label(win, textvariable=status_var, fg="#9AA4B2", bg=bg).pack(anchor="w", padx=14, pady=(12, 8))
    btns = tk.Frame(win, bg=bg)
    btns.pack(fill="x", padx=14, pady=(6, 12))
    tk.Button(btns, text="Inštalovať CodeUp", command=do_install, bg="#3B82F6", fg="#FFFFFF").pack(side="left")
    tk.Button(btns, text="Odinštalovať", command=do_uninstall, bg="#DC2626", fg="#FFFFFF").pack(side="left", padx=8)
    tk.Button(btns, text="Zavrieť", command=win.destroy, bg="#252A34", fg=fg).pack(side="right")
    win.mainloop()
    return 0


def main(argv: list[str] | None = None) -> int:
    """Vstupný bod lokálneho inštalátora CodeUp."""
    args = _parse_args(argv if argv is not None else sys.argv[1:])
    if args.silent or args.uninstall:
        return _run_silent(args)
    target = Path(args.target).resolve() if args.target else default_install_dir()
    return _run_tkinter_gui(target)


if __name__ == "__main__":
    raise SystemExit(main())
