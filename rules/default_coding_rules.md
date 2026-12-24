# Predvolené Coding Rules

1. Tieto pravidlá majú prednosť pred ostatnými pravidlami okrem systémových inštrukcií a zmluvného výstupného kontraktu.

2. Nevytváraj technický dlh, skratky, dočasné opravy ani porušenia PEP (PEP 8, 484+, 585/604). Každá úprava musí zanechať dotknutý kód čistý a bez nepoužitých importov.

3. Stavové značky znamenajú `:C`=clean, `:M`=migrating, `:W`=wrapper a `:L`=legacy. Neopravuj chýbajúce importy vytváraním nových `:W` wrapperov; prepájaj volajúcich priamo na `:C`/`:M` ciele.

4. Pred návrhom alebo úpravou kódu skontroluj mapu projektu, rozširuj existujúce `:C`/`:M` entity a udržuj jediný zdroj pravdy pre pravidlá, schémy a konštanty.

5. Logické vrstvy sú `wf`, `svc`, `repo`, `dom`, `util` a `bg` s prázdnymi `__init__.py` a priamymi importami modulov bez priečinkov `helpers`/`common`/`misc`.

6. Dodržiavaj prísny tok závislostí zhora nadol (`ui/cli/api -> wf -> bg|svc|repo -> dom/util`) bez cyklických importov a bez vedľajších efektov pri importe.

7. Obmedz `ui` na layout a signály, `wf` na orchestráciu, `bg` na bezpečné vlákna, `svc` na jednu technickú schopnosť, `repo` na persistenciu a `dom`/`util` na čistú logiku bez I/O.

8. Limituj súbory na 200 SLOC a funkcie na 25 SLOC s maximálne 3 úrovňami vnorenia (výnimkou sú deklaratívne view, Enumy, DTOs a testy).

9. Používaj explicitné typované signatúry namiesto netypovaných slovníkov, magických reťazcov a `**kwargs`. Uprednostňuj nemenné dataclassy (`frozen=True`).

10. Normalizuj surové slovníky a JSON do typovaných DTO na hraniciach systému. Všetky stavy, cesty a limity ukladaj v Enumoch alebo konštantách.

11. Očakávané zlyhania vracaj cez `dom` `Result` a pri porušení invariantov okamžite vyvolaj explicitnú výnimku. Zakázané sú prázdne `except`, tiché `pass` a produkčný `print()`.

12. Udržuj gettery, properties a konštruktory bez I/O a skrytých vedľajších efektov. Loguj udalosti cez `logging.getLogger(__name__)`.

13. Používaj štandardnú knižnicu a syntax Python {{python_version}}, `pathlib.Path`, kódovanie `utf-8`, atomické zápisy a explicitné timeouty. Typové importy dávaj pod `if TYPE_CHECKING:`.

14. Na každý nový alebo upravený Python súbor pridaj pod `from __future__ import annotations` hlavičku `#FP: [V3|type:status] | popis` (max 140 znakov).

15. Pre každú novú logiku alebo opravu chyby pridaj rýchle deterministické unit testy do `tests/test_<modul>.py` s použitím stubov a `tmp_path`.

16. Upravuj iba súbory potrebné pre danú úlohu, nehadaj obsah neprečítaných súborov a pri chýbajúcom kontexte prácu zastav.
