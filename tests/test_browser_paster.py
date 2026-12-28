from __future__ import annotations
#FP: [V3|test:C] | Deterministické unit testy BrowserPaster, profilov Gemini/AI Studio a čerstvého balíka.

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from PySide6.QtWidgets import QApplication, QMessageBox

from src.domain.constants import DEFAULT_AI_STUDIO_URL, DEFAULT_GEMINI_URL
from src.domain.enums import PromptTarget
from src.domain.models_project import AiTargetProfile, GlobalConfig, build_ai_target_profile
from src.domain.result import Result
from src.gui.components.browser_paster import BrowserPaster, MANUAL_PASTE_MSG, PasteState, compute_bundle_sha256
from src.gui.main_window.events import MainWindowController
from src.gui.main_window.signals import MainWindowSignals


class _FakeClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _FakeWin32Adapter:
    def __init__(self, available: bool = True) -> None:
        self.available = available
        self.hwnd = 0
        self.title = ""
        self.modifiers_pressed = False
        self.sent_count = 0
        self.send_result = True

    def is_available(self) -> bool:
        return self.available

    def get_foreground_window(self) -> tuple[int, str]:
        return (self.hwnd, self.title)

    def are_modifiers_pressed(self) -> bool:
        return self.modifiers_pressed

    def send_ctrl_v(self) -> bool:
        self.sent_count += 1
        return self.send_result


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if isinstance(app, QApplication):
        return app
    return QApplication([])


def _make_paster(
    adapter: _FakeWin32Adapter,
    clock: _FakeClock,
    clip_state: dict[str, str],
    opened_urls: list[str],
    ignored_hwnd: int = 10,
) -> BrowserPaster:
    def _writer(text: str, paths: tuple[Path, ...] | list[Path]) -> Result[int]:
        clip_state["hash"] = compute_bundle_sha256(text=text, file_paths=paths)
        return Result.ok(1)

    return BrowserPaster(
        adapter=adapter,
        url_opener=lambda url: (opened_urls.append(url) or True),
        clock=clock,
        clipboard_writer=_writer,
        clipboard_hash_reader=lambda: clip_state["hash"],
        ignored_hwnd_provider=lambda: ignored_hwnd,
    )


def test_browser_paster_success_flow() -> None:
    _ensure_qapp()
    adapter = _FakeWin32Adapter()
    clock = _FakeClock()
    clip_state = {"hash": ""}
    opened: list[str] = []
    manual_msgs: list[str] = []
    done_msgs: list[str] = []
    paster = _make_paster(adapter, clock, clip_state, opened)
    paster.manual_paste_required.connect(manual_msgs.append)
    paster.paste_completed.connect(done_msgs.append)

    profile = build_ai_target_profile(PromptTarget.GEMINI)
    res = paster.start_paste(profile, text="novy prompt")
    assert res.is_ok
    assert opened == [DEFAULT_GEMINI_URL]
    assert paster.last_expected_hash == clip_state["hash"]
    assert paster.state == PasteState.WAIT_WINDOW

    # Ignoruje vlastné okno CodeUp
    adapter.hwnd, adapter.title = 10, "CodeUp - Gemini"
    paster.tick()
    assert paster.state == PasteState.WAIT_WINDOW

    # Nájde okno prehliadača Gemini
    adapter.hwnd, adapter.title = 42, "Google Gemini - Chrome"
    paster.tick()
    assert paster.state == PasteState.WAIT_DELAY

    # Pred uplynutím paste_delay_ms (4.0 s) ešte neposiela kláves
    clock.advance(3.5)
    paster.tick()
    assert adapter.sent_count == 0

    # Po uplynutí paste_delay_ms odošle výhradne jeden Ctrl+V
    clock.advance(0.6)
    paster.tick()
    assert adapter.sent_count == 1
    assert paster.state == PasteState.COMPLETED
    assert not manual_msgs
    assert len(done_msgs) == 1


def test_browser_paster_aborts_on_window_change() -> None:
    _ensure_qapp()
    adapter = _FakeWin32Adapter()
    clock = _FakeClock()
    clip_state = {"hash": ""}
    opened: list[str] = []
    manual_msgs: list[str] = []
    paster = _make_paster(adapter, clock, clip_state, opened)
    paster.manual_paste_required.connect(manual_msgs.append)

    profile = build_ai_target_profile(PromptTarget.GEMINI)
    paster.start_paste(profile, text="prompt")
    adapter.hwnd, adapter.title = 42, "Gemini - Browser"
    paster.tick()
    assert paster.state == PasteState.WAIT_DELAY

    # Používateľ prepol do iného okna
    adapter.hwnd, adapter.title = 99, "Iné okno"
    clock.advance(4.1)
    paster.tick()
    assert paster.state == PasteState.FAILED
    assert adapter.sent_count == 0
    assert manual_msgs and MANUAL_PASTE_MSG in manual_msgs[0]


def test_browser_paster_waits_for_released_modifier_key() -> None:
    _ensure_qapp()
    adapter = _FakeWin32Adapter()
    clock = _FakeClock()
    clip_state = {"hash": ""}
    opened: list[str] = []
    paster = _make_paster(adapter, clock, clip_state, opened)

    profile = build_ai_target_profile(PromptTarget.AI_STUDIO)
    paster.start_paste(profile, text="prompt")
    adapter.hwnd, adapter.title = 55, "Google AI Studio"
    adapter.modifiers_pressed = True
    paster.tick()
    clock.advance(4.1)
    paster.tick()
    assert paster.state == PasteState.WAIT_MODIFIERS
    assert adapter.sent_count == 0

    adapter.modifiers_pressed = False
    paster.tick()
    assert paster.state == PasteState.COMPLETED
    assert adapter.sent_count == 1


def test_browser_paster_aborts_on_clipboard_change() -> None:
    _ensure_qapp()
    adapter = _FakeWin32Adapter()
    clock = _FakeClock()
    clip_state = {"hash": ""}
    opened: list[str] = []
    manual_msgs: list[str] = []
    paster = _make_paster(adapter, clock, clip_state, opened)
    paster.manual_paste_required.connect(manual_msgs.append)

    paster.start_paste(build_ai_target_profile(PromptTarget.GEMINI), text="povodny")
    adapter.hwnd, adapter.title = 42, "Gemini"
    paster.tick()
    clip_state["hash"] = "zmeneny-hash"
    clock.advance(4.1)
    paster.tick()
    assert paster.state == PasteState.FAILED
    assert adapter.sent_count == 0
    assert manual_msgs and MANUAL_PASTE_MSG in manual_msgs[0]


def test_browser_paster_timeout() -> None:
    _ensure_qapp()
    adapter = _FakeWin32Adapter()
    clock = _FakeClock()
    clip_state = {"hash": ""}
    opened: list[str] = []
    manual_msgs: list[str] = []
    paster = _make_paster(adapter, clock, clip_state, opened)
    paster.manual_paste_required.connect(manual_msgs.append)

    profile = AiTargetProfile(name="Gemini", url=DEFAULT_GEMINI_URL, window_title_match="Gemini", timeout_sec=5)
    paster.start_paste(profile, text="prompt")
    clock.advance(5.1)
    paster.tick()
    assert paster.state == PasteState.FAILED
    assert adapter.sent_count == 0
    assert manual_msgs and MANUAL_PASTE_MSG in manual_msgs[0]


def test_browser_paster_cancel() -> None:
    _ensure_qapp()
    adapter = _FakeWin32Adapter()
    clock = _FakeClock()
    clip_state = {"hash": ""}
    opened: list[str] = []
    paster = _make_paster(adapter, clock, clip_state, opened)

    paster.start_paste(build_ai_target_profile(PromptTarget.GEMINI), text="prompt")
    paster.cancel()
    assert paster.state == PasteState.CANCELLED
    adapter.hwnd, adapter.title = 42, "Gemini"
    clock.advance(3.0)
    paster.tick()
    assert adapter.sent_count == 0


def test_browser_paster_unavailable_adapter_non_windows() -> None:
    _ensure_qapp()
    adapter = _FakeWin32Adapter(available=False)
    clock = _FakeClock()
    clip_state = {"hash": ""}
    opened: list[str] = []
    manual_msgs: list[str] = []
    paster = _make_paster(adapter, clock, clip_state, opened)
    paster.manual_paste_required.connect(manual_msgs.append)

    res = paster.start_paste(build_ai_target_profile(PromptTarget.AI_STUDIO), text="prompt")
    assert res.is_ok
    assert opened == [DEFAULT_AI_STUDIO_URL]
    assert adapter.sent_count == 0
    assert paster.state == PasteState.FAILED
    assert manual_msgs and MANUAL_PASTE_MSG in manual_msgs[0]


def test_ai_target_profiles_switch_gemini_vs_ai_studio() -> None:
    gemini = build_ai_target_profile(PromptTarget.GEMINI, gemini_url="https://gemini.example/app")
    studio = build_ai_target_profile(PromptTarget.AI_STUDIO, ai_studio_url="https://studio.example/")
    assert gemini.name == "Gemini"
    assert gemini.url == "https://gemini.example/app"
    assert gemini.window_title_match == "Gemini"
    assert gemini.paste_delay_ms == 4000
    assert gemini.timeout_sec == 20
    assert gemini.max_attachments == 10
    assert studio.name == "AI Studio"
    assert studio.url == "https://studio.example/"
    assert studio.window_title_match == "AI Studio"
    assert studio.paste_delay_ms == 4000
    assert studio.timeout_sec == 20
    assert studio.max_attachments == 10


def test_confirm_and_open_next_prompt_always_repacks_fresh(monkeypatch) -> None:
    _ensure_qapp()
    fake_ctrl = SimpleNamespace(
        view=SimpleNamespace(
            selected_prompt_target=lambda: PromptTarget.AI_STUDIO,
            set_retry_paste_enabled=MagicMock(),
        ),
        container=SimpleNamespace(
            project_workflow=SimpleNamespace(
                load_config=lambda: Result.ok(
                    SimpleNamespace(
                        gemini_url="https://gemini.example/app",
                        ai_studio_url="https://studio.example/",
                    )
                ),
                load_global_config=lambda: Result.ok(GlobalConfig(paste_delay_ms=5500)),
            )
        ),
        handle_pack=MagicMock(),
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *_a, **_kw: QMessageBox.StandardButton.Yes)

    profile = MainWindowController.resolve_target_profile(fake_ctrl)
    assert profile.name == "AI Studio"
    assert profile.url == "https://studio.example/"
    assert profile.paste_delay_ms == 5500

    MainWindowController.confirm_and_open_next_prompt(fake_ctrl, '{"ID":"T-1","codev_task_status":"COMPLETED"}')
    fake_ctrl.handle_pack.assert_called_once_with()

    MainWindowController.handle_retry_paste(fake_ctrl)
    assert fake_ctrl.handle_pack.call_count == 2
