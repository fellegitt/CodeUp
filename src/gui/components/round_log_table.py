from __future__ import annotations
#FP: [V3|ui:C] | Tabuľkový komponent pre log posledného kola a výstup lokálnych testov.
#FD: id=ui.round_log_table | triggers=set_log_text,set_rows,clear_log | inputs=log_text,failed | outputs=QTableWidget_rows

from collections.abc import Sequence

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem, QWidget

_STATUS_COLORS: dict[str, str] = {
    "PASS": "#4EC9B0",
    "OK": "#4EC9B0",
    "FAIL": "#E53924",
    "ERROR": "#E53924",
    "WARN": "#F4B41A",
    "INFO": "#9AA4B2",
}


def _parse_log_line(raw: str, default_failed: bool) -> tuple[str, str, str] | None:
    line = raw.strip()
    if not line:
        return None
    if "|" in line:
        head, rest = (part.strip() for part in line.split("|", 1))
        upper = head.upper()
        if upper in ("PASS", "FAIL", "ERROR", "WARN", "INFO", "OK"):
            if "(" in rest and rest.endswith(")"):
                target, detail = rest.rsplit("(", 1)
                return (upper, target.strip(), detail.rstrip(")").strip())
            return (upper, rest, "")
    upper_line = line.upper()
    if upper_line.startswith(("FAIL", "ERROR", "TRACEBACK", "ASSERTIONERROR")):
        return ("FAIL", "Chyba", line)
    if upper_line.startswith(("WARN", "WARNING")):
        return ("WARN", "Upozornenie", line)
    if upper_line.startswith("PASS"):
        return ("PASS", "Test", line)
    status = "FAIL" if default_failed else "INFO"
    return (status, "Log", line)


class RoundLogTable(QTableWidget):
    """Tabuľkový prehľad výsledkov posledného kola a lokálnych testov."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(0, 3, parent)
        self._raw_text = ""
        self.setObjectName("outputLogTable")
        self.setHorizontalHeaderLabels(["Stav", "Typ / Test", "Detail"])
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        hdr = self.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)

    def set_log_text(self, text: str, failed: bool = False) -> None:
        self._raw_text = text or ""
        rows: list[tuple[str, str, str]] = []
        for raw in self._raw_text.splitlines():
            parsed = _parse_log_line(raw, default_failed=failed)
            if parsed is not None:
                rows.append(parsed)
        self.set_rows(rows)

    def set_rows(self, rows: Sequence[tuple[str, str, str]]) -> None:
        self.setRowCount(len(rows))
        for idx, (status, kind, detail) in enumerate(rows):
            st_item = QTableWidgetItem(status)
            st_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if (color_hex := _STATUS_COLORS.get(status.upper())) is not None:
                st_item.setForeground(QColor(color_hex))
            self.setItem(idx, 0, st_item)
            self.setItem(idx, 1, QTableWidgetItem(kind))
            det_item = QTableWidgetItem(detail)
            det_item.setToolTip(detail)
            self.setItem(idx, 2, det_item)

    def clear_log(self) -> None:
        self._raw_text = ""
        self.setRowCount(0)

    def toPlainText(self) -> str:
        return self._raw_text
