import ctypes
from ctypes import wintypes
import json
import os
import sys

import cv2
from PyQt6.QtCore import Qt, QTimer, QPoint, QPointF, QRect, QRectF, QAbstractNativeEventFilter
from PyQt6.QtGui import QImage, QPixmap, QPainter, QColor, QPen, QPainterPath, QPolygonF, QIcon, QAction
from PyQt6.QtWidgets import (
    QApplication,
    QMainWindow,
    QDialog,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QCheckBox,
    QSlider,
    QComboBox,
    QFrame,
    QScrollArea,
    QProgressBar,
    QSystemTrayIcon,
    QMenu,
)

from gesture_core import GestureController
import win_input


def resource_path(filename: str) -> str:
    """Находит путь к ресурсу рядом со скриптом, exe или внутри PyInstaller _MEIPASS."""
    candidates = []
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(os.path.join(meipass, filename))
        candidates.append(os.path.join(os.path.dirname(sys.executable), filename))
    candidates.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), filename))
    for path in candidates:
        if os.path.exists(path):
            return path
    return candidates[-1]


def load_app_icon() -> QIcon:
    """Загружает icon.ico или рисует аккуратную запасную иконку в стиле GestureHUD."""
    icon_file = resource_path("icon.ico")
    if os.path.exists(icon_file):
        icon = QIcon(icon_file)
        if not icon.isNull():
            return icon

    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = make_diagonal_chamfer_path(QRectF(2, 2, 60, 60), cut=14)
    p.fillPath(path, QColor(36, 2, 2))
    p.setPen(QPen(QColor(0, 253, 255), 3))
    p.drawPath(path)
    p.setPen(QColor(0, 253, 255))
    p.drawText(pix.rect(), Qt.AlignmentFlag.AlignCenter, "G")
    p.end()
    return QIcon(pix)


def make_diagonal_chamfer_path(rect: QRectF, cut: float = 28.0) -> QPainterPath:
    """Строит путь со скосами 45° на верхнем левом и нижнем правом углах."""
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    c = max(0.0, min(cut, w / 2.0, h / 2.0))

    poly = QPolygonF([
        QPointF(x + c, y),          # скос 45° вверху слева
        QPointF(x + w, y),          # прямой угол вверху справа
        QPointF(x + w, y + h - c),  # скос 45° внизу справа
        QPointF(x + w - c, y + h),
        QPointF(x, y + h),          # прямой угол внизу слева
        QPointF(x, y + c),
    ])

    path = QPainterPath()
    path.addPolygon(poly)
    path.closeSubpath()
    return path


class GlobalHotkeyFilter(QAbstractNativeEventFilter):
    """Перехватывает Windows WM_HOTKEY для глобальной паузы жестов (Ctrl+Alt+G)."""

    def __init__(self, hotkey_id: int, callback):
        super().__init__()
        self.hotkey_id = int(hotkey_id)
        self.callback = callback

    def nativeEventFilter(self, eventType, message):
        if eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == win_input.WM_HOTKEY and msg.wParam == self.hotkey_id:
                    self.callback()
                    return True, 0
            except Exception:
                pass
        return False, 0


class GestureGuideDialog(QDialog):
    """Встроенная шпаргалка по жестам и зонам управления в фирменном стиле."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._drag_pos = QPoint()
        self.chamfer_cut = 22.0

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Dialog
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(640, 620)
        self._build_ui()
        self._apply_styles()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        path = make_diagonal_chamfer_path(rect, cut=self.chamfer_cut)
        painter.fillPath(path, QColor(36, 2, 2, 252))
        painter.setPen(QPen(QColor(0, 253, 255, 145), 1.5))
        painter.drawPath(path)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 18)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.setContentsMargins(10, 0, 0, 0)
        title = QLabel("● ШПАРГАЛКА ПО ЖЕСТАМ")
        title.setObjectName("GuideTitle")
        btn_close = QPushButton("✕")
        btn_close.setObjectName("GuideCloseBtn")
        btn_close.setFixedSize(30, 26)
        btn_close.clicked.connect(self.accept)
        header.addWidget(title)
        header.addStretch()
        header.addWidget(btn_close)
        root.addLayout(header)

        scroll = QScrollArea()
        scroll.setObjectName("GuideScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        body = QWidget()
        body.setObjectName("GuideBody")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(2, 2, 6, 4)
        layout.setSpacing(10)

        sections = [
            (
                "1. ЗОНЫ КАДРА И ГОРЯЧИЕ КЛАВИШИ",
                "• Центральная бирюзовая рамка — рабочая область (тачпад) для курсора.\n"
                "• Красная горизонтальная линия Y — поднимите руку выше неё для Музыки и Документов.\n"
                "• Красная вертикальная линия X — слева зона МУЗЫКИ, справа зона ДОКУМЕНТОВ.\n"
                "• Ctrl + Alt + G — мгновенная глобальная пауза/возобновление жестов (работает поверх любых окон).",
            ),
            (
                "2. КУРСОР И ОКНА (РЕЖИМ ДВУХ РУК)",
                "• Активация курсора: на одной руке сомкните большой и мизинец, а указательный, средний и безымянный поднимите вверх.\n"
                "• Перемещение курсора: на второй руке загните безымянный и мизинец, ведите большим пальцем внутри рамки.\n"
                "• ЛКМ (клик): опустите и поднимите указательный палец.\n"
                "• Перетаскивание (Drag): опустите и удерживайте указательный палец (>= 0.28 с).\n"
                "• ПКМ (правый клик): опустите и поднимите средний палец.\n"
                "• Alt+Tab / Alt+Shift+Tab: при активном курсоре покажите «шаку» (большой + мизинец) и удержите ~0.2 с (правая / левая половина кадра).",
            ),
            (
                "3. МУЗЫКА И ГРОМКОСТЬ (ЛЕВАЯ ВЕРХНЯЯ ЗОНА)",
                "• Громкость Windows: поднят только указательный — сводите и разводите большой и указательный пальцы.\n"
                "• Play / Pause: открытая ладонь (4 пальца вверх) + короткое удержание до заполнения шкалы.\n"
                "• Следующий трек: «Виктория» (указательный + средний) + удержание.\n"
                "• Предыдущий трек: «Шака» (большой + мизинец, работает любой рукой) + удержание.",
            ),
            (
                "4. ДОКУМЕНТЫ И БРАУЗЕР (ПРАВАЯ ВЕРХНЯЯ ЗОНА)",
                "• Прокрутка (Scroll): соедините кончики большого, указательного и среднего («щепотка»), безымянный и мизинец согнуты — двигайте кистью вверх/вниз.\n"
                "• Масштаб (Ctrl + / Ctrl -): поднят только указательный — сводите или разводите с большим пальцем.",
            ),
            (
                "5. СОВЕТЫ ПРОТИВ ЛОЖНЫХ СРАБАТЫВАНИЙ",
                "• Старайтесь, чтобы свет падал на руки спереди, а позади не было яркого окна.\n"
                "• Если программа видит «фантомные» руки на фоне — увеличьте ползунок «Анти-фантом фильтр» (80–90%).\n"
                "• Если камера плохо видит руку при слабом свете — немного снизьте «Анти-фантом фильтр» (65–75%).\n"
                "• Увеличьте «Время удержания команд», если музыка/Alt+Tab срабатывают при случайных взмахах.",
            ),
        ]

        for heading, text in sections:
            card = QFrame()
            card.setObjectName("GuideCard")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(14, 10, 14, 10)
            card_layout.setSpacing(6)

            lbl_h = QLabel(heading)
            lbl_h.setObjectName("GuideSection")
            lbl_t = QLabel(text)
            lbl_t.setObjectName("GuideText")
            lbl_t.setWordWrap(True)

            card_layout.addWidget(lbl_h)
            card_layout.addWidget(lbl_t)
            layout.addWidget(card)

        layout.addStretch()
        scroll.setWidget(body)
        root.addWidget(scroll, stretch=1)

        btn_ok = QPushButton("Понятно")
        btn_ok.setObjectName("GuideOkBtn")
        btn_ok.setFixedHeight(34)
        btn_ok.clicked.connect(self.accept)
        root.addWidget(btn_ok)

    def _apply_styles(self):
        self.setStyleSheet("""
            QDialog, QWidget#GuideBody, QScrollArea#GuideScroll {
                background-color: transparent;
                color: #F1F5F9;
                font-family: "Segoe UI", "Roboto", sans-serif;
                border: none;
            }
            QLabel#GuideTitle {
                color: #00fdff;
                font-size: 14px;
                font-weight: 700;
                letter-spacing: 1px;
            }
            QFrame#GuideCard {
                background-color: rgba(59, 0, 0, 210);
                border: 1px solid rgba(255, 23, 50, 75);
                border-radius: 14px;
            }
            QLabel#GuideSection {
                color: #00fdff;
                font-size: 11px;
                font-weight: 700;
                letter-spacing: 0.6px;
            }
            QLabel#GuideText {
                color: #E2E8F0;
                font-size: 12px;
                line-height: 1.4;
            }
            QPushButton#GuideOkBtn {
                background-color: #00fdff;
                color: #240202;
                border: none;
                border-radius: 10px;
                font-weight: 700;
            }
            QPushButton#GuideOkBtn:hover {
                background-color: #00b8ba;
            }
            QPushButton#GuideCloseBtn {
                background-color: rgba(59, 0, 0, 200);
                color: #E2E8F0;
                border: 1px solid rgba(255, 23, 50, 75);
                border-radius: 7px;
                font-weight: 700;
            }
            QPushButton#GuideCloseBtn:hover {
                background-color: #DC2626;
                color: white;
            }
            QScrollBar:vertical {
                background: rgba(36, 2, 2, 160);
                width: 8px;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical {
                background: rgba(0, 253, 255, 140);
                border-radius: 4px;
                min-height: 24px;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < 52:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (event.buttons() & Qt.MouseButton.LeftButton) and not self._drag_pos.isNull():
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_pos = QPoint()
        super().mouseReleaseEvent(event)


class MiniCameraPreview(QLabel):
    """Мини-превью камеры для компактного HUD со скошенными углами."""

    def __init__(self, cut: float = 10.0, parent=None):
        super().__init__(parent)
        self.cut = cut
        self._pixmap = None
        self.setFixedSize(156, 112)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def set_frame_bgr(self, frame):
        if frame is None:
            self._pixmap = None
            self.update()
            return

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()
        self._pixmap = QPixmap.fromImage(qimg).scaled(
            self.size(),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = make_diagonal_chamfer_path(rect, cut=self.cut)

        painter.setClipPath(path)
        painter.fillRect(rect, QColor(12, 6, 10, 240))

        if self._pixmap and not self._pixmap.isNull():
            x = (self.width() - self._pixmap.width()) // 2
            y = (self.height() - self._pixmap.height()) // 2
            painter.drawPixmap(x, y, self._pixmap)
        else:
            painter.setPen(QColor(148, 163, 184))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "CAM OFF")

        painter.setClipping(False)
        painter.setPen(QPen(QColor(0, 253, 255, 110), 1.2))
        painter.drawPath(path)


class CompactHudWidget(QWidget):
    """Компактный HUD поверх окон с мини-камерой, статусом жеста и шкалами чувствительности/громкости."""

    def __init__(self, main_window):
        super().__init__(None)
        self.main_window = main_window
        self._drag_pos = QPoint()
        self.chamfer_cut = 16.0

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(470, 142)

        self._build_ui()
        self._apply_styles()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        path = make_diagonal_chamfer_path(rect, cut=self.chamfer_cut)

        painter.fillPath(path, QColor(36, 2, 2, 240))
        painter.setPen(QPen(QColor(0, 253, 255, 135), 1.5))
        painter.drawPath(path)

    def _build_ui(self):
        root_layout = QHBoxLayout(self)
        root_layout.setContentsMargins(14, 12, 14, 12)
        root_layout.setSpacing(12)

        self.mini_cam = MiniCameraPreview(cut=10.0)
        root_layout.addWidget(self.mini_cam)

        right = QVBoxLayout()
        right.setSpacing(5)

        top = QHBoxLayout()
        top.setSpacing(5)

        self.lbl_dot = QLabel("● HUD")
        self.lbl_dot.setObjectName("HudBadge")

        self.lbl_mode = QLabel("OFFLINE")
        self.lbl_mode.setObjectName("HudMode")

        self.btn_pause = QPushButton("⏸")
        self.btn_pause.setObjectName("HudMiniBtn")
        self.btn_pause.setToolTip("Пауза жестов (Ctrl+Alt+G)")
        self.btn_pause.setFixedSize(26, 22)
        self.btn_pause.clicked.connect(self.main_window.toggle_pause)

        self.btn_cam_toggle = QPushButton("▶")
        self.btn_cam_toggle.setObjectName("HudMiniBtn")
        self.btn_cam_toggle.setToolTip("Запустить / остановить камеру")
        self.btn_cam_toggle.setFixedSize(26, 22)
        self.btn_cam_toggle.clicked.connect(self._toggle_camera)

        self.btn_expand = QPushButton("▢")
        self.btn_expand.setObjectName("HudMiniBtn")
        self.btn_expand.setToolTip("Развернуть полное окно")
        self.btn_expand.setFixedSize(26, 22)
        self.btn_expand.clicked.connect(self.main_window.restore_from_hud)

        self.btn_quit = QPushButton("✕")
        self.btn_quit.setObjectName("HudCloseBtn")
        self.btn_quit.setToolTip("Закрыть программу")
        self.btn_quit.setFixedSize(26, 22)
        self.btn_quit.clicked.connect(self.main_window.quit_application)

        top.addWidget(self.lbl_dot)
        top.addWidget(self.lbl_mode)
        top.addStretch()
        top.addWidget(self.btn_pause)
        top.addWidget(self.btn_cam_toggle)
        top.addWidget(self.btn_expand)
        top.addWidget(self.btn_quit)
        right.addLayout(top)

        self.lbl_gesture = QLabel("Жест: ожидание")
        self.lbl_gesture.setObjectName("HudGesture")
        right.addWidget(self.lbl_gesture)

        sens_row = QHBoxLayout()
        sens_row.setSpacing(8)
        self.lbl_sens = QLabel("Sens x1.2")
        self.lbl_sens.setObjectName("HudMeta")
        self.lbl_sens.setFixedWidth(68)

        self.bar_sens = QProgressBar()
        self.bar_sens.setObjectName("HudCyanBar")
        self.bar_sens.setRange(5, 30)
        self.bar_sens.setValue(12)
        self.bar_sens.setTextVisible(False)
        self.bar_sens.setFixedHeight(7)

        sens_row.addWidget(self.lbl_sens)
        sens_row.addWidget(self.bar_sens, stretch=1)
        right.addLayout(sens_row)

        vol_row = QHBoxLayout()
        vol_row.setSpacing(8)
        self.lbl_vol = QLabel("Vol  50%")
        self.lbl_vol.setObjectName("HudMeta")
        self.lbl_vol.setFixedWidth(68)

        self.bar_vol = QProgressBar()
        self.bar_vol.setObjectName("HudRedBar")
        self.bar_vol.setRange(0, 100)
        self.bar_vol.setValue(50)
        self.bar_vol.setTextVisible(False)
        self.bar_vol.setFixedHeight(7)

        vol_row.addWidget(self.lbl_vol)
        vol_row.addWidget(self.bar_vol, stretch=1)
        right.addLayout(vol_row)

        root_layout.addLayout(right, stretch=1)

    def _apply_styles(self):
        self.setStyleSheet("""
            QWidget {
                background-color: transparent;
                color: #F1F5F9;
                font-family: "Segoe UI", "Roboto", sans-serif;
            }
            QLabel#HudBadge {
                color: #00fdff;
                font-size: 11px;
                font-weight: 700;
            }
            QLabel#HudMode {
                background-color: rgba(59, 0, 0, 210);
                border: 1px solid rgba(255, 23, 50, 90);
                color: #00fdff;
                border-radius: 7px;
                padding: 1px 7px;
                font-size: 10px;
                font-weight: 700;
            }
            QLabel#HudGesture {
                color: #00fdff;
                font-size: 12px;
                font-weight: 600;
            }
            QLabel#HudMeta {
                color: #E2E8F0;
                font-size: 11px;
            }
            QProgressBar#HudCyanBar, QProgressBar#HudRedBar {
                background-color: rgba(59, 0, 0, 220);
                border: 1px solid rgba(255, 23, 50, 75);
                border-radius: 3px;
            }
            QProgressBar#HudCyanBar::chunk {
                background-color: #00fdff;
                border-radius: 2px;
            }
            QProgressBar#HudRedBar::chunk {
                background-color: #ff1732;
                border-radius: 2px;
            }
            QPushButton#HudMiniBtn, QPushButton#HudCloseBtn {
                background-color: rgba(59, 0, 0, 210);
                color: #00fdff;
                border: 1px solid rgba(255, 23, 50, 75);
                border-radius: 6px;
                font-size: 11px;
                font-weight: 700;
            }
            QPushButton#HudMiniBtn:hover {
                background-color: rgba(0, 253, 255, 45);
            }
            QPushButton#HudCloseBtn:hover {
                background-color: #DC2626;
                color: white;
            }
        """)

    def _toggle_camera(self):
        if self.main_window.controller.running:
            self.main_window.stop_camera()
            self.mini_cam.set_frame_bgr(None)
        else:
            self.main_window.start_camera()

    def update_state(self, running, paused, mode, gesture_text, sens_val, vol_pct, vol_available, frame=None):
        self.btn_cam_toggle.setText("⏹" if running else "▶")
        self.btn_pause.setText("▶" if paused else "⏸")
        self.btn_pause.setEnabled(running)
        self.lbl_mode.setText(mode)

        if paused and running:
            self.lbl_mode.setStyleSheet(
                "background-color: rgba(120, 82, 0, 220); border: 1px solid #facc15;"
                "color: #fef08a; border-radius: 7px; padding: 1px 7px; font-size: 10px; font-weight: 700;"
            )
        elif mode == "ERROR":
            self.lbl_mode.setStyleSheet(
                "background-color: rgba(140, 12, 24, 230); border: 1px solid #ff1732;"
                "color: #fecaca; border-radius: 7px; padding: 1px 7px; font-size: 10px; font-weight: 700;"
            )
        else:
            self.lbl_mode.setStyleSheet("")

        self.lbl_gesture.setText(f"Жест: {gesture_text}")
        self.lbl_sens.setText(f"Sens x{sens_val:.1f}")
        self.bar_sens.setValue(int(round(sens_val * 10)))

        if vol_available:
            self.lbl_vol.setText(f"Vol  {vol_pct}%")
            self.bar_vol.setValue(int(vol_pct))
        else:
            self.lbl_vol.setText("Vol   —")
            self.bar_vol.setValue(0)

        self.mini_cam.set_frame_bgr(frame if running else None)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (event.buttons() & Qt.MouseButton.LeftButton) and not self._drag_pos.isNull():
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if not self._drag_pos.isNull():
            self.main_window.settings["hud_x"] = self.x()
            self.main_window.settings["hud_y"] = self.y()
            self.main_window.schedule_save_settings()
        self._drag_pos = QPoint()
        super().mouseReleaseEvent(event)


class RoundedVideoWidget(QLabel):
    """Виджет вывода камеры со скруглёнными краями и аккуратной рамкой."""

    def __init__(self, radius=18, parent=None):
        super().__init__(parent)
        self.radius = radius
        self._pixmap = None
        self._placeholder_text = (
            "КАМЕРА ОСТАНОВЛЕНА\nНажмите «Запустить» для активации жестов"
        )
        self._placeholder_is_error = False
        self.setMinimumSize(640, 420)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def set_placeholder(self, text: str, is_error: bool = False):
        if self._placeholder_text != text or self._placeholder_is_error != is_error:
            self._placeholder_text = text
            self._placeholder_is_error = is_error
            if self._pixmap is None:
                self.update()

    def set_frame_bgr(self, frame):
        if frame is None:
            self._pixmap = None
            self.update()
            return

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888).copy()
        scaled = QPixmap.fromImage(qimg).scaled(
            self.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._pixmap = scaled
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect().adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(
            float(rect.x()),
            float(rect.y()),
            float(rect.width()),
            float(rect.height()),
            self.radius,
            self.radius,
        )

        painter.setClipPath(path)
        painter.fillRect(rect, QColor(10, 14, 22, 235))

        if self._pixmap and not self._pixmap.isNull():
            x = (self.width() - self._pixmap.width()) // 2
            y = (self.height() - self._pixmap.height()) // 2
            painter.drawPixmap(x, y, self._pixmap)
        else:
            color = QColor(255, 95, 110) if self._placeholder_is_error else QColor(148, 163, 184)
            painter.setPen(color)
            painter.drawText(
                rect.adjusted(24, 24, -24, -24),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                self._placeholder_text,
            )

        painter.setClipping(False)
        border_color = QColor(255, 23, 50, 140) if self._placeholder_is_error else QColor(56, 189, 248, 95)
        painter.setPen(QPen(border_color, 1.5))
        painter.drawPath(path)


class GestureHudWindow(QMainWindow):
    GLOBAL_HOTKEY_ID = 1001

    def __init__(self, start_minimized: bool = False):
        super().__init__()

        self._app_icon = load_app_icon()
        self.setWindowTitle("GestureHUD — Goyda Digital Studio")
        self.setWindowIcon(self._app_icon)

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Window
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(1180, 740)

        self.chamfer_cut = 28.0
        self._drag_pos = QPoint()
        self._hotkey_registered = False
        self._hotkey_filter = None
        self._quitting = False
        self._syncing_devices = False
        self._guide_dialog = None

        self.controller = GestureController()

        if getattr(sys, "frozen", False):
            base_dir = os.path.dirname(sys.executable)
        else:
            base_dir = os.path.dirname(os.path.abspath(__file__))
        self.settings_file = os.path.join(base_dir, "settings_suite.json")

        self.default_settings = {
            "enable_mouse": True,
            "enable_music": True,
            "enable_docs": True,
            "camera_index": 0,
            "monitor_index": -1,
            "X_ZONE": 0.5,
            "Y_ZONE": 0.5,
            "min_hand_score": 0.78,
            "gesture_hold_sec": 0.22,
            "tracking_grace_sec": 0.22,
            "music_cooldown": 2.0,
            "music_smooth": 0.4,
            "zoom_cooldown": 0.55,
            "scroll_sens": 0.0009,
            "zoom_thresh": 0.05,
            "pad_size": 0.70,
            "mouse_sensitivity": 1.2,
            "hud_x": None,
            "hud_y": None,
        }
        self.settings = {**self.default_settings, **self._load_settings()}
        self._apply_settings()

        # Отложенное автосохранение настроек (debounce 400 мс)
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(400)
        self._save_timer.timeout.connect(self._save_settings)

        self._build_ui()
        self._apply_styles()
        self._refresh_devices()

        self.hud_widget = CompactHudWidget(self)
        self.hud_widget.setWindowIcon(self._app_icon)

        self._setup_tray()
        self._register_global_hotkey()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(30)

        if start_minimized:
            self.start_camera()
            if self.tray_icon and self.tray_icon.isVisible():
                self.hide()
            else:
                self.enter_compact_hud()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)
        path = make_diagonal_chamfer_path(rect, cut=self.chamfer_cut)

        painter.fillPath(path, QColor(36, 2, 2, 250))
        painter.setPen(QPen(QColor(255, 23, 50, 95), 1.5))
        painter.drawPath(path)

    def _load_settings(self):
        if os.path.exists(self.settings_file):
            try:
                with open(self.settings_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        return data
            except Exception as e:
                print(f"Ошибка загрузки настроек: {e}")
        return {}

    def _clean_settings_for_disk(self) -> dict:
        cleaned = {}
        for k, v in self.settings.items():
            if isinstance(v, float):
                cleaned[k] = round(v, 4)
            else:
                cleaned[k] = v
        return cleaned

    def schedule_save_settings(self):
        self._save_timer.start()

    def _save_settings(self):
        try:
            with open(self.settings_file, "w", encoding="utf-8") as f:
                json.dump(self._clean_settings_for_disk(), f, indent=4, ensure_ascii=False)
        except Exception as e:
            print(f"Ошибка сохранения настроек: {e}")

    def _apply_settings(self):
        self.controller.enable_mouse = bool(self.settings["enable_mouse"])
        self.controller.enable_music = bool(self.settings["enable_music"])
        self.controller.enable_docs = bool(self.settings["enable_docs"])
        self.controller.camera_index = int(self.settings["camera_index"])
        self.controller.monitor_index = int(self.settings["monitor_index"])
        self.controller.X_ZONE = float(self.settings["X_ZONE"])
        self.controller.Y_ZONE = float(self.settings["Y_ZONE"])
        self.controller.min_hand_score = float(self.settings["min_hand_score"])
        self.controller.gesture_hold_sec = float(self.settings["gesture_hold_sec"])
        self.controller.tracking_grace_sec = float(self.settings["tracking_grace_sec"])
        self.controller.music_cooldown = float(self.settings["music_cooldown"])
        self.controller.music_smooth_alpha = float(self.settings["music_smooth"])
        self.controller.zoom_cooldown = float(self.settings["zoom_cooldown"])
        self.controller.scroll_sensitivity = float(self.settings["scroll_sens"])
        self.controller.zoom_threshold = float(self.settings["zoom_thresh"])
        self.controller.pad_size = float(self.settings["pad_size"])
        self.controller.mouse_sensitivity = float(self.settings["mouse_sensitivity"])

        if not self.controller.enable_mouse:
            self.controller.release_drag()

    def _register_global_hotkey(self):
        app = QApplication.instance()
        if app is None:
            return
        try:
            hwnd = int(self.winId())
            ok = win_input.register_global_hotkey(
                self.GLOBAL_HOTKEY_ID,
                win_input.MOD_CONTROL | win_input.MOD_ALT | win_input.MOD_NOREPEAT,
                win_input.VK_G,
                hwnd=hwnd,
            )
            self._hotkey_registered = ok
            if ok:
                self._hotkey_filter = GlobalHotkeyFilter(self.GLOBAL_HOTKEY_ID, self.toggle_pause)
                app.installNativeEventFilter(self._hotkey_filter)
        except Exception:
            self._hotkey_registered = False

    def _unregister_global_hotkey(self):
        app = QApplication.instance()
        if self._hotkey_filter and app is not None:
            app.removeNativeEventFilter(self._hotkey_filter)
            self._hotkey_filter = None
        if self._hotkey_registered:
            try:
                win_input.unregister_global_hotkey(self.GLOBAL_HOTKEY_ID, hwnd=int(self.winId()))
            except Exception:
                pass
            self._hotkey_registered = False

    def _setup_tray(self):
        self.tray_icon = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return

        self.tray_icon = QSystemTrayIcon(self._app_icon, self)
        self.tray_icon.setToolTip("GestureHUD — Остановлен")

        menu = QMenu()
        self.act_show = QAction("Открыть окно", self)
        self.act_show.triggered.connect(self.restore_from_hud)

        self.act_hud = QAction("Компактный HUD", self)
        self.act_hud.triggered.connect(self.enter_compact_hud)

        self.act_cam = QAction("Запустить камеру", self)
        self.act_cam.triggered.connect(self._tray_toggle_camera)

        self.act_pause = QAction("Пауза жестов (Ctrl+Alt+G)", self)
        self.act_pause.setCheckable(True)
        self.act_pause.triggered.connect(self.toggle_pause)

        self.act_guide = QAction("Шпаргалка по жестам", self)
        self.act_guide.triggered.connect(self.show_gesture_guide)

        self.act_autostart = QAction("Автозапуск с Windows", self)
        self.act_autostart.setCheckable(True)
        self.act_autostart.setChecked(win_input.is_autostart_enabled())
        self.act_autostart.triggered.connect(self._on_autostart_toggled)

        self.act_quit = QAction("Выход", self)
        self.act_quit.triggered.connect(self.quit_application)

        menu.addAction(self.act_show)
        menu.addAction(self.act_hud)
        menu.addSeparator()
        menu.addAction(self.act_cam)
        menu.addAction(self.act_pause)
        menu.addAction(self.act_guide)
        menu.addSeparator()
        menu.addAction(self.act_autostart)
        menu.addSeparator()
        menu.addAction(self.act_quit)

        self.tray_icon.setContextMenu(menu)
        self.tray_icon.activated.connect(self._on_tray_activated)
        self.tray_icon.show()

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            if self.isVisible():
                self.hide_to_tray()
            else:
                self.restore_from_hud()

    def _tray_toggle_camera(self):
        if self.controller.running:
            self.stop_camera()
        else:
            self.start_camera()

    def hide_to_tray(self):
        if self.tray_icon and self.tray_icon.isVisible():
            self.hud_widget.hide()
            self.hide()
        else:
            self.showMinimized()

    def show_gesture_guide(self):
        if self._guide_dialog is None:
            self._guide_dialog = GestureGuideDialog(self)
        self._guide_dialog.show()
        self._guide_dialog.raise_()
        self._guide_dialog.activateWindow()

    def _build_ui(self):
        root = QWidget(self)
        root.setObjectName("RootContainer")
        self.setCentralWidget(root)

        main_layout = QVBoxLayout(root)
        main_layout.setContentsMargins(20, 16, 20, 20)
        main_layout.setSpacing(12)

        # --- КАСТОМНАЯ ШАПКА ОКНА ---
        title_bar = QHBoxLayout()
        title_bar.setContentsMargins(16, 0, 4, 0)
        title_bar.setSpacing(6)

        badge = QLabel("● GESTURING")
        badge.setObjectName("BadgeLabel")

        title_lbl = QLabel("Goyda Digital Studio")
        title_lbl.setObjectName("TitleLabel")

        self.status_pill = QLabel("OFFLINE")
        self.status_pill.setObjectName("StatusPill")

        btn_guide = QPushButton("? Жесты")
        btn_guide.setObjectName("WinBtn")
        btn_guide.setToolTip("Открыть шпаргалку по всем жестам и зонам")
        btn_guide.setFixedSize(72, 28)
        btn_guide.clicked.connect(self.show_gesture_guide)

        btn_hud = QPushButton("HUD")
        btn_hud.setObjectName("WinBtn")
        btn_hud.setToolTip("Свернуть в компактный HUD-виджет поверх окон")
        btn_hud.setFixedSize(46, 28)
        btn_hud.clicked.connect(self.enter_compact_hud)

        btn_tray = QPushButton("▾")
        btn_tray.setObjectName("WinBtn")
        btn_tray.setToolTip("Свернуть в системный трей")
        btn_tray.setFixedSize(32, 28)
        btn_tray.clicked.connect(self.hide_to_tray)

        btn_min = QPushButton("—")
        btn_min.setObjectName("WinBtn")
        btn_min.setToolTip("Свернуть на панель задач")
        btn_min.setFixedSize(32, 28)
        btn_min.clicked.connect(self.showMinimized)

        btn_close = QPushButton("✕")
        btn_close.setObjectName("WinCloseBtn")
        btn_close.setToolTip("Закрыть программу")
        btn_close.setFixedSize(32, 28)
        btn_close.clicked.connect(self.quit_application)

        title_bar.addWidget(badge)
        title_bar.addSpacing(4)
        title_bar.addWidget(title_lbl)
        title_bar.addStretch()
        title_bar.addWidget(self.status_pill)
        title_bar.addSpacing(6)
        title_bar.addWidget(btn_guide)
        title_bar.addWidget(btn_hud)
        title_bar.addWidget(btn_tray)
        title_bar.addWidget(btn_min)
        title_bar.addWidget(btn_close)
        main_layout.addLayout(title_bar)

        # --- ОСНОВНАЯ СЕТКА ---
        content_layout = QHBoxLayout()
        content_layout.setSpacing(14)

        left_col = QVBoxLayout()
        left_col.setSpacing(10)

        self.video_widget = RoundedVideoWidget(radius=18)
        left_col.addWidget(self.video_widget, stretch=1)

        bottom_bar = QFrame()
        bottom_bar.setObjectName("GlassCard")
        bottom_layout = QHBoxLayout(bottom_bar)
        bottom_layout.setContentsMargins(14, 10, 14, 10)
        bottom_layout.setSpacing(8)

        self.btn_start = QPushButton("▶ Запустить")
        self.btn_start.setObjectName("PrimaryBtn")
        self.btn_start.setFixedHeight(38)
        self.btn_start.clicked.connect(self.start_camera)

        self.btn_pause = QPushButton("⏸ Пауза")
        self.btn_pause.setObjectName("PauseBtn")
        self.btn_pause.setToolTip("Пауза жестов без отключения камеры (Ctrl+Alt+G)")
        self.btn_pause.setFixedHeight(38)
        self.btn_pause.setEnabled(False)
        self.btn_pause.clicked.connect(self.toggle_pause)

        self.btn_stop = QPushButton("⏹ Остановить")
        self.btn_stop.setObjectName("DangerBtn")
        self.btn_stop.setFixedHeight(38)
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_camera)

        self.lbl_gesture_live = QLabel("Жест: ожидание")
        self.lbl_gesture_live.setObjectName("AccentValue")

        bottom_layout.addWidget(self.btn_start)
        bottom_layout.addWidget(self.btn_pause)
        bottom_layout.addWidget(self.btn_stop)
        bottom_layout.addSpacing(10)
        bottom_layout.addWidget(self.lbl_gesture_live, stretch=1)
        left_col.addWidget(bottom_bar)

        content_layout.addLayout(left_col, stretch=3)

        # --- ПРАВАЯ КОЛОНКА С ПРОКРУТКОЙ ДЛЯ ВСЕХ НАСТРОЕК ---
        scroll = QScrollArea()
        scroll.setObjectName("SettingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFixedWidth(342)

        right_widget = QWidget()
        right_widget.setObjectName("RightPanelContent")
        right_col = QVBoxLayout(right_widget)
        right_col.setContentsMargins(0, 0, 6, 0)
        right_col.setSpacing(10)

        # 1. Статус системы
        status_card = QFrame()
        status_card.setObjectName("GlassCard")
        status_layout = QVBoxLayout(status_card)
        status_layout.setContentsMargins(14, 10, 14, 10)
        status_layout.setSpacing(4)

        hdr_status = QLabel("СТАТУС СИСТЕМЫ")
        hdr_status.setObjectName("SectionHeader")
        status_layout.addWidget(hdr_status)

        self.lbl_mode = QLabel("Режим: OFFLINE")
        self.lbl_fps_hands = QLabel("Камера: 0 FPS | Рук в кадре: 0")
        self.lbl_sens = QLabel(f"Чувствительность: x{self.settings['mouse_sensitivity']:.1f}")
        self.lbl_vol = QLabel("Громкость: —")
        self.lbl_hotkey_hint = QLabel("Пауза: Ctrl+Alt+G")

        for lbl in (self.lbl_mode, self.lbl_fps_hands, self.lbl_sens, self.lbl_vol, self.lbl_hotkey_hint):
            lbl.setObjectName("MetaLabel")
            status_layout.addWidget(lbl)

        right_col.addWidget(status_card)

        # 2. Устройства и система
        dev_card = QFrame()
        dev_card.setObjectName("GlassCard")
        dev_layout = QVBoxLayout(dev_card)
        dev_layout.setContentsMargins(14, 10, 14, 10)
        dev_layout.setSpacing(6)

        dev_hdr_row = QHBoxLayout()
        hdr_dev = QLabel("УСТРОЙСТВА И СИСТЕМА")
        hdr_dev.setObjectName("SectionHeader")
        btn_refresh_dev = QPushButton("↻")
        btn_refresh_dev.setObjectName("SmallIconBtn")
        btn_refresh_dev.setToolTip("Обновить список камер и мониторов")
        btn_refresh_dev.setFixedSize(26, 22)
        btn_refresh_dev.clicked.connect(self._refresh_devices)
        dev_hdr_row.addWidget(hdr_dev)
        dev_hdr_row.addStretch()
        dev_hdr_row.addWidget(btn_refresh_dev)
        dev_layout.addLayout(dev_hdr_row)

        lbl_cam = QLabel("Камера:")
        lbl_cam.setObjectName("MetaLabel")
        self.combo_camera = QComboBox()
        self.combo_camera.currentIndexChanged.connect(self._on_camera_changed)

        lbl_mon = QLabel("Монитор для курсора:")
        lbl_mon.setObjectName("MetaLabel")
        self.combo_monitor = QComboBox()
        self.combo_monitor.currentIndexChanged.connect(self._on_monitor_changed)

        self.chk_autostart = QCheckBox("Автозапуск с Windows")
        self.chk_autostart.setChecked(win_input.is_autostart_enabled())
        self.chk_autostart.toggled.connect(self._on_autostart_toggled)

        dev_layout.addWidget(lbl_cam)
        dev_layout.addWidget(self.combo_camera)
        dev_layout.addWidget(lbl_mon)
        dev_layout.addWidget(self.combo_monitor)
        dev_layout.addWidget(self.chk_autostart)
        right_col.addWidget(dev_card)

        # 3. Модули
        mod_card = QFrame()
        mod_card.setObjectName("GlassCard")
        mod_layout = QVBoxLayout(mod_card)
        mod_layout.setContentsMargins(14, 10, 14, 10)
        mod_layout.setSpacing(6)

        hdr_mod = QLabel("МОДУЛИ")
        hdr_mod.setObjectName("SectionHeader")
        mod_layout.addWidget(hdr_mod)

        self.chk_mouse = QCheckBox("Управление курсором")
        self.chk_mouse.setChecked(bool(self.settings["enable_mouse"]))
        self.chk_mouse.toggled.connect(lambda c: self._on_toggle("enable_mouse", c))

        self.chk_music = QCheckBox("Музыка и громкость")
        self.chk_music.setChecked(bool(self.settings["enable_music"]))
        self.chk_music.toggled.connect(lambda c: self._on_toggle("enable_music", c))

        self.chk_docs = QCheckBox("Документы (скролл / зум)")
        self.chk_docs.setChecked(bool(self.settings["enable_docs"]))
        self.chk_docs.toggled.connect(lambda c: self._on_toggle("enable_docs", c))

        for chk in (self.chk_mouse, self.chk_music, self.chk_docs):
            mod_layout.addWidget(chk)

        right_col.addWidget(mod_card)

        # 4. Точность и анти-фантом
        filter_card = QFrame()
        filter_card.setObjectName("GlassCard")
        filter_layout = QVBoxLayout(filter_card)
        filter_layout.setContentsMargins(14, 10, 14, 10)
        filter_layout.setSpacing(6)

        hdr_filter = QLabel("ТОЧНОСТЬ И АНТИ-ФАНТОМ")
        hdr_filter.setObjectName("SectionHeader")
        filter_layout.addWidget(hdr_filter)

        self.lbl_score_val = QLabel(f"Анти-фантом фильтр: {int(round(self.settings['min_hand_score'] * 100))}%")
        self.lbl_score_val.setObjectName("MetaLabel")
        self.slider_score = QSlider(Qt.Orientation.Horizontal)
        self.slider_score.setRange(50, 95)
        self.slider_score.setValue(int(round(self.settings["min_hand_score"] * 100)))
        self.slider_score.valueChanged.connect(self._on_score_changed)

        self.lbl_hold_val = QLabel(f"Удержание команд: {self.settings['gesture_hold_sec']:.2f} с")
        self.lbl_hold_val.setObjectName("MetaLabel")
        self.slider_hold = QSlider(Qt.Orientation.Horizontal)
        self.slider_hold.setRange(5, 50)
        self.slider_hold.setValue(int(round(self.settings["gesture_hold_sec"] * 100)))
        self.slider_hold.valueChanged.connect(self._on_hold_changed)

        self.lbl_grace_val = QLabel(f"Запас при потере руки: {self.settings['tracking_grace_sec']:.2f} с")
        self.lbl_grace_val.setObjectName("MetaLabel")
        self.slider_grace = QSlider(Qt.Orientation.Horizontal)
        self.slider_grace.setRange(5, 50)
        self.slider_grace.setValue(int(round(self.settings["tracking_grace_sec"] * 100)))
        self.slider_grace.valueChanged.connect(self._on_grace_changed)

        filter_layout.addWidget(self.lbl_score_val)
        filter_layout.addWidget(self.slider_score)
        filter_layout.addWidget(self.lbl_hold_val)
        filter_layout.addWidget(self.slider_hold)
        filter_layout.addWidget(self.lbl_grace_val)
        filter_layout.addWidget(self.slider_grace)
        right_col.addWidget(filter_card)

        # 5. Общие зоны
        gen_card = QFrame()
        gen_card.setObjectName("GlassCard")
        gen_layout = QVBoxLayout(gen_card)
        gen_layout.setContentsMargins(14, 10, 14, 10)
        gen_layout.setSpacing(6)

        hdr_gen = QLabel("ОБЩИЕ ЗОНЫ")
        hdr_gen.setObjectName("SectionHeader")
        gen_layout.addWidget(hdr_gen)

        self.lbl_xzone_val = QLabel(f"Разделение зон X: {self.settings['X_ZONE']:.2f}")
        self.lbl_xzone_val.setObjectName("MetaLabel")
        self.slider_xzone = QSlider(Qt.Orientation.Horizontal)
        self.slider_xzone.setRange(20, 80)
        self.slider_xzone.setValue(int(round(self.settings["X_ZONE"] * 100)))
        self.slider_xzone.valueChanged.connect(self._on_xzone_changed)

        self.lbl_yzone_val = QLabel(f"Активация по высоте Y: {self.settings['Y_ZONE']:.2f}")
        self.lbl_yzone_val.setObjectName("MetaLabel")
        self.slider_yzone = QSlider(Qt.Orientation.Horizontal)
        self.slider_yzone.setRange(20, 90)
        self.slider_yzone.setValue(int(round(self.settings["Y_ZONE"] * 100)))
        self.slider_yzone.valueChanged.connect(self._on_yzone_changed)

        gen_layout.addWidget(self.lbl_xzone_val)
        gen_layout.addWidget(self.slider_xzone)
        gen_layout.addWidget(self.lbl_yzone_val)
        gen_layout.addWidget(self.slider_yzone)
        right_col.addWidget(gen_card)

        # 6. Курсор
        mouse_card = QFrame()
        mouse_card.setObjectName("GlassCard")
        mouse_layout = QVBoxLayout(mouse_card)
        mouse_layout.setContentsMargins(14, 10, 14, 10)
        mouse_layout.setSpacing(6)

        hdr_mouse = QLabel("КУРСОР")
        hdr_mouse.setObjectName("SectionHeader")
        mouse_layout.addWidget(hdr_mouse)

        self.lbl_pad_val = QLabel(f"Рабочая область: {int(round(self.settings['pad_size'] * 100))}%")
        self.lbl_pad_val.setObjectName("MetaLabel")
        self.slider_pad = QSlider(Qt.Orientation.Horizontal)
        self.slider_pad.setRange(30, 95)
        self.slider_pad.setValue(int(round(self.settings["pad_size"] * 100)))
        self.slider_pad.valueChanged.connect(self._on_pad_changed)

        self.lbl_sens_val = QLabel(f"Чувствительность: x{self.settings['mouse_sensitivity']:.1f}")
        self.lbl_sens_val.setObjectName("MetaLabel")
        self.slider_sens = QSlider(Qt.Orientation.Horizontal)
        self.slider_sens.setRange(5, 30)
        self.slider_sens.setValue(int(round(self.settings["mouse_sensitivity"] * 10)))
        self.slider_sens.valueChanged.connect(self._on_sens_changed)

        mouse_layout.addWidget(self.lbl_pad_val)
        mouse_layout.addWidget(self.slider_pad)
        mouse_layout.addWidget(self.lbl_sens_val)
        mouse_layout.addWidget(self.slider_sens)
        right_col.addWidget(mouse_card)

        # 7. Музыка
        music_card = QFrame()
        music_card.setObjectName("GlassCard")
        music_layout = QVBoxLayout(music_card)
        music_layout.setContentsMargins(14, 10, 14, 10)
        music_layout.setSpacing(6)

        hdr_music = QLabel("МУЗЫКА")
        hdr_music.setObjectName("SectionHeader")
        music_layout.addWidget(hdr_music)

        self.lbl_mcd_val = QLabel(f"Задержка команд: {self.settings['music_cooldown']:.1f} с")
        self.lbl_mcd_val.setObjectName("MetaLabel")
        self.slider_mcd = QSlider(Qt.Orientation.Horizontal)
        self.slider_mcd.setRange(5, 50)
        self.slider_mcd.setValue(int(round(self.settings["music_cooldown"] * 10)))
        self.slider_mcd.valueChanged.connect(self._on_mcd_changed)

        self.lbl_msmooth_val = QLabel(f"Плавность громкости: {self.settings['music_smooth']:.2f}")
        self.lbl_msmooth_val.setObjectName("MetaLabel")
        self.slider_msmooth = QSlider(Qt.Orientation.Horizontal)
        self.slider_msmooth.setRange(10, 100)
        self.slider_msmooth.setValue(int(round(self.settings["music_smooth"] * 100)))
        self.slider_msmooth.valueChanged.connect(self._on_msmooth_changed)

        music_layout.addWidget(self.lbl_mcd_val)
        music_layout.addWidget(self.slider_mcd)
        music_layout.addWidget(self.lbl_msmooth_val)
        music_layout.addWidget(self.slider_msmooth)
        right_col.addWidget(music_card)

        # 8. Документы
        docs_card = QFrame()
        docs_card.setObjectName("GlassCard")
        docs_layout = QVBoxLayout(docs_card)
        docs_layout.setContentsMargins(14, 10, 14, 10)
        docs_layout.setSpacing(6)

        hdr_docs = QLabel("ДОКУМЕНТЫ")
        hdr_docs.setObjectName("SectionHeader")
        docs_layout.addWidget(hdr_docs)

        self.lbl_zcd_val = QLabel(f"Задержка зума: {self.settings['zoom_cooldown']:.2f} с")
        self.lbl_zcd_val.setObjectName("MetaLabel")
        self.slider_zcd = QSlider(Qt.Orientation.Horizontal)
        self.slider_zcd.setRange(10, 150)
        self.slider_zcd.setValue(int(round(self.settings["zoom_cooldown"] * 100)))
        self.slider_zcd.valueChanged.connect(self._on_zcd_changed)

        self.lbl_scroll_val = QLabel(f"Чувствительность скролла: {self.settings['scroll_sens']:.4f}")
        self.lbl_scroll_val.setObjectName("MetaLabel")
        self.slider_scroll = QSlider(Qt.Orientation.Horizontal)
        self.slider_scroll.setRange(2, 20)
        self.slider_scroll.setValue(int(round(self.settings["scroll_sens"] * 10000)))
        self.slider_scroll.valueChanged.connect(self._on_scroll_changed)

        self.lbl_zth_val = QLabel(f"Порог зума: {self.settings['zoom_thresh']:.2f}")
        self.lbl_zth_val.setObjectName("MetaLabel")
        self.slider_zth = QSlider(Qt.Orientation.Horizontal)
        self.slider_zth.setRange(2, 15)
        self.slider_zth.setValue(int(round(self.settings["zoom_thresh"] * 100)))
        self.slider_zth.valueChanged.connect(self._on_zth_changed)

        docs_layout.addWidget(self.lbl_zcd_val)
        docs_layout.addWidget(self.slider_zcd)
        docs_layout.addWidget(self.lbl_scroll_val)
        docs_layout.addWidget(self.slider_scroll)
        docs_layout.addWidget(self.lbl_zth_val)
        docs_layout.addWidget(self.slider_zth)
        right_col.addWidget(docs_card)

        self.btn_reset = QPushButton("Сбросить настройки")
        self.btn_reset.setObjectName("SecondaryBtn")
        self.btn_reset.setFixedHeight(34)
        self.btn_reset.clicked.connect(self.reset_settings)
        right_col.addWidget(self.btn_reset)

        scroll.setWidget(right_widget)
        content_layout.addWidget(scroll)

        main_layout.addLayout(content_layout, stretch=1)

    def _refresh_devices(self):
        self._syncing_devices = True
        try:
            # Камеры
            self.combo_camera.clear()
            cams = win_input.list_cameras(max_probe=4)
            saved_cam = int(self.settings.get("camera_index", 0))
            found_cam = False
            for idx, name in cams:
                self.combo_camera.addItem(name, idx)
                if idx == saved_cam:
                    self.combo_camera.setCurrentIndex(self.combo_camera.count() - 1)
                    found_cam = True
            if not found_cam and self.combo_camera.count() > 0:
                self.combo_camera.setCurrentIndex(0)
                self.settings["camera_index"] = int(self.combo_camera.currentData())

            # Мониторы
            self.combo_monitor.clear()
            vx, vy, vw, vh = win_input.get_virtual_screen_rect()
            self.combo_monitor.addItem(f"Все мониторы — {vw}×{vh}", -1)
            monitors = win_input.get_monitors()
            saved_mon = int(self.settings.get("monitor_index", -1))
            selected_idx = 0
            for m in monitors:
                self.combo_monitor.addItem(m["name"], m["index"])
                if m["index"] == saved_mon:
                    selected_idx = self.combo_monitor.count() - 1
            self.combo_monitor.setCurrentIndex(selected_idx)
            self.settings["monitor_index"] = int(self.combo_monitor.currentData())
            self._apply_settings()
        finally:
            self._syncing_devices = False

    def _apply_styles(self):
        self.setStyleSheet("""
            QWidget#RootContainer {
                background-color: transparent;
                color: #F1F5F9;
                font-family: "Segoe UI", "Roboto", sans-serif;
            }
            QScrollArea#SettingsScroll, QWidget#RightPanelContent {
                background-color: transparent;
                border: none;
            }
            QFrame#GlassCard {
                background-color: rgba(59, 0, 0, 195);
                border: 1px solid rgba(255, 23, 50, 55);
                border-radius: 16px;
            }
            QLabel#BadgeLabel {
                color: #00fdff;
                font-size: 11px;
                font-weight: 700;
                letter-spacing: 1px;
            }
            QLabel#TitleLabel {
                color: #00fdff;
                font-size: 16px;
                font-weight: 600;
            }
            QLabel#StatusPill {
                background-color: rgba(59, 0, 0, 195);
                border: 1px solid rgba(255, 23, 50, 55);
                color: #7DD3FC;
                border-radius: 12px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: 700;
            }
            QLabel#SectionHeader {
                color: #00fdff;
                font-size: 11px;
                font-weight: 700;
                letter-spacing: 0.8px;
            }
            QLabel#MetaLabel {
                color: #E2E8F0;
                font-size: 12px;
            }
            QLabel#AccentValue {
                color: #00fdff;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton#PrimaryBtn {
                background-color: #00fdff;
                color: #240202;
                border: none;
                border-radius: 10px;
                padding: 0 16px;
                font-weight: 700;
            }
            QPushButton#PrimaryBtn:hover {
                background-color: #00b8ba;
            }
            QPushButton#PrimaryBtn:disabled {
                background-color: rgba(100, 116, 139, 90);
                color: rgba(226, 232, 240, 120);
            }
            QPushButton#PauseBtn {
                background-color: rgba(59, 0, 0, 220);
                color: #facc15;
                border: 1px solid rgba(250, 204, 21, 130);
                border-radius: 10px;
                padding: 0 14px;
                font-weight: 700;
            }
            QPushButton#PauseBtn:hover {
                background-color: rgba(120, 82, 0, 210);
            }
            QPushButton#PauseBtn:disabled {
                background-color: rgba(100, 116, 139, 75);
                color: rgba(226, 232, 240, 110);
                border-color: rgba(100, 116, 139, 90);
            }
            QPushButton#DangerBtn {
                background-color: #ff1732;
                color: #ffffff;
                border: none;
                border-radius: 10px;
                padding: 0 16px;
                font-weight: 700;
            }
            QPushButton#DangerBtn:hover {
                background-color: #d9142b;
            }
            QPushButton#DangerBtn:disabled {
                background-color: rgba(100, 116, 139, 90);
                color: rgba(226, 232, 240, 120);
            }
            QPushButton#SecondaryBtn {
                background-color: rgba(59, 0, 0, 210);
                color: #00fdff;
                border: 1px solid rgba(255, 23, 50, 75);
                border-radius: 10px;
                font-weight: 600;
            }
            QPushButton#SecondaryBtn:hover {
                background-color: rgba(90, 0, 0, 235);
            }
            QPushButton#SmallIconBtn {
                background-color: rgba(36, 2, 2, 210);
                color: #00fdff;
                border: 1px solid rgba(0, 253, 255, 95);
                border-radius: 6px;
                font-size: 12px;
                font-weight: 700;
            }
            QPushButton#SmallIconBtn:hover {
                background-color: rgba(0, 253, 255, 45);
            }
            QPushButton#WinBtn, QPushButton#WinCloseBtn {
                background-color: rgba(59, 0, 0, 195);
                color: #E2E8F0;
                border: 1px solid rgba(255, 23, 50, 55);
                border-radius: 8px;
                font-weight: 700;
            }
            QPushButton#WinBtn:hover {
                background-color: rgba(0, 253, 255, 50);
                color: #00fdff;
            }
            QPushButton#WinCloseBtn:hover {
                background-color: #DC2626;
                color: white;
            }
            QCheckBox {
                color: #00fdff;
                font-size: 12px;
                spacing: 8px;
            }
            QComboBox {
                background-color: rgba(36, 2, 2, 230);
                color: #F1F5F9;
                border: 1px solid rgba(255, 23, 50, 95);
                border-radius: 8px;
                padding: 4px 10px;
                font-size: 12px;
            }
            QComboBox:hover {
                border-color: #00fdff;
            }
            QComboBox::drop-down {
                border: none;
                width: 22px;
            }
            QComboBox QAbstractItemView {
                background-color: #240202;
                color: #F1F5F9;
                border: 1px solid #00fdff;
                selection-background-color: #00fdff;
                selection-color: #240202;
            }
            QSlider::groove:horizontal {
                height: 6px;
                background: rgba(0, 253, 255, 160);
                border-radius: 3px;
            }
            QSlider::handle:horizontal {
                background: #00fdff;
                width: 14px;
                height: 14px;
                margin: -4px 0;
                border-radius: 7px;
            }
            QScrollBar:vertical {
                background: rgba(36, 2, 2, 160);
                width: 8px;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical {
                background: rgba(0, 253, 255, 130);
                border-radius: 4px;
                min-height: 28px;
            }
            QScrollBar::handle:vertical:hover {
                background: #00fdff;
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
        """)

    def _clamp_hud_position(self, x: int, y: int) -> tuple[int, int]:
        screens = QApplication.screens()
        if not screens:
            return x, y
        union_rect = QRect()
        for scr in screens:
            union_rect = union_rect.united(scr.availableGeometry())
        hw = self.hud_widget.width()
        hh = self.hud_widget.height()
        cx = max(union_rect.left(), min(union_rect.right() - hw, x))
        cy = max(union_rect.top(), min(union_rect.bottom() - hh, y))
        return cx, cy

    def enter_compact_hud(self):
        saved_x = self.settings.get("hud_x")
        saved_y = self.settings.get("hud_y")
        if saved_x is not None and saved_y is not None:
            cx, cy = self._clamp_hud_position(int(saved_x), int(saved_y))
            self.hud_widget.move(cx, cy)
        else:
            screen = QApplication.primaryScreen()
            if screen:
                avail = screen.availableGeometry()
                self.hud_widget.move(
                    avail.right() - self.hud_widget.width() - 24,
                    avail.top() + 24,
                )
        self.hud_widget.show()
        self.hide()

    def restore_from_hud(self):
        self.hud_widget.hide()
        self.show()
        self.showNormal()
        self.raise_()
        self.activateWindow()

    # --- ПЕРЕТАСКИВАНИЕ БЕЗРАМОЧНОГО ОКНА ---
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < 56:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if (event.buttons() & Qt.MouseButton.LeftButton) and not self._drag_pos.isNull():
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_pos = QPoint()
        super().mouseReleaseEvent(event)

    # --- ОБРАБОТЧИКИ НАСТРОЕК ---
    def _on_toggle(self, key, checked):
        self.settings[key] = bool(checked)
        self._apply_settings()
        self.schedule_save_settings()

    def _on_camera_changed(self, _index):
        if self._syncing_devices:
            return
        data = self.combo_camera.currentData()
        if data is None:
            return
        new_cam = int(data)
        if new_cam != int(self.settings["camera_index"]):
            self.settings["camera_index"] = new_cam
            self._apply_settings()
            self.schedule_save_settings()
            if self.controller.running:
                self.controller.restart()

    def _on_monitor_changed(self, _index):
        if self._syncing_devices:
            return
        data = self.combo_monitor.currentData()
        if data is None:
            return
        self.settings["monitor_index"] = int(data)
        self._apply_settings()
        self.schedule_save_settings()

    def _on_autostart_toggled(self, checked):
        enabled = bool(checked)
        ok = win_input.set_autostart(enabled)
        actual = enabled if ok else win_input.is_autostart_enabled()
        self.chk_autostart.blockSignals(True)
        self.chk_autostart.setChecked(actual)
        self.chk_autostart.blockSignals(False)
        if self.tray_icon and hasattr(self, "act_autostart"):
            self.act_autostart.blockSignals(True)
            self.act_autostart.setChecked(actual)
            self.act_autostart.blockSignals(False)

    def _on_score_changed(self, value):
        val = round(value / 100.0, 2)
        self.settings["min_hand_score"] = val
        self.lbl_score_val.setText(f"Анти-фантом фильтр: {value}%")
        self._apply_settings()
        self.schedule_save_settings()

    def _on_hold_changed(self, value):
        val = round(value / 100.0, 2)
        self.settings["gesture_hold_sec"] = val
        self.lbl_hold_val.setText(f"Удержание команд: {val:.2f} с")
        self._apply_settings()
        self.schedule_save_settings()

    def _on_grace_changed(self, value):
        val = round(value / 100.0, 2)
        self.settings["tracking_grace_sec"] = val
        self.lbl_grace_val.setText(f"Запас при потере руки: {val:.2f} с")
        self._apply_settings()
        self.schedule_save_settings()

    def _on_xzone_changed(self, value):
        val = round(value / 100.0, 2)
        self.settings["X_ZONE"] = val
        self.lbl_xzone_val.setText(f"Разделение зон X: {val:.2f}")
        self._apply_settings()
        self.schedule_save_settings()

    def _on_yzone_changed(self, value):
        val = round(value / 100.0, 2)
        self.settings["Y_ZONE"] = val
        self.lbl_yzone_val.setText(f"Активация по высоте Y: {val:.2f}")
        self._apply_settings()
        self.schedule_save_settings()

    def _on_pad_changed(self, value):
        val = round(value / 100.0, 2)
        self.settings["pad_size"] = val
        self.lbl_pad_val.setText(f"Рабочая область: {value}%")
        self._apply_settings()
        self.schedule_save_settings()

    def _on_sens_changed(self, value):
        val = round(value / 10.0, 1)
        self.settings["mouse_sensitivity"] = val
        self.lbl_sens_val.setText(f"Чувствительность: x{val:.1f}")
        self._apply_settings()
        self.schedule_save_settings()

    def _on_mcd_changed(self, value):
        val = round(value / 10.0, 1)
        self.settings["music_cooldown"] = val
        self.lbl_mcd_val.setText(f"Задержка команд: {val:.1f} с")
        self._apply_settings()
        self.schedule_save_settings()

    def _on_msmooth_changed(self, value):
        val = round(value / 100.0, 2)
        self.settings["music_smooth"] = val
        self.lbl_msmooth_val.setText(f"Плавность громкости: {val:.2f}")
        self._apply_settings()
        self.schedule_save_settings()

    def _on_zcd_changed(self, value):
        val = round(value / 100.0, 2)
        self.settings["zoom_cooldown"] = val
        self.lbl_zcd_val.setText(f"Задержка зума: {val:.2f} с")
        self._apply_settings()
        self.schedule_save_settings()

    def _on_scroll_changed(self, value):
        val = round(value / 10000.0, 4)
        self.settings["scroll_sens"] = val
        self.lbl_scroll_val.setText(f"Чувствительность скролла: {val:.4f}")
        self._apply_settings()
        self.schedule_save_settings()

    def _on_zth_changed(self, value):
        val = round(value / 100.0, 2)
        self.settings["zoom_thresh"] = val
        self.lbl_zth_val.setText(f"Порог зума: {val:.2f}")
        self._apply_settings()
        self.schedule_save_settings()

    def reset_settings(self):
        hud_x, hud_y = self.settings.get("hud_x"), self.settings.get("hud_y")
        cam_idx = self.settings.get("camera_index", 0)
        mon_idx = self.settings.get("monitor_index", -1)

        self.settings = self.default_settings.copy()
        self.settings["hud_x"] = hud_x
        self.settings["hud_y"] = hud_y
        self.settings["camera_index"] = cam_idx
        self.settings["monitor_index"] = mon_idx
        self._apply_settings()

        self.chk_mouse.setChecked(self.settings["enable_mouse"])
        self.chk_music.setChecked(self.settings["enable_music"])
        self.chk_docs.setChecked(self.settings["enable_docs"])

        self.slider_score.setValue(int(round(self.settings["min_hand_score"] * 100)))
        self.slider_hold.setValue(int(round(self.settings["gesture_hold_sec"] * 100)))
        self.slider_grace.setValue(int(round(self.settings["tracking_grace_sec"] * 100)))
        self.slider_xzone.setValue(int(round(self.settings["X_ZONE"] * 100)))
        self.slider_yzone.setValue(int(round(self.settings["Y_ZONE"] * 100)))
        self.slider_pad.setValue(int(round(self.settings["pad_size"] * 100)))
        self.slider_sens.setValue(int(round(self.settings["mouse_sensitivity"] * 10)))
        self.slider_mcd.setValue(int(round(self.settings["music_cooldown"] * 10)))
        self.slider_msmooth.setValue(int(round(self.settings["music_smooth"] * 100)))
        self.slider_zcd.setValue(int(round(self.settings["zoom_cooldown"] * 100)))
        self.slider_scroll.setValue(int(round(self.settings["scroll_sens"] * 10000)))
        self.slider_zth.setValue(int(round(self.settings["zoom_thresh"] * 100)))
        self._save_settings()

    # --- УПРАВЛЕНИЕ КАМЕРОЙ И ПАУЗОЙ ---
    def start_camera(self):
        self.video_widget.set_placeholder("Подключение к камере...", is_error=False)
        self.controller.set_paused(False)
        self.controller.start()
        self._sync_control_buttons(running=True, paused=False)

    def stop_camera(self):
        self.controller.stop()
        self.controller.set_paused(False)
        self.video_widget.set_placeholder(
            "КАМЕРА ОСТАНОВЛЕНА\nНажмите «Запустить» для активации жестов",
            is_error=False,
        )
        self.video_widget.set_frame_bgr(None)
        if hasattr(self, "hud_widget"):
            self.hud_widget.mini_cam.set_frame_bgr(None)
        self._sync_control_buttons(running=False, paused=False)

    def toggle_pause(self):
        if not self.controller.running:
            return
        paused = self.controller.toggle_pause()
        self._sync_control_buttons(running=self.controller.running, paused=paused)

    def _sync_control_buttons(self, running: bool, paused: bool):
        self.btn_start.setEnabled(not running)
        self.btn_stop.setEnabled(running)
        self.btn_pause.setEnabled(running)
        self.btn_pause.setText("▶ Продолжить" if paused else "⏸ Пауза")

        if self.tray_icon:
            self.act_cam.setText("Остановить камеру" if running else "Запустить камеру")
            self.act_pause.setEnabled(running)
            self.act_pause.blockSignals(True)
            self.act_pause.setChecked(paused)
            self.act_pause.blockSignals(False)

    def _tick(self):
        info = self.controller.get_telemetry()
        running = info["running"]
        paused = info["paused"]
        mode = info["mode"]
        gesture_text = info["gesture_state"]
        sens_val = info["sensitivity"]
        vol_pct = info["volume_pct"]
        vol_available = info["volume_available"]
        last_error = info["last_error"]
        hands_cnt = info["hands_detected"]
        fps = info["fps"]

        # Автосинхронизация кнопок, если камера завершилась с ошибкой в фоновом потоке
        self._sync_control_buttons(running=running, paused=paused)

        frame = self.controller.get_latest_frame() if running else None
        if self.isVisible():
            if running and frame is not None:
                self.video_widget.set_frame_bgr(frame)
            elif not running:
                if last_error:
                    self.video_widget.set_placeholder(f"ОШИБКА КАМЕРЫ\n{last_error}", is_error=True)
                else:
                    self.video_widget.set_placeholder(
                        "КАМЕРА ОСТАНОВЛЕНА\nНажмите «Запустить» для активации жестов",
                        is_error=False,
                    )
                self.video_widget.set_frame_bgr(None)

        vol_label_text = f"Громкость: {vol_pct}%" if vol_available else "Громкость: недоступна"
        hk_status = "активен" if self._hotkey_registered else "недоступен"

        self.status_pill.setText(mode)
        if mode == "PAUSED":
            self.status_pill.setStyleSheet(
                "background-color: rgba(120, 82, 0, 220); border: 1px solid #facc15;"
                "color: #fef08a; border-radius: 12px; padding: 4px 10px; font-size: 11px; font-weight: 700;"
            )
        elif mode == "ERROR":
            self.status_pill.setStyleSheet(
                "background-color: rgba(140, 12, 24, 230); border: 1px solid #ff1732;"
                "color: #fecaca; border-radius: 12px; padding: 4px 10px; font-size: 11px; font-weight: 700;"
            )
        else:
            self.status_pill.setStyleSheet("")

        self.lbl_mode.setText(f"Режим: {mode}")
        self.lbl_fps_hands.setText(f"Камера: {fps:.0f} FPS | Рук в кадре: {hands_cnt}")
        self.lbl_gesture_live.setText(f"Жест: {gesture_text}")
        self.lbl_sens.setText(f"Чувствительность: x{sens_val:.1f}")
        self.lbl_vol.setText(vol_label_text)
        self.lbl_hotkey_hint.setText(f"Пауза Ctrl+Alt+G: {hk_status}")

        if self.tray_icon:
            self.tray_icon.setToolTip(f"GestureHUD — {mode} ({gesture_text})")

        if self.hud_widget.isVisible():
            self.hud_widget.update_state(
                running=running,
                paused=paused,
                mode=mode,
                gesture_text=gesture_text,
                sens_val=sens_val,
                vol_pct=vol_pct,
                vol_available=vol_available,
                frame=frame,
            )

    def quit_application(self):
        self._quitting = True
        self.close()

    def closeEvent(self, event):
        self.timer.stop()
        if self._save_timer.isActive():
            self._save_timer.stop()
        self._save_settings()
        self._unregister_global_hotkey()
        if self._guide_dialog:
            self._guide_dialog.close()
        if hasattr(self, "hud_widget"):
            self.hud_widget.hide()
            self.hud_widget.deleteLater()
        if self.tray_icon:
            self.tray_icon.hide()
            self.tray_icon.deleteLater()
        self.controller.stop()
        event.accept()
        app = QApplication.instance()
        if app is not None:
            app.quit()


if __name__ == "__main__":
    start_min = "--minimized" in sys.argv
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(load_app_icon())
    win = GestureHudWindow(start_minimized=start_min)
    if not start_min:
        win.show()
    sys.exit(app.exec())
