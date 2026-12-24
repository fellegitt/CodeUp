from __future__ import annotations
#FP: [V3|dom:C] | Generický nemenný typ Result pre explicitné spracovanie úspechu a zlyhania bez tichého None.

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Result[T]:
    """Nemenný výsledok operácie s explicitným stavom úspechu alebo chyby."""

    is_ok: bool
    value: T | None = None
    error: str | None = None
    error_code: str | None = None

    def __post_init__(self) -> None:
        if self.is_ok:
            if self.error is not None or self.error_code is not None:
                raise ValueError("Úspešný Result nesmie obsahovať chybu ani kód chyby.")
            return
        if self.value is not None:
            raise ValueError("Chybový Result nesmie obsahovať návratovú hodnotu.")
        if self.error is None or not self.error.strip():
            raise ValueError("Chybový Result vyžaduje neprázdny popis chyby.")
        if self.error_code is None or not self.error_code.strip():
            raise ValueError("Chybový Result vyžaduje neprázdny kód chyby.")

    @classmethod
    def ok(cls, value: T) -> Result[T]:
        """Vytvorí úspešný Result so zadanou hodnotou."""
        return cls(is_ok=True, value=value, error=None, error_code=None)

    @classmethod
    def fail(cls, error: str, error_code: str = "DOMAIN_ERROR") -> Result[T]:
        """Vytvorí chybový Result s explicitným popisom a kódom chyby."""
        return cls(is_ok=False, value=None, error=error.strip(), error_code=error_code.strip())

    @property
    def is_fail(self) -> bool:
        """Vráti True, ak operácia zlyhala."""
        return not self.is_ok

    def unwrap(self) -> T:
        """Vráti hodnotu úspešného Resultu alebo vyvolá RuntimeError pri chybe."""
        if self.is_fail:
            raise RuntimeError(f"[{self.error_code}] {self.error}")
        return self.value  # type: ignore[return-value]

    def unwrap_or(self, default: T) -> T:
        """Vráti hodnotu pri úspechu alebo zadanú predvolenú hodnotu pri chybe."""
        if self.is_fail:
            return default
        return self.value  # type: ignore[return-value]

    def map[U](self, fn: Callable[[T], U]) -> Result[U]:
        """Transformuje hodnotu úspešného Resultu alebo prenesie pôvodnú chybu."""
        if self.is_fail:
            return Result.fail(error=self.error or "Neznáma chyba", error_code=self.error_code or "DOMAIN_ERROR")
        return Result.ok(fn(self.value))  # type: ignore[arg-type]
