from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.core.process_monitor import (
    CATEGORY_BACKGROUND,
    CATEGORY_FOREGROUND,
    CATEGORY_OTHER,
    CATEGORY_WINDOWS,
    ProcessEntry,
    ProcessSnapshot,
)
from src.system.process_control import is_critical_process, terminate_process_safely
from src.system.theme_detector import ThemeMode
from src.ui.theme import get_palette


def _format_proc_speed(bps: float | None) -> str:
    if bps is None:
        return "Unavailable"
    kbps = (max(0.0, bps) * 8.0) / 1_000.0
    if kbps < 1_000.0:
        return f"{kbps:.1f} Kbps"
    return f"{kbps / 1_000.0:.2f} Mbps"


class ProcessesPage(QWidget):
    """Processes tab displaying categorized processes, network activity, and safe End Task."""

    nav_toggle_requested = Signal()
    refresh_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = ThemeMode.LIGHT
        self._entries: list[ProcessEntry] = []
        self._filtered: list[ProcessEntry] = []
        self._selected_identity: tuple[int, float | None] | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(12)

        # Header
        header = QHBoxLayout()
        self.nav_toggle_btn = QPushButton("☰")
        self.nav_toggle_btn.setObjectName("NavToggleButton")
        self.nav_toggle_btn.setFixedSize(30, 28)
        self.nav_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.nav_toggle_btn.setToolTip("Hide navigation menu")
        self.nav_toggle_btn.clicked.connect(self.nav_toggle_requested.emit)
        header.addWidget(self.nav_toggle_btn)
        header.addSpacing(6)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        h1 = QLabel("Processes")
        h1.setStyleSheet("font-size: 20px; font-weight: 700;")
        self.subtitle_lbl = QLabel("Running applications, Windows services, and per-process network activity")
        title_col.addWidget(h1)
        title_col.addWidget(self.subtitle_lbl)
        header.addLayout(title_col)
        header.addStretch(1)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.setObjectName("SecondaryButton")
        self.refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.refresh_requested.emit)

        self.end_task_btn = QPushButton("End Task")
        self.end_task_btn.setObjectName("DangerButton")
        self.end_task_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.end_task_btn.setEnabled(False)
        self.end_task_btn.clicked.connect(self._on_end_task_clicked)

        header.addWidget(self.refresh_btn)
        header.addWidget(self.end_task_btn)
        root.addLayout(header)

        # Filter + note bar
        filter_card = QFrame()
        filter_card.setObjectName("Card")
        f_lay = QVBoxLayout(filter_card)
        f_lay.setContentsMargins(14, 10, 14, 10)
        f_lay.setSpacing(8)

        controls = QHBoxLayout()
        controls.setSpacing(10)

        self.category_combo = QComboBox()
        self.category_combo.addItem("All Processes", "ALL")
        self.category_combo.addItem("Foreground Apps", CATEGORY_FOREGROUND)
        self.category_combo.addItem("Background Apps", CATEGORY_BACKGROUND)
        self.category_combo.addItem("Windows Processes", CATEGORY_WINDOWS)
        self.category_combo.addItem("Other Processes", CATEGORY_OTHER)
        self.category_combo.currentIndexChanged.connect(self._apply_filters)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Filter by process name or PID...")
        self.search_input.textChanged.connect(self._apply_filters)

        self.count_lbl = QLabel("0 processes")
        controls.addWidget(self.category_combo)
        controls.addWidget(self.search_input, 1)
        controls.addWidget(self.count_lbl)
        f_lay.addLayout(controls)

        self.note_lbl = QLabel("Collecting process list...")
        f_lay.addWidget(self.note_lbl)
        root.addWidget(filter_card)

        # Table card
        table_card = QFrame()
        table_card.setObjectName("Card")
        t_lay = QVBoxLayout(table_card)
        t_lay.setContentsMargins(1, 1, 1, 1)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Process Name", "Category", "PID", "Download", "Upload", "Status"])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col in (1, 2, 3, 4, 5):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        self.table.cellClicked.connect(self._on_row_clicked)
        t_lay.addWidget(self.table)
        root.addWidget(table_card, 1)

        self.apply_theme(ThemeMode.LIGHT)

    def apply_theme(self, mode: ThemeMode) -> None:
        self._theme = mode
        p = get_palette(mode)
        self.subtitle_lbl.setStyleSheet(f"font-size: 11px; color: {p['text_muted']};")
        self.count_lbl.setStyleSheet(f"font-size: 11px; font-weight: 600; color: {p['text_muted']};")
        self.note_lbl.setStyleSheet(f"font-size: 11px; color: {p['text_muted']};")
        self.search_input.setStyleSheet(
            f"background-color: {p['surface_low']}; color: {p['text']}; "
            f"border: 1px solid {p['border']}; border-radius: 6px; padding: 5px 10px; font-size: 12px;"
        )

    def set_snapshot(self, snap: ProcessSnapshot) -> None:
        self._entries = list(snap.entries)
        self.note_lbl.setText(snap.measurement_note)
        self._apply_filters()

    def _apply_filters(self) -> None:
        cat = str(self.category_combo.currentData() or "ALL")
        query = self.search_input.text().strip().lower()

        filtered: list[ProcessEntry] = []
        for e in self._entries:
            if cat != "ALL" and e.category != cat:
                continue
            if query and query not in e.name.lower() and query not in str(e.pid):
                continue
            filtered.append(e)

        self._filtered = filtered
        self.count_lbl.setText(f"{len(filtered)} processes")
        self._render_table()

    def _render_table(self) -> None:
        self.table.setRowCount(len(self._filtered))
        restored_row = -1
        for row, entry in enumerate(self._filtered):
            vals = (
                entry.name,
                entry.category,
                str(entry.pid),
                _format_proc_speed(entry.rx_bps),
                _format_proc_speed(entry.tx_bps),
                entry.status,
            )
            for col, text in enumerate(vals):
                item = QTableWidgetItem(text)
                if col in (2, 3, 4):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, col, item)

            if self._selected_identity is not None and (entry.pid, entry.create_time) == self._selected_identity:
                restored_row = row

        if restored_row >= 0:
            self.table.selectRow(restored_row)
            self._update_end_task_button(self._filtered[restored_row])
        else:
            self._selected_identity = None
            self.end_task_btn.setEnabled(False)

    def _on_row_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._filtered):
            entry = self._filtered[row]
            self._selected_identity = (entry.pid, entry.create_time)
            self._update_end_task_button(entry)

    def _update_end_task_button(self, entry: ProcessEntry) -> None:
        protected, reason = is_critical_process(entry.pid, entry.name)
        self.end_task_btn.setEnabled(not protected)
        self.end_task_btn.setToolTip(reason if protected else f"End {entry.name} (PID {entry.pid})")

    def _on_end_task_clicked(self) -> None:
        if self._selected_identity is None:
            return
        target = next(
            (e for e in self._filtered if (e.pid, e.create_time) == self._selected_identity),
            None,
        )
        if target is None:
            QMessageBox.information(self, "End Task", "The selected process is no longer in the list.")
            self.refresh_requested.emit()
            return

        protected, reason = is_critical_process(target.pid, target.name)
        if protected:
            QMessageBox.warning(self, "Protected Process", reason)
            return

        confirm = QMessageBox.question(
            self,
            "Confirm End Task",
            f"End process '{target.name}' (PID {target.pid})?\n\nUnsaved data in this process may be lost.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        result = terminate_process_safely(target.pid, target.name, target.create_time)
        if result.success:
            QMessageBox.information(self, "End Task", result.message)
        else:
            QMessageBox.warning(self, "End Task", result.message)
        self.refresh_requested.emit()
