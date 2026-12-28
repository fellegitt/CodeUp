CODEUP – Záväzná technická špecifikácia

Verzia 2.4 – finálny uzamknutý lean kontrakt (Python + Flutter ready)

0. Záväzné pravidlá pre AI

Tieto pravidlá platia v každom implementačnom kroku bez výnimky.

Implementuj výhradne požadovaný krok. Nerozširuj rozsah úlohy, nepridávaj nepovinné funkcie a nevykonávaj nesúvisiaci refaktoring.
Ak ti chýba súbor alebo detail nevyhnutný na bezpečnú implementáciu, najprv si ho vyžiadaj. Nikdy nehádaj obsah chýbajúceho kódu.
Ak sa krok nezmestí do jednej odpovede, rozdeľ ho na časti (napr. 7a, 7b). Po každej časti musí aplikácia zostať syntakticky validná a funkčná.
Zachovávaj existujúce verejné rozhrania, pokiaľ ich zmena nie je výslovne súčasťou kroku.
Každý krok musí zachovať funkčnosť existujúcej aplikácie. Používaj Strangler prístup, nie rozsiahle prepisovanie fungujúcich častí.
AI nesmie tvrdiť, že testy prešli, pretože ich sama nevie spustiť. Môže uviesť iba výsledky, ktoré skutočne oznámi lokálny patch skript alebo používateľ.
Pri každej chybe uveď presný súbor, príčinu, miesto a navrhované riešenie.
Nepridávaj nové závislosti bez nevyhnutného dôvodu. Uprednostňuj Python štandardnú knižnicu a existujúce závislosti projektu.
Na konci každého kroku stručne po slovensky uveď:

čo sa zmenilo,
ktoré súbory boli vytvorené, upravené alebo odstránené,
aké kontroly boli navrhnuté,
presný postup ručného testovania,
známe obmedzenia alebo nevykonané testy.

Formát dodania: jeden samostatný skript patch_krokNN.pyw pre každý krok.

AI nesmie priamo odovzdávať súbory s upraveným zdrojovým kódom namiesto patch skriptu.

1. Patch skript a transakčný model – záväzný vykonávací kontrakt

CodeUp prísne rozlišuje dva typy transakcií:

Implementačná transakcia (patch_krokNN.pyw): slúži na dodanie kroku prestavby CodeUp. Automatický rollback celej transakcie nastáva pri chybe zápisu, chybe ast.parse, zlyhaní testov aj zlyhaní lintu.
Pracovná transakcia (LoopWorkflow): slúži na bežný iteratívny vývoj projektu. Automatický rollback celej transakcie nastáva iba pri chybe zápisu alebo chybe ast.parse. Pri zlyhaní testov alebo lintu sa transakcia nerollbackuje — upravený kód ostáva na disku, úloha prechádza do test_failed a záloha ostáva pripravená na prípadný manuálny Rollback.

Skript patch_krokNN.pyw používa výhradne Python štandardnú knižnicu (moduly pre súbory, hashe, AST, procesy, JSON, cesty a systém) a vykoná presne toto poradie:

1. Identifikácia projektu a bezpečnosť ciest

Kontrola pôvodnej cesty skriptu pred rozlíšením: ešte pred volaním .resolve() overí pôvodnú absolútnu cestu skriptu (Path(os.path.abspath(__file__))) aj všetky jej nadradené komponenty; ak je skript alebo jeho cesta symlink, vykonávanie sa okamžite odmietne.
Až po overení určí koreň projektu ako nadradený adresár skriptu a nastaví naň pracovný adresár.
Prísny zákaz symlinkov: každá cieľová cesta, ktorá je sama symlinkom alebo má akýkoľvek symlink komponent v nadradenej ceste v rámci projektu, sa okamžite odmietne. Rovnako sa odmietnu absolútne cesty, .. a únik mimo koreňa projektu.

2. Kompletná validácia všetkých zmien a kódovania v pamäti

Pred prvým zápisom na disk musí overiť všetky plánované zmeny a pripraviť výsledný bajtový obsah každého súboru v pamäti:

Kódovanie súborov: povolené sú výhradne UTF-8 a UTF-8 BOM. Ak existujúci cieľový súbor nie je platné UTF-8 (napr. CP1250, UTF-16 alebo binárny súbor), zmena sa okamžite odmietne ešte pred zápisom — žiadna automatická konverzia kódovania.
Presné porovnanie SEARCH: porovnáva riadky po odstránení výhradne znakov konca riadku (\r\n, \n, \r) — nikdy nie všeobecným .rstrip(), ktoré by odstránilo významné koncové medzery. Musí existovať presne jeden výskyt.
Záložný fallback SEARCH: len ak presná zhoda neexistuje, porovná riadky po odstránení koncových medzier a tabulátorov (rstrip(" \t") po odstránení koncov riadku), a to iba pri presne jednej zhode.
WRITE môže vytvoriť nový súbor alebo prepísať celý existujúci súbor (záloha zaznamená existed_before, aby rollback pri chybe súbor buď obnovil, alebo zmazal).
Každý DELETE musí cieliť na existujúci súbor.
Jeden súbor môže mať viacero REPLACE blokov aplikovaných v poradí, ale nesmie sa v tom istom patchi kombinovať WRITE alebo DELETE s inou operáciou na rovnaký súbor.
Každý vytvorený alebo upravený .py a .pyw súbor musí prejsť ast.parse.
Všetky cieľové cesty musia prejsť bezpečnostnou validáciou.

Ak čo i len jedna zmena neprejde validáciou, nesmie sa zapísať nič.

3. Zálohovanie a inicializácia transakčného manifestu (vrátane predpočítaného expected_post_hash)

Všetky dotknuté súbory zálohuje ešte pred prvým zápisom do .codeup/patch_backup/krokNN/ a bezpečne vytvorí transakčný manifest so stavom transaction_status: "in_progress", obsahujúci pre každý súbor:

pôvodný bajtový obsah existujúcich dotknutých súborov,
existed_before (true/false) a typ operácie (create, replace, overwrite, delete),
pre_hash (SHA-256 pôvodného súboru alebo null pri create),
expected_post_hash (SHA-256 výsledného bajtového obsahu predpočítaného v pamäti, alebo null pri delete),
encoding (utf-8 alebo utf-8-bom),
počiatočný stav: written: false, deleted: false, post_hash: null.

Bezpečnosť samotného manifestu: pôvodný manifest sa nikdy neprepisuje priamo. Každý zápis a aktualizácia manifestu sa zapíše do dočasného súboru v rovnakom adresári, vykoná flush() + os.fsync(), zvaliduje sa parsovaním JSON a kontrolou povinnej schémy a až potom sa nahradí cez os.replace().

4. Transakčné atomické zapisovanie a zachovanie koncov riadkov

Keďže os.replace() je atomický len pre jeden súbor, viacsúborová transakcia dodržiava tento postup:

Zachovanie koncov riadkov a jediného BOM: existujúce súbory číta bez univerzálnej konverzie (newline="") a delí na riadky cez splitlines(keepends=True). Výsledný obsah zostavuje samostatne z pôvodných nedotknutých úsekov (bajtovo nezmenených) a nových úsekov z WITH, pričom nové riadky normalizuje na prevažujúci koniec riadku cieľového súboru (pri rovnosti alebo novom súbore LF). Existujúci UTF-8 BOM sa zachová prísne raz, na úplnom začiatku súboru (nikdy sa neduplikuje).
Postupný atomický zápis: každý súbor zapisuje cez dočasný súbor v rovnakom adresári → flush() → os.fsync() → os.replace().
Atomická aktualizácia manifestu: bezprostredne po každom úspešnom zápise alebo zmazaní atomicky a s validáciou aktualizuje transakčný manifest:

pre create / replace / overwrite: written: true, deleted: false, post_hash: expected_post_hash,
pre delete: written: true, deleted: true, post_hash: null.
Pri zlyhaní zápisu súboru alebo aktualizácie manifestu sa okamžite spustí bezpečná obnova celej transakcie.

5. Validácia výsledku

Najprv sa opätovne spustí ast.parse nad všetkými upravenými a vytvorenými .py/.pyw súbormi. Pri chybe AST sa testy ani lint vôbec nespúšťajú a okamžite nastáva rollback.
Až po úspešnej AST validácii sa spustia príslušné automatizované testy (kapitola 2) a Ruff (ak je dostupný), pričom sa zaznamenajú presné príkazy, návratové kódy a výstupy.

Príkazy sa spúšťajú ako samostatné argumenty procesu (nikdy shell=True), prednostne z .venv a s QT_QPA_PLATFORM=offscreen.

6. Matica zlyhaní a bezpečný rollback (vrátane obnovy po páde)




Fáza zlyhania


Implementačná transakcia (patch_krokNN.pyw)


Pracovná transakcia (LoopWorkflow)



Chyba validácie / zápisu patchu


Automatický rollback celej transakcie


Automatický rollback celej transakcie



Chyba ast.parse


Automatický rollback celej transakcie


Automatický rollback celej transakcie



Zlyhanie testov


Automatický rollback celej transakcie


Bez rollbacku — kód ostáva na disku, úloha → test_failed, záloha ostáva pre manuálny Rollback



Zlyhanie lintu


Automatický rollback celej transakcie


Bez rollbacku — kód ostáva na disku, diagnostika do ďalšieho kola, záloha ostáva pre manuálny Rollback



Zlyhanie archivácie skriptu


Bez rollbacku — transakcia ostáva úspešná, chyba sa zaznamená


Netýka sa



Zlyhanie spustenia GUI


Bez rollbacku — transakcia ostáva úspešná, chyba sa zaznamená


Netýka sa

Ochrana pred stratou súbežných zmien (ROLLBACK_CONFLICT) a obnova po páde:

Pred obnovením prvého súboru rollback najprv skontroluje integritu manifestu aj záloh (poškodený alebo nejednoznačný manifest okamžite zastaví automatickú obnovu na manuálne riešenie) a preverí aktuálny stav všetkých dotknutých súborov voči manifestu:

written: true, deleted: false: súbor musí existovať a jeho aktuálny SHA-256 sa musí rovnať post_hash.
written: true, deleted: true: súbor stále nesmie existovať (ak medzitým znova vznikol, ide o konflikt).
written: false pri create / replace / overwrite (pád mohol nastať pred alebo po zápise súboru, no pred aktualizáciou manifestu):

ak aktuálny stav zodpovedá pre_hash (alebo súbor pri create neexistuje) → zápis ešte neprebehol, netreba obnovovať,
ak aktuálny SHA-256 súboru presne zodpovedá expected_post_hash → zápis dobehol pred pádom, bezpečne sa obnoví z pôvodnej zálohy (pre_hash), resp. zmaže pri create,
ak nezodpovedá ani jednému → ROLLBACK_CONFLICT.
written: false pri delete:

ak súbor stále existuje s pre_hash → zmazanie neprebehlo, stav je čistý,
ak súbor neexistuje → zmazanie dobehlo pred pádom, bezpečne sa obnoví zo zálohy,
ak súbor existuje s iným hashom → ROLLBACK_CONFLICT.

Pri akomkoľvek konflikte alebo nejednoznačnosti sa rollback zastaví ešte pred prvým zápisom na disk, nikdy neprepíše cudzie dáta, zobrazí ROLLBACK_CONFLICT s konfliktnými súbormi a hashmi a ponechá zálohu aj diagnostiku na manuálne riešenie. Ak konflikt neexistuje, obnoví pôvodný bajtový obsah existujúcich súborov, odstráni novovytvorené súbory (existed_before == false), označí manifest ako rolled_back, zobrazí chybový dialóg a celý text chyby automaticky skopíruje do schránky.

Kontrola pri štarte aplikácie: pri každom štarte CodeUp skontroluje v .codeup/backups/ existenciu manifestu v stave transaction_status: "in_progress" (neukončená pracovná transakcia po páde). Ak existuje a je poškodený alebo má konflikt, zastaví automatické operácie a zobrazí používateľovi diagnostiku na manuálne riešenie.

7. Dokončenie (oddelenie úspechu transakcie od post-commit krokov)

Po úspešnej validácii sa manifest označí ako transaction_status: "committed". Stav transakcie je týmto definitívne úspešný a prísne oddelený od následných krokov:

Úspešná aplikácia a validácia patchu (patch_applied: true, validation_passed: true).
Archivácia skriptu: pokus o presun patch_krokNN.pyw do .codeup/patch_backup/krokNN/. Presun nie je podmienkou úspechu transakcie — ak presun zlyhá, aplikovaný kód ostáva platný, skript ostáva na pôvodnom mieste a chyba sa iba zaznamená.
Spustenie GUI: zobrazí výsledok a pokúsi sa spustiť aplikáciu (pythonw -m src.main na Windows, vhodný interpreter inde). Zlyhanie spustenia GUI nevyvolá rollback a zaznamená sa samostatne.

2. Testovacia stratégia a kvalita

Cieľom je vysoká spoľahlivosť pri nízkej časovej réžii a jednoduchej deterministickej logike bez zložitých grafov závislostí.

2.1 Trojstupňová multi-platform validácia

Rozsah testov sa určuje deterministickým pravidlom podľa upravených súborov, naposledy zlyhaných testov a validovaných cieľov z AI delty (tests). Testy a lint sa spúšťajú vždy až po úspešnej AST kontrole.

Úroveň A – povinná po každom patchi

Python: ast.parse upravených .py/.pyw súborov → ruff check nad upravenými súbormi (ak je dostupný) → testy priamo mapované na upravené moduly + validované tests z AI delty + naposledy zlyhané testy. Architektonické guardy pri zásahu do src/.
Flutter: dart analyze nad projektom + cielené flutter test súbory (mapované na upravené moduly v lib/, validované tests z AI delty, naposledy zlyhané testy + test/architecture_guards_test.dart, ak existuje).
Android / Generic: používateľom nakonfigurovaný lint_command a test_command.

Úroveň B – rozšírená

Použije sa pri zmene verejného rozhrania, doménových modelov, workflows/, parsera, plánovača patchov, správy WIP, schránky alebo procesov. Spúšťa celú relevantnú skupinu testov vrstvy. Pri neistote o rozsahu dopadov sa automaticky spustí Úroveň C.

Úroveň C – úplná

Celá testovacia sada (pytest -q, resp. flutter test) sa povinne spustí:

keď navrhované done uzatvára všetky otvorené WIP úlohy,
pri zásadnej architektonickej zmene,
pri uzatváraní etapy a finálnom overení,
v Kroku 1 a Kroku 10.

Pri každom spustení sa zaznamená skutočný výsledok. Ak projekt nemá nakonfigurované testy, úloha sa nesmie automaticky označiť ako done.

2.2 Pravidlá bezpečnosti testov

Automatizované testy nikdy nesmú otvoriť reálny prehliadač, odosielať reálne klávesy, meniť systémovú schránku, vykonávať reálne používateľské operácie, meniť súbory mimo tmp_path ani čítať/meniť skutočný používateľský profil. Browser automation musí používať vymeniteľný falošný Win32 adaptér.

3. Východiskový stav aplikácie (Current State)

CodeUp je lokálny desktopový nástroj (Python 3.14, PySide6, tmavý štýl VS Code) pre vývoj s webovými AI modelmi Gemini a AI Studio bez potreby API kľúčov. Projektové dáta sú izolované v .codeup/, globálna konfigurácia v používateľskom profile.

3.1 Existujúce časti, ktoré treba zachovať

Vrstvová architektúra V3, src/main.py, src/bootstrap.py (AppContainer), BackgroundTaskRunner s CancelToken, Result[T].
Multi-platformová detekcia projektu (python, flutter, android, generic).
Inkrementálny mapper s mtime_ns/size_bytes cache (.codeup/map_cache.json → .codeup/map.txt).
Lokálny Windows inštalátor (src/services/local_installer.py, install.pyw).
Klávesové skratky: Ctrl+Shift+C (Štart/Pack), Ctrl+Shift+V (Apply), Ctrl+T (Testy), Ctrl+R (Obnoviť mapu), Ctrl+F (Filter stromu súborov), Ctrl+V (Vloženie screenshotu).

3.2 Známe technické problémy

Zlyháva 5 zo 6 architektonických testov (falošný poplach na str.replace() ako I/O, import gui → repositories v settings_dialog.py, getattr/hasattr v events.py, tiché except, duplicitná definícia WipState v models_wip.py, prekročené SLOC limity).
buildverify_commands spúšťa nebezpečne testovacie ciele (každý test_target s medzerou ako príkaz).
Prázdny zoznam testov sa vyhodnocuje ako úspech.
Patch mení CRLF na LF.
Vždy sa otvára Gemini namiesto vybraného cieľa.
confirmand_open_next_prompt odosiela starý balík.
Počítanie tokenov blokuje GUI vlákno; nefunguje korektné zrušenie bežiaceho procesu; chyba v set_blacklist_patterns.

3.3 Balast určený na odstránenie

Starý AI JSON kontrakt s escapovaným zdrojovým kódom.
Celý OVERVIEW.md subsystém (overview_generator.py, overview_dialog.py, overview_tldr, tlačidlá auditu).
Trojkartový Activity Bar, instructions_dialog, rules_editor, questionnaire_panel.
Duplicitný .codeup/prompt.txt, staré undo_*.json a last_undo.json.
Automatické schvaľovanie [tech] návrhov a 1-sekundový polling schránky.

4. Architektonické a štýlové pravidlá

4.1 Jednosmerný tok závislostí

gui → workflows → background | services | repositories → domain | utils

gui komunikuje iba s workflows, domain a utils (NESMIE importovať services ani repositories).
workflows koordinujú aplikáciu a môžu používať background, services, repositories, domain a utils.
services NESMÚ importovať repositories (dáta a hashe dostávajú cez parametre alebo čisté Callable z workflows).
domain a utils NESMÚ vykonávať I/O (hashlib.sha256 v utils je povolený).
Nižšia vrstva nikdy neimportuje vyššiu. Cyklické importy sú zakázané.

4.2 SLOC limity súborov a funkcií

Definícia SLOC: počet neprázdnych riadkov zdrojového kódu (samostatné komentáre a prázdne riadky sa nepočítajú; dekorátory sa započítavajú).

Súbory v src/ (výnimky zo štandardného limitu: view.py, enums.py, constants.py, models_*.py — pre všetky však platí tvrdý strop 600 SLOC):

0–200 SLOC: PASS.
201–400 SLOC: PASS + varovanie.
401–600 SLOC: PASS iba s # SLOC-EXCEPTION: {dôvod} (mimo Pythonu // SLOC-EXCEPTION: {dôvod}).
Nad 600 SLOC: HARD FAIL bez výnimky.
Funkcie a metódy (hĺbka vnorenia max. 3 úrovne; nevytvárať umelé triviálne wrappery):

Rozsah počítania: do SLOC funkcie/metódy sa započítavajú jej dekorátory a riadky patriace priamo do jej tela, bez tiel vnorených definícií (def, async def, class). Každá vnorená funkcia a každá metóda triedy sa vyhodnocuje samostatne podľa rovnakých limitov.
0–25 SLOC: PASS (cieľový stav).
26–40 SLOC: PASS + upozornenie.
41–60 SLOC: vyžaduje # FUNCTION-EXCEPTION: {dôvod} (resp. // FUNCTION-EXCEPTION: {dôvod}).
Nad 60 SLOC: HARD FAIL.

4.3 Kvalita kódu, jazyk, UI a izolácia

Hlavička v src/ pod from future import annotations: #FP: [V3|{vrstva}:C] | {popis max. 140 znakov}. V project_mapper podporuj rovnocenne aj //FP: (Dart/Flutter, Kotlin, Java, TS).
Doménové modely ako @dataclass(frozen=True, slots=True). Očakávané chyby cez Result[T].
Zakázané: getattr, hasattr, print, Mixin, holý except, except: pass, tiché potláčanie výnimiek, zbytočné wrappery.
V novom kóde nepoužívaj zbytočné docstringy (vysvetlenia do # komentárov); over, že pyproject.toml nemá zapnuté D* pravidlá Ruffu a staré docstringy neblokujú guardy.
Angličtina: systémové, globálne a projektové AI inštrukcie, manifesty a hlavičky sekcií wip.txt.
Slovenčina: texty UI, dialógy, tooltipy, hlášky, logy, komentáre, obsah WIP a diagnostika. Systémový kontrakt prikazuje AI písať výstup/UI v jazyku zadania (predvolene slovenčina).
GUI: iba farebné SVG ikony VS Code (QToolButton, žiadne QPushButton), vypnuté prepínače #858585, všade slovenské tooltipy, bez emoji.
Všetky projektové dáta patria do .codeup/. Ak v .codeup/ chýba .gitignore, vytvor ho s obsahom *.

5. Cieľová špecifikácia systému (Single Source of Truth)

5.1 Cieľový 1-click pracovný cyklus

Používateľ napíše prompt (voliteľne) a klikne Štart (Ctrl+Shift+C). Prázdny prompt spustí Auto-WIP (najvyššia prioritná otvorená úloha). Pri prázdnom WIP manuálne kolo vyberie nezmapované/STALE súbory na doplnenie file_notes a návrhy zjednodušení.
CodeUp zostaví čerstvý balík (prompt1..N.txt, WebP screenshoty, voliteľné binárne prílohy) s novým round + 1 a vloží ho do schránky.
Otvorí Gemini alebo AI Studio v predvolenom prehliadači ako nový čistý chat.
Po bezpečnom overení vloží obsah cez Ctrl+V. Automatizácia nikdy nestláča Enter.
Používateľ skontroluje prílohy, sám potvrdí odoslanie (Enter) a po dokončení skopíruje odpoveď AI.
CodeUp odpoveď zachytí, overí session/round, zálohuje, transakčne aplikuje zmeny, spustí AST + testy, aktualizuje WIP, zapíše auditný záznam a pripraví ďalší balík (round + 1).

Nikdy sa nesmie odoslať starý balík iba preto, že používateľ klikol Vložiť znova.

5.2 Prehliadač a bezpečné Ctrl+V

Dva prednastavené profily (upraviteľné v Nastaveniach):

Gemini: name, url, window_title_match: "Gemini", paste_delay_ms: 1500, timeout_sec: 20, max_attachments: 10.
AI Studio: name, url, window_title_match: "AI Studio", paste_delay_ms: 1500, timeout_sec: 20, max_attachments: 10.

Stavový automat src/gui/components/browser_paster.py cez QTimer (nikdy time.sleep() v GUI) s vymeniteľným Win32 adaptérom pre unit testy:

Zaregistruj SHA-256 hash odchádzajúceho balíka ešte pred zápisom do schránky.
Naplň schránku (QMimeData.setUrls alebo textový režim).
Zavolaj webbrowser.open(url).
Každých 200 ms kontroluj popredné okno (GetForegroundWindow, GetWindowTextW), ignoruj okno CodeUp.
Po zhode titulku zaznamenaj konkrétny HWND.
Počkaj paste_delay_ms.
Počkaj, kým sú uvoľnené Ctrl, Shift, Alt a Win (GetAsyncKeyState).
Znova over HWND, titulok a integritu schránky.
Bezprostredne pred SendInput opäť over HWND a titulok. Ak všetko sedí, odošli iba Ctrl+V (ctypes, bez externých závislostí). Nikdy neposielaj Enter — ani v Auto režime.

Každá zmena okna, zmena schránky alebo timeout zruší automatické vloženie (nepošle žiadny kláves), zobrazí „Vlož ručne cez Ctrl+V“ a aktivuje Vložiť znova. Operáciu možno kedykoľvek zrušiť. Mimo Windows iba naplň schránku a otvor URL.

5.3 Bez-JSON blokový protokol

Celá odpoveď AI je v jednom vonkajšom bloku ~~~~. Parser odstraňuje výhradne prvý a posledný neprázdny riadok začínajúci ~~~~, nikdy nehľadá ~~~~ vo vnútri tela.

Značky: #@@ HEADER, #@@ REPLACE, #@@ SEARCH, #@@ WITH, #@@ WRITE, #@@ DELETE, #@@ END, #!!# (začiatok JSON delty).

~~~~text

#@@ HEADER session=a1b2c3d4 round=3 mode=WORK


#@@ REPLACE src/a.py

#@@ SEARCH

stary_kod()

#@@ WITH

novy_kod()

#@@ END


#@@ WRITE tests/test_parser.py ::X1

from future import annotations

#FP: [V3|test:C] | Test blokového parsera.


SAMPLE = "#@@ END\n#!!#"

#@@ END ::X1


#@@ DELETE src/stary.py


#!!#

{

  "session": "a1b2c3d4",

  "round": 3,

  "summary": "Stručný 1-2 vetový súhrn zmien.",

  "tasks": [

    {

      "id": "t-1",

      "parent": "",

      "title": "Názov úlohy",

      "status": "in_progress",

      "done_criteria": "Konkrétny overiteľný výsledok alebo test.",

      "files": ["src/a.py"],

      "note": "Poznámka pre ďalšie kolo"

    }

  ],

  "file_notes": [{"path": "src/a.py", "note": "1 veta o úlohe súboru"}],

  "lessons": ["1 veta poučenia"],

  "questions": [],

  "ideas": [],

  "need_files": [],

  "tests": ["tests/test_a.py"]

}

~~~~

Delimiter ::{token} (napr. ::X1): Voliteľný pri WRITE/REPLACE, ak telo obsahuje značky protokolu (#@@ END ::X1, pri REPLACE aj #@@ SEARCH ::X1, #@@ WITH ::X1).
WRITE: Vytvorí nový alebo prepíše celý existujúci súbor.
JSON delta: Povinné session, round, summary; nepovinné zoznamy majú default []. Typy otázok: single, multiple, yes_no. Kategórie nápadov: ZJEDNODUSENIE, UX, STABILITA, INE (max. 2 nápady/kolo; ZJEDNODUSENIE iba pri reálnom zjednodušení UI/workflow).
Jednoznačnosť session/round (odolná voči reštartu): Každý vytvorený balík — bežný, opravný po chybe parsera, opravný po zlyhaní testov aj opätovne zostavený — dostane nové číslo round + 1. active_session, current_round a applied_rounds (príp. monotónne last_applied_round) sa perzistujú v .codeup/wip_state.json, takže tú istú odpoveď nemožno aplikovať dvakrát ani po reštarte aplikácie.
Všetko alebo nič: Zlyhanie bloku, cesty, kódovania, AST, delimitera, jednoznačnosti SEARCH, JSONu alebo session/round nezapíše na disk nič.
Presný a tolerantný SEARCH: Najprv presná zhoda riadkov po odstránení výhradne \r\n, \n, \r (presne 1 výskyt) → záložne po odstránení koncových medzier a tabulátorov rstrip(" \t") (tiež presne 1 výskyt) → inak SEARCH_NOT_FOUND s najbližšou zhodou z difflib.SequenceMatcher (súbor, rozsah riadkov, % podobnosti, krátky kontext).
TRUNCATED_RESPONSE: Neuzavretý blok, chýbajúce #!!# alebo neuzavretý JSON → nič nezapisovať, uložiť diagnostiku a pripraviť opravný balík (round + 1) so žiadosťou o menší rozsah.

5.4 WIP engine, rozsah transakcie a oddelenie úložísk

Oddelenie troch úložísk v .codeup/




Úložisko


Účel


Správanie



.codeup/history.jsonl


Jednotný append-only audit kôl (round_audit), detekcia opakovaných chýb (error_hash), záznam rollbackov a archív kompaktovaných WIP položiek (wip_compaction).


Prísne append-only — nikdy sa neprepisuje ani nevracia rollbackom; neukladá celé zdrojáky ani citlivé prompty.



.codeup/backups/iter_{N}/


Zálohy pracovných transakcií z LoopWorkflow (zdrojové súbory, wip_state.json vrátane current_round/applied_rounds, atomicky validovaný transakčný manifest).


Rotácia max. 10 iterácií (+ zálohy wip_pre_compact_*.json).



.codeup/patch_backup/krokNN/


Archivácia vykonaných skriptov patch_krokNN.pyw a ich krokových záloh implementačných transakcií.


Oddelené od prevádzkových rollbackov LoopWorkflow.

Rozsah pracovnej transakcie

Pracovná transakcia v LoopWorkflow zahŕňa ako jeden konzistentný celok:

všetky dotknuté zdrojové súbory projektu,
.codeup/wip_state.json vrátane active_session, current_round, applied_rounds a všetkých perzistentných údajov zabraňujúcich dvojitému aplikovaniu odpovede.

.codeup/history.jsonl je mimo rollbacku (ostáva prísne append-only; samotný rollback zapíše nový auditný riadok).

Stavy a Test-Gated done (.codeup/wip_state.json)

Stavy (WipTaskStatus): pending, in_progress, awaiting_test, test_failed, blocked, done.

Stav done nastavuje výhradne CodeUp, a to iba keď AI navrhne done, testovací plán nebol prázdny, spustil sa aspoň 1 relevantný test a všetky spustené testy prešli (exit_code == 0). Bez nakonfigurovaných testov ostáva úloha v awaiting_test (možno uzavrieť ručne vo WIP dialógu). Úloha v test_failed sa uzavrie až po novom návrhu done a zelených testoch.

Presné poradie krokov LoopWorkflow (pracovná transakcia)

Parsovanie odpovede, kontrola session/round (aj proti applied_rounds), kontrola kódovania (iba UTF-8 / UTF-8 BOM) a kompletná validácia patchu v pamäti (cesty, symlinky, SEARCH, ast.parse pre Python, predpočítanie expected_post_hash).
Zálohovanie dotknutých súborov a wip_state.json do .codeup/backups/iter_{N}/ s atomicky zapísaným a validovaným počiatočným transakčným manifestom (transaction_status: "in_progress").
Postupná atomická aplikácia patchu (nedotknuté úseky bajtovo zachované, nové úseky v prevažujúcom konci riadku, jediný BOM) s atomickou validovanou aktualizáciou manifestu po každom súbore (written: true, post_hash alebo deleted: true).
Po-zápisová AST kontrola: pri chybe zápisu alebo ast.parse okamžitý automatický rollback celej pracovnej transakcie s kontrolou ROLLBACK_CONFLICT; testy a lint sa nespúšťajú.
Vyhodnotenie návrhov na uzatvorenie úloh (ak sa uzatvárajú všetky otvorené → Úroveň C).
Spustenie príslušnej multi-platform testovacej úrovne (kapitola 2.1). Pri zlyhaní testov alebo lintu sa pracovná transakcia nerollbackuje — upravený kód ostáva na disku a záloha v backups/iter_{N}/ ostáva dostupná pre prípadný manuálny Rollback.
Aktualizácia stavov WIP (done / test_failed / awaiting_test), uloženie applied_rounds a current_round do wip_state.json, aktualizácia stagnácie a uzavretie transakčného manifestu (transaction_status: "committed").
Zápis round_audit do append-only .codeup/history.jsonl (vrátane error_hash pri chybe).
Inkrementálna obnova .codeup/map.txt.
Kompilácia .codeup/wip.txt (pri prekročení 30k lokálne deterministické zhusťovanie so zálohou do .codeup/backups/ a záznamom wip_compaction do .codeup/history.jsonl).
Vygenerovanie čerstvého balíka s round + 1 (a perzistencia nového current_round do wip_state.json).

Ochrana testov, stagnácia a Auto režim

Ochrana testov: Úprava alebo zmazanie súboru v tests/ alebo test/ zobrazí výrazné upozornenie v súhrne kola a nikdy neobíde vykonanie testov.
Stagnácia: stagnation_rounds rastie o +1 pri každom kole so zmenami kódu, ktoré neuzavrelo žiadnu úlohu, nerozdelilo úlohu (parent) ani neopravilo test_failed. Po 2 kolách vloží wip_compiler na začiatok wip.txt príkaz STAGNATION_LOCK (dokončiť alebo rozdeliť prioritnú úlohu č. 1; zákaz nesúvisiacej práce). Kolo iba s need_files sa neráta, max. 2 po sebe.
Detekcia opakovaných chýb: Ak posledné dve zlyhania v .codeup/history.jsonl majú zhodný normalizovaný error_hash, CodeUp zastaví automatické opakovanie, zobrazí históriu chyby a vyžiada manuálne rozhodnutie.
Tvrdé zastavenie Auto režimu: Auto režim sa okamžite pozastaví pri: zlyhaných testoch, chybe protokolu/patchu, 2 zhodných error_hash chybách po sebe, otázkach od AI, prázdnom WIP, 3 zlyhaniach po sebe alebo 10 automatických kolách. Auto režim nikdy nestláča Enter v prehliadači — používateľ vždy kontroluje prílohy a potvrdzuje odoslanie sám.

5.5 Konfigurácia, manifesty a inštrukcie (3 úrovne)

Systém (src/domain/constants.py, Read-Only): Iba mechanika CodeUp v angličtine (protokol, limity, WIP, STAGNATION_LOCK, bezpečnosť, jazykové pravidlo). V UI iba na čítanie + tlačidlo Kopírovať systémový kontrakt (JSON). Mení sa iba patchom kódu.
Globálna konfigurácia (%LOCALAPPDATA%\CodeUp\global_config.json, fallback ~/.codeup_app/global_config.json):

Global Manifest (EN): filozofia maximálnej jednoduchosti aj pre netechnických používateľov, 1-click workflow, minimum ručných krokov.
Global Instruction Sections (EN): dynamické sekcie (id, title, priority, enabled, locked_priority, content); č. 1 s pevnou prioritou = Universal Coding Rules.
Ciele AI (Gemini, AI Studio), limity, tooltipy a predvolený Python + Flutter blacklist (.git/, .venv/, pycache/, build/, .dart_tool/, android/.gradle/, windows/flutter/ephemeral/, ios/, macos/, linux/, web/, .g.dart, .freezed.dart).
Projektová konfigurácia (.codeup/project.json): Project Manifest (EN), Project Instruction Sections (EN), platforma (python, flutter, android, generic), test_command, lint_command a null-inherit prepísania globálnych limitov a blacklistu.

5.6 Skladanie promptu, rozpočty, WebP a binárne prílohy

Poradie promptu: (1) Systémové pravidlá a protokol EN + jednoriadkový úvodný pokyn v prompt1.txt → (2) Globálny manifest a aktívne globálne sekcie EN → (3) Projektový manifest a aktívne projektové sekcie EN → (4) .codeup/wip.txt (EN hlavičky, SK obsah: kompletná pamäť pre nový chat) → (5) .codeup/map.txt (po blackliste) → (6) Súbory v poradí: ručne zaškrtnuté → prioritná WIP úloha → need_files → ostatné do rozpočtu → (7) Aktuálna požiadavka používateľa.
Rozpočty: Orientačný odhad počet znakov / 3.426. Príloha cieľ 20k / strop 25k tokenov (prompt1.txt..promptN.txt). Celý balík max. 150k. wip.txt max. 30k. Max. 10 príloh spolu (prompty + screenshoty + binárne súbory). Splitter delí dlhé hlavičky po sekciách a veľké súbory po riadkoch s rozsahom v nadpise (bez čísel riadkov v kóde). Pri prekročení najskôr vynecháva voliteľné súbory; pri nezmestení povinného obsahu balík odmietne a vypíše presnú príčinu.
WebP screenshoty (Ctrl+V): Konverzia cez dostupné Qt obrazové nástroje (kvalita 80, max. šírka 1920 px) do .codeup/screenshots/, zobrazenie v ScreenshotStrip. Pri nepodporovanom formáte zobrazí chybu a zachová pôvodný obrázok. Po úspešnom kole sa vyčistia; pri zlyhaní ostávajú.
Binárne / netextové súbory: .xlsb, .xlsx, .pdf, .docx, obrázky, súbory s null bytmi alebo UnicodeDecodeError nejdú do promptN.txt — uvedú sa ako ATTACHED_BINARY_FILES: {cesty} a pribalia cez QMimeData.setUrls.

5.7 Bezpečnosť patchov a príkazov

Chránené cesty a symlinky (v patch_planner.py): Zakázaný zápis/mazanie v .git, .codeup, .venv, venv (case-insensitive, normalizácia Windows koncových bodiek a medzier), .., cesty mimo koreňa projektu a akákoľvek cesta obsahujúca symlink komponent. Interné repozitáre CodeUp môžu do .codeup/ zapisovať.
Prísne oddelenie príkazov od AI cieľov: test_command a lint_command konfiguruje výhradne používateľ; AI ich nikdy nesmie meniť ani dopĺňať vlastnými príkazmi. AI môže v tests navrhnúť iba relatívne cesty pod tests/ alebo test/ (syntax ::meno_testu povolená iba pre python; zakázané medzery, prepínače -, shell operátory, ..), ktoré sa pridávajú ako samostatné argumenty procesu bez shell=True.
Upozornenie Auto režimu: Pri zapnutí zobraziť: „Lokálne testy môžu automaticky spúšťať kód vygenerovaný AI. Zapnutím Auto režimu povoľujete ich automatické vykonávanie.“

5.8 Minimalistické GUI – Sophisticated Simple

Jedna hlavná obrazovka bez Activity Baru:

Horná lišta: projekt (a nedávne), cieľ AI (Gemini / AI Studio), prepínač Auto režimu, prepínač Skenera schránky, ikona WIP (odznak otvorených/zlyhaných úloh), Nastavenia, Rollback, Testy, prepínač pravého FileTreePanel.
Stred: nenásilný Auto-Continue banner (3 s odpočet + Zrušiť/Hneď), pole Prompt („Voliteľný prompt – prázdne pole automaticky spustí prioritnú úlohu z WIP...“), ScreenshotStrip, Štart, záložné Vložiť znova, kompaktný token badge, log posledného kola.
Pravý FileTreePanel: štandardne zbalený, prísne opt-in (bez WIP/Git výberu), po úspešnom kole zruší zaškrtnutie.
WIP dialóg (wip_dialog.py): úlohy, priorita, stav, done_criteria, zvýraznenie test_failed, pridanie úlohy, ručné uzavretie awaiting_test.
Nastavenia (settings_dialog.py + pomocné moduly pod SLOC limitom): 3 karty (Systém, Globálne, Projekt), vyhľadávanie, živý odhad tokenov manifestov a sekcií.
Dialóg po kole (turn_review_dialog.py): v krokovom režime vždy, v Auto režime pri zastavení. Hore: TL;DR, výsledky testov, reálne uzavreté úlohy, upozornenie na zmenu tests//test/, stagnácia a diagnostika. Stred: otázky AI s komentármi, nápady (ZJEDNODUSENIE vždy prvé; Schváliť / Priorita / Zamietnuť + dôvod). Dole: nový prompt, Rollback, Zastaviť, Pokračovať (Enter platí len v dialógu, nikdy v prehliadači).

6. Implementačný plán v 10 krokoch

Každý krok musí byť dokončený samostatne. V Krokoch 2–9 priebežne aktualizuj tests/arch_baseline.json — každý upravený alebo zmazaný súbor/funkciu odstráň z baseline (zoznam sa smie iba zmenšovať; nové porušenie je chyba).

KROK 1 – Zelený základ a architektonický baseline

Oprav falošný poplach v tests/test_architecture_guards.py (str.replace() nesmie byť I/O) a zaveď 4-stupňový SLOC guard pre súbory (200/400/600) a funkcie/metódy (25/40/60 — dekorátory započítané, bez tiel vnorených definícií, každá vnorená funkcia a metóda hodnotená samostatne) podľa kapitoly 4 (s podporou # aj // výnimiek).
Over pyproject.toml, aby Ruff nemal zapnuté D* pravidlá proti zákazu docstringov.
Existujúce priveľké funkcie a súbory zapíš do tests/arch_baseline.json (nerefaktoruj kód, ktorý sa neskôr zmaže).
Oprav import gui → repositories v settings_dialog.py, odstráň getattr/hasattr a oprav set_blacklist_patterns v events.py, odstráň tiché except, oprav duplicitnú definíciu WipState.
Pridaj requirements.txt (ak chýba), .codeup/.gitignore (*) a patch_krok*.pyw do koreňového .gitignore.
Overenie: celá sada pytest -q, ruff check src tests, architektonické guardy, vytvorenie baseline.

KROK 2 – Bezpečnosť a stabilizačné chyby

Oprav buildverify_commands a zaveď multi-platform validáciu tests podľa kapitoly 5.7: používateľské test_command a lint_command sa nesmú meniť ani dopĺňať príkazmi z AI delty; povolené sú iba validované relatívne cesty pod tests/ alebo test/ (::meno len pre Python) odovzdávané ako samostatné argumenty bez shell=True.
Zaveď ochranu chránených ciest, prísny zákaz symlinkov (vrátane nadradených komponentov) a odmietnutie ne-UTF-8 kódovania bez konverzie v patch_planner.py.
Prázdny zoznam spustených testov nesmie znamenať úspech.
Oprav zachovanie CRLF/LF, zmiešaných koncov riadkov (nedotknuté úseky bajtovo, nové v prevažujúcom konci riadku) a jediného UTF-8 BOM na začiatku súboru.
Kým neexistuje kontrola session, skener schránky si pred aplikáciou vyžiada potvrdenie.
Presuň výpočet tokenov mimo GUI vlákna s cache podľa mtime + veľkosti a 300 ms debounce po písaní.
Oprav CancelToken: kontrola pred zápisom na disk a bezpečné ukončenie bežiaceho podprocesu.
Doplň atomicky validovaný transakčný manifest (pre_hash, expected_post_hash, written, deleted, post_hash, transaction_status) a kontrolu ROLLBACK_CONFLICT vrátane obnovy po páde medzi zápisom súboru a aktualizáciou manifestu.
Overenie: na každú opravu (vrátane symlink komponentu, ne-UTF-8 odmietnutia, nezmeniteľnosti test_command/lint_command, test/ pre Flutter, zmiešaných CRLF/LF, jediného BOM, pádu pri written: false s expected_post_hash a ROLLBACK_CONFLICT) existuje samostatný automatizovaný test.

KROK 3 – Štart, prehliadač a bezpečné Ctrl+V

Vytvor src/gui/components/browser_paster.py podľa kapitoly 5.2 (QTimer bez time.sleep, vymeniteľný Win32 adaptér, overenie titulku + HWND, uvoľnené modifikátory, znovoverenie schránky a okna tesne pred SendInput, nikdy žiadny Enter).
Oprav prepínanie Gemini / AI Studio a oprav confirmand_open_next_prompt tak, aby sa pred každým odoslaním zostavil čerstvý balík.
Pridaj tlačidlá Štart a Vložiť znova.
Testy: otvorenie okna, zmena okna/HWND, podržaná modifikačná klávesa, zmenená schránka, timeout, zrušenie, nedostupný Win32 adaptér.
Ručný test: Gemini aj AI Studio, klik aj Ctrl+Shift+C, viac súborov + screenshot, prepnutie do iného okna počas čakania.

KROK 4 – Nový blokový parser a patch planner (bokom)

Implementuj src/services/block_parser.py, parser JSON delty a aktualizáciu patch_planner.py podľa kapitol 1, 5.3 a 5.7 (zatiaľ nezapájaj do GUI).
Testy: REPLACE, WRITE (nový aj prepis existujúceho súboru), DELETE (vrátane chyby pri chýbajúcom súbore), konflikt WRITE+REPLACE na rovnaký súbor, delimiter ::X1, odstránenie iba vonkajšieho ~~~~, odmietnutie ne-UTF-8 súboru, zachovanie jediného UTF-8 BOM, CRLF aj zmiešaných koncov riadkov, presné SEARCH vs. koncové medzery, rstrip(" \t") fallback, TRUNCATED_RESPONSE, nezhoda session/round, duplicitné aplikovanie, nejednoznačný SEARCH, difflib diagnostika, AST, zlyhanie zápisu uprostred viacsúborovej transakcie (vrátane pádu pred aktualizáciou manifestu a poškodeného manifestu), chránené cesty, symlinky (súbor aj nadradený adresár), .., všetko alebo nič.

KROK 5 – Nový WIP engine a anti-stagnácia (bokom)

Implementuj modely, stavový automat (WipTaskStatus), Test-Gated done, perzistenciu active_session / current_round / applied_rounds, počítadlo stagnácie, logiku lokálnej kompakcie s archívnym záznamom a src/services/wip_compiler.py ukladané do .codeup/wip_state.json (zatiaľ nezapájaj do GUI).
Testy: done bez testov (awaiting_test), test_failed, rozdelenie parent, STAGNATION_LOCK po 2 kolách, limit 2 need_files kôl po sebe, blokovanie duplicitného round aj po opätovnom načítaní wip_state.json, lokálna kompakcia so zachovaním otvorených úloh/otázok/lessons, všetky povinné sekcie v wip.txt.

KROK 6 – Kontextový budgeter, delič dávok a EN systémový kontrakt (bokom)

Implementuj context_budgeter.py, prompt_renderer.py, prompt_splitter.py a EN SYSTEM_LOCKED_INSTRUCTIONS podľa kapitol 5.5 a 5.6 (zatiaľ nezapájaj do GUI).
Doplň podporu //FP: hlavičiek do project_mapper.py (pre Dart/Flutter projekty).
Testy: delenie dlhej hlavičky po sekciách, delenie veľkého súboru po riadkoch s rozsahom v nadpise, limit 10 príloh, odmietnutie pri prekročení povinného obsahu, binárne prílohy (.xlsb, .pdf), prázdny WIP udržiavacie kolo, //FP: v .dart súbore.

KROK 7 – LoopWorkflow, jednotný history.jsonl a odstránenie starého cyklu

Vytvor src/repositories/history_repo.py pre jednotný prísne append-only .codeup/history.jsonl (round_audit + wip_compaction + rollback záznam + error_hash detekcia 2 opakovaných chýb po sebe).
Vytvor src/workflows/loop_workflow.py ako pracovnú transakciu podľa kapitoly 5.4 (transakcia zahŕňa zdrojové súbory aj wip_state.json vrátane current_round/applied_rounds; history.jsonl sa nikdy nerollbackuje; chyba zápisu/AST → automatický rollback; zlyhanie testov/lintu → kód ostáva na disku, záloha ostáva pre manuálny Rollback, úloha → test_failed).
Implementuj kontrolu neukončenej transakcie (transaction_status: "in_progress") pri štarte aplikácie, upozornenie pri zmene súborov v tests/ alebo test/, ručný rollback s kontrolou ROLLBACK_CONFLICT, inkrementovanie round + 1 pri každom novom aj opravnom balíku a perzistentnú ochranu proti dvojitému aplikovaniu po reštarte.
Zapoj do GUI. Starý .codeup/wip.json premenuj na wip.json.bak. Zmaž starý JSON kontrakt, starý parser, starý ApplyWorkflow, undo_*.json, last_undo.json a očisti arch_baseline.json.
Povinné testy navyše: zlyhanie testov v LoopWorkflow overí, že zdrojový kód zostal na disku, záloha ostala dostupná na manuálny rollback a úloha prešla do test_failed; chyba ast.parse overí okamžitý automatický rollback bez spustenia testov; rollback vráti aj wip_state.json ale nezmaže záznam z history.jsonl; detekcia poškodeného alebo neukončeného manifestu pri štarte.
Ručný test: dve reálne kolá v Gemini, dve v AI Studio, reštart aplikácie a pokus o opätovné aplikovanie rovnakej odpovede (musí odmietnuť), jeden Rollback, kontrola ROLLBACK_CONFLICT a záznamu v history.jsonl.

KROK 8 – Minimalistické GUI a WebP screenshoty

Odstráň celý OVERVIEW.md subsystém (overview_generator.py, overview_dialog.py, audit_btn, include_overview_check, overview_tldr) a 3-kartový Activity Bar.
Prestav src/gui/main_window/view.py podľa kapitoly 5.8.
Vytvor src/gui/components/screenshot_strip.py (WebP konverzia kvalita 80, max. šírka 1920 px, miniatúry, krížik) a src/gui/dialogs/wip_dialog.py.
FileTreePanel nastav ako štandardne zbalený a opt-in. Zachovaj všetky klávesové skratky. Očisti baseline.
Ručný test: celý cyklus s prázdnym promptom, celý cyklus so screenshotom, všetky skratky, otvorenie/zatvorenie stromu súborov.

KROK 9 – 3-kartové Nastavenia a jediný Dialóg po kole

Implementuj GlobalConfigRepository (global_config.json vrátane predvoleného Python + Flutter blacklistu), projektové null-inherit overrides a 3-kartový SettingsDialog (rozdelený na moduly pod SLOC limitom, vyhľadávanie, živý odhad tokenov, tlačidlo Kopírovať systémový kontrakt (JSON)).
Vytvor src/gui/dialogs/turn_review_dialog.py podľa kapitoly 5.8 (TL;DR, testy, uzavreté úlohy, upozornenie na zmeny v tests//test/, otázky s komentármi, nápady s ZJEDNODUSENIE vždy na vrchu, nový prompt, Rollback, Zastaviť, Pokračovať).
Zmaž instructions_dialog, rules_editor, questionnaire_panel a očisti baseline.
Ručný test: zmena globálneho/projektového manifestu, sekcií alebo blacklistu sa okamžite prejaví v novo vygenerovanom prompt1.txt.

KROK 10 – Event-driven schránka, Auto režim, lokálne zhusťovanie WIP a finálne upratanie

Prepíš skener schránky na QClipboard.dataChanged s 150 ms debounce (QTimer.singleShot), ignorovaním netextového obsahu a textu nad 2 MB, registráciou SHA-256 ešte pred zápisom do schránky; odstráň 1-sekundový polling.
Implementuj Auto režim podľa kapitol 5.4 a 5.7 (upozornenie pri zapnutí, 3 s zrušiteľný odpočet, čerstvý balík → prehliadač → Ctrl+V bez Enter, všetky podmienky tvrdého zastavenia vrátane 2 zhodných error_hash chýb).
Prepoj lokálne deterministické zhusťovanie wip.txt nad 30 000 tokenov so zálohou do .codeup/backups/ a archiváciou do .codeup/history.jsonl.
Skontroluj kompatibilitu local_installer.py, aktualizuj README.md, vyprázdni tests/arch_baseline.json na prázdny stav a over skutočný 100 % PASS (platí iba vtedy, ak je arch_baseline.json prázdny, všetky testovacie sady sú reálne nakonfigurované a úspech nebol dosiahnutý odstránením ani obídením testov):

pytest -q

ruff check src tests

7. Mimo rozsahu – odložené na neskôr

Tieto funkcie sa nesmú implementovať v rámci prvých desiatich krokov:

Diagnostické bloky #@@ RUN a #@@ RUN_PY (v budúcnosti predvolene vypnuté, vždy s náhľadom a potvrdením).
Lokálny AST dependency index.
AI kompakcia WIP (mode=COMPACT).
Postupné znižovanie SLOC vlastného kódu.
Ďalšie AI modely a platené API integrácie.

8. Záverečné princípy CodeUp

Pri každom rozhodnutí počas implementácie majú prednosť tieto princípy v tomto poradí:

Bezpečnosť dát a ochrana používateľských zmien.
Funkčnosť aplikácie po každom kroku.
Správnosť vykonávaných zmien.
Jednoduchosť architektúry a údržby.
Presnosť kontextu a nízka spotreba tokenov.
Automatizácia opakovaných operácií.
Minimalistické používateľské rozhranie.

CodeUp je lokálny riadiaci, kontextový, validačný a bezpečnostný systém nad externými webovými AI modelmi.

Základné pravidlo: AI navrhuje, CodeUp validuje, používateľ riadi.