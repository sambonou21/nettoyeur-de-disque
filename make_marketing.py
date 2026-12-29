r"""Generate marketing screenshots + hero banner for Nettoyeur de Disque.

Run: .\.venv\Scripts\python.exe make_marketing.py
Outputs PNG files into .\marketing\
"""
from __future__ import annotations

import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor, QFont, QFontDatabase, QImage, QLinearGradient, QPainter,
    QPainterPath, QPen, QPixmap, QRadialGradient,
)
from PySide6.QtWidgets import QApplication

import core
import main

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "marketing")
os.makedirs(OUT, exist_ok=True)

WINDOW_W, WINDOW_H = 1440, 900


def gi(size: int) -> int:
    return size * 1024 ** 3


def mo(size: int) -> int:
    return size * 1024 ** 2


def ts(y: int, m: int, d: int, h: int = 14, mn: int = 0) -> float:
    return time.mktime((y, m, d, h, mn, 0, 0, 0, -1))


FAKE_DRIVES = [
    {"letter": "C:\\", "letter_short": "C:", "label": "Windows", "kind": "SSD NVMe",
     "total": gi(954), "used": gi(611), "free": gi(343), "pct": 64.0},
    {"letter": "D:\\", "letter_short": "D:", "label": "Données", "kind": "SSD SATA",
     "total": gi(1863), "used": gi(1204), "free": gi(659), "pct": 64.6},
    {"letter": "E:\\", "letter_short": "E:", "label": "Sauvegardes", "kind": "Disque externe",
     "total": gi(3726), "used": gi(3590), "free": gi(136), "pct": 96.4},
]

FAKE_LARGE = [
    {"path": "C:\\Users\\olivia\\Vidéos\\projet-montage-final.mp4", "size": gi(4) + mo(820), "mtime": ts(2026, 12, 21, 18, 42)},
    {"path": "D:\\Sauvegardes\\machine-virtuelle.ova", "size": gi(3) + mo(410), "mtime": ts(2026, 11, 2, 9, 15)},
    {"path": "D:\\Jeux\\archive-textures-4k.pak", "size": gi(2) + mo(180), "mtime": ts(2026, 10, 14, 21, 3)},
    {"path": "C:\\Users\\olivia\\Téléchargements\\image-disque.iso", "size": gi(1) + mo(640), "mtime": ts(2026, 12, 8, 11, 27)},
    {"path": "C:\\Users\\olivia\\AppData\\Local\\Temp\\dump-memoire.dmp", "size": mo(940), "mtime": ts(2026, 12, 19, 16, 8)},
    {"path": "D:\\Projets\\rendu-3d\\scene-finale.blend", "size": mo(710), "mtime": ts(2026, 12, 24, 23, 51)},
    {"path": "C:\\Users\\olivia\\Musique\\discographie-flac.zip", "size": mo(520), "mtime": ts(2026, 9, 30, 10, 20)},
    {"path": "D:\\Docs\\videos-tutoriels.tar.gz", "size": mo(380), "mtime": ts(2026, 8, 17, 15, 34)},
]

FAKE_DUPES = [
    {"count": 3, "size": mo(412), "wasted": mo(824), "files": [
        {"path": "D:\\Photos\\vacances-2025\\album-final.zip", "size": mo(412), "mtime": ts(2026, 7, 12, 12, 0)},
        {"path": "D:\\Sauvegardes\\photos\\album-final.zip", "size": mo(412), "mtime": ts(2026, 7, 12, 12, 0)},
        {"path": "E:\\Backup\\album-final (1).zip", "size": mo(412), "mtime": ts(2026, 7, 13, 8, 30)},
    ]},
    {"count": 2, "size": mo(268), "wasted": mo(268), "files": [
        {"path": "C:\\Users\\olivia\\Vidéos\\intro-chaine.mp4", "size": mo(268), "mtime": ts(2026, 5, 3, 19, 10)},
        {"path": "D:\\Projets\\youtube\\intro-chaine.mp4", "size": mo(268), "mtime": ts(2026, 5, 3, 19, 10)},
    ]},
    {"count": 4, "size": mo(96), "wasted": mo(288), "files": [
        {"path": "C:\\Users\\olivia\\Documents\\modele-contrat.docx", "size": mo(96), "mtime": ts(2026, 3, 22, 10, 45)},
        {"path": "C:\\Users\\olivia\\Bureau\\modele-contrat.docx", "size": mo(96), "mtime": ts(2026, 3, 22, 10, 45)},
        {"path": "D:\\Docs\\modele-contrat (copie).docx", "size": mo(96), "mtime": ts(2026, 4, 1, 9, 0)},
        {"path": "E:\\Backup\\modele-contrat.docx", "size": mo(96), "mtime": ts(2026, 4, 1, 9, 0)},
    ]},
]

FAKE_CACHE_SIZES = {
    "temp_user": (gi(1) + mo(720), 4821, 37),
    "temp_windows": (mo(860), 312, 4),
    "browser": (gi(1) + mo(340), 12840, 12),
    "thumbnails": (mo(310), 1240, 0),
    "inetcache": (mo(420), 890, 3),
    "crashdumps": (mo(280), 6, 0),
    "dev_caches": (mo(640), 2140, 58),
    "update_cache": (mo(520), 18, 2),
}


def build_treemap_node() -> dict:
    folders = [
        ("Jeux", gi(112) + mo(240), ["Steam", "Epic Games", "Riot Games", "Sauvegardes"]),
        ("Users", gi(86) + mo(510), ["olivia", "Public", "Partagé"]),
        ("Windows", gi(38) + mo(120), ["WinSxS", "System32", "Installer", "Temp"]),
        ("Program Files", gi(24) + mo(680), ["Adobe", "Blender", "Python", "Autres"]),
        ("ProgramData", gi(9) + mo(410), ["Microsoft", "Adobe", "Cache"]),
        ("Divers", gi(4) + mo(260), ["ISO", "Logs", "Outils"]),
    ]
    children = []
    for name, size, subs in folders:
        sub_items = []
        weights = [0.38, 0.27, 0.2, 0.15] if len(subs) == 4 else [0.5, 0.3, 0.2]
        for sub, weight in zip(subs, weights):
            sub_items.append({
                "name": sub, "path": f"C:\\{name}\\{sub}", "size": int(size * weight),
                "is_dir": True, "children": [],
            })
        children.append({"name": name, "path": f"C:\\{name}", "size": size, "is_dir": True, "children": sub_items})
    root = {"name": "C:\\", "path": "C:\\", "size": sum(c["size"] for c in children), "is_dir": True, "children": children}
    return root


def populate(window: main.MainWindow) -> None:
    # Overview
    ov = window.overview
    ov.scan_box.setVisible(True)
    ov.scan_btn.setEnabled(True)
    ov._scan_done({
        "cache": {
            "browser": (gi(1) + mo(340), 12840, 12),
            "temp_user": (gi(1) + mo(720), 4821, 37),
            "dev_caches": (mo(640), 2140, 58),
            "update_cache": (mo(520), 18, 2),
        },
        "total_bytes": gi(4) + mo(830),
        "total_files": 22417,
        "total_protected": 116,
        "large_files": FAKE_LARGE,
        "large_root": "C:\\Users\\olivia",
    })

    # Large files
    window.large_page.path_edit.setText("C:\\Users\\olivia")
    window.large_page._scan_done((FAKE_LARGE, 148230))
    window.large_page.min_spin.setValue(50)

    # Duplicates
    window.dup_page.path_edit.setText("D:\\")
    window.dup_page.min_spin.setValue(50)
    window.dup_page._scan_done(FAKE_DUPES)

    # Cache
    cp = window.cache_page
    cp._measured = True
    cp._update_banner()
    cp._sizes_done(FAKE_CACHE_SIZES)

    # Treemap
    tm = window.treemap_page
    tm.path_edit.setText("C:\\")
    tm.history = ["C:\\"]
    tm._scan_done(build_treemap_node())

    # Freed counter + settings extras
    window.state.add_freed(gi(12) + mo(400))
    window.settings["protected_dirs"] = ["C:\\Projets", "D:\\Travail"]
    window.settings["excluded_extensions"] = [".log", ".psd"]
    cp._update_banner()
    sp = window.settings_page
    sp.dirs_list.clear()
    sp.dirs_list.addItem("C:\\Projets")
    sp.dirs_list.addItem("D:\\Travail")
    sp.ext_edit.setText(".log, .psd")


def grab_page(window: main.MainWindow, index: int, filename: str, theme: str = "light",
              height: int = WINDOW_H, current_theme: str = "light") -> str:
    window.resize(WINDOW_W, height)
    if theme != current_theme:
        # Qt's offscreen backend drops text on re-polish; re-apply the stylesheet
        # before showing, then let the layout settle.
        window.apply_theme(theme)
        window.show()
        for _ in range(12):
            QApplication.processEvents()
    window.switch_page(index)
    for _ in range(8):
        QApplication.processEvents()
    window.repaint()
    pixmap = window.grab()
    path = os.path.join(OUT, filename)
    pixmap.save(path, "PNG")
    window.resize(WINDOW_W, WINDOW_H)
    return path


def rounded_pix(painter: QPainter, rect: QRectF, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    return path


def draw_banner() -> str:
    W, H = 1600, 900
    image = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
    image.fill(QColor("#070b11"))
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)

    # Background gradient
    bg = QLinearGradient(0, 0, W, H)
    bg.setColorAt(0.0, QColor("#070b11"))
    bg.setColorAt(0.55, QColor("#0a1420"))
    bg.setColorAt(1.0, QColor("#0c1b12"))
    p.fillRect(0, 0, W, H, bg)

    # Glows
    for cx, cy, radius, color in (
        (1300, 760, 620, QColor(184, 255, 60, 46)),
        (1380, 260, 480, QColor(47, 143, 0, 42)),
        (180, 80, 420, QColor(76, 216, 255, 26)),
    ):
        glow = QRadialGradient(QPointF(cx, cy), radius)
        glow.setColorAt(0.0, color)
        glow.setColorAt(1.0, QColor(color.red(), color.green(), color.blue(), 0))
        p.fillRect(0, 0, W, H, glow)

    # Subtle grid
    p.setPen(QPen(QColor(140, 180, 230, 14), 1))
    for x in range(0, W, 48):
        p.drawLine(x, 0, x, H)
    for y in range(0, H, 48):
        p.drawLine(0, y, W, y)

    # Right: window screenshot card
    shot_path = os.path.join(OUT, "01-vue-ensemble.png")
    shot = QPixmap(shot_path)
    card_w = 900.0
    card_h = card_w * shot.height() / max(1, shot.width())
    card = QRectF(W - card_w - 56, (H - card_h) / 2 + 18, card_w, card_h)
    # shadow layers
    for i in range(18, 0, -2):
        alpha = int(90 * (1 - i / 18) ** 2)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, alpha))
        p.drawPath(rounded_pix(p, card.adjusted(-i * 0.6, -i * 0.3 + i, i * 0.6, i * 1.3), 18 + i * 0.4))
    # clipped screenshot
    p.save()
    clip = rounded_pix(p, card, 16)
    p.setClipPath(clip)
    scaled = shot.scaled(int(card.width()), int(card.height()), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    p.drawPixmap(int(card.left()), int(card.top()), scaled)
    p.restore()
    # border
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(184, 255, 60, 120), 2))
    p.drawPath(rounded_pix(p, card, 16))
    # fake browser bar dots above screenshot
    dots_y = card.top() - 22
    for i, col in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(col))
        p.drawEllipse(QPointF(card.left() + 14 + i * 20, dots_y), 6, 6)
    p.setPen(QColor(129, 148, 171, 190))
    p.setFont(QFont("Consolas", 12))
    p.drawText(QRectF(card.left() + 76, dots_y - 14, 420, 28), Qt.AlignVCenter | Qt.AlignLeft,
               "Nettoyeur de Disque — Vue d'ensemble")

    # Left: icon
    icon = QPixmap(os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "icon.png"))
    icon_rect = QRectF(92, 84, 96, 96)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(184, 255, 60, 30))
    p.drawPath(rounded_pix(p, icon_rect.adjusted(-10, -10, 10, 10), 28))
    p.save()
    p.setClipPath(rounded_pix(p, icon_rect, 20))
    p.drawPixmap(icon_rect.toRect(), icon.scaled(icon_rect.size().toSize(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
    p.restore()
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(184, 255, 60, 150), 2))
    p.drawPath(rounded_pix(p, icon_rect, 20))

    # Eyebrow pill (sized to its text)
    pill_font = QFont("Segoe UI", 10, QFont.Bold)
    pill_font.setLetterSpacing(QFont.AbsoluteSpacing, 0.8)
    pill_text = "GRATUIT  ·  TOUTES LES FONCTIONS  ·  WINDOWS 10 / 11"
    from PySide6.QtGui import QFontMetrics
    pill_w = QFontMetrics(pill_font).horizontalAdvance(pill_text) + 44
    pill = QRectF(92, 224, pill_w, 40)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(184, 255, 60, 28))
    p.drawPath(rounded_pix(p, pill, 20))
    p.setPen(QColor("#b8ff3c"))
    p.setFont(pill_font)
    p.drawText(pill, Qt.AlignCenter, pill_text)

    # Title
    p.setPen(QColor("#f2f8ff"))
    p.setFont(QFont("Segoe UI", 48, QFont.Black))
    p.drawText(QRectF(88, 286, 560, 180), Qt.AlignLeft | Qt.AlignTop, "Nettoyeur\nde Disque")

    # Subtitle
    p.setPen(QColor("#a8bdd4"))
    p.setFont(QFont("Segoe UI", 15, QFont.Normal))
    p.drawText(QRectF(92, 478, 520, 70), Qt.AlignLeft | Qt.AlignTop,
               "Analysez, repérez et libérez l'espace\nqui étouffe votre PC. Sans licence, sans compte.")

    # Feature bullets
    features = [
        "Scan complet en un clic",
        "Doublons stricts vérifiés par empreinte SHA-256",
        "Caches temporaires protégés par règles",
        "Carte treemap de tout votre disque",
        "Nettoyage automatique planifié",
    ]
    y = 586
    for feat in features:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#b8ff3c"))
        p.drawEllipse(QPointF(102, y + 13), 6, 6)
        p.setPen(QColor("#e6f0fb"))
        p.setFont(QFont("Segoe UI", 13, QFont.DemiBold))
        p.drawText(QRectF(122, y, 540, 28), Qt.AlignVCenter | Qt.AlignLeft, feat)
        y += 35

    # Footer badge
    p.setPen(QColor(129, 148, 171))
    p.setFont(QFont("Consolas", 11, QFont.Bold))
    p.drawText(QRectF(92, H - 66, 700, 28), Qt.AlignVCenter | Qt.AlignLeft,
               "OLLTATERFX  ·  NETTOYEUR DE DISQUE  ·  v1.5.0")

    # Accent bar bottom
    acc = QLinearGradient(0, 0, W, 0)
    acc.setColorAt(0.0, QColor("#b8ff3c"))
    acc.setColorAt(1.0, QColor("#2f8f00"))
    p.fillRect(0, H - 8, W, 8, acc)

    p.end()
    out = os.path.join(OUT, "banniere-1600x900.png")
    image.save(out, "PNG")

    # 1200x630 social card
    social = image.scaled(1200, 675, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    crop = social.copy(0, (675 - 630) // 2, 1200, 630)
    crop.save(os.path.join(OUT, "banniere-1200x630.png"), "PNG")

    # 1080x1080 square
    sq = QImage(1080, 1080, QImage.Format_ARGB32_Premultiplied)
    sq.fill(QColor("#070b11"))
    sp = QPainter(sq)
    sp.setRenderHint(QPainter.Antialiasing, True)
    sp.setRenderHint(QPainter.SmoothPixmapTransform, True)
    sq_bg = QLinearGradient(0, 0, 1080, 1080)
    sq_bg.setColorAt(0.0, QColor("#070b11"))
    sq_bg.setColorAt(1.0, QColor("#0c1b12"))
    sp.fillRect(0, 0, 1080, 1080, sq_bg)
    glow = QRadialGradient(QPointF(900, 950), 560)
    glow.setColorAt(0.0, QColor(184, 255, 60, 50))
    glow.setColorAt(1.0, QColor(184, 255, 60, 0))
    sp.fillRect(0, 0, 1080, 1080, glow)
    sp.drawPixmap(60, 64, 88, 88, icon.scaled(88, 88, Qt.KeepAspectRatio, Qt.SmoothTransformation))
    sp.setPen(QColor("#f2f8ff"))
    sp.setFont(QFont("Segoe UI", 46, QFont.Black))
    sp.drawText(QRectF(52, 170, 980, 130), Qt.AlignLeft | Qt.AlignVCenter, "Nettoyeur de Disque")
    sp.setPen(QColor("#b8ff3c"))
    sp.setFont(QFont("Segoe UI", 17, QFont.Bold))
    sp.drawText(QRectF(56, 296, 960, 40), Qt.AlignLeft | Qt.AlignVCenter,
                "GRATUIT  ·  TOUTES LES FONCTIONS  ·  WINDOWS 10 / 11")
    sq_shot = shot.scaled(960, 600, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    sq_card = QRectF(60, 372, 960, 600)
    sp.save()
    sp.setClipPath(rounded_pix(sp, sq_card, 18))
    sp.drawPixmap(int(sq_card.left()), int(sq_card.top()), sq_shot)
    sp.restore()
    sp.setBrush(Qt.NoBrush)
    sp.setPen(QPen(QColor(184, 255, 60, 130), 2))
    sp.drawPath(rounded_pix(sp, sq_card, 18))
    sp.setPen(QColor("#8194ab"))
    sp.setFont(QFont("Consolas", 12, QFont.Bold))
    sp.drawText(QRectF(56, 1010, 960, 30), Qt.AlignVCenter | Qt.AlignLeft, "OLLTATERFX  ·  NETTOYEUR DE DISQUE  ·  v1.5.0")
    sp.end()
    sq.save(os.path.join(OUT, "banniere-1080x1080.png"), "PNG")
    return out


def load_fonts() -> None:
    """Offscreen platform ships no system font scan; register the Windows faces explicitly."""
    fonts_dir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for name in (
        "segoeui.ttf", "segoeuib.ttf", "segoeuisl.ttf", "segoeuibl.ttf",
        "segoeuii.ttf", "segoeuiz.ttf", "seguisb.ttf", "seguiemj.ttf",
        "consola.ttf", "consolab.ttf",
    ):
        path = os.path.join(fonts_dir, name)
        if os.path.isfile(path):
            QFontDatabase.addApplicationFont(path)


def main_run() -> int:
    app = QApplication(sys.argv)
    load_fonts()
    # Prevent the cache page / settings from spawning workers during show.
    orig_list_drives = core.list_drives
    orig_scan_root = core.default_scan_root
    core.list_drives = lambda: [dict(d) for d in FAKE_DRIVES]
    core.default_scan_root = lambda: "C:\\Users\\olivia"
    try:
        window = main.MainWindow()
        window.resize(WINDOW_W, WINDOW_H)
        window.show()
        for _ in range(6):
            QApplication.processEvents()
        populate(window)
        # Let the live CPU/RAM timer fire once so the perf meters show a real sample.
        deadline = time.time() + 1.25
        while time.time() < deadline:
            QApplication.processEvents()
            time.sleep(0.05)
        shots = [
            (0, "01-vue-ensemble.png", "light"),
            (1, "02-grands-fichiers.png", "light"),
            (2, "03-doublons.png", "light"),
            (3, "04-cache-residus.png", "light"),
            (4, "05-arborescence.png", "light"),
            (5, "06-parametres.png", "light"),
            (0, "07-vue-ensemble-sombre.png", "dark"),
        ]
        current_theme = "light"
        for index, name, theme in shots:
            height = 1180 if index == 5 else (1050 if index == 0 else WINDOW_H)
            path = grab_page(window, index, name, theme, height, current_theme)
            current_theme = theme
            print("saved", os.path.relpath(path))
        window.apply_theme("light")
        window.close()
    finally:
        core.list_drives = orig_list_drives
        core.default_scan_root = orig_scan_root
    print("saved", os.path.relpath(draw_banner()))
    print("saved", os.path.join("marketing", "banniere-1200x630.png"))
    print("saved", os.path.join("marketing", "banniere-1080x1080.png"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main_run())
