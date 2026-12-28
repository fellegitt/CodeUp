# CodeUp

Lokálny desktopový riadiaci, kontextový, validačný a bezpečnostný nástroj (Python 3.14, PySide6) pre iteratívny vývoj s webovými AI modelmi (**Gemini**, **AI Studio**) bez potreby API kľúčov.

Základné pravidlo: **AI navrhuje, CodeUp validuje, používateľ riadi.**

## Kľúčové vlastnosti

- **1-click pracovný cyklus**: zostavenie čerstvého balíka (`prompt_01..N.txt`, WebP screenshoty, binárne prílohy), otvorenie zvoleného AI cieľa a bezpečné vloženie cez `Ctrl+V` (nikdy nestláča `Enter`).
- **Event-driven skener schránky**: počúva `QClipboard.dataChanged` so 150 ms debounce, ignoruje netextový obsah a text nad 2 MB a registruje SHA-256 odchádzajúceho balíka ešte pred zápisom do schránky.
- **Auto režim s tvrdými brzdami**: povinné bezpečnostné upozornenie pri zapnutí, 3 s zrušiteľný Auto-Continue banner (`Zrušiť` / `Hneď`) a okamžité zastavenie pri zlyhaných testoch, chybe protokolu/patchu, 2 zhodných `error_hash` chybách po sebe, otázkach od AI, prázdnom WIP, 3 zlyhaniach po sebe alebo 10 automatických kolách.
- **Transakčný `LoopWorkflow`**: zálohovanie do `.codeup/backups/iter_{N}/`, atomicky validovaný transakčný manifest, po-zápisová AST kontrola s automatickým rollbackom, manuálny Rollback s ochranou `ROLLBACK_CONFLICT`, prísne append-only `.codeup/history.jsonl`.
- **WIP engine a lokálna kompakcia**: stavy `pending`, `in_progress`, `awaiting_test`, `test_failed`, `blocked`, `done` (Test-Gated `done`), `STAGNATION_LOCK` po 2 kolách bez postupu a deterministické zhusťovanie nad 30 000 tokenov so zálohou `wip_pre_compact_*.json` do `.codeup/backups/` a záznamom `wip_compaction` do `.codeup/history.jsonl`.
- **3-úrovňová konfigurácia**: Systém (Read-Only EN kontrakt), Globálne (`%LOCALAPPDATA%\CodeUp\global_config.json`) a Projekt (`.codeup/project.json` s `null`-inherit overrides).
- **Multi-platformová podpora**: `python`, `flutter` (vrátane `//FP:` hlavičiek), `android`, `generic`.

## Inštalácia a spustenie

- Grafický alebo CLI inštalátor do `%LOCALAPPDATA%\CodeUp`:
  ```powershell
  python install.pyw
  ```
- Bezobslužná inštalácia:
  ```powershell
  python install.pyw --silent
  ```
- Spustenie priamo z repozitára:
  ```powershell
  pythonw start.pyw
  ```

## Klávesové skratky

| Skratka | Akcia |
| --- | --- |
| `Ctrl+Shift+C` | Štart / zostavenie čerstvého balíka a vloženie do prehliadača |
| `Ctrl+Shift+V` | Aplikovať AI odpoveď zo schránky cez `LoopWorkflow` |
| `Ctrl+T` | Spustiť lokálne testy a lint |
| `Ctrl+R` | Obnoviť `.codeup/map.txt` |
| `Ctrl+F` | Filter stromu súborov (opt-in pravý panel) |
| `Ctrl+V` | Vložiť screenshot (konverzia na WebP, kvalita 80, max. 1920 px) |

## Overenie kvality

```powershell
pytest -q
ruff check src tests
```
