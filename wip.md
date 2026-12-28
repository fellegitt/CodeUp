# CodeUp WIP – Krok 3

## Stav kroku
- Krok 3: Štart cyklu, profily prehliadača (Gemini/AI Studio) a bezpečné Ctrl+V
- Stav: Implementované (čaká na ručný test v prehliadači a post-commit schválenie).

## Hotové zmeny
- `src/utils/path_utils.py`: Ochrana chránených ciest (.git, .codeup, .venv, venv), normalizácia Windows segmentov, zákaz symlinkov, validácia testovacích cieľov.
- `src/background/task_runner.py`: `CancelToken` rozšírený o register/unregister callbackov mimo zámku.
- `src/services/command_runner.py`: Podpora `cancel_token` a bezpečné ukončenie podprocesov cez Popen/terminate/kill.
- `src/services/patch_planner.py`: Prísne UTF-8 / UTF-8 BOM, zachovanie zmiešaných CRLF/LF cez `splitlines(keepends=True)`, jediný BOM, zákaz konfliktných operácií a symlinkov.
- `src/repositories/fs_atomic.py`: `sha256_bytes`, atomický zápis/čítanie, transakčný manifest a kontrola konfliktov.
- `src/workflows/verify_workflow.py`: `build_verify_commands` bez `shell=True`, bez dopĺňania používateľských príkazov AI príkazmi, prázdny zoznam testov vracia `exit_code=1`.
- `src/workflows/apply_workflow.py`: Preposielanie `project_root` do `plan_patch` a kontrola `cancel_token` pred zápisom.
- `src/gui/main_window/events.py`: Povinné potvrdenie `QMessageBox` v skeneri schránky a 300 ms debounce + výpočet tokenov mimo GUI vlákna.
- `src/repositories/project_fs_repo.py`: Pridaná validácia transakčného manifestu (`existed_before`, `operation`, `pre_hash`, `expected_post_hash`, `encoding`, `written`, `deleted`, `post_hash`, `transaction_status`), atomický zápis (temp + flush + fsync + validácia + `os.replace`), detekcia `ROLLBACK_CONFLICT` (vrátane pádu pri `written: false`) a kontrola symlink komponentov v `_resolve_safe`.
- `src/services/wip_state_engine.py`: Opravené `build_verify_report`, aby prázdny zoznam `TestResult` vracal `exit_code=1` (nikdy úspech).
- `src/workflows/pack_workflow.py`: Pridaná `mtime_ns + size_bytes` cache do `estimate_file_tokens` (s voliteľným `project_root`).
- `tests/arch_baseline.json`: Odstránený upravený súbor `src/gui/main_window/events.py` (zoznam sa iba zmenšuje).
- `tests/test_step2_security_and_manifest.py`: Nové deterministické unit testy pre prázdny zoznam testov, transakčný manifest, `ROLLBACK_CONFLICT`, symlinky a token cache.

## Problémy a resty
- [ ] Overiť zjednotenie manifest helperov medzi `src/repositories/project_fs_repo.py` a `src/repositories/fs_atomic.py` po zverejnení finálnych signatúr v ďalšom kroku.
- [ ] `src/gui/main_window/events.py` bol odstránený z `tests/arch_baseline.json`; pri ďalšej úprave skontrolovať jeho SLOC limit (200/400/600).
- [ ] Spustiť plnú overovaciu sadu `pytest -q` a `ruff check src tests` lokálne.

## Schválené odchýlky voči plan.md
- Kým nie je implementovaný Krok 3/4, `project_fs_repo.py` obsahuje samostatné `validate_manifest_payload` a `detect_rollback_conflicts`, aby sa zabránilo neovereným importom signatúr z `fs_atomic.py`.

## Hotové zmeny Kroku 3
- `src/domain/constants.py` a `src/domain/models_project.py`: pridaný `AiTargetProfile` a `build_ai_target_profile` pre Gemini a AI Studio (`name`, `url`, `window_title_match`, `paste_delay_ms`, `timeout_sec`, `max_attachments`).
- `src/gui/components/browser_paster.py`: neblokujúci `QTimer` stavový automat (200 ms polling bez `time.sleep`), SHA-256 registrácia pred zápisom do schránky, vymeniteľný `Win32AdapterProtocol`, `Win32BrowserAdapter` cez `ctypes` odosielajúci výhradne `Ctrl+V` bez `Enter`, bezpečný fallback mimo Windows.
- `src/gui/main_window/signals.py`, `view.py`, `events.py`: tlačidlo `Vložiť znova` (SVG `QToolButton`), aktualizované slovenské tooltipy pre `Štart (Ctrl+Shift+C)` a `Vložiť znova`, opravené prepínanie Gemini / AI Studio a `confirm_and_open_next_prompt` tak, aby sa vždy zostavil čerstvý balík.
- `tests/test_browser_paster.py`: deterministické unit testy s falošným Win32 adaptérom.

## Presný postup ručného testovania (plan.md Krok 3)
1. Spusti CodeUp, otvor projekt a vyber 2+ súbory (príp. prilož screenshot).
2. Prepni cieľ AI na **Gemini** a spusti **Štart** klikom aj klávesovou skratkou `Ctrl+Shift+C`: over, že sa otvorí Gemini, balík sa vloží cez `Ctrl+V` a **nikdy** sa neodošle `Enter`.
3. Prepni cieľ AI na **AI Studio** a spusti **Štart**: over, že sa otvorí AI Studio (nie Gemini).
4. Zopakuj štart a počas čakania (`paste_delay_ms`) prepni do iného okna (napr. editor): over, že sa neodošle žiadny kláves, zobrazí sa `Vlož ručne cez Ctrl+V` a aktivuje sa tlačidlo `Vložiť znova`.
5. Klikni `Vložiť znova`: over, že sa zostaví čerstvý balík a znova sa spustí bezpečné vloženie.

## Odpovede z post-commit dialógu
- (čaká na vyplnenie)

### Post-commit odpovede (2026-12-28 09:26:07)
- Preferovaný rozsah Kroku 3: Rozšírený
- Prioritné kontroly: Unit testy browser_paster
- Návrhy (Áno/Nie):
  - Zaviesť browser_paster.py s QTimer bez time.sleep: Áno
  - Pridať tlačidlá Štart a Vložiť znova: Áno
  - Skontrolovať SLOC v events.py po odstránení z baseline: Áno

### Post-commit odpovede (2026-12-28 09:30:36)
- Gemini + AI Studio prepínanie: Nie
- Ctrl+V bez Enter: Nie
- Zrušenie pri zmene okna: Nie
- Poznámka: -

## Stav kroku (Krok 4 – čiastočne dokončený)
- Krok 4: Nový bez-JSON blokový parser a rozšírený patch planner (bokom)
- Hotové zmeny:
  - `src/domain/enums.py`: pridané enumy `DeltaQuestionType` (`single`, `multiple`, `yes_no`) a `IdeaCategory` (`ZJEDNODUSENIE`, `UX`, `STABILITA`, `INE`).
  - `src/domain/models_patch.py`: pridané `@dataclass(frozen=True, slots=True)` DTO: `BlockHeader`, `DeltaTask`, `DeltaFileNote`, `DeltaQuestion`, `DeltaIdea`, `BlockDelta`, `ParsedBlockResponse`.
  - `src/services/block_parser.py`: implementovaný bez-JSON blokový parser (`~~~~` iba vonkajšie, `#@@ HEADER`, `REPLACE`, `SEARCH`, `WITH`, `WRITE`, `DELETE`, `END`, voliteľný delimiter `::token`, JSON delta za `#!!#`, `TRUNCATED_RESPONSE`, kontrola `session`/`round`/`applied_rounds`, limit max. 2 nápady/kolo).
  - `src/services/patch_planner.py`: doplnená diagnostika `SEARCH_NOT_FOUND` cez `difflib.SequenceMatcher` (súbor, rozsah riadkov, % podobnosti, krátky kontext), `PlannedPatch.expected_post_hashes` a `plan_patch_bytes` so striktnou UTF-8 validáciou.
  - `tests/test_block_parser.py`: vytvorené kompletné deterministické unit testy pre všetky scenáre Kroku 4.
- Zostáva dokončiť v pokračovaní:
  - Rozšíriť `tests/test_response_and_patch.py` po jeho priložení.

### Post-commit odpovede (2026-12-28 09:36:10)
- Ponechať Strangler bez zapojenia do GUI: Áno
- Rozšíriť tests/test_response_and_patch.py v ďalšom kole: Áno
- Poznámka: -

## Stav kroku (Krok 5 – dokončený bokom)
- Krok 5: Nový WIP engine, Test-Gated done, perzistencia session/round a `wip_compiler` (bokom, bez zásahu do existujúceho GUI).
- Hotové zmeny:
  - `src/domain/enums.py`: pridaný `WipTaskStatus` (`pending`, `in_progress`, `awaiting_test`, `test_failed`, `blocked`, `done`).
  - `src/domain/constants.py`: pridané `WIP_STATE_PATH`, `WIP_TXT_PATH`, `WIP_MAX_TOKENS` (30000), `MAX_STAGNATION_ROUNDS` (2), `MAX_CONSECUTIVE_NEED_FILES_ROUNDS` (2), `STAGNATION_LOCK_MARKER`.
  - `src/domain/models_wip.py`: pridané nemenné DTO (`@dataclass(frozen=True, slots=True)`): `WipEngineTask`, `WipFileNote`, `WipQuestion`, `WipIdea`, `WipCompactionRecord`, `WipEngineState`, `WipRoundOutcome`.
  - `src/services/wip_compiler.py`: vytvorený kompilátor `.codeup/wip.txt` (EN hlavičky, SK obsah, `STAGNATION_LOCK` na začiatku po 2 kolách stagnácie) a deterministická lokálna kompakcia pri prekročení 30 000 tokenov s výstupom `wip_compaction`.
  - `src/services/wip_state_engine.py`: pridané `evaluate_test_gated_status`, `manually_close_awaiting_test`, `apply_engine_round`, anti-stagnácia, limit 2 `need_files` kôl po sebe a blokovanie duplicitného `session:round` proti perzistovanému `applied_rounds`.
  - `src/repositories/wip_repo.py`: pridaná serializácia/deserializácia a `WipStateRepository` pre atomické ukladanie/načítanie `.codeup/wip_state.json` a `.codeup/wip.txt`.
  - `src/utils/json_utils.py`: spresnený `#FP:` komentár (súbor nebol pre Krok 5 potrebný).
  - `tests/test_wip_engine_v2.py`: deterministické unit testy pre všetky scenáre Kroku 5 z `plan.md`.
- Poznámka: vývojový `root/wip.md` ostáva striktne oddelený od produkčných `.codeup/wip_state.json` a `.codeup/wip.txt`.

### Post-commit odpovede (2026-12-28 09:42:45)
- Test-Gated done bez testov -> awaiting_test: Áno
- Anti-stagnácia + STAGNATION_LOCK po 2 kolách: Áno
- Oddelenie wip.md od .codeup/wip_state.json a .codeup/wip.txt: Áno
- Poznámka: -

## Stav kroku (Krok 6 – dokončený bokom)
- Krok 6: Kontextový budgeter, delič dávok, EN systémový kontrakt a `//FP:` mapper (bokom, bez zásahu do existujúceho GUI).
- Hotové zmeny:
  - `src/domain/constants.py`: pridané limity `PROMPT_TARGET_TOKENS` (20000), `PROMPT_HARD_MAX_TOKENS` (25000), `PROMPT_BUNDLE_MAX_TOKENS` (150000), `PROMPT_MAX_ATTACHMENTS` (10), `BINARY_FILE_EXTENSIONS` a nahradené `SYSTEM_LOCKED_INSTRUCTIONS` za Read-Only EN kontrakt pokrývajúci `~~~~`, `#@@`, `#!!#`, limity, WIP pravidlá, `STAGNATION_LOCK`, bezpečnosť ciest/testov a jazykové pravidlo (predvolene slovenčina).
  - `src/services/context_budgeter.py`: nový budgeter s odhadom `chars / 3.426`, 7-krokovým poradím sekcií, udržiavacím výberom nezmapovaných/`STALE` súborov pri prázdnom WIP v manuálnom kole, detekciou binárnych/netextových príloh do `ATTACHED_BINARY_FILES`, vynechávaním voliteľných súborov a odmietnutím cez `Result.fail` pri prekročení povinného obsahu alebo 10 príloh.
  - `src/services/prompt_renderer.py`: doplnené `INTRO_LINE_PROMPT1`, `OrderedPromptSpec`, `format_system_contract_en`, `render_binary_files_section`, `render_ordered_prefix_sections` a `render_ordered_suffix_sections` bez narušenia existujúceho volania z GUI.
  - `src/services/prompt_splitter.py`: doplnené `split_header_by_sections`, `split_file_by_lines` (rozsah riadkov v nadpise bez čísel riadkov v kóde) a `split_budgeted_prompt` (`prompt1.txt..promptN.txt`) bez narušenia existujúceho `split_prompt_context`.
  - `src/services/project_mapper.py`: sprísnený regex pre rovnocennú podporu `#FP:` a `//FP:` (`.dart`, `.kt`, `.java`, `.ts`) s kontrolou prvých 12 riadkov súboru.
  - `tests/arch_baseline.json`: bez zmeny (žiaden upravený súbor sa v baseline nenachádzal; zoznam sa nezväčšil).
  - `tests/test_context_budgeter.py`: deterministické unit testy pre všetky scenáre Kroku 6 z `plan.md`.

### Post-commit odpovede (2026-12-28 09:48:15)
- EN SYSTEM_LOCKED_INSTRUCTIONS pokrývajú celú mechaniku CodeUp: Áno
- Rozpočty 20k/25k/150k/30k a limit 10 príloh v context_budgeter.py: Áno
- Rovnocenná podpora //FP: v project_mapper.py (.dart/.kt/.java/.ts): Áno
- Poznámka: -
## Stav kroku (Krok 7 – dokončený)
- Krok 7: `LoopWorkflow`, jednotný append-only `.codeup/history.jsonl` a odstránenie starého cyklu.
- Vytvorené súbory:
  - `src/repositories/history_repo.py`: prísne append-only `.codeup/history.jsonl` (`round_audit`, `wip_compaction`, `rollback`), normalizovaný `error_hash` a detekcia 2 zhodných opakovaných chýb po sebe.
  - `src/workflows/loop_workflow.py`: 11-kroková pracovná transakcia (parsovanie `block_parser`, kontrola `applied_rounds`, záloha dotknutých súborov + `wip_state.json` do `.codeup/backups/iter_{N}/` s rotáciou max. 10, atomický zápis + manifest, po-zápisová AST kontrola s okamžitým rollbackom bez testov, vyhodnotenie Úrovne C, testy/lint bez rollbacku pri zlyhaní, aktualizácia `wip_state.json` a `committed`, zápis `round_audit`, obnova `map.txt`, kompilácia `wip.txt`, príprava `round + 1`).
  - `tests/test_loop_workflow.py`: povinné unit testy Kroku 7 z `plan.md`.
- Upravené súbory:
  - `src/bootstrap.py`, `src/workflows/protocols.py`, `src/workflows/pack_workflow.py`, `src/gui/main_window/events.py`, `src/services/wip_state_engine.py`, `tests/arch_baseline.json`.
- Odstránené súbory:
  - `src/services/response_parser.py`, `src/workflows/apply_workflow.py`, prípadné staré `undo_*.json`, `last_undo.json`, duplicitný `.codeup/prompt.txt`.
  - Starý `.codeup/wip.json` (ak existoval) bol premenovaný na `.codeup/wip.json.bak`.

## Presný postup ručného testovania (plan.md Krok 7)
1. Spusti CodeUp a vykonaj dve reálne kolá v **Gemini** a dve kolá v **AI Studio**.
2. Reštartuj aplikáciu a skús znova aplikovať rovnakú odpoveď AI -> musí ju odmietnuť (`DUPLICATE_ROUND`).
3. Vykonaj jeden manuálny **Rollback** -> over obnovenie zdrojových súborov aj `wip_state.json` a zachovanie pôvodných záznamov + nový `rollback` riadok v `.codeup/history.jsonl`.
4. Ručne uprav súbor po transakcii a spusti Rollback -> over hlášku `ROLLBACK_CONFLICT` bez prepísania cudzej zmeny.
5. Over upozornenie pri úprave/zmazaní súboru v `tests/` alebo `test/`.

### Post-commit odpovede (2026-12-28 09:52:28)
- Overené 2 kolá Gemini + 2 kolá AI Studio: Áno
- Overené odmietnutie duplicity po reštarte: Áno
- Overený Rollback + ROLLBACK_CONFLICT + history.jsonl: Áno
- Poznámka: -

## Stav kroku (Krok 9 – čiastočne dokončený)
- Krok 9: 3-úrovňová konfigurácia, 3-kartové Nastavenia a jediný Dialóg po kole.
- Hotové zmeny:
  - `src/domain/constants.py`, `src/domain/models_project.py`: pridaný `DEFAULT_GLOBAL_BLACKLIST` (Python + Flutter), `InstructionSection`, `ProjectOverrides`, `GlobalConfig`, `resolve_effective_limits`, `resolve_effective_blacklist`, `format_enabled_sections`, `build_system_contract_json`.
  - `src/repositories/global_config_repo.py`: implementovaný `GlobalConfigRepository` (`%LOCALAPPDATA%\CodeUp\global_config.json`, fallback `~/.codeup_app/global_config.json`) s predvolenou sekciou #1 `Universal Coding Rules` (`locked_priority=True`, `priority=1`).
  - `src/repositories/config_repo.py`: rozšírený o `project_manifest`, `project_sections` a null-inherit `overrides` (JSON `null` = dedí globálne hodnoty).
  - `src/gui/dialogs/settings_sections.py`, `settings_system_tab.py`, `settings_global_tab.py`, `settings_project_tab.py`, `settings_dialog.py`: 3-kartový `SettingsDialog` (Systém Read-Only + `Kopírovať systémový kontrakt (JSON)`, Globálne, Projekt) pod SLOC limitom, s vyhľadávaním a živým odhadom tokenov.
  - `src/gui/dialogs/turn_review_dialog.py`: nový jednotný `TurnReviewDialog` podľa kap. 5.8 (TL;DR, testy, varovanie na zmenu `tests/`/`test/`, otázky AI, nápady so `ZJEDNODUSENIE` navrchu, nový prompt, Rollback/Zastaviť/Pokračovať).
  - `src/bootstrap.py`, `src/workflows/project_workflow.py`, `src/workflows/pack_workflow.py`, `src/gui/main_window/events.py`: zapojený `GlobalConfigRepository`, okamžité premietnutie manifestov/sekcií do skladania promptu a otvorenie `TurnReviewDialog`.
  - Odstránené staré súbory: `src/gui/dialogs/instructions_dialog.py`, `src/gui/dialogs/rules_editor.py`, `src/gui/components/questionnaire_panel.py`.
  - Vytvorené testy: `tests/test_global_config_repo.py`, `tests/test_settings_and_turn_review.py`.
- Zostáva dokončiť v pokračovaní:
  - Vyčistiť referencie na zmazané dialógy v `src/workflows/protocols.py` a existujúcich testoch (`test_gui_components_and_dialogs.py`, `test_gui_step2_dialogs_and_controller.py`, `test_gui_step8.py`, `test_imports.py`).

## Presný postup ručného testovania (plan.md Krok 9)
1. Spusti CodeUp, otvor projekt a otvor **Nastavenia**.
2. Na karte **Systém** over, že text je len na čítanie a tlačidlo **Kopírovať systémový kontrakt (JSON)** uloží platný JSON do schránky.
3. Na karte **Globálne** uprav Global Manifest (EN) alebo sekciu č. 1 a sleduj živý odhad tokenov.
4. Na karte **Projekt** nastav Project Manifest (EN), platformu a otestuj null-inherit prepísanie limitu/blacklistu.
5. Ulož nastavenia, klikni **Štart** a over, že zmeny sa okamžite prejavili v novo vygenerovanom `prompt_01.txt` / `prompt1.txt`.
6. Po spracovaní kola over `TurnReviewDialog` (TL;DR, varovanie pri zmene `tests/`, radenie `ZJEDNODUSENIE` navrchu, Rollback/Zastaviť/Pokračovať).
## Stav kroku (Krok 10 – čiastočne dokončený)
- Krok 10: Event-driven schránka, Auto režim, kompakcia WIP, `local_installer.py` a `README.md`.
- Hotové zmeny v tomto kole:
  - `src/gui/components/clipboard_io.py`: prepísaný `ClipboardScanner` na event-driven `QClipboard.dataChanged` so 150 ms debounce (`QTimer.singleShot`), ignorovaním netextového obsahu a textu nad 2 MB, registráciou SHA-256 odchádzajúceho balíka ešte pred zápisom do schránky; odstránený 1-sekundový polling.
  - `src/gui/components/browser_paster.py`: callback `on_register_outgoing_hash` volaný ešte pred zápisom do schránky.
  - `src/gui/main_window/events.py`: odstránený 1 s `_clipboard_timer`, zapojený event-driven `ClipboardScanner`, implementovaný Auto režim s povinným upozornením (`QMessageBox.question`), 3 s zrušiteľný Auto-Continue banner (`Zrušiť`/`Hneď`) a všetky tvrdé brzdy (zlyhané testy, chyba protokolu/patchu, 2 zhodné `error_hash`, otázky AI, prázdny WIP, 3 zlyhania po sebe, 10 automatických kôl).
  - `src/workflows/loop_workflow.py`: pridaný zápis zálohy `wip_pre_compact_*.json` do `.codeup/backups/` pri kompakcii nad 30 000 tokenov (`wip_compaction` záznam do append-only `.codeup/history.jsonl`).
  - `src/services/local_installer.py`: extrahované `_remove_manifest_shortcuts` (hĺbka vnorenia <= 2), odstránený silent `except: pass`.
  - `tests/arch_baseline.json`: odstránená položka `src/services/local_installer.py:uninstall_local`.
  - `README.md`: vytvorená finálna dokumentácia.
  - `tests/test_step10_clipboard_auto_compact.py`: pridané deterministické unit testy Kroku 10.
## Stav kroku (cgq5 Krok 2 – dokončený)
- Automatická prioritná oprava a zabalenie chýb patchu a zlyhaných testov + finálne uzavretie WIP.
- Hotové zmeny:
  - `src/domain/models_wip.py`: pridané nemenné DTO `PendingRepair` a voliteľné pole `pending_repair` do `WipEngineState`.
  - `src/repositories/wip_repo.py`: pridaná atomická serializácia a deserializácia `pending_repair` do `.codeup/wip_state.json`.
  - `src/services/repair_planner.py`: čistá služba bez I/O na klasifikáciu chýb patchu a testov, výpočet `error_hash`, výber dotknutých súborov a zostavenie prioritného opravného promptu.
  - `src/services/wip_compiler.py`: sekcia `## PRIORITY_REPAIR` na samotnom vrchu `.codeup/wip.txt` (pred `## OPEN_TASKS`) vždy pri aktívnom `pending_repair`.
  - `src/workflows/loop_workflow.py`: zápis pre-write chýb parsovania/patchu aj `POST_WRITE_AST_ERROR` do append-only `history.jsonl`, nastavenie `pending_repair`, kompilácia `wip.txt`, anti-loop kontrola (2 zhodné `error_hash` po sebe), príznak `auto_repair_needed` a automatické vyčistenie `pending_repair` po zelených testoch.
  - `src/workflows/pack_workflow.py` a `src/gui/main_window/events.py`: absolútna prednosť `pending_repair` pred všetkými WIP úlohami, automatické zvýšenie `round + 1`, zabalenie čerstvého opravného balíka s dotknutými súbormi a odoslanie cez `BrowserPaster` (pokiaľ nezasiahne anti-loop brzda).
  - `tests/test_auto_repair.py`: deterministické unit testy pokrývajúce všetky scenáre automatickej opravy, priority, anti-loop a vyčistenia.
- Stav WIP: DOKONČENÉ (všetky položky uzavreté).
