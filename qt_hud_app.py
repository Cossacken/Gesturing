import json
import os
import sys
import cv2
from PyQt6.QtCore import Qt, QTimer, QPoint, QPointF, QRectF
from PyQt6.QtGui import QImage, QPixmap, QPainter, QColor, QPen, QPainterPath, QPolygonF
from PyQt6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QCheckBox,
    QSlider,
    QFrame,
    QScrollArea,
    QProgressBar,
)

from gesture_core import GestureController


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
        qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888)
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
        self.setFixedSize(460, 140)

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

        # Слева — мини-окно камеры
        self.mini_cam = MiniCameraPreview(cut=10.0)
        root_layout.addWidget(self.mini_cam)

        # Справа — телеметрия, шкалы и кнопки
        right = QVBoxLayout()
        right.setSpacing(5)

        top = QHBoxLayout()
        top.setSpacing(6)

        self.lbl_dot = QLabel("● HUD")
        self.lbl_dot.setObjectName("HudBadge")

        self.lbl_mode = QLabel("OFFLINE")
        self.lbl_mode.setObjectName("HudMode")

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
        self.btn_quit.clicked.connect(self.main_window.close)

        top.addWidget(self.lbl_dot)
        top.addWidget(self.lbl_mode)
        top.addStretch()
        top.addWidget(self.btn_cam_toggle)
        top.addWidget(self.btn_expand)
        top.addWidget(self.btn_quit)
        right.addLayout(top)

        self.lbl_gesture = QLabel("Жест: ожидание")
        self.lbl_gesture.setObjectName("HudGesture")
        right.addWidget(self.lbl_gesture)

        # Полоска чувствительности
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

        # Полоска громкости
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

    def update_state(self, running, mode, gesture_text, sens_val, vol_pct, vol_available, frame=None):
        self.btn_cam_toggle.setText("⏹" if running else "▶")
        self.lbl_mode.setText(mode if running else "OFFLINE")
        self.lbl_gesture.setText(f"Жест: {gesture_text}" if running else "Жест: камера выключена")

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
        self._drag_pos = QPoint()
        super().mouseReleaseEvent(event)


class RoundedVideoWidget(QLabel):
    """Виджет вывода камеры со скруглёнными краями и аккуратной рамкой."""

    def __init__(self, radius=18, parent=None):
        super().__init__(parent)
        self.radius = radius
        self._pixmap = None
        self.setMinimumSize(640, 420)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def set_frame_bgr(self, frame):
        if frame is None:
            self._pixmap = None
            self.update()
            return

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        qimg = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888)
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
            painter.setPen(QColor(148, 163, 184))
            painter.drawText(
                rect,
                Qt.AlignmentFlag.AlignCenter,
                "КАМЕРА ОСТАНОВЛЕНА\nНажмите «Запустить» для активации жестов",
            )

        painter.setClipping(False)
        pen = QPen(QColor(56, 189, 248, 95), 1.5)
        painter.setPen(pen)
        painter.drawPath(path)


class GestureHudWindow(QMainWindow):
    def __init__(self):
        super().__init__()

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Window
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(1160, 720)

        self.chamfer_cut = 28.0
        self._drag_pos = QPoint()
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
            "X_ZONE": 0.5,
            "Y_ZONE": 0.5,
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

        self._build_ui()
        self._apply_styles()

        self.hud_widget = CompactHudWidget(self)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(30)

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

    def _save_settings(self):
        try:
            with open(self.settings_file, "w", encoding="utf-8") as f:
                json.dump(self.settings, f, indent=4, ensure_ascii=False)
        except Exception as e:
            print(f"Ошибка сохранения настроек: {e}")

    def _apply_settings(self):
        self.controller.enable_mouse = bool(self.settings["enable_mouse"])
        self.controller.enable_music = bool(self.settings["enable_music"])
        self.controller.enable_docs = bool(self.settings["enable_docs"])
        self.controller.X_ZONE = float(self.settings["X_ZONE"])
        self.controller.Y_ZONE = float(self.settings["Y_ZONE"])
        self.controller.music_cooldown = float(self.settings["music_cooldown"])
        self.controller.music_smooth_alpha = float(self.settings["music_smooth"])
        self.controller.zoom_cooldown = float(self.settings["zoom_cooldown"])
        self.controller.scroll_sensitivity = float(self.settings["scroll_sens"])
        self.controller.zoom_threshold = float(self.settings["zoom_thresh"])
        self.controller.pad_size = float(self.settings["pad_size"])
        self.controller.mouse_sensitivity = float(self.settings["mouse_sensitivity"])

        if not self.controller.enable_mouse:
            self.controller.release_drag()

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

        badge = QLabel("● GESTURING")
        badge.setObjectName("BadgeLabel")

        title_lbl = QLabel("Goyda Digital Studio")
        title_lbl.setObjectName("TitleLabel")

        self.status_pill = QLabel("STANDBY")
        self.status_pill.setObjectName("StatusPill")

        btn_hud = QPushButton("HUD")
        btn_hud.setObjectName("WinBtn")
        btn_hud.setToolTip("Свернуть в компактный HUD-виджет поверх окон")
        btn_hud.setFixedSize(46, 28)
        btn_hud.clicked.connect(self.enter_compact_hud)

        btn_min = QPushButton("—")
        btn_min.setObjectName("WinBtn")
        btn_min.setFixedSize(32, 28)
        btn_min.clicked.connect(self.showMinimized)

        btn_close = QPushButton("✕")
        btn_close.setObjectName("WinCloseBtn")
        btn_close.setFixedSize(32, 28)
        btn_close.clicked.connect(self.close)

        title_bar.addWidget(badge)
        title_bar.addWidget(title_lbl)
        title_bar.addStretch()
        title_bar.addWidget(self.status_pill)
        title_bar.addSpacing(8)
        title_bar.addWidget(btn_hud)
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

        self.btn_start = QPushButton("▶ Запустить")
        self.btn_start.setObjectName("PrimaryBtn")
        self.btn_start.setFixedHeight(38)
        self.btn_start.clicked.connect(self.start_camera)

        self.btn_stop = QPushButton("Остановить")
        self.btn_stop.setObjectName("DangerBtn")
        self.btn_stop.setFixedHeight(38)
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_camera)

        self.lbl_gesture_live = QLabel("Жест: ожидание")
        self.lbl_gesture_live.setObjectName("AccentValue")

        bottom_layout.addWidget(self.btn_start)
        bottom_layout.addWidget(self.btn_stop)
        bottom_layout.addSpacing(12)
        bottom_layout.addWidget(self.lbl_gesture_live, stretch=1)
        left_col.addWidget(bottom_bar)

        content_layout.addLayout(left_col, stretch=3)

        # --- ПРАВАЯ КОЛОНКА С ПРОКРУТКОЙ ДЛЯ ВСЕХ НАСТРОЕК ---
        scroll = QScrollArea()
        scroll.setObjectName("SettingsScroll")
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFixedWidth(330)

        right_widget = QWidget()
        right_widget.setObjectName("RightPanelContent")
        right_col = QVBoxLayout(right_widget)
        right_col.setContentsMargins(0, 0, 4, 0)
        right_col.setSpacing(10)

        status_card = QFrame()
        status_card.setObjectName("GlassCard")
        status_layout = QVBoxLayout(status_card)
        status_layout.setContentsMargins(14, 10, 14, 10)
        status_layout.setSpacing(4)

        hdr_status = QLabel("СТАТУС СИСТЕМЫ")
        hdr_status.setObjectName("SectionHeader")
        status_layout.addWidget(hdr_status)

        self.lbl_mode = QLabel("Режим: IDLE")
        self.lbl_sens = QLabel(f"Чувствительность: x{self.settings['mouse_sensitivity']:.1f}")
        self.lbl_vol = QLabel("Громкость: —")

        for lbl in (self.lbl_mode, self.lbl_sens, self.lbl_vol):
            lbl.setObjectName("MetaLabel")
            status_layout.addWidget(lbl)

        right_col.addWidget(status_card)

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
        self.chk_mouse.stateChanged.connect(lambda s: self._on_toggle("enable_mouse", bool(s)))

        self.chk_music = QCheckBox("Музыка и громкость")
        self.chk_music.setChecked(bool(self.settings["enable_music"]))
        self.chk_music.stateChanged.connect(lambda s: self._on_toggle("enable_music", bool(s)))

        self.chk_docs = QCheckBox("Документы (скролл / зум)")
        self.chk_docs.setChecked(bool(self.settings["enable_docs"]))
        self.chk_docs.stateChanged.connect(lambda s: self._on_toggle("enable_docs", bool(s)))

        for chk in (self.chk_mouse, self.chk_music, self.chk_docs):
            mod_layout.addWidget(chk)

        right_col.addWidget(mod_card)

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

        mouse_card = QFrame()
        mouse_card.setObjectName("GlassCard")
        mouse_layout = QVBoxLayout(mouse_card)
        mouse_layout.setContentsMargins(14, 10, 14, 10)
        mouse_layout.setSpacing(6)

        hdr_mouse = QLabel("КУРСОР")
        hdr_mouse.setObjectName("SectionHeader")
        mouse_layout.addWidget(hdr_mouse)

        self.lbl_pad_val = QLabel(f"Рабочая область: {int(self.settings['pad_size'] * 100)}%")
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
                font-weight: 600;
            }
            QPushButton#PrimaryBtn:hover {
                background-color: #008f8f;
            }
            QPushButton#PrimaryBtn:disabled {
                background-color: rgba(100, 116, 139, 90);
                color: rgba(226, 232, 240, 120);
            }
            QPushButton#DangerBtn {
                background-color: #00fdff;
                color: #240202;
                border: none;
                border-radius: 10px;
                padding: 0 16px;
                font-weight: 600;
            }
            QPushButton#DangerBtn:hover {
                background-color: #008f8f;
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
            QPushButton#WinBtn, QPushButton#WinCloseBtn {
                background-color: rgba(59, 0, 0, 195);
                color: #E2E8F0;
                border: 1px solid rgba(255, 23, 50, 55);
                border-radius: 8px;
                font-weight: 700;
            }
            QPushButton#WinBtn:hover {
                background-color: rgba(71, 85, 105, 220);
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
            QSlider::groove:horizontal {
                height: 6px;
                background: rgba(0, 253, 255, 200);
                border-radius: 3px;
            }
            QSlider::handle:horizontal {
                background: #00fdff;
                width: 14px;
                height: 14px;
                margin: -4px 0;
                border-radius: 7px;
            }
        """)

    def enter_compact_hud(self):
        saved_x = self.settings.get("hud_x")
        saved_y = self.settings.get("hud_y")
        if saved_x is not None and saved_y is not None:
            self.hud_widget.move(int(saved_x), int(saved_y))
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

    def _on_xzone_changed(self, value):
        val = value / 100.0
        self.settings["X_ZONE"] = val
        self.lbl_xzone_val.setText(f"Разделение зон X: {val:.2f}")
        self._apply_settings()

    def _on_yzone_changed(self, value):
        val = value / 100.0
        self.settings["Y_ZONE"] = val
        self.lbl_yzone_val.setText(f"Активация по высоте Y: {val:.2f}")
        self._apply_settings()

    def _on_pad_changed(self, value):
        val = value / 100.0
        self.settings["pad_size"] = val
        self.lbl_pad_val.setText(f"Рабочая область: {value}%")
        self._apply_settings()

    def _on_sens_changed(self, value):
        val = value / 10.0
        self.settings["mouse_sensitivity"] = val
        self.lbl_sens_val.setText(f"Чувствительность: x{val:.1f}")
        self._apply_settings()

    def _on_mcd_changed(self, value):
        val = value / 10.0
        self.settings["music_cooldown"] = val
        self.lbl_mcd_val.setText(f"Задержка команд: {val:.1f} с")
        self._apply_settings()

    def _on_msmooth_changed(self, value):
        val = value / 100.0
        self.settings["music_smooth"] = val
        self.lbl_msmooth_val.setText(f"Плавность громкости: {val:.2f}")
        self._apply_settings()

    def _on_zcd_changed(self, value):
        val = value / 100.0
        self.settings["zoom_cooldown"] = val
        self.lbl_zcd_val.setText(f"Задержка зума: {val:.2f} с")
        self._apply_settings()

    def _on_scroll_changed(self, value):
        val = value / 10000.0
        self.settings["scroll_sens"] = val
        self.lbl_scroll_val.setText(f"Чувствительность скролла: {val:.4f}")
        self._apply_settings()

    def _on_zth_changed(self, value):
        val = value / 100.0
        self.settings["zoom_thresh"] = val
        self.lbl_zth_val.setText(f"Порог зума: {val:.2f}")
        self._apply_settings()

    def reset_settings(self):
        hud_x, hud_y = self.settings.get("hud_x"), self.settings.get("hud_y")
        self.settings = self.default_settings.copy()
        self.settings["hud_x"] = hud_x
        self.settings["hud_y"] = hud_y
        self._apply_settings()

        self.chk_mouse.setChecked(self.settings["enable_mouse"])
        self.chk_music.setChecked(self.settings["enable_music"])
        self.chk_docs.setChecked(self.settings["enable_docs"])

        self.slider_xzone.setValue(int(round(self.settings["X_ZONE"] * 100)))
        self.slider_yzone.setValue(int(round(self.settings["Y_ZONE"] * 100)))
        self.slider_pad.setValue(int(round(self.settings["pad_size"] * 100)))
        self.slider_sens.setValue(int(round(self.settings["mouse_sensitivity"] * 10)))
        self.slider_mcd.setValue(int(round(self.settings["music_cooldown"] * 10)))
        self.slider_msmooth.setValue(int(round(self.settings["music_smooth"] * 100)))
        self.slider_zcd.setValue(int(round(self.settings["zoom_cooldown"] * 100)))
        self.slider_scroll.setValue(int(round(self.settings["scroll_sens"] * 10000)))
        self.slider_zth.setValue(int(round(self.settings["zoom_thresh"] * 100)))

    def start_camera(self):
        self.controller.start()
        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)

    def stop_camera(self):
        self.controller.stop()
        self.video_widget.set_frame_bgr(None)
        if hasattr(self, "hud_widget"):
            self.hud_widget.mini_cam.set_frame_bgr(None)
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)

    def _tick(self):
        frame = self.controller.get_latest_frame() if self.controller.running else None

        if self.isVisible() and frame is not None:
            self.video_widget.set_frame_bgr(frame)

        if hasattr(self.controller, "get_telemetry"):
            info = self.controller.get_telemetry()
            mode = info["mode"]
            gesture_text = info["gesture_state"]
            sens_val = info["sensitivity"]
            vol_pct = info["volume_pct"]
            vol_available = self.controller.volume is not None
            vol_label_text = f"Громкость: {vol_pct}%" if vol_available else "Громкость: недоступна"
        else:
            mode = "ACTIVE" if self.controller.running else "IDLE"
            gesture_text = "работает" if self.controller.running else "ожидание"
            sens_val = self.controller.mouse_sensitivity
            vol_pct = int(round(self.controller.current_volume * 100))
            vol_available = self.controller.volume is not None
            vol_label_text = f"Громкость: {vol_pct}%" if vol_available else "Громкость: недоступна"

        self.status_pill.setText(mode if self.controller.running else "OFFLINE")
        self.lbl_mode.setText(f"Режим: {mode}")
        self.lbl_gesture_live.setText(f"Жест: {gesture_text}")
        self.lbl_sens.setText(f"Чувствительность: x{sens_val:.1f}")
        self.lbl_vol.setText(vol_label_text)

        if self.hud_widget.isVisible():
            self.hud_widget.update_state(
                running=self.controller.running,
                mode=mode,
                gesture_text=gesture_text,
                sens_val=sens_val,
                vol_pct=vol_pct,
                vol_available=vol_available,
                frame=frame,
            )

    def closeEvent(self, event):
        self.timer.stop()
        if hasattr(self, "hud_widget"):
            self.hud_widget.hide()
            self.hud_widget.deleteLater()
        self._save_settings()
        self.controller.stop()
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = GestureHudWindow()
    win.show()
    sys.exit(app.exec())