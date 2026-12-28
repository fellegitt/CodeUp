# Výsledky testovacej sady CodeUp

Spustené: 2026-12-28 14:24:50
Celkový počet testovacích súborov: 32
Počet dávok: 7

## Priebežné výsledky po dávkach

### Dávka 1/7 — FAIL (exit=1)
Súbory: tests/test_app_state_and_installer.py, tests/test_architecture_guards.py, tests/test_audit_fixes.py, tests/test_auto_repair.py, tests/test_block_parser.py

```text
........FFFF.......F....F..................................              [100%]
================================== FAILURES ===================================
______________________ test_domain_and_utils_have_no_io _______________________
tests\test_architecture_guards.py:355: in test_domain_and_utils_have_no_io
    assert not errors, "\n".join(errors)
E   AssertionError: src/utils/path_utils.py: zakázaný I/O import 'os'
E   assert not ["src/utils/path_utils.py: zakázaný I/O import 'os'"]
______________________________ test_sloc_limits _______________________________
tests\test_architecture_guards.py:440: in test_sloc_limits
    assert not errors, "\n".join(errors)
E   AssertionError: src/bootstrap.py:build_app_container: 57 SLOC vyžaduje # FUNCTION-EXCEPTION:
E     src/gui/dialogs/test_runner_dialog.py:TestRunnerDialog._build_ui: 45 SLOC vyžaduje # FUNCTION-EXCEPTION:
E     src/gui/dialogs/wip_dialog.py:WipDialog._build_ui: 41 SLOC vyžaduje # FUNCTION-EXCEPTION:
E     src/gui/main_window/events.py: 694 SLOC > 600 (HARD FAIL)
E     src/gui/main_window/events.py:MainWindowController.handle_open_settings_dialog: 47 SLOC vyžaduje # FUNCTION-EXCEPTION:
E     src/gui/main_window/events.py:MainWindowController._apply_loop_result: 111 SLOC > 60 (HARD FAIL)
E     src/repositories/config_repo.py:serialize_project_config: 54 SLOC vyžaduje # FUNCTION-EXCEPTION:
E     src/repositories/error_log_repo.py:ErrorLogRepository.record_error: 43 SLOC vyžaduje # FUNCTION-EXCEPTION:
E     src/repositories/global_config_repo.py:deserialize_global_config: 44 SLOC vyžaduje # FUNCTION-EXCEPTION:
E     src/repositories/wip_repo.py: 412 SLOC vyžaduje # SLOC-EXCEPTION:
E     src/services/block_parser.py:_parse_blocks: 48 SLOC vyžaduje # FUNCTION-EXCEPTION:
E     src/services/block_parser.py:_parse_json_delta: 46 SLOC vyžaduje # FUNCTION-EXCEPTION:
E     src/services/context_budgeter.py:build_budgeted_prompt: 44 SLOC vyžaduje # FUNCTION-EXCEPTION:
E     src/services/local_installer.py:install_local: 44 SLOC vyžaduje # FUNCTION-EXCEPTION:
E     src/services/prompt_splitter.py:split_budgeted_prompt: 41 SLOC vyžaduje # FUNCTION-EXCEPTION:
E     src/services/test_stream_runner.py:run_command_streaming: 85 SLOC > 60 (HARD FAIL)
E     src/services/wip_compiler.py:compact_wip_engine_state: 49 SLOC vyžaduje # FUNCTION-EXCEPTION:
E     src/services/wip_state_engine.py: 504 SLOC vyžaduje # SLOC-EXCEPTION:
E     src/services/wip_state_engine.py:_merge_engine_tasks: 47 SLOC vyžaduje # FUNCTION-EXCEPTION:
E     src/services/wip_state_engine.py:apply_engine_round: 99 SLOC > 60 (HARD FAIL)
E     src/workflows/loop_workflow.py: 888 SLOC > 600 (HARD FAIL)
E     src/workflows/loop_workflow.py:LoopWorkflow._create_backup_manifest: 60 SLOC vyžaduje # FUNCTION-EXCEPTION:
E     src/workflows/loop_workflow.py:LoopWorkflow._record_patch_failure: 59 SLOC vyžaduje # FUNCTION-EXCEPTION:
E     src/workflows/loop_workflow.py:LoopWorkflow.execute_round: 200 SLOC > 60 (HARD FAIL)
E     src/workflows/loop_workflow.py:LoopWorkflow.rollback: 71 SLOC > 60 (HARD FAIL)
E     src/workflows/loop_workflow.py:LoopWorkflow.apply_turn_review_decisions: 62 SLOC > 60 (HARD FAIL)
E     src/workflows/pack_workflow.py:PackWorkflow.pack_prompt: 105 SLOC > 60 (HARD FAIL)
E     src/workflows/project_workflow.py:ProjectWorkflow.save_settings: 44 SLOC vyžaduje # FUNCTION-EXCEPTION:
E     src/workflows/verify_workflow.py:VerifyWorkflow.verify_all_streaming: 46 SLOC vyžaduje # FUNCTION-EXCEPTION:
E   assert not ['src/bootstrap.py:build_app_container: 57 SLOC vyžaduje # FUNCTION-EXCEPTION:', 'src/gui/dialogs/test_runner_dialog.p...N-EXCEPTION:', 'src/gui/main_window/events.py:MainWindowController._apply_loop_result: 111 SLOC > 60 (HARD FAIL)', ...]
___________________________ test_max_nesting_level ____________________________
tests\test_architecture_guards.py:457: in test_max_nesting_level
    assert not errors, "\n".join(errors)
E   AssertionError: src/gui/main_window/events.py:MainWindowController._on_background_result: hĺbka vnorenia 4 > 3
E     src/gui/main_window/events.py:MainWindowController._apply_loop_result: hĺbka vnorenia 4 > 3
E     src/repositories/history_repo.py:HistoryRepository.read_records: hĺbka vnorenia 4 > 3
E     src/services/test_stream_runner.py:_prepare_streaming_args: hĺbka vnorenia 4 > 3
E     src/workflows/pack_workflow.py:PackWorkflow._collect_candidates: hĺbka vnorenia 4 > 3
E   assert not ['src/gui/main_window/events.py:MainWindowController._on_background_result: hĺbka vnorenia 4 > 3', 'src/gui/main_windo...g_args: hĺbka vnorenia 4 > 3', 'src/workflows/pack_workflow.py:PackWorkflow._collect_candidates: hĺbka vnorenia 4 > 3']
________________________ test_forbidden_code_patterns _________________________
tests\test_architecture_guards.py:479: in test_forbidden_code_patterns
    assert not errors, "\n".join(errors)
E   AssertionError: src/gui/components/clipboard_io.py:124: zakázaný silent pass v except
E     src/gui/components/clipboard_io.py:131: zakázaný silent pass v except
E     src/repositories/error_log_repo.py:228: zakázaný silent pass v except
E   assert not ['src/gui/components/clipboard_io.py:124: zakázaný silent pass v except', 'src/gui/components/clipboard_io.py:131: zakázaný silent pass v except', 'src/repositories/error_log_repo.py:228: zakázaný silent pass v except']
_______ test_main_window_controller_budget_timer_signal_and_turn_review _______
tests\test_audit_fixes.py:286: in test_main_window_controller_budget_timer_signal_and_turn_review
    controller._update_budget_meter()
src\gui\main_window\events.py:586: in _update_budget_meter
    self.container.task_runner.submit(_calc, on_done=self.signals.budget_result_ready.emit)
tests\test_audit_fixes.py:193: in submit
    val = fn(SimpleNamespace(is_cancelled=False))
          ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
src\gui\main_window\events.py:578: in _calc
    used_tokens = estimate.used_tokens
                  ^^^^^^^^^^^^^^^^^^^^
E   AttributeError: 'tuple' object has no attribute 'used_tokens'
______ test_project_workflow_regenerate_map_applies_effective_blacklist _______
tests\test_audit_fixes.py:514: in test_project_workflow_regenerate_map_applies_effective_blacklist
    assert "glob_skip.tmp" in map_override
E   AssertionError: assert 'glob_skip.tmp' in '# Mapa projektu (deterministický výstup, zoradené podľa cesty)\nsrc/keep.py\n'
============================== warnings summary ===============================
tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/components/browser_paster.py: 290 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/components/browser_paster.py:BrowserPaster.__init__: 33 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/components/browser_paster.py:BrowserPaster.start_paste: 34 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/components/clipboard_io.py: 215 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/components/clipboard_io.py:_extract_json_dict: 26 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/components/collapsible_sidebar.py:CollapsibleSidebar._build_ui: 39 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/components/file_tree.py: 252 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/components/file_tree.py:FileTreePanel._build_ui: 29 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/components/file_tree.py:FileTreePanel.set_files: 27 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/components/screenshot_strip.py:save_screenshot_webp: 36 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/components/screenshot_strip.py:ScreenshotStrip._make_thumb_card: 34 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/dialogs/settings_dialog.py:SettingsDialog._handle_save: 37 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/dialogs/settings_global_tab.py:SettingsGlobalTab._build_ui: 26 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/dialogs/settings_global_tab.py:SettingsGlobalTab._build_form: 32 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/dialogs/settings_global_tab.py:SettingsGlobalTab.collect_global_config: 28 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/dialogs/settings_project_tab.py: 224 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/dialogs/settings_project_tab.py:SettingsProjectTab._build_ui: 32 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/dialogs/settings_project_tab.py:SettingsProjectTab._build_form: 34 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/dialogs/settings_system_tab.py:SettingsSystemTab._build_ui: 27 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/dialogs/turn_review_dialog.py: 215 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/dialogs/turn_review_dialog.py:TurnReviewDialog._build_question_card: 30 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/dialogs/turn_review_dialog.py:TurnReviewDialog._build_bottom_bar: 29 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/dialogs/wip_dialog.py: 202 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/dialogs/wip_dialog.py:WipDialog.set_tasks: 27 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/main_window/events.py:MainWindowController.__init__: 35 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/gui/main_window/events.py:MainWindowController._on_background_result: 38 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/main.py:install_error_hooks: 28 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/main.py:main: 27 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/repositories/config_repo.py: 217 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/repositories/config_repo.py:deserialize_project_config: 33 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/repositories/fs_atomic.py: 205 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/repositories/fs_atomic.py:atomic_write_manifest: 26 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/repositories/fs_atomic.py:_check_single_rollback_entry: 29 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/repositories/history_repo.py:HistoryRepository.append_round_audit: 29 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/repositories/project_fs_repo.py: 332 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/repositories/wip_repo.py:deserialize_wip_engine_state: 31 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/block_parser.py: 305 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/block_parser.py:_parse_replace_block: 28 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/block_parser.py:_parse_questions: 28 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/command_runner.py: 237 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/command_runner.py:_execute_with_cancel: 33 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/command_runner.py:_execute_subprocess: 33 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/context_budgeter.py: 237 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/context_budgeter.py:_try_pack: 31 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/local_installer.py: 224 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/local_installer.py:_create_windows_shortcut: 28 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/patch_planner.py: 212 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/patch_planner.py:_apply_operation: 33 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/patch_planner.py:plan_patch: 35 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/project_detector.py: 209 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/project_detector.py:build_project_profile: 26 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/project_mapper.py: 234 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/project_mapper.py:_iter_supported_files: 27 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/prompt_renderer.py: 247 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/prompt_splitter.py: 330 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/prompt_splitter.py:split_prompt_context: 39 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/prompt_splitter.py:estimate_pack_budget: 40 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/prompt_splitter.py:split_header_by_sections: 26 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/prompt_splitter.py:split_file_by_lines: 31 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/prompt_splitter.py:_pack_ordered_blocks: 32 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/test_stream_runner.py:_emit_line_progress: 38 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/wip_compiler.py:compile_wip_txt: 26 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/services/wip_state_engine.py:apply_verify_report_to_engine: 37 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/workflows/loop_workflow.py:_to_engine_tasks: 29 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/workflows/loop_workflow.py:_write_pre_compact_backup: 30 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/workflows/loop_workflow.py:_check_entry_conflict: 36 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/workflows/loop_workflow.py:LoopWorkflow.check_startup_transaction: 27 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/workflows/loop_workflow.py:LoopWorkflow._apply_files_with_manifest: 28 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/workflows/pack_workflow.py: 355 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/workflows/pack_workflow.py:_validate_safe_rel_path: 28 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/workflows/pack_workflow.py:PackWorkflow._collect_candidates: 26 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/workflows/project_workflow.py: 237 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/workflows/project_workflow.py:regenerate_map: 26 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/workflows/project_workflow.py:ProjectWorkflow.open_project: 27 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/workflows/verify_workflow.py: 218 SLOC (varovanie nad 200)
    warnings.warn(msg, UserWarning, stacklevel=1)

tests/test_architecture_guards.py::test_sloc_limits
  D:\Dev\CodeUp\tests\test_architecture_guards.py:439: UserWarning: src/workflows/verify_workflow.py:VerifyWorkflow.collect_failed_files: 28 SLOC (upozornenie nad 25)
    warnings.warn(msg, UserWarning, stacklevel=1)

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
=========================== short test summary info ===========================
FAILED tests/test_architecture_guards.py::test_domain_and_utils_have_no_io - ...
FAILED tests/test_architecture_guards.py::test_sloc_limits - AssertionError: ...
FAILED tests/test_architecture_guards.py::test_max_nesting_level - AssertionE...
FAILED tests/test_architecture_guards.py::test_forbidden_code_patterns - Asse...
FAILED tests/test_audit_fixes.py::test_main_window_controller_budget_timer_signal_and_turn_review
FAILED tests/test_audit_fixes.py::test_project_workflow_regenerate_map_applies_effective_blacklist
6 failed, 53 passed, 76 warnings in 19.80s
```

### Dávka 2/7 — FAIL (exit=1)
Súbory: tests/test_browser_paster.py, tests/test_context_budgeter.py, tests/test_domain.py, tests/test_error_log_repo.py, tests/test_global_config_repo.py

```text
...................F................                                     [100%]
================================== FAILURES ===================================
______________________ test_constants_and_default_paths _______________________
tests\test_domain.py:61: in test_constants_and_default_paths
    assert OVERVIEW_DOC_PATH == ".codeup/docs/OVERVIEW.md"
E   AssertionError: assert 'docs/OVERVIEW.md' == '.codeup/docs/OVERVIEW.md'
E     
E     - .codeup/docs/OVERVIEW.md
E     ? --------
E     + docs/OVERVIEW.md
=========================== short test summary info ===========================
FAILED tests/test_domain.py::test_constants_and_default_paths - AssertionErro...
1 failed, 35 passed in 1.14s
```

### Dávka 3/7 — FAIL (exit=1)
Súbory: tests/test_gui_components_and_dialogs.py, tests/test_gui_main_window_and_entry.py, tests/test_gui_smoke.py, tests/test_gui_step2_dialogs_and_controller.py, tests/test_gui_step8.py

```text
..............F.FFFF....                                                 [100%]
================================== FAILURES ===================================
______________ test_controller_clipboard_scan_and_create_project ______________
tests\test_gui_step2_dialogs_and_controller.py:67: in test_controller_clipboard_scan_and_create_project
    signals.clipboard_scan_toggled.emit(True)
    ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
E   AttributeError: 'MainWindowSignals' object has no attribute 'clipboard_scan_toggled'
__________ test_controller_active_bg_ops_and_auto_stop_on_pack_error __________
tests\test_gui_step2_dialogs_and_controller.py:123: in test_controller_active_bg_ops_and_auto_stop_on_pack_error
    assert ctrl._auto_mode_enabled is False
E   assert True is False
E    +  where True = <src.gui.main_window.events.MainWindowController object at 0x000001BB3A9D8380>._auto_mode_enabled
------------------------------ Captured log call ------------------------------
WARNING  src.gui.main_window.events:events.py:820 Operácia zlyhala: Chyba balenia
________ test_controller_apply_pack_result_attaches_existing_binaries _________
tests\test_gui_step2_dialogs_and_controller.py:135: in test_controller_apply_pack_result_attaches_existing_binaries
    from src.domain.models_project import ContextBundle
E   ImportError: cannot import name 'ContextBundle' from 'src.domain.models_project' (D:\Dev\CodeUp\src\domain\models_project.py)
_____ test_controller_prepare_fix_prompt_includes_wip_state_failed_tasks ______
tests\test_gui_step2_dialogs_and_controller.py:187: in test_controller_prepare_fix_prompt_includes_wip_state_failed_tasks
    monkeypatch.setattr(container.wip_workflow, "load_state", lambda: Result.fail("Prázdne"))
<string>:16: in __setattr__
    ???
E   TypeError: super(type, obj): obj (instance of WipWorkflow) is not an instance or subtype of type (WipWorkflow).
____________________ test_controller_turn_review_outcomes _____________________
tests\test_gui_step2_dialogs_and_controller.py:246: in test_controller_turn_review_outcomes
    loop_res = LoopResult(
E   TypeError: LoopResult.__init__() missing 2 required positional arguments: 'iter_name' and 'validation_level'
=========================== short test summary info ===========================
FAILED tests/test_gui_step2_dialogs_and_controller.py::test_controller_clipboard_scan_and_create_project
FAILED tests/test_gui_step2_dialogs_and_controller.py::test_controller_active_bg_ops_and_auto_stop_on_pack_error
FAILED tests/test_gui_step2_dialogs_and_controller.py::test_controller_apply_pack_result_attaches_existing_binaries
FAILED tests/test_gui_step2_dialogs_and_controller.py::test_controller_prepare_fix_prompt_includes_wip_state_failed_tasks
FAILED tests/test_gui_step2_dialogs_and_controller.py::test_controller_turn_review_outcomes
5 failed, 19 passed in 2.61s
```

### Dávka 4/7 — FAIL (exit=1)
Súbory: tests/test_gui_theme_and_clipboard.py, tests/test_imports.py, tests/test_loop_workflow.py, tests/test_path_normalization_regression.py, tests/test_project_detector_and_mapper.py

```text
.........................F.F.........                                    [100%]
================================== FAILURES ===================================
________ test_repair_planner_ignores_windows_and_posix_absolute_paths _________
tests\test_path_normalization_regression.py:20: in test_repair_planner_ignores_windows_and_posix_absolute_paths
    assert extracted == ("src/services/repair_planner.py",)
E   AssertionError: assert ('codeup/out/...r_planner.py') == ('src/service..._planner.py',)
E     
E     At index 0 diff: 'codeup/out/prompt_01.txt' != 'src/services/repair_planner.py'
E     Left contains one more item: 'src/services/repair_planner.py'
E     Use -v to get more diff
____ test_verify_workflow_collect_failed_files_converts_project_abs_paths _____
tests\test_path_normalization_regression.py:49: in test_verify_workflow_collect_failed_files_converts_project_abs_paths
    wip = (WipTask(id="1", title="T", status=WipStatus.TEST_FAILED, files=("src/a.py",)),)
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
E   TypeError: WipTask.__init__() got an unexpected keyword argument 'id'
=========================== short test summary info ===========================
FAILED tests/test_path_normalization_regression.py::test_repair_planner_ignores_windows_and_posix_absolute_paths
FAILED tests/test_path_normalization_regression.py::test_verify_workflow_collect_failed_files_converts_project_abs_paths
2 failed, 35 passed in 2.57s
```

### Dávka 5/7 — FAIL (exit=1)
Súbory: tests/test_prompt_splitter_and_renderer.py, tests/test_repositories.py, tests/test_response_and_patch.py, tests/test_settings_and_turn_review.py, tests/test_step10_clipboard_auto_compact.py

```text
...........................F..............                               [100%]
================================== FAILURES ===================================
_____________ test_config_blacklist_and_rules_instruction_scopes ______________
tests\test_repositories.py:281: in test_config_blacklist_and_rules_instruction_scopes
    assert any("VS Code ikonky" in item.content and "sivá" in item.content for item in bundle.system_instructions)
E   assert False
E    +  where False = any(<generator object test_config_blacklist_and_rules_instruction_scopes.<locals>.<genexpr> at 0x000001624B91F370>)
=========================== short test summary info ===========================
FAILED tests/test_repositories.py::test_config_blacklist_and_rules_instruction_scopes
1 failed, 41 passed in 1.78s
```

### Dávka 6/7 — FAIL (exit=1)
Súbory: tests/test_step1_verify_binary_wip.py, tests/test_step2_security_and_manifest.py, tests/test_test_runner_dialog.py, tests/test_utils.py, tests/test_wip_engine_v2.py

```text
............................F.........                                   [100%]
================================== FAILURES ===================================
_________________ test_text_utils_newlines_emoji_and_sections _________________
tests\test_utils.py:112: in test_text_utils_newlines_emoji_and_sections
    assert sanitize_text("  a \r\n  b \U0001F680  \r\n") == "  a\n  b"
E   AssertionError: assert 'a\n  b' == '  a\n  b'
E     
E     -   a
E     + a
E         b
============================== warnings summary ===============================
src\gui\dialogs\test_runner_dialog.py:26
  D:\Dev\CodeUp\src\gui\dialogs\test_runner_dialog.py:26: PytestCollectionWarning: cannot collect test class 'TestRunnerDialog' because it has a __init__ constructor (from: tests/test_test_runner_dialog.py)
    class TestRunnerDialog(QDialog):

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
=========================== short test summary info ===========================
FAILED tests/test_utils.py::test_text_utils_newlines_emoji_and_sections - Ass...
1 failed, 37 passed, 1 warning in 1.11s
```

### Dávka 7/7 — FAIL (exit=1)
Súbory: tests/test_wip_state_and_questionnaire.py, tests/test_workflows_integration.py

```text
..F.....FF..F.                                                           [100%]
================================== FAILURES ===================================
________________ test_apply_verify_report_success_and_failure _________________
tests\test_wip_state_and_questionnaire.py:126: in test_apply_verify_report_success_and_failure
    assert "skrátených" in failed_state.last_verify.error_output
                           ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
E   AttributeError: 'TestResult' object has no attribute 'error_output'
___ test_engine_verify_report_distinguishes_unconfigured_failed_and_passed ____
tests\test_wip_state_and_questionnaire.py:412: in test_engine_verify_report_distinguishes_unconfigured_failed_and_passed
    assert failed_1.pending_repair.affected_files == ("src/services/wip_state_engine.py",)
E   AssertionError: assert ('src/service...ts/test_x.py') == ('src/service...e_engine.py',)
E     
E     Left contains one more item: 'tests/test_x.py'
E     Use -v to get more diff
_____ test_e2e_pack_workflow_context_budgeter_round_increment_and_binary ______
tests\test_workflows_integration.py:81: in test_e2e_pack_workflow_context_budgeter_round_increment_and_binary
    assert pack2.unwrap().round_number == 2
E   AssertionError: assert 1 == 2
E    +  where 1 = PackResult(bundle=BudgetedPromptResult(parts=(PromptPart(filename='prompt1.txt', index=1, content='## SYSTEM_LOCKED_IN...ontext0/.codeup/prompt.txt'), attached_binary_files=(), dropped_files=(), warnings=(), round_number=1, is_repair=False).round_number
E    +    where PackResult(bundle=BudgetedPromptResult(parts=(PromptPart(filename='prompt1.txt', index=1, content='## SYSTEM_LOCKED_IN...ontext0/.codeup/prompt.txt'), attached_binary_files=(), dropped_files=(), warnings=(), round_number=1, is_repair=False) = unwrap()
E    +      where unwrap = Result(is_ok=True, value=PackResult(bundle=BudgetedPromptResult(parts=(PromptPart(filename='prompt1.txt', index=1, con...attached_binary_files=(), dropped_files=(), warnings=(), round_number=1, is_repair=False), error=None, error_code=None).unwrap
______________ test_e2e_project_refresh_map_and_verify_workflow _______________
tests\test_workflows_integration.py:195: in test_e2e_project_refresh_map_and_verify_workflow
    assert verified.report.passed is True
E   assert False is True
E    +  where False = VerifyReport(exit_code=2, command='D:\\Dev\\CodeUp\\.venv\\Scripts\\python.exe -m pytest --noconftest -q tests/test_ca...lection !!!!!!!!!!!!!!!!!!!!\n1 error in 0.28s", duration_sec=2.7566203999995196, failed_tests=('tests/test_calc.py',)).passed
E    +    where VerifyReport(exit_code=2, command='D:\\Dev\\CodeUp\\.venv\\Scripts\\python.exe -m pytest --noconftest -q tests/test_ca...lection !!!!!!!!!!!!!!!!!!!!\n1 error in 0.28s", duration_sec=2.7566203999995196, failed_tests=('tests/test_calc.py',)) = VerifyResult(report=VerifyReport(exit_code=2, command='D:\\Dev\\CodeUp\\.venv\\Scripts\\python.exe -m pytest --noconft...rror in 0.28s", failed_tests=('tests/test_calc.py',)), round_number=1, questionnaire_submissions=(), schema_version=1)).report
=========================== short test summary info ===========================
FAILED tests/test_wip_state_and_questionnaire.py::test_apply_verify_report_success_and_failure
FAILED tests/test_wip_state_and_questionnaire.py::test_engine_verify_report_distinguishes_unconfigured_failed_and_passed
FAILED tests/test_workflows_integration.py::test_e2e_pack_workflow_context_budgeter_round_increment_and_binary
FAILED tests/test_workflows_integration.py::test_e2e_project_refresh_map_and_verify_workflow
4 failed, 10 passed in 3.95s
```

## Finálny súhrn

- Stav: FAIL (7 zlyhaných dávok)
- Úspešné dávky: 0/7
- Zlyhané dávky: 7/7
