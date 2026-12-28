from __future__ import annotations
#FP: [V3|ui:C] | Neblokujúci QTimer automat na otvorenie prehliadača a bezpečné vloženie cez Ctrl+V bez Enter.
#FD: id=ui.browser_paster | triggers=start_paste,tick,cancel | inputs=AiTargetProfile,payload,Win32AdapterProtocol | outputs=status_changed,manual_paste_required,paste_completed

import ctypes
import hashlib
import logging
import sys
import time
import webbrowser
from collections.abc import Callable, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QClipboard
from PySide6.QtWidgets import QApplication

from src.domain.models_project import AiTargetProfile
from src.domain.result import Result
from src.gui.components.clipboard_io import (
    copy_prompt_files_to_clipboard,
    copy_prompt_text_to_clipboard,
)

_LOG = logging.getLogger(__name__)
POLL_INTERVAL_MS = 200
MANUAL_PASTE_MSG = "Vlož ručne cez Ctrl+V"
_VK_SHIFT = 0x10
_VK_CONTROL = 0x11
_VK_MENU = 0x12
_VK_LWIN = 0x5B
_VK_RWIN = 0x5C
_VK_LSHIFT = 0xA0
_VK_RSHIFT = 0xA1
_VK_LCONTROL = 0xA2
_VK_RCONTROL = 0xA3
_VK_LMENU = 0xA4
_VK_RMENU = 0xA5
_VK_V = 0x56
_MODIFIER_VKS = (
    _VK_CONTROL,
    _VK_LCONTROL,
    _VK_RCONTROL,
    _VK_SHIFT,
    _VK_LSHIFT,
    _VK_RSHIFT,
    _VK_MENU,
    _VK_LMENU,
    _VK_RMENU,
    _VK_LWIN,
    _VK_RWIN,
)
_INPUT_KEYBOARD = 1
_KEYEVENTF_KEYUP = 0x0002


class PasteState(StrEnum):
    """Stavy neblokujúceho automatu vkladania do prehliadača."""

    IDLE = "idle"
    WAIT_WINDOW = "wait_window"
    WAIT_DELAY = "wait_delay"
    WAIT_MODIFIERS = "wait_modifiers"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    FAILED = "failed"


class Win32AdapterProtocol(Protocol):
    """Vymeniteľný adaptér pre čítanie popredného okna, modifikátorov a odoslanie Ctrl+V."""

    def is_available(self) -> bool: ...

    def get_foreground_window(self) -> tuple[int, str]: ...

    def are_modifiers_pressed(self) -> bool: ...

    def send_ctrl_v(self) -> bool: ...


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.c_ulong),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_ushort),
        ("wScan", ctypes.c_ushort),
        ("dwFlags", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("union", _INPUTUNION)]


def _load_user32() -> ctypes.WinDLL:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.SendInput.argtypes = [ctypes.c_uint, ctypes.POINTER(_INPUT), ctypes.c_int]
    user32.SendInput.restype = ctypes.c_uint
    return user32


class Win32BrowserAdapter:
    """Predvolený ctypes Win32 adaptér odosielajúci výhradne Ctrl+V bez Enter."""

    def is_available(self) -> bool:
        return sys.platform == "win32"

    def get_foreground_window(self) -> tuple[int, str]:
        if not self.is_available():
            return (0, "")
        user32 = _load_user32()
        hwnd = int(user32.GetForegroundWindow() or 0)
        if hwnd == 0:
            return (0, "")
        length = int(user32.GetWindowTextLengthW(hwnd))
        if length <= 0:
            return (hwnd, "")
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return (hwnd, buf.value)

    def are_modifiers_pressed(self) -> bool:
        if not self.is_available():
            return False
        user32 = _load_user32()
        return any((int(user32.GetAsyncKeyState(vk)) & 0x8000) != 0 for vk in _MODIFIER_VKS)

    def send_ctrl_v(self) -> bool:
        if not self.is_available():
            return False
        user32 = _load_user32()
        events = (
            _INPUT(type=_INPUT_KEYBOARD, union=_INPUTUNION(ki=_KEYBDINPUT(_VK_CONTROL, 0, 0, 0, 0))),
            _INPUT(type=_INPUT_KEYBOARD, union=_INPUTUNION(ki=_KEYBDINPUT(_VK_V, 0, 0, 0, 0))),
            _INPUT(type=_INPUT_KEYBOARD, union=_INPUTUNION(ki=_KEYBDINPUT(_VK_V, 0, _KEYEVENTF_KEYUP, 0, 0))),
            _INPUT(type=_INPUT_KEYBOARD, union=_INPUTUNION(ki=_KEYBDINPUT(_VK_CONTROL, 0, _KEYEVENTF_KEYUP, 0, 0))),
        )
        arr = (_INPUT * len(events))(*events)
        sent = int(user32.SendInput(len(events), ctypes.cast(arr, ctypes.POINTER(_INPUT)), ctypes.sizeof(_INPUT)))
        return sent == len(events)


def compute_bundle_sha256(text: str = "", file_paths: Sequence[Path] = ()) -> str:
    """Vypočíta deterministický SHA-256 hash odchádzajúceho balíka."""
    digest = hashlib.sha256()
    if file_paths:
        digest.update(b"URLS:")
        normalized = [str(Path(p).resolve()) for p in file_paths]
        digest.update("\n".join(normalized).encode("utf-8"))
        return digest.hexdigest()
    digest.update(b"TEXT:")
    digest.update(text.encode("utf-8"))
    return digest.hexdigest()


class BrowserPaster(QObject):
    """Stavový automat riadený cez QTimer (200 ms) pre bezpečné Ctrl+V do prehliadača."""

    status_changed = Signal(str)
    manual_paste_required = Signal(str)
    paste_completed = Signal(str)

    def __init__(
        self,
        adapter: Win32AdapterProtocol | None = None,
        url_opener: Callable[[str], bool] | None = None,
        clock: Callable[[], float] | None = None,
        clipboard: QClipboard | None = None,
        clipboard_writer: Callable[[str, Sequence[Path]], Result[int]] | None = None,
        clipboard_hash_reader: Callable[[], str] | None = None,
        ignored_hwnd_provider: Callable[[], int] | None = None,
        poll_interval_ms: int = POLL_INTERVAL_MS,
        on_register_outgoing_hash: Callable[[str], None] | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._adapter: Win32AdapterProtocol = adapter if adapter is not None else Win32BrowserAdapter()
        self._url_opener = url_opener if url_opener is not None else webbrowser.open
        self._clock = clock if clock is not None else time.monotonic
        self._clipboard = clipboard
        self._clipboard_writer = clipboard_writer
        self._clipboard_hash_reader = clipboard_hash_reader
        self._ignored_hwnd_provider = ignored_hwnd_provider
        self._on_register_outgoing_hash = on_register_outgoing_hash
        self._timer = QTimer(self)
        self._timer.setInterval(max(50, poll_interval_ms))
        self._timer.timeout.connect(self.tick)
        self._state = PasteState.IDLE
        self._profile: AiTargetProfile | None = None
        self._expected_hash = ""
        self._is_text_mode = False
        self._target_hwnd = 0
        self._ignored_hwnd = 0
        self._started_at = 0.0
        self._matched_at = 0.0

    @property
    def state(self) -> PasteState:
        """Aktuálny stav automatu."""
        return self._state

    @property
    def last_expected_hash(self) -> str:
        """SHA-256 posledného zaregistrovaného odchádzajúceho balíka."""
        return self._expected_hash

    def start_paste(
        self,
        profile: AiTargetProfile,
        *,
        text: str = "",
        file_paths: Sequence[Path] = (),
        ignored_hwnd: int = 0,
    ) -> Result[str]:
        """Zaregistruje hash, naplní schránku, otvorí URL a spustí bezpečné sledovanie okna."""
        self.cancel()
        paths = tuple(file_paths)
        self._is_text_mode = not bool(paths)
        self._expected_hash = compute_bundle_sha256(text=text, file_paths=paths)
        if self._on_register_outgoing_hash is not None:
            self._on_register_outgoing_hash(self._expected_hash)
            if self._is_text_mode and text:
                self._on_register_outgoing_hash(hashlib.sha256(text.encode("utf-8")).hexdigest())
        self._profile = profile
        self._target_hwnd = 0
        self._ignored_hwnd = ignored_hwnd or (self._ignored_hwnd_provider() if self._ignored_hwnd_provider else 0)
        write_res = self._write_clipboard(text, paths)
        if write_res.is_fail:
            return Result.fail(write_res.error or "Zápis do schránky zlyhal.", write_res.error_code or "CLIPBOARD_ERROR")
        if not self._url_opener(profile.url):
            self._fail_manual(f"Nepodarilo sa otvoriť {profile.name}. {MANUAL_PASTE_MSG}")
            return Result.fail(f"Nepodarilo sa otvoriť prehliadač pre {profile.url}.", "BROWSER_ERROR")
        if not self._adapter.is_available():
            self._fail_manual(f"Otvorené {profile.name}. {MANUAL_PASTE_MSG}")
            return Result.ok(self._expected_hash)
        self._started_at = self._clock()
        self._matched_at = 0.0
        self._state = PasteState.WAIT_WINDOW
        self.status_changed.emit(f"Čakám na okno {profile.name}...")
        self._timer.start()
        return Result.ok(self._expected_hash)

    def cancel(self) -> None:
        """Okamžite zastaví sledovanie okna bez odoslania akéhokoľvek klávesu."""
        was_active = self._timer.isActive()
        self._timer.stop()
        if was_active or self._state in (PasteState.WAIT_WINDOW, PasteState.WAIT_DELAY, PasteState.WAIT_MODIFIERS):
            self._state = PasteState.CANCELLED
            self.status_changed.emit("Automatické vloženie bolo zrušené.")

    def tick(self) -> None:
        """Jeden neblokujúci krok stavového automatu vyvolaný z QTimer."""
        if self._profile is None or self._state not in (PasteState.WAIT_WINDOW, PasteState.WAIT_DELAY, PasteState.WAIT_MODIFIERS):
            self._timer.stop()
            return
        if self._clock() - self._started_at >= self._profile.timeout_sec:
            self._fail_manual(f"Časový limit vypršal. {MANUAL_PASTE_MSG}")
            return
        if self._state == PasteState.WAIT_WINDOW:
            self._step_wait_window(self._profile)
            return
        if self._state == PasteState.WAIT_DELAY:
            self._step_wait_delay(self._profile)
            return
        self._step_wait_modifiers(self._profile)

    def _write_clipboard(self, text: str, paths: tuple[Path, ...]) -> Result[int]:
        if self._clipboard_writer is not None:
            return self._clipboard_writer(text, paths)
        if paths:
            return copy_prompt_files_to_clipboard(paths, clipboard=self._clipboard)
        return copy_prompt_text_to_clipboard(text, clipboard=self._clipboard)

    def _read_clipboard_hash(self) -> str:
        if self._clipboard_hash_reader is not None:
            return self._clipboard_hash_reader()
        target_clipboard = self._clipboard if self._clipboard is not None else QApplication.clipboard()
        if target_clipboard is None:
            return ""
        if self._is_text_mode:
            return compute_bundle_sha256(text=target_clipboard.text() or "")
        mime = target_clipboard.mimeData()
        urls = mime.urls() if mime is not None else []
        local_paths = [Path(u.toLocalFile()) for u in urls if u.toLocalFile()]
        return compute_bundle_sha256(file_paths=local_paths)

    def _title_matches(self, title: str, profile: AiTargetProfile) -> bool:
        return profile.window_title_match.lower() in title.lower()

    def _step_wait_window(self, profile: AiTargetProfile) -> None:
        hwnd, title = self._adapter.get_foreground_window()
        if hwnd == 0 or hwnd == self._ignored_hwnd:
            return
        if not self._title_matches(title, profile):
            return
        self._target_hwnd = hwnd
        self._matched_at = self._clock()
        self._state = PasteState.WAIT_DELAY
        self.status_changed.emit(f"Okno {profile.name} nájdené, čakám pred vložením...")

    def _verify_window_and_clipboard(self, profile: AiTargetProfile) -> bool:
        hwnd, title = self._adapter.get_foreground_window()
        if hwnd != self._target_hwnd or not self._title_matches(title, profile):
            self._fail_manual(f"Zmenené aktívne okno. {MANUAL_PASTE_MSG}")
            return False
        if self._read_clipboard_hash() != self._expected_hash:
            self._fail_manual(f"Schránka sa zmenila. {MANUAL_PASTE_MSG}")
            return False
        return True

    def _step_wait_delay(self, profile: AiTargetProfile) -> None:
        if not self._verify_window_and_clipboard(profile):
            return
        elapsed_ms = (self._clock() - self._matched_at) * 1000.0
        if elapsed_ms < profile.paste_delay_ms:
            return
        self._state = PasteState.WAIT_MODIFIERS
        self._step_wait_modifiers(profile)

    def _step_wait_modifiers(self, profile: AiTargetProfile) -> None:
        if not self._verify_window_and_clipboard(profile):
            return
        if self._adapter.are_modifiers_pressed():
            self.status_changed.emit("Čakám na uvoľnenie modifikačných kláves...")
            return
        if not self._verify_window_and_clipboard(profile):
            return
        hwnd, title = self._adapter.get_foreground_window()
        if hwnd != self._target_hwnd or not self._title_matches(title, profile):
            self._fail_manual(f"Zmenené aktívne okno. {MANUAL_PASTE_MSG}")
            return
        self._timer.stop()
        if not self._adapter.send_ctrl_v():
            self._fail_manual(f"Odoslanie Ctrl+V zlyhalo. {MANUAL_PASTE_MSG}")
            return
        self._state = PasteState.COMPLETED
        msg = f"Balík vložený do {profile.name} cez Ctrl+V. Skontroluj prílohy a odošli ručne."
        _LOG.info(msg)
        self.paste_completed.emit(msg)

    def _fail_manual(self, message: str) -> None:
        self._timer.stop()
        self._state = PasteState.FAILED
        _LOG.warning(message)
        self.manual_paste_required.emit(message)
