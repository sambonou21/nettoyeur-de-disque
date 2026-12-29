#!/usr/bin/env python3
"""Nettoyeur de Disque — PySide6 desktop application for Windows.

Tabs: Vue d'ensemble, Grands fichiers, Doublons, Cache & résidus, Arborescence.
All scanning runs in background QThreads; deletes go to the Recycle Bin for
large files and duplicates, cache targets are deleted permanently.
"""
from __future__ import annotations

import html
import os
import subprocess
import sys
from datetime import datetime
from string import Template

from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame,
    QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QMainWindow, QMessageBox, QProgressBar, QPushButton, QRadioButton,
    QSizePolicy, QSpinBox, QSplitter, QStackedWidget, QTableWidget,
    QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

try:
    from send2trash import send2trash
except ImportError:  # pragma: no cover - shown as a clear runtime message
    send2trash = None

import config
import core
from core import human_size
from widgets import TreemapWidget


def resource_path(*parts: str) -> str:
    """Resolve an asset next to the script or inside a PyInstaller bundle."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


# --------------------------------------------------------------------------
# Shared state + worker thread
# --------------------------------------------------------------------------

class AppState(QObject):
    freedChanged = Signal(int)

    def __init__(self):
        super().__init__()
        self.total_freed = 0

    def add_freed(self, amount: int) -> None:
        if amount > 0:
            self.total_freed += amount
            self.freedChanged.emit(self.total_freed)


class TaskWorker(QThread):
    progress = Signal(int, str)
    finishedOk = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def is_cancelled(self) -> bool:
        return self._cancelled

    def run(self) -> None:
        try:
            result = self._fn(self)
        except Exception as exc:  # surfaced in the UI, never kills the app
            self.failed.emit(f"{type(exc).__name__}: {exc}")
            return
        if not self._cancelled:
            self.finishedOk.emit(result)


def fmt_date(timestamp: float) -> str:
    if not timestamp:
        return "—"
    try:
        return datetime.fromtimestamp(timestamp).strftime("%d/%m/%Y %H:%M")
    except (OverflowError, OSError, ValueError):
        return "—"


def explorer_select(path: str) -> None:
    try:
        subprocess.Popen(["explorer", f"/select,{os.path.normpath(path)}"])
    except OSError:
        pass


def trash_paths(paths: list[str]) -> tuple[int, int, int]:
    """Send paths to Recycle Bin. Returns (freed_bytes, deleted, failed)."""
    if send2trash is None:
        raise RuntimeError("send2trash manquant: pip install send2trash")
    freed = deleted = failed = 0
    for path in paths:
        try:
            size = os.path.getsize(path) if os.path.isfile(path) else core.dir_size(path)
            send2trash(os.path.normpath(path))
            freed += size
            deleted += 1
        except Exception:
            failed += 1
    return freed, deleted, failed


class BasePage(QWidget):
    def __init__(self, state: AppState, parent=None):
        super().__init__(parent)
        self.state = state
        self.worker: TaskWorker | None = None
        self.theme = "light"

    def accent(self) -> str:
        return "#b8ff3c" if self.theme == "dark" else "#2f8f00"

    def muted(self) -> str:
        return "#8194ab" if self.theme == "dark" else "#5f7085"

    def apply_theme(self, theme: str) -> None:
        self.theme = theme
        self._retheme()

    def _retheme(self) -> None:
        """Subclasses override to refresh hard-coded item colors."""

    def _run(self, fn, on_done, on_progress=None, on_error=None) -> bool:
        if self.worker is not None and self.worker.isRunning():
            return False
        worker = TaskWorker(fn, self)
        self.worker = worker
        if on_progress:
            worker.progress.connect(on_progress)
        worker.finishedOk.connect(on_done)
        if on_error:
            worker.failed.connect(on_error)
        else:
            worker.failed.connect(lambda msg: self._show_error(msg))
        worker.finished.connect(lambda: setattr(self, "worker", None))
        worker.start()
        return True

    def _show_error(self, msg: str) -> None:
        QMessageBox.critical(self, "Erreur", msg)

    def cancel_worker(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            self.worker.cancel()


# --------------------------------------------------------------------------
# Page: Vue d'ensemble
# --------------------------------------------------------------------------

class OverviewPage(BasePage):
    def __init__(self, state: AppState, open_treemap, open_large, get_settings=None,
                 open_cache=None, parent=None):
        super().__init__(state, parent)
        self.open_treemap = open_treemap
        self.open_large = open_large
        self.get_settings = get_settings or (lambda: {})
        self.open_cache = open_cache
        self.scan_result: dict | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        title = QLabel("Vue d'ensemble")
        title.setObjectName("pageTitle")
        subtitle = QLabel("Lecteurs de l'ordinateur, espace utilisé et raccourcis de nettoyage.")
        subtitle.setObjectName("pageSub")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        head.addLayout(titles)
        head.addStretch(1)
        refresh = QPushButton("Actualiser")
        refresh.setObjectName("ghost")
        refresh.clicked.connect(self.refresh_drives)
        head.addWidget(refresh)
        self.scan_btn = QPushButton("Scan complet")
        self.scan_btn.setObjectName("primary")
        self.scan_btn.setCursor(Qt.PointingHandCursor)
        self.scan_btn.clicked.connect(self.start_full_scan)
        head.addWidget(self.scan_btn)
        layout.addLayout(head)

        self.summary = QLabel("")
        self.summary.setObjectName("summaryBox")
        layout.addWidget(self.summary)

        self.scan_box = QFrame()
        self.scan_box.setObjectName("card")
        self.scan_box.setVisible(False)
        scan_layout = QVBoxLayout(self.scan_box)
        scan_layout.setContentsMargins(16, 14, 16, 14)
        scan_layout.setSpacing(6)
        self.scan_title = QLabel("Scan complet")
        self.scan_title.setObjectName("cardTitle")
        scan_layout.addWidget(self.scan_title)
        self.scan_progress = QProgressBar()
        self.scan_progress.setRange(0, 100)
        self.scan_progress.setValue(0)
        self.scan_progress.setTextVisible(False)
        self.scan_progress.setFixedHeight(7)
        scan_layout.addWidget(self.scan_progress)
        self.scan_status = QLabel("")
        self.scan_status.setObjectName("statusLine")
        scan_layout.addWidget(self.scan_status)
        self.scan_report = QLabel("")
        self.scan_report.setWordWrap(True)
        scan_layout.addWidget(self.scan_report)
        scan_actions = QHBoxLayout()
        self.go_cache_btn = QPushButton("Ouvrir Cache & résidus")
        self.go_cache_btn.setObjectName("primary")
        self.go_cache_btn.clicked.connect(self._go_cache)
        self.go_large_btn = QPushButton("Voir les grands fichiers")
        self.go_large_btn.setObjectName("ghost")
        self.go_large_btn.clicked.connect(self._go_large)
        scan_actions.addWidget(self.go_cache_btn)
        scan_actions.addWidget(self.go_large_btn)
        scan_actions.addStretch(1)
        scan_layout.addLayout(scan_actions)
        layout.addWidget(self.scan_box)

        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(14)
        layout.addWidget(self.grid_host)
        layout.addStretch(1)
        self.refresh_drives()

    # --- one-click full scan ---
    def start_full_scan(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        self.scan_box.setVisible(True)
        self.scan_btn.setEnabled(False)
        self.scan_progress.setRange(0, 100)
        self.scan_progress.setValue(0)
        self.scan_report.setText("")
        self.scan_status.setText("Analyse des caches et des grands fichiers…")
        settings_snapshot = dict(self.get_settings())

        def job(worker: TaskWorker):
            return core.scan_full(
                settings_snapshot,
                progress=lambda pct, msg: worker.progress.emit(pct, msg),
                cancel=worker.is_cancelled,
            )

        started = self._run(job, self._scan_done, self._scan_progress)
        if started and self.worker is not None:
            self.worker.finished.connect(self._scan_finished)

    def _scan_finished(self) -> None:
        self.scan_btn.setEnabled(True)

    def _scan_progress(self, pct: int, msg: str) -> None:
        if pct < 0:
            self.scan_progress.setRange(0, 0)
        else:
            self.scan_progress.setRange(0, 100)
            self.scan_progress.setValue(pct)
        self.scan_status.setText(msg)

    def _scan_done(self, result: dict) -> None:
        self.scan_result = result
        self.scan_progress.setRange(0, 100)
        self.scan_progress.setValue(100)
        cats = core.cache_categories()
        labels = {cat["key"]: cat["label"] for cat in cats}
        size_map = result.get("cache", {})
        top = sorted(
            ((key, value[0]) for key, value in size_map.items() if value[0] > 0),
            key=lambda item: item[1], reverse=True,
        )[:3]
        top_txt = " · ".join(f"{labels.get(key, key)} : {human_size(size)}" for key, size in top)
        total = result.get("total_bytes", 0)
        files = result.get("total_files", 0)
        protected = result.get("total_protected", 0)
        large = result.get("large_files", [])
        large_total = sum(item["size"] for item in large)
        lines = [
            f"♻ {human_size(total)} récupérables sur {files} fichier(s) de cache "
            f"({protected} protégé(s) exclus).",
        ]
        if top_txt:
            lines.append("Principales sources : " + top_txt + ".")
        lines.append(
            f"📁 {len(large)} fichier(s) de plus de 200 Mo dans {result.get('large_root', '')} "
            f"({human_size(large_total)})."
        )
        if large:
            first = large[0]
            lines.append(f"Plus gros : {first['path']} — {human_size(first['size'])}")
        lines.append("Utilise « Cache & résidus » pour nettoyer ou « Grands fichiers » pour traiter la liste.")
        self.scan_report.setText("\n".join(lines))
        self.scan_status.setText("Scan complet terminé.")
        self.scan_title.setText(f"Scan complet — {human_size(total)} récupérables")

    def _go_cache(self) -> None:
        if self.open_cache:
            self.open_cache()

    def _go_large(self) -> None:
        root = self.scan_result.get("large_root") if self.scan_result else None
        if root:
            self.open_large(root)
        else:
            self.open_large(core.default_scan_root())

    def refresh_drives(self) -> None:
        while self.grid.count():
            item = self.grid.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()
        drives = core.list_drives()
        if not drives:
            empty = QLabel("Aucun lecteur détecté.")
            empty.setObjectName("pageSub")
            self.grid.addWidget(empty, 0, 0)
            self.summary.setText("")
            return
        total = sum(d["total"] for d in drives)
        free = sum(d["free"] for d in drives)
        used = total - free
        self.summary.setText(
            f"{len(drives)} lecteur(s) — {human_size(used)} utilisés sur {human_size(total)} "
            f"· {human_size(free)} libres ({used / total * 100:.0f} % occupés)"
        )
        for index, drive in enumerate(drives):
            self.grid.addWidget(self._drive_card(drive), index // 2, index % 2)

    def _drive_card(self, drive: dict) -> QFrame:
        card = QFrame()
        card.setObjectName("card")
        box = QVBoxLayout(card)
        box.setContentsMargins(18, 16, 18, 16)
        box.setSpacing(9)

        top = QHBoxLayout()
        name = QLabel(f"{drive['letter_short']}  {drive['label']}")
        name.setObjectName("cardTitle")
        kind = QLabel(drive["kind"])
        kind.setObjectName("tag")
        top.addWidget(name)
        top.addStretch(1)
        top.addWidget(kind)
        box.addLayout(top)

        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(int(round(drive["pct"])))
        bar.setTextVisible(False)
        bar.setFixedHeight(9)
        pct = drive["pct"]
        color = "#ff6277" if pct >= 90 else ("#ffb84d" if pct >= 75 else "#b8ff3c")
        bar.setStyleSheet(f"QProgressBar::chunk {{ background: {color}; border-radius: 4px; }}")
        box.addWidget(bar)

        info = QLabel(
            f"{human_size(drive['used'])} utilisés · {human_size(drive['free'])} libres "
            f"sur {human_size(drive['total'])} ({pct:.0f} %)"
        )
        info.setObjectName("cardDetail")
        box.addWidget(info)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        btn_tree = QPushButton("Explorer l'arborescence")
        btn_tree.setObjectName("ghost")
        btn_tree.clicked.connect(lambda _=False, root=drive["letter"]: self.open_treemap(root))
        btn_large = QPushButton("Grands fichiers")
        btn_large.setObjectName("ghost")
        btn_large.clicked.connect(lambda _=False, root=drive["letter"]: self.open_large(root))
        actions.addWidget(btn_tree)
        actions.addWidget(btn_large)
        actions.addStretch(1)
        box.addLayout(actions)
        return card


# --------------------------------------------------------------------------
# Page: Grands fichiers
# --------------------------------------------------------------------------

class LargeFilesPage(BasePage):
    def __init__(self, state: AppState, parent=None):
        super().__init__(state, parent)
        self.rows: list[dict] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        title = QLabel("Grands fichiers")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        subtitle = QLabel("Repère les fichiers qui pèsent le plus lourd et envoie-les à la corbeille.")
        subtitle.setObjectName("pageSub")
        layout.addWidget(subtitle)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(QLabel("Dossier :"))
        self.path_edit = QLineEdit(core.default_scan_root())
        self.path_edit.setObjectName("pathEdit")
        bar.addWidget(self.path_edit, 1)
        browse = QPushButton("Parcourir…")
        browse.setObjectName("ghost")
        browse.clicked.connect(self._browse)
        bar.addWidget(browse)
        bar.addWidget(QLabel("Taille min :"))
        self.min_spin = QSpinBox()
        self.min_spin.setRange(1, 1024 * 1024)
        self.min_spin.setValue(50)
        self.min_spin.setSuffix(" Mo")
        self.min_spin.setFixedWidth(110)
        bar.addWidget(self.min_spin)
        self.scan_btn = QPushButton("Analyser")
        self.scan_btn.setObjectName("primary")
        self.scan_btn.clicked.connect(self.start_scan)
        bar.addWidget(self.scan_btn)
        self.cancel_btn = QPushButton("Annuler")
        self.cancel_btn.setObjectName("danger")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel)
        bar.addWidget(self.cancel_btn)
        layout.addLayout(bar)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(7)
        layout.addWidget(self.progress)
        self.status = QLabel("Prêt à analyser.")
        self.status.setObjectName("statusLine")
        layout.addWidget(self.status)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Nom", "Taille", "Modifié le", "Emplacement"])
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.ExtendedSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 280)
        self.table.doubleClicked.connect(self._open_selected_location)
        layout.addWidget(self.table, 1)

        foot = QHBoxLayout()
        self.total_label = QLabel("Aucun résultat.")
        self.total_label.setObjectName("statusLine")
        foot.addWidget(self.total_label, 1)
        self.open_btn = QPushButton("Voir l'emplacement")
        self.open_btn.setObjectName("ghost")
        self.open_btn.clicked.connect(self._open_selected_location)
        foot.addWidget(self.open_btn)
        self.delete_btn = QPushButton("Mettre à la corbeille")
        self.delete_btn.setObjectName("danger")
        self.delete_btn.clicked.connect(self._delete_selected)
        foot.addWidget(self.delete_btn)
        layout.addLayout(foot)

    def set_folder(self, path: str) -> None:
        self.path_edit.setText(path)
        self.start_scan()

    def _browse(self) -> None:
        start = self.path_edit.text().strip() or core.default_scan_root()
        chosen = QFileDialog.getExistingDirectory(self, "Choisir un dossier à analyser", start)
        if chosen:
            self.path_edit.setText(os.path.normpath(chosen))

    def _cancel(self) -> None:
        self.cancel_worker()
        self.status.setText("Annulation demandée…")

    def start_scan(self) -> None:
        root = self.path_edit.text().strip().strip('"')
        if not root or not os.path.exists(root):
            QMessageBox.warning(self, "Dossier introuvable", "Choisis un dossier valide à analyser.")
            return
        min_bytes = self.min_spin.value() * 1024 * 1024
        try:
            min_bytes = max(1024, int(min_bytes))
        except OverflowError:
            min_bytes = 1024 * 1024 * 1024
        self.scan_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.progress.setRange(0, 0)
        self.status.setText(f"Analyse de {root}…")
        self.table.setRowCount(0)
        self.rows = []

        def job(worker: TaskWorker):
            return core.find_large_files(
                root, min_bytes, limit=400,
                progress=lambda pct, msg: worker.progress.emit(pct, msg),
                cancel=worker.is_cancelled,
            )

        self._run(job, self._scan_done, self._on_progress)
        if self.worker is not None:
            self.worker.finished.connect(self._scan_finished_any)

    def _scan_finished_any(self) -> None:
        self.scan_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        if self.progress.maximum() == 0:
            self.progress.setRange(0, 100)
            self.progress.setValue(0)

    def _on_progress(self, pct: int, msg: str) -> None:
        if pct < 0:
            self.progress.setRange(0, 0)
        else:
            self.progress.setRange(0, 100)
            self.progress.setValue(pct)
        self.status.setText(msg)

    def _scan_done(self, result) -> None:
        files, walked = result
        self.rows = files
        self.table.setRowCount(len(files))
        for row, info in enumerate(files):
            name_item = QTableWidgetItem(os.path.basename(info["path"]))
            name_item.setData(Qt.UserRole, info["path"])
            name_item.setData(Qt.UserRole + 1, info["size"])
            size_item = QTableWidgetItem(human_size(info["size"]))
            size_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            date_item = QTableWidgetItem(fmt_date(info["mtime"]))
            path_item = QTableWidgetItem(os.path.dirname(info["path"]))
            path_item.setForeground(QColor(self.muted()))
            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, size_item)
            self.table.setItem(row, 2, date_item)
            self.table.setItem(row, 3, path_item)
        total = sum(info["size"] for info in files)
        self.total_label.setText(
            f"{len(files)} fichier(s) · {human_size(total)} · {walked} fichiers parcourus"
        )
        self.status.setText("Analyse terminée." if files else "Aucun fichier au-dessus du seuil.")
        self.progress.setRange(0, 100)
        self.progress.setValue(100 if files else 0)

    def _selected_rows(self) -> list[int]:
        return sorted({idx.row() for idx in self.table.selectionModel().selectedRows()})

    def _open_selected_location(self) -> None:
        rows = self._selected_rows()
        if not rows:
            return
        item = self.table.item(rows[0], 0)
        if item:
            explorer_select(item.data(Qt.UserRole))

    def _delete_selected(self) -> None:
        rows = self._selected_rows()
        if not rows:
            QMessageBox.information(self, "Aucune sélection", "Sélectionne un ou plusieurs fichiers.")
            return
        paths = []
        sizes = {}
        for row in rows:
            item = self.table.item(row, 0)
            if item:
                path = item.data(Qt.UserRole)
                paths.append(path)
                sizes[path] = int(item.data(Qt.UserRole + 1) or 0)
        total = sum(sizes.values())
        answer = QMessageBox.question(
            self, "Envoyer à la corbeille",
            f"Envoyer {len(paths)} fichier(s) ({human_size(total)}) à la corbeille ?\n\n"
            "Les fichiers restent récupérables depuis la corbeille de Windows.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        freed, deleted, failed = trash_paths(paths)
        self.state.add_freed(freed)
        for row in reversed(rows):
            self.table.removeRow(row)
        self.total_label.setText(
            f"{deleted} fichier(s) envoyé(s) à la corbeille · {human_size(freed)} libérés"
            + (f" · {failed} échec(s)" if failed else "")
        )

    def _retheme(self) -> None:
        color = QColor(self.muted())
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 3)
            if item is not None:
                item.setForeground(color)


# --------------------------------------------------------------------------
# Page: Doublons
# --------------------------------------------------------------------------

class DuplicatesPage(BasePage):
    def __init__(self, state: AppState, parent=None):
        super().__init__(state, parent)
        self.groups: list[dict] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        title = QLabel("Doublons")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        subtitle = QLabel("Fichiers strictement identiques (taille + empreinte SHA-256). Un exemplaire par groupe est décoché.")
        subtitle.setObjectName("pageSub")
        layout.addWidget(subtitle)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(QLabel("Dossier :"))
        self.path_edit = QLineEdit(core.default_scan_root())
        self.path_edit.setObjectName("pathEdit")
        bar.addWidget(self.path_edit, 1)
        browse = QPushButton("Parcourir…")
        browse.setObjectName("ghost")
        browse.clicked.connect(self._browse)
        bar.addWidget(browse)
        bar.addWidget(QLabel("Taille min :"))
        self.min_spin = QSpinBox()
        self.min_spin.setRange(1, 100000)
        self.min_spin.setValue(1)
        self.min_spin.setSuffix(" Mo")
        self.min_spin.setFixedWidth(105)
        bar.addWidget(self.min_spin)
        self.scan_btn = QPushButton("Chercher les doublons")
        self.scan_btn.setObjectName("primary")
        self.scan_btn.clicked.connect(self.start_scan)
        bar.addWidget(self.scan_btn)
        self.cancel_btn = QPushButton("Annuler")
        self.cancel_btn.setObjectName("danger")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel)
        bar.addWidget(self.cancel_btn)
        layout.addLayout(bar)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(7)
        layout.addWidget(self.progress)
        self.status = QLabel("Prêt à chercher.")
        self.status.setObjectName("statusLine")
        layout.addWidget(self.status)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Groupe / fichier", "Taille", "Modifié le"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree.header().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.tree.setColumnWidth(0, 520)
        layout.addWidget(self.tree, 1)

        foot = QHBoxLayout()
        self.summary_label = QLabel("Aucun résultat.")
        self.summary_label.setObjectName("statusLine")
        foot.addWidget(self.summary_label, 1)
        self.delete_btn = QPushButton("Supprimer la sélection (corbeille)")
        self.delete_btn.setObjectName("danger")
        self.delete_btn.clicked.connect(self._delete_checked)
        foot.addWidget(self.delete_btn)
        layout.addLayout(foot)

    def set_folder(self, path: str) -> None:
        self.path_edit.setText(path)
        self.start_scan()

    def _browse(self) -> None:
        start = self.path_edit.text().strip() or core.default_scan_root()
        chosen = QFileDialog.getExistingDirectory(self, "Choisir un dossier à analyser", start)
        if chosen:
            self.path_edit.setText(os.path.normpath(chosen))

    def _cancel(self) -> None:
        self.cancel_worker()
        self.status.setText("Annulation demandée…")

    def start_scan(self) -> None:
        root = self.path_edit.text().strip().strip('"')
        if not root or not os.path.exists(root):
            QMessageBox.warning(self, "Dossier introuvable", "Choisis un dossier valide à analyser.")
            return
        min_bytes = max(1, self.min_spin.value()) * 1024 * 1024
        self.scan_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.progress.setRange(0, 0)
        self.status.setText(f"Recherche de doublons dans {root}…")
        self.tree.clear()
        self.groups = []

        def job(worker: TaskWorker):
            return core.find_duplicates(
                root, min_bytes,
                progress=lambda pct, msg: worker.progress.emit(pct, msg),
                cancel=worker.is_cancelled,
            )

        started = self._run(job, self._scan_done, self._on_progress)
        if started and self.worker is not None:
            self.worker.finished.connect(self._scan_finished_any)

    def _scan_finished_any(self) -> None:
        self.scan_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        if self.progress.maximum() == 0:
            self.progress.setRange(0, 100)
            self.progress.setValue(0)

    def _on_progress(self, pct: int, msg: str) -> None:
        if pct < 0:
            self.progress.setRange(0, 0)
        else:
            self.progress.setRange(0, 100)
            self.progress.setValue(pct)
        self.status.setText(msg)

    def _scan_done(self, groups: list[dict]) -> None:
        self.groups = groups
        self.tree.clear()
        for group in groups:
            parent = QTreeWidgetItem(self.tree)
            parent.setText(0, f"{group['count']} copies identiques · {human_size(group['size'])} chacune")
            parent.setText(1, human_size(group["size"]))
            parent.setText(2, f"{human_size(group['wasted'])} récupérables")
            parent.setForeground(0, QColor(self.accent()))
            parent.setForeground(2, QColor("#ffb84d" if self.theme == "dark" else "#a86400"))
            font = parent.font(0)
            font.setBold(True)
            parent.setFont(0, font)
            parent.setData(0, Qt.UserRole, group["size"])
            for index, info in enumerate(group["files"]):
                child = QTreeWidgetItem(parent)
                child.setText(0, info["path"])
                child.setText(1, human_size(info["size"]))
                child.setText(2, fmt_date(info["mtime"]))
                child.setData(0, Qt.UserRole, info["path"])
                child.setData(0, Qt.UserRole + 1, info["size"])
                child.setFlags(child.flags() | Qt.ItemIsUserCheckable)
                # Keep the first copy, pre-check the others for deletion.
                child.setCheckState(0, Qt.Unchecked if index == 0 else Qt.Checked)
            parent.setExpanded(True)
        self._update_summary()
        self.status.setText("Recherche terminée." if groups else "Aucun doublon trouvé.")
        self.progress.setRange(0, 100)
        self.progress.setValue(100 if groups else 0)

    def _update_summary(self) -> None:
        wasted = 0
        count = 0
        for index in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(index)
            files = [parent.child(i) for i in range(parent.childCount())]
            if not files:
                continue
            size = int(parent.data(0, Qt.UserRole) or 0)
            count += 1
            wasted += size * (len(files) - 1)
        self.summary_label.setText(
            f"{count} groupe(s) de doublons · {human_size(wasted)} récupérables"
            if count else "Aucun doublon."
        )

    def _delete_checked(self) -> None:
        victims: list[tuple[QTreeWidgetItem, QTreeWidgetItem]] = []
        total = 0
        for index in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(index)
            for child_index in range(parent.childCount()):
                child = parent.child(child_index)
                if child.checkState(0) == Qt.Checked:
                    victims.append((parent, child))
                    total += int(child.data(0, Qt.UserRole + 1) or 0)
        if not victims:
            QMessageBox.information(self, "Aucune sélection", "Coche les fichiers à supprimer.")
            return
        answer = QMessageBox.question(
            self, "Supprimer les doublons",
            f"Envoyer {len(victims)} fichier(s) ({human_size(total)}) à la corbeille ?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        paths = [child.data(0, Qt.UserRole) for _, child in victims]
        freed, deleted, failed = trash_paths(paths)
        self.state.add_freed(freed)
        # Remove deleted children; drop groups left with a single copy.
        for parent, child in victims:
            parent.removeChild(child)
        for index in reversed(range(self.tree.topLevelItemCount())):
            parent = self.tree.topLevelItem(index)
            if parent.childCount() <= 1:
                self.tree.takeTopLevelItem(index)
            else:
                parent.setText(0, f"{parent.childCount()} copies identiques · {human_size(int(parent.data(0, Qt.UserRole) or 0))} chacune")
        self._update_summary()
        self.summary_label.setText(
            self.summary_label.text()
            + f"  ·  {deleted} supprimé(s), {human_size(freed)} libérés"
            + (f", {failed} échec(s)" if failed else "")
        )

    def _retheme(self) -> None:
        accent = QColor(self.accent())
        for index in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(index)
            parent.setForeground(0, accent)


# --------------------------------------------------------------------------
# Page: Cache & résidus
# --------------------------------------------------------------------------

class CachePage(BasePage):
    def __init__(self, state: AppState, get_settings, parent=None):
        super().__init__(state, parent)
        self.get_settings = get_settings
        self.categories = core.cache_categories()
        self.sizes: dict[str, tuple[int, int, int]] = {}
        self._measured = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        title = QLabel("Cache & résidus")
        title.setObjectName("pageTitle")
        subtitle = QLabel("Fichiers temporaires et caches supprimables sans risque (ils se régénèrent).")
        subtitle.setObjectName("pageSub")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        head.addLayout(titles)
        head.addStretch(1)
        refresh = QPushButton("Actualiser les tailles")
        refresh.setObjectName("ghost")
        refresh.clicked.connect(self.refresh_sizes)
        head.addWidget(refresh)
        layout.addLayout(head)

        self.protect_banner = QLabel("")
        self.protect_banner.setObjectName("protectBanner")
        self.protect_banner.setWordWrap(True)
        layout.addWidget(self.protect_banner)

        self.table = QTableWidget(len(self.categories), 4)
        self.table.setHorizontalHeaderLabels(["", "Catégorie", "Taille", "Détail"])
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.NoSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 40)
        self.table.verticalHeader().setDefaultSectionSize(46)
        for row, cat in enumerate(self.categories):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            check.setCheckState(Qt.Checked)
            check.setData(Qt.UserRole, cat["key"])
            name = f"{cat['label']}" + (" (admin)" if cat["admin"] else "")
            name_item = QTableWidgetItem(name)
            name_item.setFont(QFont("Segoe UI", 10, QFont.DemiBold))
            size_item = QTableWidgetItem("…")
            size_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            detail_item = QTableWidgetItem(cat["desc"])
            detail_item.setForeground(QColor(self.muted()))
            self.table.setItem(row, 0, check)
            self.table.setItem(row, 1, name_item)
            self.table.setItem(row, 2, size_item)
            self.table.setItem(row, 3, detail_item)
        layout.addWidget(self.table, 1)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(7)
        layout.addWidget(self.progress)
        self.status = QLabel("Prêt.")
        self.status.setObjectName("statusLine")
        layout.addWidget(self.status)

        foot = QHBoxLayout()
        self.total_label = QLabel("Total sélectionné : —")
        self.total_label.setObjectName("statusLine")
        foot.addWidget(self.total_label, 1)
        self.clean_btn = QPushButton("Nettoyer la sélection")
        self.clean_btn.setObjectName("primary")
        self.clean_btn.clicked.connect(self._clean_selected)
        foot.addWidget(self.clean_btn)
        layout.addLayout(foot)

        for row in range(len(self.categories)):
            self.table.item(row, 0).setCheckState(Qt.Checked)
        self.table.itemChanged.connect(lambda _item: self._recompute_total())

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._measured:
            self._measured = True
            self.refresh_sizes()

    def _active_rules(self) -> tuple[float, list[str], list[str]]:
        settings = self.get_settings() if self.get_settings else {}
        return core.rules_from_settings(settings)

    def _update_banner(self) -> None:
        min_age, extra, exts = self._active_rules()
        if min_age > 0:
            age_txt = f"aucun fichier modifié depuis moins de {min_age:g} h n'est touché"
        else:
            age_txt = "filtre d'âge désactivé (seuls les fichiers verrouillés et les dossiers protégés sont épargnés)"
        txt = (
            "🛡 Protection active : " + age_txt + ". Les dossiers de travail (opencode, VS Code, "
            "Cursor, JetBrains, Python/pip, npm, cargo, build…), vos dossiers protégés "
            f"({len(extra)}) et vos extensions exclues ({len(exts)}) ne sont jamais mesurés comme supprimables."
        )
        self.protect_banner.setText(txt)

    def refresh_sizes(self) -> None:
        self._update_banner()
        self.status.setText("Calcul des tailles…")
        self.progress.setRange(0, 0)
        cats = list(self.categories)
        min_age, extra, exts = self._active_rules()

        def job(worker: TaskWorker):
            result: dict[str, tuple[int, int, int]] = {}
            for index, cat in enumerate(cats):
                if worker.is_cancelled():
                    break
                worker.progress.emit(int(index * 100 / max(1, len(cats))), f"Mesure : {cat['label']}")
                size, count, protected = core.measure_paths(
                    cat["paths"], worker.is_cancelled,
                    min_age_hours=min_age, extra_dirs=extra, excluded_exts=exts,
                )
                result[cat["key"]] = (size, count, protected)
            return result

        self._run(job, self._sizes_done, self._on_progress, on_error=self._error_done)

    def _error_done(self, msg: str) -> None:
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.status.setText("Erreur : " + msg)

    def _on_progress(self, pct: int, msg: str) -> None:
        if pct < 0:
            self.progress.setRange(0, 0)
        else:
            self.progress.setRange(0, 100)
            self.progress.setValue(pct)
        self.status.setText(msg)

    def _sizes_done(self, sizes: dict[str, tuple[int, int, int]]) -> None:
        self.sizes = sizes
        for row, cat in enumerate(self.categories):
            size, count, protected = sizes.get(cat["key"], (0, 0, 0))
            item = self.table.item(row, 2)
            item.setText(human_size(size) if count else "—")
            item.setForeground(QColor(self.accent()) if size > 0 else QColor(self.muted()))
            detail = self.table.item(row, 3)
            extra = f"  ·  {count} fichier(s)" if count else "  ·  vide"
            if protected:
                extra += f"  ·  {protected} protégé(s)"
            detail.setText(cat["desc"] + extra)
        self.progress.setRange(0, 100)
        self.progress.setValue(100)
        self.status.setText("Tailles calculées.")
        self._recompute_total()

    def _retheme(self) -> None:
        for row, cat in enumerate(self.categories):
            size = self.sizes.get(cat["key"], (0, 0, 0))[0]
            item = self.table.item(row, 2)
            if item is not None:
                item.setForeground(QColor(self.accent()) if size > 0 else QColor(self.muted()))
            detail = self.table.item(row, 3)
            if detail is not None:
                detail.setForeground(QColor(self.muted()))

    def _checked_categories(self) -> list[dict]:
        chosen = []
        for row, cat in enumerate(self.categories):
            item = self.table.item(row, 0)
            if item.checkState() == Qt.Checked:
                chosen.append(cat)
        return chosen

    def _recompute_total(self) -> None:
        total = sum(self.sizes.get(cat["key"], (0, 0, 0))[0] for cat in self._checked_categories())
        self.total_label.setText(f"Total sélectionné : {human_size(total)}")

    def _clean_selected(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        chosen = self._checked_categories()
        if not chosen:
            QMessageBox.information(self, "Aucune sélection", "Coche au moins une catégorie.")
            return
        paths: list[str] = []
        for cat in chosen:
            paths.extend(cat["paths"])
        if not paths:
            QMessageBox.information(self, "Rien à nettoyer", "Les catégories sélectionnées sont déjà vides.")
            return
        min_age, extra, exts = self._active_rules()
        estimated = sum(self.sizes.get(cat["key"], (0, 0, 0))[0] for cat in chosen)
        names = "\n".join("• " + cat["label"] for cat in chosen)
        rules = (
            f"• fichiers modifiés depuis moins de {min_age:g} h : ignorés\n"
            if min_age > 0 else ""
        )
        rules += "• dossiers de travail (opencode, VS Code, IDEs, toolchains) et dossiers protégés : jamais touchés\n"
        if exts:
            rules += f"• extensions exclues ({', '.join(exts)}) : ignorées\n"
        rules += "• fichiers verrouillés par un programme ouvert : ignorés"
        answer = QMessageBox.question(
            self, "Nettoyer le cache",
            f"Supprimer définitivement les fichiers de :\n{names}\n\n"
            f"Environ {human_size(estimated)} seront libérés.\n\n{rules}",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self.clean_btn.setEnabled(False)
        self.progress.setRange(0, 0)
        self.status.setText("Nettoyage en cours…")

        def job(worker: TaskWorker):
            return core.clean_cache_paths(
                paths,
                cancel=worker.is_cancelled,
                progress=lambda pct, msg: worker.progress.emit(pct, msg),
                min_age_hours=min_age,
                extra_dirs=extra,
                excluded_exts=exts,
            )

        self._run(job, self._clean_done, self._on_progress, on_error=self._clean_error)
        if self.worker is not None:
            self.worker.finished.connect(lambda: self.clean_btn.setEnabled(True))

    def _clean_error(self, msg: str) -> None:
        self.clean_btn.setEnabled(True)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.status.setText("Erreur : " + msg)

    def _clean_done(self, result: dict) -> None:
        self.clean_btn.setEnabled(True)
        freed = result.get("freed", 0)
        self.state.add_freed(freed)
        self.progress.setRange(0, 100)
        self.progress.setValue(100)
        parts = [f"{result.get('deleted', 0)} fichier(s) supprimé(s) · {human_size(freed)} libérés"]
        if result.get("skipped"):
            parts.append(f"{result['skipped']} verrouillé(s)")
        if result.get("protected"):
            parts.append(f"{result['protected']} protégé(s) ({human_size(result.get('protected_bytes', 0))})")
        self.status.setText(" · ".join(parts))
        # Re-measure the categories that were cleaned once the worker is done.
        self.sizes = {}
        QTimer.singleShot(150, self.refresh_sizes)


# --------------------------------------------------------------------------
# Page: Arborescence (treemap)
# --------------------------------------------------------------------------

class TreemapPage(BasePage):
    def __init__(self, state: AppState, parent=None):
        super().__init__(state, parent)
        self.history: list[str] = []
        self.current_path = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        title = QLabel("Arborescence")
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        subtitle = QLabel("Carte proportionnelle de l'espace disque. Double-clique un dossier pour descendre.")
        subtitle.setObjectName("pageSub")
        layout.addWidget(subtitle)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.up_btn = QPushButton("← Remonter")
        self.up_btn.setObjectName("ghost")
        self.up_btn.setEnabled(False)
        self.up_btn.clicked.connect(self._go_up)
        bar.addWidget(self.up_btn)
        self.path_edit = QLineEdit(core.default_scan_root())
        self.path_edit.setObjectName("pathEdit")
        bar.addWidget(self.path_edit, 1)
        browse = QPushButton("Parcourir…")
        browse.setObjectName("ghost")
        browse.clicked.connect(self._browse)
        bar.addWidget(browse)
        self.scan_btn = QPushButton("Analyser")
        self.scan_btn.setObjectName("primary")
        self.scan_btn.clicked.connect(self.start_scan)
        bar.addWidget(self.scan_btn)
        self.cancel_btn = QPushButton("Annuler")
        self.cancel_btn.setObjectName("danger")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel)
        bar.addWidget(self.cancel_btn)
        layout.addLayout(bar)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(7)
        layout.addWidget(self.progress)
        self.status = QLabel("Prêt à analyser.")
        self.status.setObjectName("statusLine")
        layout.addWidget(self.status)

        splitter = QSplitter(Qt.Horizontal)
        self.treemap = TreemapWidget()
        self.treemap.itemActivated.connect(self._drill)
        self.treemap.itemSelected.connect(self._highlight_row)
        splitter.addWidget(self.treemap)

        right = QWidget()
        right_box = QVBoxLayout(right)
        right_box.setContentsMargins(10, 0, 0, 0)
        right_box.setSpacing(8)
        self.crumb = QLabel("—")
        self.crumb.setObjectName("crumb")
        right_box.addWidget(self.crumb)
        self.child_table = QTableWidget(0, 3)
        self.child_table.setHorizontalHeaderLabels(["Nom", "Taille", "%"])
        self.child_table.verticalHeader().setVisible(False)
        self.child_table.setShowGrid(False)
        self.child_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.child_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.child_table.setSelectionMode(QTableWidget.SingleSelection)
        header = self.child_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.child_table.doubleClicked.connect(self._drill_from_table)
        right_box.addWidget(self.child_table, 1)
        right_box.addWidget(self._hint())
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        layout.addWidget(splitter, 1)

    def _hint(self) -> QLabel:
        hint = QLabel("Astuce : double-clic sur un dossier pour l'explorer.")
        hint.setObjectName("statusLine")
        hint.setWordWrap(True)
        return hint

    def scan_path(self, path: str, push_history: bool = False) -> None:
        if not path or not os.path.isdir(path):
            return
        if push_history and self.current_path and self.current_path != path:
            self.history.append(self.current_path)
        elif not self.history:
            self.history = [path]
        self.current_path = path
        self.path_edit.setText(path)
        self.up_btn.setEnabled(len(self.history) > 1)
        self.scan_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.progress.setRange(0, 0)
        self.status.setText(f"Analyse de {path}…")

        def job(worker: TaskWorker):
            return core.folder_children(
                path,
                cancel=worker.is_cancelled,
                progress=lambda pct, msg: worker.progress.emit(pct, msg),
            )

        started = self._run(job, self._scan_done, self._on_progress)
        if started and self.worker is not None:
            self.worker.finished.connect(self._scan_finished_any)

    def start_scan(self) -> None:
        path = self.path_edit.text().strip().strip('"')
        if not path or not os.path.isdir(path):
            QMessageBox.warning(self, "Dossier introuvable", "Choisis un dossier valide à analyser.")
            return
        self.history = []
        self.current_path = ""
        self.scan_path(path)

    def _browse(self) -> None:
        start = self.path_edit.text().strip() or core.default_scan_root()
        chosen = QFileDialog.getExistingDirectory(self, "Choisir un dossier à explorer", start)
        if chosen:
            self.path_edit.setText(os.path.normpath(chosen))

    def _cancel(self) -> None:
        self.cancel_worker()
        self.status.setText("Annulation demandée…")

    def _go_up(self) -> None:
        if len(self.history) > 1:
            parent = self.history.pop()
            self.scan_path(parent, push_history=False)
            self.up_btn.setEnabled(len(self.history) > 1)

    def _drill(self, item: dict) -> None:
        if item.get("is_dir"):
            self.scan_path(item["path"], push_history=True)
            self.up_btn.setEnabled(len(self.history) > 1)

    def _drill_from_table(self) -> None:
        row = self.child_table.currentRow()
        if row < 0:
            return
        item = self.child_table.item(row, 0)
        if item:
            payload = item.data(Qt.UserRole)
            if payload and payload.get("is_dir"):
                self._drill(payload)

    def _highlight_row(self, item: dict) -> None:
        for row in range(self.child_table.rowCount()):
            cell = self.child_table.item(row, 0)
            if cell and cell.data(Qt.UserRole) == item:
                self.child_table.selectRow(row)
                break

    def _scan_finished_any(self) -> None:
        self.scan_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        if self.progress.maximum() == 0:
            self.progress.setRange(0, 100)
            self.progress.setValue(0)

    def _on_progress(self, pct: int, msg: str) -> None:
        if pct < 0:
            self.progress.setRange(0, 0)
        else:
            self.progress.setRange(0, 100)
            self.progress.setValue(pct)
        self.status.setText(msg)

    def _scan_done(self, node: dict) -> None:
        total = node["size"]
        children = node["children"]
        self.treemap.set_items(children)
        self.child_table.setRowCount(len(children))
        for row, item in enumerate(children):
            name_item = QTableWidgetItem(("▸ " if item.get("is_dir") else "· ") + item["name"])
            name_item.setData(Qt.UserRole, item)
            size_item = QTableWidgetItem(human_size(item["size"]))
            size_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            pct = (item["size"] / total * 100) if total else 0
            pct_item = QTableWidgetItem(f"{pct:.1f} %")
            pct_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.child_table.setItem(row, 0, name_item)
            self.child_table.setItem(row, 1, size_item)
            self.child_table.setItem(row, 2, pct_item)
        self.crumb.setText(node["name"])
        self.status.setText(f"{node['name']} · {human_size(total)} · {len(children)} élément(s)")
        self.progress.setRange(0, 100)
        self.progress.setValue(100)
        self.up_btn.setEnabled(len(self.history) > 1)


# --------------------------------------------------------------------------
# Page: Paramètres
# --------------------------------------------------------------------------

class SettingsPage(QWidget):
    """Theme, protection rules, scheduler, licence and updates."""

    settingsSaved = Signal(dict)

    def __init__(self, settings: dict, parent=None):
        super().__init__(parent)
        self._settings = settings
        self._update_mgr = None
        self._update_info = None
        self._update_worker: TaskWorker | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)

        title = QLabel("Paramètres")
        title.setObjectName("pageTitle")
        outer.addWidget(title)
        subtitle = QLabel("Apparence, protections, planificateur, licence Pro et mises à jour.")
        subtitle.setObjectName("pageSub")
        outer.addWidget(subtitle)

        from PySide6.QtWidgets import QScrollArea
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        host = QWidget()
        layout = QVBoxLayout(host)
        layout.setContentsMargins(0, 4, 10, 10)
        layout.setSpacing(14)
        scroll.setWidget(host)
        outer.addWidget(scroll, 1)

        # --- Appearance ---
        theme_card = QFrame()
        theme_card.setObjectName("card")
        theme_box = QVBoxLayout(theme_card)
        theme_box.setContentsMargins(18, 16, 18, 16)
        theme_box.setSpacing(8)
        theme_title = QLabel("Apparence")
        theme_title.setObjectName("cardTitle")
        theme_box.addWidget(theme_title)
        self.radio_light = QRadioButton("Fond clair (par défaut)")
        self.radio_dark = QRadioButton("Fond sombre")
        self.radio_group = QButtonGroup(self)
        self.radio_group.addButton(self.radio_light)
        self.radio_group.addButton(self.radio_dark)
        if settings.get("theme", "light") == "dark":
            self.radio_dark.setChecked(True)
        else:
            self.radio_light.setChecked(True)
        theme_box.addWidget(self.radio_light)
        theme_box.addWidget(self.radio_dark)
        layout.addWidget(theme_card)

        # --- Protection ---
        prot_card = QFrame()
        prot_card.setObjectName("card")
        prot_box = QVBoxLayout(prot_card)
        prot_box.setContentsMargins(18, 16, 18, 16)
        prot_box.setSpacing(10)
        prot_title = QLabel("Protection des fichiers actifs")
        prot_title.setObjectName("cardTitle")
        prot_box.addWidget(prot_title)
        prot_note = QLabel(
            "Les fichiers temporaires de opencode, VS Code, Cursor, JetBrains, Python/pip, npm, "
            "cargo, build et autres outils de développement sont toujours épargnés. "
            "Les fichiers verrouillés par un programme en cours sont également ignorés."
        )
        prot_note.setObjectName("pageSub")
        prot_note.setWordWrap(True)
        prot_box.addWidget(prot_note)

        age_row = QHBoxLayout()
        age_row.addWidget(QLabel("Ne supprimer que les fichiers modifiés depuis plus de"))
        self.age_spin = QSpinBox()
        self.age_spin.setRange(0, 24 * 365)
        self.age_spin.setSuffix(" h")
        self.age_spin.setValue(int(round(float(settings.get("min_age_hours", 24.0)))))
        self.age_spin.setFixedWidth(110)
        age_row.addWidget(self.age_spin)
        age_row.addStretch(1)
        prot_box.addLayout(age_row)
        age_hint = QLabel("0 = désactive le filtre d'âge (déconseillé : tes fichiers de travail récents deviennent supprimables).")
        age_hint.setObjectName("statusLine")
        age_hint.setWordWrap(True)
        prot_box.addWidget(age_hint)

        ext_row = QHBoxLayout()
        ext_row.addWidget(QLabel("Extensions jamais supprimées :"))
        self.ext_edit = QLineEdit(", ".join(settings.get("excluded_extensions", [])))
        self.ext_edit.setPlaceholderText(".log, .psd, .blend, .db")
        ext_row.addWidget(self.ext_edit, 1)
        prot_box.addLayout(ext_row)
        ext_hint = QLabel("Séparées par des virgules (ex. .log, .bak). Elles s'appliquent au nettoyage de cache et au scan complet.")
        ext_hint.setObjectName("statusLine")
        ext_hint.setWordWrap(True)
        prot_box.addWidget(ext_hint)
        layout.addWidget(prot_card)

        # --- Protected folders ---
        dirs_card = QFrame()
        dirs_card.setObjectName("card")
        dirs_box = QVBoxLayout(dirs_card)
        dirs_box.setContentsMargins(18, 16, 18, 16)
        dirs_box.setSpacing(10)
        dirs_title = QLabel("Dossiers protégés")
        dirs_title.setObjectName("cardTitle")
        dirs_box.addWidget(dirs_title)
        dirs_note = QLabel("Ajoute ici tes dossiers de projets, de code ou de données : ils ne seront jamais nettoyés par l'onglet Cache.")
        dirs_note.setObjectName("pageSub")
        dirs_note.setWordWrap(True)
        dirs_box.addWidget(dirs_note)

        self.dirs_list = QListWidget()
        self.dirs_list.setMaximumHeight(140)
        for folder in settings.get("protected_dirs", []):
            self.dirs_list.addItem(folder)
        dirs_box.addWidget(self.dirs_list)

        dirs_row = QHBoxLayout()
        add_btn = QPushButton("Ajouter un dossier…")
        add_btn.setObjectName("ghost")
        add_btn.clicked.connect(self._add_folder)
        del_btn = QPushButton("Retirer")
        del_btn.setObjectName("danger")
        del_btn.clicked.connect(self._remove_folder)
        dirs_row.addWidget(add_btn)
        dirs_row.addWidget(del_btn)
        dirs_row.addStretch(1)
        dirs_box.addLayout(dirs_row)
        layout.addWidget(dirs_card)

        # --- Scheduler ---
        sched_card = QFrame()
        sched_card.setObjectName("card")
        sched_box = QVBoxLayout(sched_card)
        sched_box.setContentsMargins(18, 16, 18, 16)
        sched_box.setSpacing(10)
        sched_title = QLabel("Planificateur de nettoyage auto (Pro)")
        sched_title.setObjectName("cardTitle")
        sched_box.addWidget(sched_title)
        sched_note = QLabel(
            "Crée une tâche planifiée Windows qui exécute le nettoyage de cache en arrière-plan "
            "(sans interface) avec les protections actives."
        )
        sched_note.setObjectName("pageSub")
        sched_note.setWordWrap(True)
        sched_box.addWidget(sched_note)

        sched_row = QHBoxLayout()
        self.sched_enable = QCheckBox("Activer")
        sched = settings.get("schedule", {})
        self.sched_enable.setChecked(bool(sched.get("enabled", False)))
        sched_row.addWidget(self.sched_enable)
        self.sched_freq = QComboBox()
        self.sched_freq.addItem("Quotidien", "daily")
        self.sched_freq.addItem("Hebdomadaire", "weekly")
        self.sched_freq.setCurrentIndex(1 if sched.get("frequency") == "weekly" else 0)
        sched_row.addWidget(self.sched_freq)
        self.sched_weekday = QComboBox()
        for code, name in (("MON", "Lundi"), ("TUE", "Mardi"), ("WED", "Mercredi"), ("THU", "Jeudi"),
                           ("FRI", "Vendredi"), ("SAT", "Samedi"), ("SUN", "Dimanche")):
            self.sched_weekday.addItem(name, code)
        idx = self.sched_weekday.findData(sched.get("weekday", "MON"))
        if idx >= 0:
            self.sched_weekday.setCurrentIndex(idx)
        sched_row.addWidget(self.sched_weekday)
        self.sched_time = QLineEdit(sched.get("time", "03:00"))
        self.sched_time.setFixedWidth(72)
        self.sched_time.setPlaceholderText("03:00")
        sched_row.addWidget(self.sched_time)
        sched_row.addStretch(1)
        sched_box.addLayout(sched_row)

        sched_actions = QHBoxLayout()
        self.sched_create_btn = QPushButton("Créer / mettre à jour la tâche")
        self.sched_create_btn.setObjectName("ghost")
        self.sched_create_btn.clicked.connect(self._create_task)
        self.sched_delete_btn = QPushButton("Supprimer la tâche")
        self.sched_delete_btn.setObjectName("danger")
        self.sched_delete_btn.clicked.connect(self._delete_task)
        sched_actions.addWidget(self.sched_create_btn)
        sched_actions.addWidget(self.sched_delete_btn)
        sched_actions.addStretch(1)
        sched_box.addLayout(sched_actions)
        self.sched_status = QLabel("")
        self.sched_status.setObjectName("statusLine")
        self.sched_status.setWordWrap(True)
        sched_box.addWidget(self.sched_status)
        self._refresh_task_status()
        layout.addWidget(sched_card)

        # --- Licence ---
        lic_card = QFrame()
        lic_card.setObjectName("card")
        lic_box = QVBoxLayout(lic_card)
        lic_box.setContentsMargins(18, 16, 18, 16)
        lic_box.setSpacing(10)
        lic_title = QLabel("Licence Pro")
        lic_title.setObjectName("cardTitle")
        lic_box.addWidget(lic_title)
        lic_note = QLabel(
            "La licence Pro débloque le planificateur de nettoyage automatique. "
            "Paiement sécurisé via Paddle : la clé est envoyée par e-mail et validée hors-ligne."
        )
        lic_note.setObjectName("pageSub")
        lic_note.setWordWrap(True)
        lic_box.addWidget(lic_note)
        self.lic_status = QLabel("")
        self.lic_status.setObjectName("statusLine")
        lic_box.addWidget(self.lic_status)
        lic_row = QHBoxLayout()
        self.lic_edit = QLineEdit(settings.get("license_key", ""))
        self.lic_edit.setPlaceholderText("NDD1.…")
        lic_row.addWidget(self.lic_edit, 1)
        lic_activate = QPushButton("Activer")
        lic_activate.setObjectName("ghost")
        lic_activate.clicked.connect(self._activate_license)
        lic_row.addWidget(lic_activate)
        lic_buy = QPushButton("Acheter Pro")
        lic_buy.setObjectName("primary")
        lic_buy.clicked.connect(self._open_checkout)
        lic_row.addWidget(lic_buy)
        lic_box.addLayout(lic_row)
        layout.addWidget(lic_card)

        # --- Updates ---
        upd_card = QFrame()
        upd_card.setObjectName("card")
        upd_box = QVBoxLayout(upd_card)
        upd_box.setContentsMargins(18, 16, 18, 16)
        upd_box.setSpacing(10)
        upd_title = QLabel("Mises à jour automatiques (Velopack)")
        upd_title.setObjectName("cardTitle")
        upd_box.addWidget(upd_title)
        upd_note = QLabel(
            "Indique le dépôt GitHub (owner/repo) ou l'URL du flux Velopack. "
            "L'application vérifie les nouvelles versions, les télécharge et redémarre."
        )
        upd_note.setObjectName("pageSub")
        upd_note.setWordWrap(True)
        upd_box.addWidget(upd_note)
        upd_row = QHBoxLayout()
        self.upd_edit = QLineEdit(settings.get("update_source", ""))
        self.upd_edit.setPlaceholderText("owner/repo ou https://…/releases")
        upd_row.addWidget(self.upd_edit, 1)
        self.upd_check_btn = QPushButton("Vérifier les mises à jour")
        self.upd_check_btn.setObjectName("ghost")
        self.upd_check_btn.clicked.connect(self._check_updates)
        upd_row.addWidget(self.upd_check_btn)
        upd_box.addLayout(upd_row)
        self.upd_status = QLabel("")
        self.upd_status.setObjectName("statusLine")
        self.upd_status.setWordWrap(True)
        upd_box.addWidget(self.upd_status)
        self.upd_install_btn = QPushButton("Télécharger et installer")
        self.upd_install_btn.setObjectName("primary")
        self.upd_install_btn.setVisible(False)
        self.upd_install_btn.clicked.connect(self._install_update)
        upd_box.addWidget(self.upd_install_btn, 0, Qt.AlignLeft)
        layout.addWidget(upd_card)

        layout.addStretch(1)

        foot = QHBoxLayout()
        self.saved_label = QLabel("")
        self.saved_label.setObjectName("statusLine")
        foot.addWidget(self.saved_label, 1)
        save_btn = QPushButton("Enregistrer et appliquer")
        save_btn.setObjectName("primary")
        save_btn.clicked.connect(self._save)
        foot.addWidget(save_btn)
        outer.addLayout(foot)

        self._refresh_license_status()

    # --- folders ---
    def _add_folder(self) -> None:
        start = self.dirs_list.item(self.dirs_list.count() - 1).text() if self.dirs_list.count() else core.default_scan_root()
        chosen = QFileDialog.getExistingDirectory(self, "Choisir un dossier à protéger", start)
        if chosen:
            self.dirs_list.addItem(os.path.normpath(chosen))

    def _remove_folder(self) -> None:
        row = self.dirs_list.currentRow()
        if row >= 0:
            self.dirs_list.takeItem(row)

    # --- settings save ---
    def collect(self) -> dict:
        folders = [self.dirs_list.item(i).text() for i in range(self.dirs_list.count()) if self.dirs_list.item(i).text().strip()]
        exts = [part.strip() for part in self.ext_edit.text().replace(";", ",").split(",") if part.strip()]
        return {
            "theme": "dark" if self.radio_dark.isChecked() else "light",
            "min_age_hours": float(self.age_spin.value()),
            "protected_dirs": folders,
            "excluded_extensions": exts,
            "schedule": {
                "enabled": self.sched_enable.isChecked(),
                "frequency": self.sched_freq.currentData(),
                "time": self.sched_time.text().strip() or "03:00",
                "weekday": self.sched_weekday.currentData(),
            },
            "license_key": self.lic_edit.text().strip(),
            "update_source": self.upd_edit.text().strip(),
        }

    def _save(self) -> None:
        data = self.collect()
        self._settings.update(data)
        config.save(self._settings)
        self.settingsSaved.emit(data)
        self._refresh_license_status()
        self.saved_label.setText("Paramètres enregistrés.")

    # --- licence ---
    def _is_pro(self) -> bool:
        try:
            import license as lic
            ok, _msg = lic.status(self._settings.get("license_key", ""))
            return ok
        except Exception:
            return False

    def _refresh_license_status(self) -> None:
        try:
            import license as lic
            ok, msg = lic.status(self._settings.get("license_key", ""))
        except Exception:
            ok, msg = False, "Module de licence indisponible."
        self.lic_status.setText(msg)
        self.lic_status.setStyleSheet("color: #2f8f00;" if ok else "")

    def _activate_license(self) -> None:
        key = self.lic_edit.text().strip()
        self._settings["license_key"] = key
        config.save(self._settings)
        self._refresh_license_status()
        if self._is_pro():
            self.settingsSaved.emit(self.collect())

    def _open_checkout(self) -> None:
        url = "https://pay.paddle.io/"  # remplacé par ton lien de checkout Paddle
        try:
            from PySide6.QtGui import QDesktopServices
            from PySide6.QtCore import QUrl
            QDesktopServices.openUrl(QUrl(url))
        except Exception:
            pass

    # --- scheduler ---
    def _refresh_task_status(self) -> None:
        try:
            import schedule
            exists = schedule.task_exists()
        except Exception:
            exists = False
        if exists:
            details = ""
            try:
                details = schedule.task_details()
            except Exception:
                pass
            self.sched_status.setText("Tâche Windows présente" + (f" — {details}" if details else "."))
            return
        self.sched_status.setText("Aucune tâche planifiée enregistrée.")

    def _create_task(self) -> None:
        if not self._is_pro():
            self.sched_status.setText("Réservé à la version Pro : active d'abord une licence valide.")
            return
        try:
            import schedule
        except Exception as exc:
            self.sched_status.setText(f"Planificateur indisponible : {exc}")
            return
        self._save()
        ok, msg = schedule.create_task(
            self.sched_freq.currentData(),
            self.sched_time.text().strip() or "03:00",
            self.sched_weekday.currentData(),
        )
        self.sched_status.setText(msg)
        if ok:
            self.sched_enable.setChecked(True)
            self._settings["schedule"]["enabled"] = True
            config.save(self._settings)

    def _delete_task(self) -> None:
        try:
            import schedule
            ok, msg = schedule.delete_task()
        except Exception as exc:
            ok, msg = False, str(exc)
        self.sched_status.setText(msg)
        if ok:
            self.sched_enable.setChecked(False)
            self._settings.setdefault("schedule", {})["enabled"] = False
            config.save(self._settings)

    # --- updates ---
    def _check_updates(self) -> None:
        if self._update_worker is not None and self._update_worker.isRunning():
            return
        source = self.upd_edit.text().strip()
        self._settings["update_source"] = source
        config.save(self._settings)
        self.upd_status.setText("Vérification des mises à jour…")
        self.upd_install_btn.setVisible(False)

        def job(worker: TaskWorker):
            import updater
            return updater.check_for_updates(source)

        worker = TaskWorker(job, self)
        self._update_worker = worker
        worker.finishedOk.connect(self._updates_checked)
        worker.failed.connect(lambda msg: self.upd_status.setText(f"Échec de la vérification : {msg}"))
        worker.start()

    def _updates_checked(self, result) -> None:
        manager, info = result
        self._update_mgr = manager
        self._update_info = info
        if info is None:
            self.upd_status.setText("Aucune mise à jour disponible — l'application est à jour.")
            self.upd_install_btn.setVisible(False)
            return
        version = ""
        try:
            version = str(info.TargetFullRelease.Version)
        except Exception:
            try:
                version = str(info.TargetFullRelease)
            except Exception:
                version = "?"
        self.upd_status.setText(f"Mise à jour disponible : version {version}.")
        self.upd_install_btn.setVisible(True)

    def _install_update(self) -> None:
        if self._update_mgr is None or self._update_info is None:
            return
        manager, info = self._update_mgr, self._update_info
        self.upd_install_btn.setEnabled(False)
        self.upd_status.setText("Téléchargement de la mise à jour…")

        def job(worker: TaskWorker):
            import updater
            updater.download_update(manager, info)
            return True

        worker = TaskWorker(job, self)
        self._update_worker = worker
        worker.finishedOk.connect(self._apply_update)
        worker.failed.connect(lambda msg: (self.upd_install_btn.setEnabled(True), self.upd_status.setText(f"Échec du téléchargement : {msg}")))
        worker.start()

    def _apply_update(self, _result) -> None:
        import updater
        self.upd_status.setText("Installation et redémarrage…")
        try:
            updater.apply_and_restart(self._update_mgr, self._update_info)
        except Exception as exc:
            self.upd_status.setText(f"Impossible d'appliquer la mise à jour : {exc}")
            self.upd_install_btn.setEnabled(True)


# --------------------------------------------------------------------------
# Main window
# --------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Nettoyeur de Disque")
        self.resize(1320, 840)
        self.setMinimumSize(1080, 680)
        icon_path = resource_path("assets", "icon.ico")
        if os.path.isfile(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        self.state = AppState()
        self.settings = config.load()

        self.overview = OverviewPage(
            self.state, self.open_treemap, self.open_large,
            get_settings=lambda: self.settings,
            open_cache=lambda: self.switch_page(3),
        )
        self.large_page = LargeFilesPage(self.state)
        self.dup_page = DuplicatesPage(self.state)
        self.cache_page = CachePage(self.state, lambda: self.settings)
        self.treemap_page = TreemapPage(self.state)
        self.settings_page = SettingsPage(self.settings)
        self.settings_page.settingsSaved.connect(self._on_settings_saved)
        self.pages = [
            ("Vue d'ensemble", self.overview),
            ("Grands fichiers", self.large_page),
            ("Doublons", self.dup_page),
            ("Cache & résidus", self.cache_page),
            ("Arborescence", self.treemap_page),
            ("Paramètres", self.settings_page),
        ]

        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(236)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(18, 22, 18, 18)
        side.setSpacing(6)

        logo = QLabel("NETTOYEUR\nDE DISQUE")
        logo.setObjectName("logo")
        side.addWidget(logo)
        tag = QLabel("Windows · analyse locale")
        tag.setObjectName("tagline")
        side.addWidget(tag)
        self.license_badge = QLabel("")
        self.license_badge.setObjectName("tag")
        side.addSpacing(8)
        side.addWidget(self.license_badge, 0, Qt.AlignLeft)
        side.addSpacing(14)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: list[QPushButton] = []
        for index, (label, _page) in enumerate(self.pages):
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setObjectName("navBtn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=index: self.switch_page(i))
            self.nav_group.addButton(btn, index)
            self.nav_buttons.append(btn)
            side.addWidget(btn)
        side.addStretch(1)

        self.theme_btn = QPushButton("")
        self.theme_btn.setObjectName("ghost")
        self.theme_btn.setCursor(Qt.PointingHandCursor)
        self.theme_btn.clicked.connect(self._toggle_theme)
        side.addWidget(self.theme_btn)

        report_btn = QPushButton("Exporter le rapport…")
        report_btn.setObjectName("ghost")
        report_btn.setCursor(Qt.PointingHandCursor)
        report_btn.clicked.connect(self._export_report)
        side.addWidget(report_btn)

        freed_box = QFrame()
        freed_box.setObjectName("freedBox")
        freed_layout = QVBoxLayout(freed_box)
        freed_layout.setContentsMargins(12, 10, 12, 10)
        freed_layout.setSpacing(3)
        freed_caption = QLabel("LIBÉRÉ CETTE SESSION")
        freed_caption.setObjectName("freedCaption")
        self.freed_label = QLabel("0 o")
        self.freed_label.setObjectName("freedValue")
        freed_layout.addWidget(freed_caption)
        freed_layout.addWidget(self.freed_label)
        side.addWidget(freed_box)

        root.addWidget(sidebar)

        content = QWidget()
        content.setObjectName("content")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(26, 22, 26, 22)
        self.stack = QStackedWidget()
        for _label, page in self.pages:
            self.stack.addWidget(page)
        content_layout.addWidget(self.stack)
        root.addWidget(content, 1)
        self.setCentralWidget(central)

        self.state.freedChanged.connect(self._on_freed)
        self.nav_buttons[0].setChecked(True)
        self.stack.setCurrentIndex(0)
        self.apply_theme(self.settings.get("theme", "light"))
        self._refresh_license_badge()

    def _refresh_license_badge(self) -> None:
        try:
            import license as lic
            ok, _msg = lic.status(self.settings.get("license_key", ""))
        except Exception:
            ok = False
        self.license_badge.setText("★  PRO" if ok else "Version gratuite")

    # --- theme ---
    def apply_theme(self, theme: str) -> None:
        dark = theme == "dark"
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_stylesheet(dark))
        self.theme_btn.setText("☀  Passer en clair" if dark else "☾  Passer en sombre")
        self.treemap_page.treemap.set_theme(dark)
        for _label, page in self.pages:
            if hasattr(page, "apply_theme"):
                page.apply_theme(theme)

    def _toggle_theme(self) -> None:
        current = self.settings.get("theme", "light")
        new_theme = "light" if current == "dark" else "dark"
        self.settings["theme"] = new_theme
        self.apply_theme(new_theme)
        config.save(self.settings)
        if new_theme == "dark":
            self.settings_page.radio_dark.setChecked(True)
        else:
            self.settings_page.radio_light.setChecked(True)

    def _on_settings_saved(self, data: dict) -> None:
        self.apply_theme(data.get("theme", "light"))
        self.cache_page._update_banner()
        self._refresh_license_badge()

    # --- report ---
    def _export_report(self) -> None:
        default = os.path.join(os.path.expanduser("~"), "Documents", "rapport-nettoyeur-disque.html")
        path, _ = QFileDialog.getSaveFileName(self, "Exporter le rapport", default, "Page HTML (*.html)")
        if not path:
            return
        theme = self.settings.get("theme", "light")
        rows = []
        for drive in core.list_drives():
            rows.append(
                f"<tr><td>{html.escape(drive['letter_short'])}</td><td>{html.escape(drive['label'])}</td>"
                f"<td>{html.escape(drive['kind'])}</td><td>{human_size(drive['total'])}</td>"
                f"<td>{human_size(drive['used'])}</td><td>{human_size(drive['free'])}</td>"
                f"<td>{drive['pct']:.0f} %</td></tr>"
            )
        cache_rows = []
        for cat in core.cache_categories():
            size, count, protected = core.measure_paths(
                cat["paths"],
                min_age_hours=float(self.settings.get("min_age_hours", 24.0)),
                extra_dirs=self.settings.get("protected_dirs", []),
            )
            cache_rows.append(
                f"<tr><td>{html.escape(cat['label'])}</td><td>{human_size(size)}</td>"
                f"<td>{count}</td><td>{protected}</td></tr>"
            )
        page = f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><title>Rapport Nettoyeur de Disque</title>
<style>
body {{ font-family: Segoe UI, sans-serif; background: {'#0b1018' if theme == 'dark' else '#f5f7fa'}; color: {'#e9f2fc' if theme == 'dark' else '#10202f'}; padding: 32px; }}
h1 {{ font-size: 22px; }} h2 {{ font-size: 16px; margin-top: 28px; }}
table {{ border-collapse: collapse; width: 100%; margin-top: 8px; }}
th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid rgba(120,140,160,0.3); font-size: 13px; }}
th {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.6px; opacity: 0.7; }}
</style></head><body>
<h1>Rapport Nettoyeur de Disque</h1>
<p>Généré le {datetime.now().strftime('%d/%m/%Y à %H:%M')} · filtrage : {self.settings.get('min_age_hours', 24):g} h · dossiers protégés : {len(self.settings.get('protected_dirs', []))}</p>
<h2>Lecteurs</h2>
<table><tr><th>Lecteur</th><th>Nom</th><th>Type</th><th>Total</th><th>Utilisé</th><th>Libre</th><th>%</th></tr>
{''.join(rows)}</table>
<h2>Cache récupérable (protections appliquées)</h2>
<table><tr><th>Catégorie</th><th>Récupérable</th><th>Fichiers</th><th>Protégés</th></tr>
{''.join(cache_rows)}</table>
</body></html>"""
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(page)
        except OSError as exc:
            QMessageBox.critical(self, "Erreur d'export", str(exc))
            return
        self.statusBar().showMessage(f"Rapport exporté : {path}", 6000)

    def _on_freed(self, amount: int) -> None:
        self.freed_label.setText(human_size(amount))

    def switch_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        self.nav_buttons[index].setChecked(True)

    def open_treemap(self, path: str) -> None:
        self.switch_page(4)
        self.treemap_page.path_edit.setText(path)
        self.treemap_page.start_scan()

    def open_large(self, path: str) -> None:
        self.switch_page(1)
        self.large_page.set_folder(path)

    def closeEvent(self, event) -> None:
        for page in (self.large_page, self.dup_page, self.cache_page, self.treemap_page):
            page.cancel_worker()
        for page in (self.large_page, self.dup_page, self.cache_page, self.treemap_page):
            if page.worker is not None and page.worker.isRunning():
                page.worker.wait(1500)
        super().closeEvent(event)


_CSS_TEMPLATE = """
* { font-family: "Segoe UI", system-ui, sans-serif; }
QMainWindow, QWidget { background: $bg; color: $text; font-size: 13px; }
#sidebar { background: $sidebar; border-right: 1px solid $border; }
#content { background: $bg; }
#logo { font-size: 17px; font-weight: 800; letter-spacing: 2px; color: $text; }
#tagline { font-size: 11px; color: $muted; letter-spacing: 0.5px; }
#navBtn {
  text-align: left; padding: 11px 12px; border: none; border-radius: 9px;
  background: transparent; color: $nav_text; font-weight: 600; font-size: 13px;
}
#navBtn:hover { background: $hover_bg; color: $text; }
#navBtn:checked { background: $accent_bg; color: $accent; border-left: 3px solid $accent; padding-left: 9px; }
#freedBox { background: $accent_bg_soft; border: 1px solid $accent_border; border-radius: 12px; }
#freedCaption { font-size: 9px; letter-spacing: 1.2px; color: $muted; font-weight: 700; }
#freedValue { font-family: Consolas, monospace; font-size: 20px; font-weight: 800; color: $accent; }
#pageTitle { font-size: 24px; font-weight: 800; letter-spacing: 0.3px; }
#pageSub { font-size: 12.5px; color: $muted; }
#summaryBox {
  background: $info_bg; border: 1px solid $info_border;
  border-radius: 10px; padding: 10px 14px; color: $info_text; font-size: 12.5px;
}
#protectBanner {
  background: $protect_bg; border: 1px solid $protect_border;
  border-radius: 10px; padding: 9px 13px; color: $protect_text; font-size: 12px;
}
#card {
  background: $card; border: 1px solid $border; border-radius: 14px;
}
#cardTitle { font-size: 15px; font-weight: 700; }
#cardDetail { color: $muted; font-size: 12px; }
#tag {
  font-family: Consolas, monospace; font-size: 10.5px; color: $muted;
  border: 1px solid $border_strong; border-radius: 999px; padding: 4px 9px;
}
QPushButton {
  background: $btn_bg; color: $text; border: 1px solid $border_strong;
  border-radius: 9px; padding: 8px 13px; font-weight: 600;
}
QPushButton:hover { background: $btn_hover; border-color: $border_hover; }
QPushButton:disabled { color: $disabled; background: $btn_disabled; border-color: $border; }
#primary { background: $accent; color: $accent_text; border: none; font-weight: 800; }
#primary:hover { background: $accent_hover; }
#primary:disabled { background: $accent_disabled; color: $disabled; }
#danger { color: $danger_text; border-color: $danger_border; background: $danger_bg; }
#danger:hover { background: $danger_bg_hover; }
#ghost { background: transparent; color: $ghost_text; }
#ghost:hover { background: $hover_bg; }
QLineEdit {
  background: $input; border: 1px solid $border_strong; border-radius: 9px;
  padding: 8px 10px; color: $text; selection-background-color: $accent; selection-color: $accent_text;
}
QLineEdit:focus { border-color: $accent_border; }
#pathEdit { font-family: Consolas, monospace; font-size: 12px; }
QSpinBox {
  background: $input; border: 1px solid $border_strong; border-radius: 9px;
  padding: 7px 8px; color: $text; font-family: Consolas, monospace;
}
QListWidget {
  background: $input; border: 1px solid $border; border-radius: 9px; color: $text;
  padding: 4px; alternate-background-color: $alt_row;
}
QListWidget::item { padding: 5px 6px; }
QListWidget::item:selected { background: $accent_bg; color: $accent; }
QRadioButton { spacing: 8px; padding: 3px 0; }
QProgressBar { background: $card; border: none; border-radius: 4px; }
QProgressBar::chunk { background: $progress; border-radius: 4px; }
#statusLine { color: $muted; font-size: 12px; }
#crumb { color: $accent; font-family: Consolas, monospace; font-weight: 700; font-size: 13px; padding-top: 4px; }
QTableWidget, QTreeWidget {
  background: $input; alternate-background-color: $alt_row; border: 1px solid $border;
  border-radius: 11px; gridline-color: $gridline; color: $text;
  selection-background-color: $selection_bg; selection-color: $selection_text;
}
QHeaderView::section {
  background: $card; color: $muted; border: none; border-bottom: 1px solid $border_strong;
  padding: 8px 10px; font-family: Consolas, monospace; font-size: 10.5px; font-weight: 700;
  letter-spacing: 0.8px; text-transform: uppercase;
}
QTableWidget::item, QTreeWidget::item { padding: 6px 8px; }
QSplitter::handle { background: $border; width: 2px; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $scroll; border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: $scroll_hover; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $scroll; border-radius: 4px; min-width: 30px; }
QToolTip { background: $card; color: $text; border: 1px solid $border_strong; padding: 5px 7px; }
QMessageBox { background: $card; }
QStatusBar { background: $sidebar; color: $muted; }
"""

_PALETTES = {
    "light": {
        "bg": "#f4f6fa", "sidebar": "#ffffff", "card": "#ffffff", "text": "#10202f",
        "muted": "#5f7085", "disabled": "#9aa8b8", "border": "rgba(20,40,70,0.12)",
        "border_strong": "rgba(20,40,70,0.22)", "border_hover": "rgba(20,40,70,0.4)",
        "nav_text": "#40536a", "hover_bg": "rgba(20,60,110,0.07)",
        "accent": "#2f8f00", "accent_bg": "rgba(47,143,0,0.10)",
        "accent_bg_soft": "rgba(47,143,0,0.07)", "accent_border": "rgba(47,143,0,0.35)",
        "accent_text": "#ffffff", "accent_hover": "#3aa800", "accent_disabled": "#b9d3a8",
        "btn_bg": "#ffffff", "btn_hover": "#eef3f9", "btn_disabled": "#f0f2f6",
        "danger_text": "#c62839", "danger_border": "rgba(198,40,57,0.35)",
        "danger_bg": "rgba(198,40,57,0.06)", "danger_bg_hover": "rgba(198,40,57,0.14)",
        "ghost_text": "#33485f", "input": "#ffffff", "alt_row": "#f7f9fc",
        "selection_bg": "rgba(47,143,0,0.14)", "selection_text": "#10202f",
        "gridline": "rgba(20,40,70,0.07)", "progress": "#2a8fd6",
        "scroll": "rgba(20,40,70,0.22)", "scroll_hover": "rgba(20,40,70,0.4)",
        "info_bg": "rgba(42,143,214,0.08)", "info_border": "rgba(42,143,214,0.28)",
        "info_text": "#145a8a",
        "protect_bg": "rgba(47,143,0,0.07)", "protect_border": "rgba(47,143,0,0.28)",
        "protect_text": "#245c12",
    },
    "dark": {
        "bg": "#070b11", "sidebar": "#0a1018", "card": "#0d151f", "text": "#e9f2fc",
        "muted": "#8194ab", "disabled": "#5a6b80", "border": "rgba(140,180,230,0.14)",
        "border_strong": "rgba(140,180,230,0.28)", "border_hover": "rgba(140,180,230,0.5)",
        "nav_text": "#93a6bc", "hover_bg": "rgba(140,180,230,0.08)",
        "accent": "#b8ff3c", "accent_bg": "rgba(184,255,60,0.12)",
        "accent_bg_soft": "rgba(184,255,60,0.06)", "accent_border": "rgba(184,255,60,0.25)",
        "accent_text": "#05130a", "accent_hover": "#c9ff63", "accent_disabled": "#3a4a22",
        "btn_bg": "#101b28", "btn_hover": "#182739", "btn_disabled": "#0c141d",
        "danger_text": "#ff9caa", "danger_border": "rgba(255,98,119,0.42)",
        "danger_bg": "rgba(255,98,119,0.09)", "danger_bg_hover": "rgba(255,98,119,0.2)",
        "ghost_text": "#a8bdd4", "input": "#060b11", "alt_row": "#090f17",
        "selection_bg": "rgba(184,255,60,0.16)", "selection_text": "#eaffc9",
        "gridline": "rgba(140,180,230,0.08)", "progress": "#4cd8ff",
        "scroll": "rgba(140,180,230,0.24)", "scroll_hover": "rgba(140,180,230,0.42)",
        "info_bg": "rgba(76,216,255,0.06)", "info_border": "rgba(76,216,255,0.22)",
        "info_text": "#a8dcf0",
        "protect_bg": "rgba(184,255,60,0.06)", "protect_border": "rgba(184,255,60,0.22)",
        "protect_text": "#c9e7a0",
    },
}


def build_stylesheet(dark: bool) -> str:
    return Template(_CSS_TEMPLATE).substitute(_PALETTES["dark" if dark else "light"])


APP_VERSION = "1.3.0"


def run_auto_clean_cli() -> int:
    """Headless entry for the Windows scheduled task: `--auto-clean`."""
    settings = config.load()
    log_path = os.path.join(config.config_dir(), "auto-clean.log")
    try:
        with open(log_path, "a", encoding="utf-8") as log:
            def log_fn(message: str) -> None:
                log.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {message}\n")
                log.flush()

            log_fn("=== Nettoyage automatique démarré ===")
            try:
                core.run_auto_clean(settings, log_fn)
            except Exception as exc:  # logged, never crashes the task
                log_fn(f"ERREUR: {type(exc).__name__}: {exc}")
    except OSError:
        return 1
    return 0


def run_self_test(report_path: str) -> int:
    """Frozen-build diagnostic: `--self-test <path>`; 0 when every module imports."""
    lines: list[str] = []
    ok = True
    for name in ("license", "schedule", "updater"):
        try:
            module = __import__(name)
            lines.append(f"import {name}: OK ({module.__file__ if hasattr(module, '__file__') else 'frozen'})")
        except Exception as exc:
            ok = False
            lines.append(f"import {name}: FAIL {type(exc).__name__}: {exc}")
    try:
        import velopack
        for attr in ("App", "UpdateManager", "UpdateOptions", "HttpSource", "GithubSource"):
            getattr(velopack, attr)
        lines.append("velopack symbols: OK")
    except Exception as exc:
        ok = False
        lines.append(f"velopack symbols: FAIL {type(exc).__name__}: {exc}")
    try:
        import license as lic
        import base64, traceback
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey as _E  # noqa: F401
            lines.append("cryptography ed25519 import: OK")
        except Exception:
            ok = False
            lines.append("cryptography ed25519 import: FAIL " + traceback.format_exc().replace("\n", " | "))
        key = config.load().get("license_key", "")
        valid, msg = lic.status(key)
        lines.append(f"license: {'OK' if valid else 'KO'} — {msg}")
        lines.append(f"license pubkey: {getattr(lic, 'PUBLIC_KEY_B64', '?')} | Ed25519PublicKey={lic.Ed25519PublicKey}")
        if not valid and key:
            try:
                parts = key.strip().split(".")
                payload_bytes = lic._b64d(parts[1])
                signature = lic._b64d(parts[2])
                pub = lic.Ed25519PublicKey.from_public_bytes(base64.b64decode(lic.PUBLIC_KEY_B64))
                pub.verify(signature, parts[1].encode("ascii"))
                lines.append("license manual verify: OK")
            except Exception:
                lines.append("license manual verify: FAIL " + traceback.format_exc().replace("\n", " | "))
    except Exception as exc:
        ok = False
        lines.append(f"license check: FAIL {type(exc).__name__}: {exc}")
    lines.append(f"version: {APP_VERSION}")
    try:
        with open(report_path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    except OSError:
        return 2
    return 0 if ok else 1


def main() -> int:
    # Velopack hooks must be the very first thing in a frozen build (before CLI parsing):
    # it consumes its own install/update/uninstall arguments and may exit/restart the process.
    try:
        import updater
        updater.init_app()
    except Exception:
        pass
    if "--auto-clean" in sys.argv:
        return run_auto_clean_cli()
    if "--self-test" in sys.argv:
        idx = sys.argv.index("--self-test")
        target = sys.argv[idx + 1] if len(sys.argv) > idx + 1 else os.path.join(config.config_dir(), "self-test.txt")
        return run_self_test(target)
    app = QApplication(sys.argv)
    app.setApplicationName("Nettoyeur de Disque")
    app.setApplicationVersion(APP_VERSION)
    icon_path = resource_path("assets", "icon.ico")
    if os.path.isfile(icon_path):
        app.setWindowIcon(QIcon(icon_path))
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
