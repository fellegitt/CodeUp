from __future__ import annotations
#FP: [V3|svc:C] | Čistá klasifikácia chýb patchu a testov, hashovanie chýb a zostavenie prioritného opravného promptu bez I/O.
#FD: id=svc.repair_planner | triggers=classify_failure,plan_pending_repair,build_priority_repair_prompt,select_repair_files | inputs=error_code,error_message,affected_files | outputs=PendingRepair,str,tuple

from collections.abc import Sequence
import hashlib
import re
from typing import Final

from src.domain.models_wip import PendingRepair
from src.utils.path_utils import normalize_slashes, validate_relative_path

KNOWN_REPAIR_CODES: Final[frozenset[str]] = frozenset({
    "SYNTAX_ERROR",
    "POST_WRITE_AST_ERROR",
    "SEARCH_NOT_FOUND",
    "AMBIGUOUS_SEARCH",
    "TRUNCATED_RESPONSE",
    "INVALID_HEADER",
    "INVALID_BLOCK",
    "INVALID_DELTA",
    "CONFLICTING_OPERATIONS",
    "DELETE_MISSING_FILE",
    "FILE_NOT_FOUND",
    "INVALID_PATH",
    "INVALID_ENCODING",
    "TEST_FAILED",
    "RUNTIME_ERROR",
    "PATCH_ERROR",
})

_FILE_PATH_RE: Final[re.Pattern[str]] = re.compile(
    r"(?<![\w/\\:.])([A-Za-z0-9_.\-/\\]+\.(?:py|pyw|json|md|toml|txt|dart|kt|java|ts))(?![\w])"
)
_WHITESPACE_RE: Final[re.Pattern[str]] = re.compile(r"\s+")

_MESSAGE_CLASSIFIERS: Final[tuple[tuple[tuple[str, ...], str], ...]] = (
    (("syntaxerror", "syntax error", "indentationerror", "invalid syntax"), "SYNTAX_ERROR"),
    (("post_write_ast", "ast kontrola"), "POST_WRITE_AST_ERROR"),
    (("ambiguous", "viackrát", "2x", "found 2", "count=2", "viacero zhôd"), "AMBIGUOUS_SEARCH"),
    (("search_not_found", "search blok nenájdený", "0x", "difflib", "not found in"), "SEARCH_NOT_FOUND"),
    (("truncated", "neuzavret", "unexpected eof", "chýba koniec bloku"), "TRUNCATED_RESPONSE"),
    (("invalid_header", "hlavička #@@ header", "neplatná hlavička"), "INVALID_HEADER"),
    (("invalid_delta", "neplatná delta", "#!!#"), "INVALID_DELTA"),
    (("invalid_block", "neplatný blok", "#@@"), "INVALID_BLOCK"),
    (("conflicting", "konfliktné operácie"), "CONFLICTING_OPERATIONS"),
    (("delete_missing", "neexistujúci súbor na zmazanie"), "DELETE_MISSING_FILE"),
    (("invalid_encoding", "utf-8", "unicodedecodeerror"), "INVALID_ENCODING"),
    (("invalid_path", "neplatná cesta", "symlink"), "INVALID_PATH"),
    (("file_not_found", "súbor neexistuje", "no such file"), "FILE_NOT_FOUND"),
    (("test_failed", "pytest", "assertionerror", "zlyhali testy"), "TEST_FAILED"),
)

_REPAIR_GUIDANCE: Final[dict[str, str]] = {
    "SYNTAX_ERROR": "Oprav syntaktickú chybu v Python kóde tak, aby prešiel ast.parse().",
    "POST_WRITE_AST_ERROR": "Po zápise zlyhala AST kontrola (kód bol vrátený rollbackom). Dodaj syntakticky validný patch.",
    "SEARCH_NOT_FOUND": "Hľadaný SEARCH blok sa našiel 0x. Presne skopíruj existujúci kód z priložených súborov (využi difflib diagnostiku).",
    "AMBIGUOUS_SEARCH": "Hľadaný SEARCH blok sa našiel 2x+. Pridaj viac okolitého kontextu, aby mal výskyt count == 1.",
    "TRUNCATED_RESPONSE": "Odpoveď bola neúplná alebo obsahovala neuzavretý blok. Dodaj kompletný a korektne uzavretý výstup.",
    "INVALID_HEADER": "Prvý riadok musí byť: #@@ HEADER session=<session> round=<cislo> mode=WORK (hodnoty session a round musia sedieť s JSON deltou za #!!#).",
    "INVALID_BLOCK": "Oprav formát blokovej odpovede (~~~~, #@@ HEADER session=<id> round=<N> mode=WORK, REPLACE/SEARCH/WITH/WRITE/DELETE/END).",
    "INVALID_DELTA": "Oprav štruktúru JSON delty za oddeľovačom #!!# bez komentárov a koncových čiarok.",
    "CONFLICTING_OPERATIONS": "Odstráň konfliktné operácie nad tým istým súborom v jednom kole.",
    "DELETE_MISSING_FILE": "Nežiadaj zmazanie súboru, ktorý v projekte neexistuje.",
    "FILE_NOT_FOUND": "Skontroluj relatívnu cestu súboru voči root/ a pracuj len s existujúcimi súbormi.",
    "INVALID_PATH": "Použi bezpečnú relatívnu cestu s doprednými lomkami '/' mimo chránených priečinkov.",
    "INVALID_ENCODING": "Zabezpeč korektné UTF-8 kódovanie bez neplatných bajtov.",
    "TEST_FAILED": "Oprav príčinu zlyhania testov z výstupu nižšie bez obchádzania alebo mazania testov.",
    "RUNTIME_ERROR": "Oprav nevyriešenú runtime chybu z .codeup/errors.json ešte pred ďalšími úlohami.",
    "PATCH_ERROR": "Odstráň chybu spracovania patchu a dodaj platnú opravnú odpoveď.",
}


def classify_failure(error_code: str, error_message: str) -> str:
    """Klasifikuje chybu patchu alebo testov do kanonického kódu chyby."""
    code = error_code.strip().upper()
    if code in KNOWN_REPAIR_CODES:
        return code
    lowered = error_message.lower()
    for keywords, mapped_code in _MESSAGE_CLASSIFIERS:
        if any(token in lowered for token in keywords):
            return mapped_code
    return "PATCH_ERROR"


def compute_error_hash(error_code: str, error_message: str) -> str:
    """Vypočíta deterministický skrátený SHA-256 hash z normalizovaného kódu a správy chyby."""
    code = classify_failure(error_code, error_message)
    normalized = _WHITESPACE_RE.sub(" ", error_message.strip()).lower()
    digest = hashlib.sha256(f"{code}:{normalized}".encode("utf-8")).hexdigest()
    return digest[:16]


def extract_affected_files(
    error_message: str,
    explicit_files: Sequence[str] = (),
) -> tuple[str, ...]:
    """Vyberie deduplikované relatívne cesty dotknutých súborov z parametra aj textu chyby."""
    ordered: list[str] = []
    seen: set[str] = set()
    for raw in (*explicit_files, *_FILE_PATH_RE.findall(error_message)):
        cleaned = raw.strip().strip("'\"`")
        if not cleaned:
            continue
        try:
            norm = validate_relative_path(normalize_slashes(cleaned))
        except ValueError:
            continue
        if norm not in seen:
            seen.add(norm)
            ordered.append(norm)
    return tuple(ordered)


def plan_pending_repair(
    error_code: str,
    error_message: str,
    affected_files: Sequence[str] = (),
    previous_repair: PendingRepair | None = None,
) -> PendingRepair:
    """Zostaví nemenný DTO PendingRepair s klasifikovaným kódom, hashom a počtom pokusov."""
    canonical_code = classify_failure(error_code, error_message)
    clean_message = error_message.strip() or f"Nešpecifikovaná chyba ({canonical_code})."
    err_hash = compute_error_hash(canonical_code, clean_message)
    files = extract_affected_files(clean_message, affected_files)
    attempt = (
        previous_repair.attempt_count + 1
        if previous_repair is not None and previous_repair.error_hash == err_hash
        else 1
    )
    return PendingRepair(
        error_code=canonical_code,
        error_message=clean_message,
        affected_files=files,
        error_hash=err_hash,
        attempt_count=attempt,
    )


def select_repair_files(
    repair: PendingRepair,
    extra_files: Sequence[str] = (),
) -> tuple[str, ...]:
    """Vráti súbory s prioritným poradím: najprv dotknuté súbory opravy, potom ostatné."""
    ordered: list[str] = []
    seen: set[str] = set()
    for raw in (*repair.affected_files, *extra_files):
        cleaned = raw.strip()
        if not cleaned:
            continue
        try:
            norm = validate_relative_path(normalize_slashes(cleaned))
        except ValueError:
            continue
        if norm not in seen:
            seen.add(norm)
            ordered.append(norm)
    return tuple(ordered)


def build_priority_repair_prompt(repair: PendingRepair) -> str:
    """Zostaví prioritný opravný prompt s absolútnou prednosťou pred všetkými WIP úlohami."""
    guidance = _REPAIR_GUIDANCE.get(repair.error_code, _REPAIR_GUIDANCE["PATCH_ERROR"])
    files_txt = ", ".join(repair.affected_files) if repair.affected_files else "nezistené"
    return "\n".join([
        "[PRIORITNÁ OPRAVA — ABSOLÚTNA PREDNOSŤ PRED WIP]",
        "Vyrieš túto chybu PRED akoukoľvek inou úlohou v .codeup/wip.txt.",
        f"Kód chyby: {repair.error_code}",
        f"error_hash: {repair.error_hash}",
        f"Pokus č.: {repair.attempt_count}",
        f"Dotknuté súbory: {files_txt}",
        f"Pokyn: {guidance}",
        "Detail chyby:",
        repair.error_message.strip(),
    ])


def build_runtime_errors_prompt(errors: Sequence[tuple[str, str, str]]) -> str:
    """Zostaví prioritný blok opravy runtime chýb zo záznamov (error_hash, source, message)."""
    if not errors:
        return ""
    lines = [
        "[PRIORITNÁ OPRAVA RUNTIME CHÝB — .codeup/errors.json]",
        "Aplikácia zaznamenala nevyriešené runtime chyby. Oprav ich pred ostatnými úlohami:",
    ]
    for err_hash, source, message in errors:
        first_line = message.strip().splitlines()[0][:240] if message.strip() else "Bez detailu chyby"
        lines.append(f"- [{err_hash}] ({source}): {first_line}")
    return "\n".join(lines)
