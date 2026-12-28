# CodeUp WIP – Krok 2

## Stav kroku
- Krok 2: Bezpečnosť ciest a príkazov, transakčný manifest a stabilizačné opravy
- Stav: Implementované zostávajúce časti Kroku 2 (čaká na používateľské potvrdenie a plnú verifikáciu).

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

## Návrhy pre Krok 3
- Implementovať `src/gui/components/browser_paster.py` s `QTimer` bez `time.sleep` a vymeniteľným Win32 adaptérom.
- Opraviť prepínanie Gemini / AI Studio a `confirm_and_open_next_prompt` (vždy čerstvý balík).
- Pridať tlačidlá Štart a Vložiť znova.

## Odpovede z post-commit dialógu
- (čaká na vyplnenie)

### Post-commit odpovede (2026-12-28 09:26:07)
- Preferovaný rozsah Kroku 3: Rozšírený
- Prioritné kontroly: Unit testy browser_paster
- Návrhy (Áno/Nie):
  - Zaviesť browser_paster.py s QTimer bez time.sleep: Áno
  - Pridať tlačidlá Štart a Vložiť znova: Áno
  - Skontrolovať SLOC v events.py po odstránení z baseline: Áno
