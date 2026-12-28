import math
import threading
import time

import cv2
import mediapipe as mp
import numpy as np
from comtypes import CLSCTX_ALL
import comtypes
from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

import win_input

TIP = mp.solutions.hands.HandLandmark


class _LowPassFilter:
    """Простой экспоненциальный фильтр нижних частот для One-Euro."""

    def __init__(self):
        self.y = None

    def reset(self):
        self.y = None

    def apply(self, value: float, alpha: float) -> float:
        if self.y is None:
            self.y = value
        else:
            self.y = alpha * value + (1.0 - alpha) * self.y
        return self.y


class OneEuroFilter2D:
    """Адаптивный 2D One-Euro фильтр: минимальное дрожание в покое и низкая задержка при движении."""

    def __init__(self, min_cutoff: float = 1.4, beta: float = 0.06, d_cutoff: float = 1.0):
        self.min_cutoff = min_cutoff
        self.beta = beta
        self.d_cutoff = d_cutoff
        self._x = _LowPassFilter()
        self._y = _LowPassFilter()
        self._dx = _LowPassFilter()
        self._dy = _LowPassFilter()
        self._last_t = None
        self._last_raw = None

    def reset(self):
        self._x.reset()
        self._y.reset()
        self._dx.reset()
        self._dy.reset()
        self._last_t = None
        self._last_raw = None

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2.0 * math.pi * max(cutoff, 1e-4))
        return 1.0 / (1.0 + tau / max(dt, 1e-4))

    def filter(self, x: float, y: float, t: float, beta_scale: float = 1.0) -> tuple[float, float]:
        if self._last_t is None or self._last_raw is None:
            self._last_t = t
            self._last_raw = (x, y)
            return self._x.apply(x, 1.0), self._y.apply(y, 1.0)

        dt = max(1e-3, min(0.25, t - self._last_t))
        self._last_t = t

        raw_dx = (x - self._last_raw[0]) / dt
        raw_dy = (y - self._last_raw[1]) / dt
        self._last_raw = (x, y)

        a_d = self._alpha(self.d_cutoff, dt)
        edx = self._dx.apply(raw_dx, a_d)
        edy = self._dy.apply(raw_dy, a_d)

        speed = math.hypot(edx, edy)
        cutoff = self.min_cutoff + (self.beta * beta_scale) * speed
        a = self._alpha(cutoff, dt)

        return self._x.apply(x, a), self._y.apply(y, a)


class _BoolDebouncer:
    """Подтверждает смену булева состояния только после N подряд идущих кадров."""

    def __init__(
        self,
        required_frames: int = 2,
        initial: bool = False,
        required_true_frames: int | None = None,
        required_false_frames: int | None = None,
    ):
        self.required_frames = max(1, int(required_frames))
        self.required_true_frames = max(
            1,
            int(required_true_frames if required_true_frames is not None else self.required_frames),
        )
        self.required_false_frames = max(
            1,
            int(required_false_frames if required_false_frames is not None else self.required_frames),
        )
        self.state = bool(initial)
        self._candidate = None
        self._frames = 0

    def reset(self, initial: bool = False):
        self.state = bool(initial)
        self._candidate = None
        self._frames = 0

    def update(self, raw_value: bool, required_override: int | None = None) -> tuple[bool, bool]:
        raw_value = bool(raw_value)
        if raw_value == self.state:
            self._candidate = None
            self._frames = 0
            return self.state, False

        if self._candidate == raw_value:
            self._frames += 1
        else:
            self._candidate = raw_value
            self._frames = 1

        if required_override is not None:
            needed = max(1, int(required_override))
        else:
            needed = self.required_true_frames if raw_value else self.required_false_frames

        if self._frames >= needed:
            self.state = raw_value
            self._candidate = None
            self._frames = 0
            return self.state, True

        return self.state, False


class GestureController:
    def __init__(self):
        # --- ВКЛЮЧЕНИЕ МОДУЛЕЙ ---
        self.enable_mouse = True
        self.enable_music = True
        self.enable_docs = True

        # --- УСТРОЙСТВА ---
        self.camera_index = 0
        self.monitor_index = -1  # -1 = все мониторы, >=0 = конкретный монитор

        # --- ОБЩИЕ НАСТРОЙКИ ЗОН ---
        self.X_ZONE = 0.5
        self.Y_ZONE = 0.5

        # --- НАСТРОЙКИ ФИЛЬТРАЦИИ (АНТИ-ФАНТОМ И ЗАЩИТА ОТ ЛОЖНЫХ СРАБАТЫВАНИЙ) ---
        self.min_hand_score = 0.78        # порог уверенности MediaPipe handedness
        self.min_hand_size = 0.06         # минимальный размер ладони в долях кадра
        self.max_hand_size = 0.78         # максимальный размер ладони в долях кадра
        self.hand_confirm_frames = 2      # сколько кадров рука должна стабильно быть в кадре
        self.gesture_hold_sec = 0.22      # время удержания дискретных команд (музыка / Alt+Tab)
        self.tracking_grace_sec = 0.22    # задержка перед сбросом курсора/drag при краткой потере руки
        self.post_cursor_cooldown = 0.40  # пауза после выхода из режима курсора, чтобы не сработали музыка/доки

        # --- НАСТРОЙКИ МУЗЫКИ ---
        self.music_cooldown = 2.0
        self.music_smooth_alpha = 0.4
        self.current_volume = 0.5

        # --- НАСТРОЙКИ ДОКУМЕНТОВ ---
        self.zoom_cooldown = 0.55
        self.scroll_sensitivity = 0.0009
        self.zoom_threshold = 0.05

        # --- НАСТРОЙКИ КУРСОРА ---
        self.pad_size = 0.70
        self.mouse_sensitivity = 1.2
        self.click_debounce = 0.25
        self.drag_hold_threshold = 0.28
        self.deadzone_px = 3.0
        self.rmb_feedback_sec = 0.40
        self.rmb_move_freeze_sec = 0.06

        # --- ЦВЕТА ЭЛЕМЕНТОВ НА КАДРЕ (RGB / RGBA -> конвертируются в BGR для OpenCV) ---
        self.colors = {
            "x_zone": (255, 23, 50, 55),
            "y_zone": (255, 23, 50, 55),
            "pad_rect": (0, 253, 255, 55),
            "zone_labels": (255, 23, 50, 100),
            "raise_hand": (219, 2, 2),
            "cursor_active": (0, 255, 0),
            "move": (234, 255, 0),
            "click": (255, 23, 50),
            "rmb": (0, 253, 255),
            "drag": (255, 23, 50),
            "alt_tab": (255, 23, 50),
            "music_vol": (234, 255, 0),
            "music_cmd": (234, 255, 0),
            "docs_scroll": (234, 255, 0),
            "docs_zoom": (234, 255, 0),
            "paused": (255, 196, 0),
            "hold_bar": (0, 253, 255),
        }

        # Потоки и синхронизация
        self.running = False
        self.paused = False
        self.camera_status = "STOPPED"
        self.last_error: str | None = None
        self.thread: threading.Thread | None = None
        self.cap = None
        self.latest_frame = None
        self._frame_lock = threading.Lock()
        self._state_lock = threading.RLock()

        # Телеметрия
        self._fps = 0.0
        self._hands_detected = 0
        self._active_mode = "IDLE"
        self._gesture_state = "Ожидание жеста"
        self._valid_presence_frames = 0

        # Состояния музыки и документов
        self.last_music_action = 0.0
        self._music_hold_action: str | None = None
        self._music_hold_start = 0.0
        self._music_vol_frames = 0
        self._music_vol_synced = False
        self._music_feedback_text = ""
        self._music_feedback_until = 0.0

        self.last_zoom = 0.0
        self.scroll_prev = None
        self.scroll_accum = 0.0
        self._scroll_frames = 0
        self.zoom_anchor = None

        # Состояния курсора
        self.mouse_active = False
        self._activation_frames = 0
        self._mouse_lost_since: float | None = None
        self._pointer_lost_since: float | None = None
        self._last_cursor_exit_time = 0.0

        self._cursor_filter = OneEuroFilter2D(min_cutoff=1.4, beta=0.06, d_cutoff=1.0)
        self.last_cursor_pos = None
        self._prev_thumb_norm: tuple[float, float] | None = None
        self._index_debouncer = _BoolDebouncer(required_frames=2, initial=False)
        self._middle_debouncer = _BoolDebouncer(required_frames=2, initial=False)
        self.index_state = False
        self.index_down_time = None
        self.drag_on = False
        self.last_click = 0.0
        self._last_right_click: float | None = None
        self._rmb_feedback_until = 0.0
        self._rmb_freeze_until = 0.0

        # Состояния переключения окон (Alt+Tab)
        self._switch_hold_start: dict[str, float] = {}
        self._switch_fired: dict[str, bool] = {}
        self.last_switch = 0.0

        # Инициализация системной громкости Windows (pycaw)
        self.volume = None
        self._init_audio()

    def _init_audio(self):
        try:
            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            self.volume = interface.QueryInterface(IAudioEndpointVolume)
            self.current_volume = float(np.clip(self.volume.GetMasterVolumeLevelScalar(), 0.0, 1.0))
        except Exception as e:
            print(f"Ошибка инициализации звука: {e}")
            self.volume = None

    def sync_system_volume(self) -> float:
        """Считывает актуальную системную громкость Windows."""
        if self.volume is not None:
            try:
                val = float(np.clip(self.volume.GetMasterVolumeLevelScalar(), 0.0, 1.0))
                self.current_volume = val
                return val
            except Exception:
                pass
        return self.current_volume

    def _bgr(self, key: str) -> tuple[int, int, int]:
        """Переводит цвет из self.colors (RGB/RGBA) в кортеж BGR (B, G, R) для OpenCV."""
        col = self.colors.get(key, (0, 253, 255))
        return (int(col[2]), int(col[1]), int(col[0]))

    def set_paused(self, paused: bool):
        with self._state_lock:
            self.paused = bool(paused)
            if self.paused:
                self.reset_mouse_state(record_exit=False)
                self._reset_music_docs_state()
                if self.running:
                    self.camera_status = "PAUSED"
            elif self.running:
                self.camera_status = "RUNNING"

    def toggle_pause(self) -> bool:
        with self._state_lock:
            self.set_paused(not self.paused)
            return self.paused

    def get_telemetry(self, now: float | None = None) -> dict:
        """Потокобезопасно возвращает текущее состояние контроллера для UI."""
        ts = time.time() if now is None else float(now)
        with self._state_lock:
            running = self.running
            paused = self.paused
            status = self.camera_status
            last_error = self.last_error
            vol_pct = int(round(self.current_volume * 100))

            if last_error and not running:
                mode = "ERROR"
                gesture_state = last_error
            elif not running:
                mode = "OFFLINE"
                gesture_state = "Камера остановлена"
            elif status == "STARTING":
                mode = "STARTING"
                gesture_state = "Подключение к камере..."
            elif paused:
                mode = "PAUSED"
                gesture_state = "Пауза (Ctrl+Alt+G)"
            elif self.enable_mouse and self.mouse_active:
                mode = "CURSOR"
                if self.drag_on:
                    gesture_state = "DRAG (зажата ЛКМ)"
                elif ts < self._rmb_feedback_until:
                    gesture_state = "RMB (правый клик)"
                elif not self.index_state:
                    gesture_state = "CLICK / жест пальцев"
                else:
                    gesture_state = "MOVE (наведение)"
            else:
                mode = self._active_mode
                gesture_state = self._gesture_state

            return {
                "running": running,
                "paused": paused,
                "camera_status": status,
                "last_error": last_error,
                "mode": mode,
                "mouse_active": self.mouse_active,
                "gesture_state": gesture_state,
                "sensitivity": self.mouse_sensitivity,
                "volume_pct": vol_pct,
                "volume_available": self.volume is not None,
                "hands_detected": self._hands_detected,
                "fps": round(self._fps, 1),
                "enable_mouse": self.enable_mouse,
                "enable_music": self.enable_music,
                "enable_docs": self.enable_docs,
            }

    def get_pad_bounds(self) -> tuple[float, float, float, float]:
        half = float(np.clip(self.pad_size, 0.25, 0.96)) / 2.0
        center = 0.5
        return center - half, center + half, center - half, center + half

    def release_drag(self):
        if self.drag_on:
            try:
                win_input.mouse_up("left")
            except Exception:
                pass
            self.drag_on = False
        self.index_down_time = None

    def _reset_pointer_only(self):
        self.release_drag()
        self._cursor_filter.reset()
        self.last_cursor_pos = None
        self._prev_thumb_norm = None
        self._index_debouncer.reset(False)
        self._middle_debouncer.reset(False)
        self.index_state = False
        self.index_down_time = None
        self._pointer_lost_since = None
        self._rmb_freeze_until = 0.0
        self._rmb_feedback_until = 0.0

    def reset_mouse_state(self, record_exit: bool = True):
        was_active = self.mouse_active
        self._reset_pointer_only()
        try:
            win_input.cancel_pending_clicks(release=True)
        except Exception:
            pass
        self.mouse_active = False
        self._activation_frames = 0
        self._mouse_lost_since = None
        self._switch_hold_start.clear()
        self._switch_fired.clear()
        if record_exit and was_active:
            self._last_cursor_exit_time = time.time()

    def _reset_music_docs_state(self):
        self._music_hold_action = None
        self._music_hold_start = 0.0
        self._music_vol_frames = 0
        self._music_vol_synced = False
        self.scroll_prev = None
        self.scroll_accum = 0.0
        self._scroll_frames = 0
        self.zoom_anchor = None

    @staticmethod
    def _dist(a, b) -> float:
        return float(math.hypot(a.x - b.x, a.y - b.y))

    def hand_size(self, lm) -> float:
        return max(self._dist(lm[TIP.WRIST], lm[TIP.MIDDLE_FINGER_MCP]), 1e-5)

    def _is_valid_hand(self, lm, score: float) -> tuple[bool, float]:
        """Анти-фантом фильтр: проверяет уверенность, размер и геометрию ладони."""
        if score < self.min_hand_score:
            return False, 0.0

        size = self.hand_size(lm)
        if size < self.min_hand_size or size > self.max_hand_size:
            return False, size

        xs = [p.x for p in lm]
        ys = [p.y for p in lm]
        bw = max(xs) - min(xs)
        bh = max(ys) - min(ys)
        if max(bw, bh) < 0.05:
            return False, size

        # Проверяем, что центр руки находится в пределах видимого кадра (без крайних артефактов)
        cx = sum(xs) / len(xs)
        cy = sum(ys) / len(ys)
        if cx < -0.05 or cx > 1.05 or cy < -0.05 or cy > 1.05:
            return False, size

        return True, size

    def fingers_up(self, lm, size: float | None = None) -> list[bool]:
        """Определяет поднятые пальцы независимо от того, левая рука или правая.

        Большой палец проверяется по геометрическому отведению от ладони (работает
        одинаково для обеих рук), остальные 4 пальца — по высоте И радиальному выпрямлению.
        """
        if size is None:
            size = self.hand_size(lm)

        wrist = lm[TIP.WRIST]

        # Большой палец (инвариантно к левой/правой руке)
        thumb_to_pinky = self._dist(lm[TIP.THUMB_TIP], lm[TIP.PINKY_MCP])
        thumb_ip_to_pinky = self._dist(lm[TIP.THUMB_IP], lm[TIP.PINKY_MCP])
        thumb_to_index = self._dist(lm[TIP.THUMB_TIP], lm[TIP.INDEX_FINGER_MCP]) / size
        thumb_up = (thumb_to_pinky > thumb_ip_to_pinky * 1.06) and (thumb_to_index > 0.36)

        def finger_extended(
            tip_idx,
            pip_idx,
            mcp_idx,
            wrist_ratio: float = 1.04,
            mcp_ratio: float = 1.06,
            allow_foreshortened: bool = False,
        ) -> bool:
            tip, pip, mcp = lm[tip_idx], lm[pip_idx], lm[mcp_idx]
            if not (tip.y < pip.y):
                return False

            d_tip_w = self._dist(tip, wrist)
            d_pip_w = self._dist(pip, wrist)
            d_tip_m = self._dist(tip, mcp)
            d_pip_m = self._dist(pip, mcp)

            if d_tip_w > d_pip_w * wrist_ratio and d_tip_m > d_pip_m * mcp_ratio:
                return True

            # При наведении руки в сторону камеры палец перспективно укорачивается
            # в 2D, хотя остаётся направленным вверх (tip.y < pip.y < mcp.y) и не поджат к ладони.
            if allow_foreshortened and pip.y < mcp.y:
                return d_tip_w >= d_pip_w * 0.97 and d_tip_m >= d_pip_m * 0.96
            return False

        return [
            thumb_up,
            finger_extended(
                TIP.INDEX_FINGER_TIP,
                TIP.INDEX_FINGER_PIP,
                TIP.INDEX_FINGER_MCP,
                wrist_ratio=1.02,
                mcp_ratio=1.03,
                allow_foreshortened=True,
            ),
            finger_extended(
                TIP.MIDDLE_FINGER_TIP,
                TIP.MIDDLE_FINGER_PIP,
                TIP.MIDDLE_FINGER_MCP,
                wrist_ratio=1.00,
                mcp_ratio=1.00,
                allow_foreshortened=True,
            ),
            finger_extended(
                TIP.RING_FINGER_TIP,
                TIP.RING_FINGER_PIP,
                TIP.RING_FINGER_MCP,
                wrist_ratio=1.04,
                mcp_ratio=1.06,
                allow_foreshortened=False,
            ),
            finger_extended(
                TIP.PINKY_TIP,
                TIP.PINKY_PIP,
                TIP.PINKY_MCP,
                wrist_ratio=1.04,
                mcp_ratio=1.06,
                allow_foreshortened=False,
            ),
        ]

    def pinch_dist(self, lm) -> float:
        return self._dist(lm[TIP.THUMB_TIP], lm[TIP.INDEX_FINGER_TIP])

    def is_cross_gesture(self, lm, size: float) -> bool:
        d1 = self._dist(lm[TIP.THUMB_TIP], lm[TIP.INDEX_FINGER_TIP])
        d2 = self._dist(lm[TIP.INDEX_FINGER_TIP], lm[TIP.MIDDLE_FINGER_TIP])
        tips_close = (d1 + d2) / (2.0 * size) < 0.5
        ring_down = lm[TIP.RING_FINGER_TIP].y > lm[TIP.RING_FINGER_PIP].y
        pinky_down = lm[TIP.PINKY_TIP].y > lm[TIP.PINKY_PIP].y
        return tips_close and ring_down and pinky_down

    def is_activation_gesture(self, lm, f: list[bool], size: float) -> bool:
        d = self._dist(lm[TIP.THUMB_TIP], lm[TIP.PINKY_TIP])
        return (d / size < 0.62) and f[1] and f[2] and f[3]

    def is_switch_gesture(self, lm, f: list[bool], size: float) -> bool:
        pinky_up = f[4]
        others_down = (not f[1]) and (not f[2]) and (not f[3])
        thumb_out = self._dist(lm[TIP.THUMB_TIP], lm[TIP.INDEX_FINGER_MCP]) / size > 0.45
        return pinky_up and others_down and thumb_out

    def get_latest_frame(self):
        with self._frame_lock:
            if self.latest_frame is None:
                return None
            return self.latest_frame.copy()

    def start(self):
        with self._state_lock:
            if self.running:
                return
            self.last_error = None
            self.camera_status = "STARTING"
            self._active_mode = "STARTING"
            self._gesture_state = "Подключение к камере..."
            self.running = True
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()

    def stop(self):
        with self._state_lock:
            self.running = False
            thread = self.thread
        if thread and thread.is_alive():
            thread.join(timeout=2.5)
        with self._state_lock:
            self.thread = None
            self.reset_mouse_state(record_exit=False)
            self._reset_music_docs_state()
            self._hands_detected = 0
            self._fps = 0.0
            self._active_mode = "IDLE"
            self._gesture_state = "Камера остановлена"
            if self.camera_status != "ERROR":
                self.camera_status = "STOPPED"
        with self._frame_lock:
            self.latest_frame = None

    def restart(self):
        was_running = self.running
        if was_running:
            self.stop()
            self.start()

    def _open_camera(self, cam_idx: int):
        cap = cv2.VideoCapture(cam_idx, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap.release()
            cap = cv2.VideoCapture(cam_idx)
        if not cap.isOpened():
            cap.release()
            return None

        # Оптимальное разрешение для стабильной экспозиции в помещении и быстрого MediaPipe
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def _draw_hold_progress(self, frame, label: str, progress: float, anchor_x: int, anchor_y: int):
        """Рисует на кадре компактную шкалу подтверждения удержания жеста."""
        progress = float(np.clip(progress, 0.0, 1.0))
        bar_w, bar_h = 120, 10
        h, w = frame.shape[:2]
        x0 = max(12, min(w - bar_w - 12, anchor_x - bar_w // 2))
        y0 = max(36, min(h - 24, anchor_y - 36))

        cv2.putText(
            frame,
            label,
            (x0, y0 - 6),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            self._bgr("hold_bar"),
            2,
        )
        cv2.rectangle(frame, (x0, y0), (x0 + bar_w, y0 + bar_h), (40, 20, 20), -1)
        cv2.rectangle(
            frame,
            (x0, y0),
            (x0 + int(bar_w * progress), y0 + bar_h),
            self._bgr("hold_bar"),
            -1,
        )
        cv2.rectangle(frame, (x0, y0), (x0 + bar_w, y0 + bar_h), self._bgr("hold_bar"), 1)

    def _run(self):
        com_initialized = False
        try:
            comtypes.CoInitialize()
            com_initialized = True
        except Exception:
            pass

        cam_idx = int(self.camera_index)
        self.cap = self._open_camera(cam_idx)
        if self.cap is None:
            with self._state_lock:
                self.last_error = f"Не удалось открыть камеру #{cam_idx}. Проверьте подключение или выберите другую."
                self.camera_status = "ERROR"
                self.running = False
            if com_initialized:
                try:
                    comtypes.CoUninitialize()
                except Exception:
                    pass
            return

        with self._state_lock:
            self.last_error = None
            self.camera_status = "PAUSED" if self.paused else "RUNNING"

        hands = mp.solutions.hands.Hands(
            max_num_hands=2,
            model_complexity=1,
            min_detection_confidence=0.65,
            min_tracking_confidence=0.50,
        )
        draw = mp.solutions.drawing_utils

        failed_reads = 0
        last_frame_time = time.time()

        try:
            while self.running and self.cap.isOpened():
                ok, frame = self.cap.read()
                if not ok or frame is None:
                    failed_reads += 1
                    if failed_reads >= 15:
                        with self._state_lock:
                            self.last_error = f"Потеряно соединение с камерой #{cam_idx}."
                            self.camera_status = "ERROR"
                        break
                    time.sleep(0.03)
                    continue

                failed_reads = 0
                now = time.time()
                dt = max(1e-3, now - last_frame_time)
                last_frame_time = now
                inst_fps = 1.0 / dt
                self._fps = inst_fps if self._fps <= 0.1 else (self._fps * 0.85 + inst_fps * 0.15)

                frame = cv2.flip(frame, 1)
                h, w = frame.shape[:2]

                if self.paused:
                    self.reset_mouse_state(record_exit=False)
                    self._reset_music_docs_state()
                    self._hands_detected = 0
                    cv2.rectangle(frame, (0, 0), (w, 48), (20, 12, 36), -1)
                    cv2.putText(
                        frame,
                        "PAUSED  (Ctrl+Alt+G to resume)",
                        (18, 32),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.8,
                        self._bgr("paused"),
                        2,
                    )
                    with self._frame_lock:
                        self.latest_frame = frame
                    continue

                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                res = hands.process(rgb)

                if not self.enable_mouse:
                    self.reset_mouse_state(record_exit=False)

                # Отрисовка зон управления
                if self.enable_music or self.enable_docs:
                    if self.enable_music and self.enable_docs:
                        cv2.line(
                            frame,
                            (int(w * self.X_ZONE), 0),
                            (int(w * self.X_ZONE), h),
                            self._bgr("x_zone"),
                            2,
                        )
                    cv2.line(
                        frame,
                        (0, int(h * self.Y_ZONE)),
                        (w, int(h * self.Y_ZONE)),
                        self._bgr("y_zone"),
                        1,
                    )
                    if self.enable_music:
                        cv2.putText(
                            frame,
                            "MUSIC",
                            (20, h - 20),
                            cv2.FONT_HERSHEY_SIMPLEX,
                            0.9,
                            self._bgr("zone_labels"),
                            2,
                        )
                    if self.enable_docs:
                        cv2.putText(
                            frame,
                            "DOCUMENTS",
                            (w - 220, h - 20),
                            cv2.FONT_HERSHEY_SIMPLEX,
                            0.9,
                            self._bgr("zone_labels"),
                            2,
                        )

                pad_l, pad_r, pad_t, pad_b = self.get_pad_bounds()
                if self.enable_mouse:
                    cv2.rectangle(
                        frame,
                        (int(w * pad_l), int(h * pad_t)),
                        (int(w * pad_r), int(h * pad_b)),
                        self._bgr("pad_rect"),
                        2,
                    )

                # Отбор валидных (не фантомных) рук
                detected_hands = []
                if res.multi_hand_landmarks:
                    for i, hand in enumerate(res.multi_hand_landmarks):
                        if res.multi_handedness and i < len(res.multi_handedness):
                            cls = res.multi_handedness[i].classification[0]
                            label = cls.label
                            score = float(cls.score)
                        else:
                            label = f"Hand_{i}"
                            score = 1.0

                        lm = hand.landmark
                        valid, size = self._is_valid_hand(lm, score)
                        if not valid:
                            continue

                        draw.draw_landmarks(frame, hand, mp.solutions.hands.HAND_CONNECTIONS)
                        detected_hands.append({
                            "label": label,
                            "score": score,
                            "lm": lm,
                            "f": self.fingers_up(lm, size=size),
                            "size": size,
                        })

                self._hands_detected = len(detected_hands)

                if detected_hands:
                    self._valid_presence_frames += 1
                    hands_confirmed = self._valid_presence_frames >= self.hand_confirm_frames
                else:
                    self._valid_presence_frames = 0
                    hands_confirmed = False

                if detected_hands and hands_confirmed:
                    # 1. Модуль курсора (приоритетный)
                    if self.enable_mouse:
                        activator_idx = None
                        for idx, item in enumerate(detected_hands):
                            if self.is_activation_gesture(item["lm"], item["f"], item["size"]):
                                activator_idx = idx
                                break

                        if activator_idx is not None:
                            self._mouse_lost_since = None
                            self._activation_frames += 1
                            if self._activation_frames >= 3:
                                self.mouse_active = True
                        else:
                            self._activation_frames = 0
                            if self.mouse_active:
                                if self._mouse_lost_since is None:
                                    self._mouse_lost_since = now
                                elif (now - self._mouse_lost_since) >= self.tracking_grace_sec:
                                    self.reset_mouse_state(record_exit=True)

                        if self.mouse_active:
                            cv2.putText(
                                frame,
                                f"CURSOR ACTIVE  sens x{self.mouse_sensitivity:.1f}",
                                (20, 40),
                                cv2.FONT_HERSHEY_SIMPLEX,
                                0.85,
                                self._bgr("cursor_active"),
                                2,
                            )
                            self._handle_window_switch(detected_hands, frame, now)

                            if activator_idx is not None:
                                if len(detected_hands) >= 2:
                                    other_idx = 1 if activator_idx == 0 else 0
                                    pointer_hand = detected_hands[other_idx]
                                else:
                                    pointer_hand = detected_hands[activator_idx]
                                self._handle_mouse(pointer_hand, frame, w, h, pad_l, pad_r, pad_t, pad_b, now)
                            else:
                                # Краткая потеря активатора (внутри grace period) — безопасно держим позицию
                                cv2.putText(
                                    frame,
                                    "HOLDING...",
                                    (20, 80),
                                    cv2.FONT_HERSHEY_SIMPLEX,
                                    0.85,
                                    self._bgr("paused"),
                                    2,
                                )

                    # 2. Модули музыки и документов (когда курсор неактивен и прошла пост-курсорная пауза)
                    cursor_cooling = (now - self._last_cursor_exit_time) < self.post_cursor_cooldown
                    if not (self.enable_mouse and self.mouse_active) and not cursor_cooling:
                        music_seen = False
                        docs_seen = False
                        mode_updated = False

                        for item in detected_hands:
                            lm = item["lm"]
                            f = item["f"]
                            hand_x = sum(p.x for p in lm) / len(lm)
                            hand_y = sum(p.y for p in lm) / len(lm)

                            if hand_y >= self.Y_ZONE and (self.enable_music or self.enable_docs):
                                cv2.putText(
                                    frame,
                                    "Raise hand!",
                                    (int(hand_x * w) - 50, int(hand_y * h) - 50),
                                    cv2.FONT_HERSHEY_SIMPLEX,
                                    0.85,
                                    self._bgr("raise_hand"),
                                    2,
                                )
                                continue

                            if hand_x < self.X_ZONE and self.enable_music:
                                music_seen = True
                                mode_updated = True
                                self._handle_music(lm, f, frame, w, h, now)
                            elif hand_x >= self.X_ZONE and self.enable_docs:
                                docs_seen = True
                                mode_updated = True
                                self._handle_documents(lm, f, frame, w, h, now)

                        if not music_seen:
                            self._music_hold_action = None
                            self._music_vol_frames = 0
                            self._music_vol_synced = False
                        if not docs_seen:
                            self.scroll_prev = None
                            self.scroll_accum = 0.0
                            self._scroll_frames = 0
                            self.zoom_anchor = None
                        if not mode_updated:
                            self._active_mode = "IDLE"
                            self._gesture_state = "Готов (поднимите руку выше линии)"
                    else:
                        self._reset_music_docs_state()
                else:
                    # Руки временно пропали: для активного курсора применяем grace period
                    if self.mouse_active:
                        if self._mouse_lost_since is None:
                            self._mouse_lost_since = now
                        elif (now - self._mouse_lost_since) >= self.tracking_grace_sec:
                            self.reset_mouse_state(record_exit=True)
                    else:
                        self._activation_frames = 0
                    self._reset_music_docs_state()
                    if not self.mouse_active:
                        self._active_mode = "IDLE"
                        self._gesture_state = "Ожидание руки в кадре"

                with self._frame_lock:
                    self.latest_frame = frame
        except Exception as e:
            with self._state_lock:
                self.last_error = f"Ошибка обработчика жестов: {e}"
                self.camera_status = "ERROR"
        finally:
            self.reset_mouse_state(record_exit=False)
            self._reset_music_docs_state()
            if self.cap:
                self.cap.release()
                self.cap = None
            hands.close()
            with self._state_lock:
                self.running = False
                if self.camera_status != "ERROR":
                    self.camera_status = "STOPPED"
            if com_initialized:
                try:
                    comtypes.CoUninitialize()
                except Exception:
                    pass

    def _handle_window_switch(self, detected_hands, frame, now: float):
        hold_needed = max(0.14, self.gesture_hold_sec * 0.8)
        h, w = frame.shape[:2]
        active_labels = set()

        for item in detected_hands:
            label = item["label"]
            active_labels.add(label)
            lm_s = item["lm"]
            f_s = item["f"]
            size_s = item["size"]

            shown = self.is_switch_gesture(lm_s, f_s, size_s)
            if shown:
                if label not in self._switch_hold_start:
                    self._switch_hold_start[label] = now
                    self._switch_fired[label] = False

                if not self._switch_fired.get(label, False) and (now - self.last_switch) > 1.0:
                    elapsed = now - self._switch_hold_start[label]
                    hand_x = sum(p.x for p in lm_s) / len(lm_s)
                    hand_y = sum(p.y for p in lm_s) / len(lm_s)
                    cmd_name = "ALT+TAB" if hand_x > 0.5 else "ALT+SHIFT+TAB"

                    if elapsed >= hold_needed:
                        win_input.send_alt_tab(reverse=(hand_x <= 0.5))
                        self.last_switch = now
                        self._switch_fired[label] = True
                        cv2.putText(
                            frame,
                            cmd_name,
                            (20, 120),
                            cv2.FONT_HERSHEY_SIMPLEX,
                            1.0,
                            self._bgr("alt_tab"),
                            2,
                        )
                    else:
                        self._draw_hold_progress(
                            frame,
                            cmd_name,
                            elapsed / hold_needed,
                            int(hand_x * w),
                            int(hand_y * h),
                        )
            else:
                self._switch_hold_start.pop(label, None)
                self._switch_fired.pop(label, None)

        for stale in list(self._switch_hold_start.keys()):
            if stale not in active_labels:
                self._switch_hold_start.pop(stale, None)
                self._switch_fired.pop(stale, None)

    def _is_pointer_pose(self, lm, f: list[bool], size: float) -> bool:
        """Проверяет позу указательной руки (безымянный и мизинец согнуты).

        Когда курсор уже ведётся, терпимо относится к лёгкому непроизвольному
        приподниманию безымянного пальца (f[3]) при сгибании среднего (ПКМ),
        пока мизинец согнут и рука не показывает жест активации.
        """
        if f[4]:
            return False
        if not f[3]:
            return True

        # Для первичного входа в ведение курсора требуем чистую позу (not f[3] and not f[4])
        if self.last_cursor_pos is None:
            return False
        if self.is_activation_gesture(lm, f, size):
            return False

        # При сгибании среднего пальца безымянный может слегка приподняться из-за сухожильной связи
        if not f[2]:
            return True

        ring_tip = lm[TIP.RING_FINGER_TIP]
        ring_pip = lm[TIP.RING_FINGER_PIP]
        wrist = lm[TIP.WRIST]
        ring_clearly_up = (
            (ring_pip.y - ring_tip.y) > 0.18 * size
            and self._dist(ring_tip, wrist) > self._dist(ring_pip, wrist) * 1.18
        )
        return not ring_clearly_up

    def _eval_middle_finger(
        self,
        lm,
        f: list[bool],
        size: float,
        hand_steady: bool,
    ) -> tuple[bool, int | None]:
        """Оценивает состояние среднего пальца с гистерезисом и ускоренным откликом на чёткий кивок."""
        tip = lm[TIP.MIDDLE_FINGER_TIP]
        pip = lm[TIP.MIDDLE_FINGER_PIP]
        wrist = lm[TIP.WRIST]

        d_tip_w = self._dist(tip, wrist)
        d_pip_w = self._dist(pip, wrist)

        if not self._middle_debouncer.state:
            return bool(f[2]), None

        drop_norm = (tip.y - pip.y) / max(size, 1e-5)
        mid_bent = (not f[2]) and (drop_norm >= 0.03 or d_tip_w < d_pip_w * 0.96)
        if not mid_bent:
            return True, None

        # Чёткий глубокий кивок средним пальцем при поднятом указательном и спокойной руке
        # подтверждается за 1 кадр, чтобы быстрый кивок не терялся на 15–20 FPS.
        deep_bend = (drop_norm >= 0.12) and (d_tip_w < d_pip_w * 0.94)
        if deep_bend and hand_steady and f[1]:
            return False, 1
        return False, None

    def _handle_mouse(self, pointer_hand, frame, w: int, h: int, pad_l: float, pad_r: float, pad_t: float, pad_b: float, now: float):
        lm = pointer_hand["lm"]
        f = pointer_hand["f"]
        size = pointer_hand.get("size") or self.hand_size(lm)

        if self._is_pointer_pose(lm, f, size):
            self._pointer_lost_since = None
            tx, ty = lm[TIP.THUMB_TIP].x, lm[TIP.THUMB_TIP].y

            if self._prev_thumb_norm is None:
                thumb_step = 0.0
            else:
                thumb_step = math.hypot(tx - self._prev_thumb_norm[0], ty - self._prev_thumb_norm[1]) / max(size, 1e-5)
            self._prev_thumb_norm = (tx, ty)
            hand_steady = thumb_step < 0.14

            # Сглаживание One-Euro фильтром
            beta_scale = float(np.clip(0.8 + (self.mouse_sensitivity - 1.0) * 0.3, 0.6, 1.8))
            sx, sy = self._cursor_filter.filter(tx, ty, now, beta_scale=beta_scale)

            nx = (sx - pad_l) / max(pad_r - pad_l, 1e-4)
            ny = (sy - pad_t) / max(pad_b - pad_t, 1e-4)

            nx = 0.5 + (nx - 0.5) * self.mouse_sensitivity
            ny = 0.5 + (ny - 0.5) * self.mouse_sensitivity

            rect_l, rect_t, rect_w, rect_h = win_input.get_target_rect(self.monitor_index)
            target_x = rect_l + float(np.clip(nx, 0.0, 1.0)) * max(1, rect_w - 1)
            target_y = rect_t + float(np.clip(ny, 0.0, 1.0)) * max(1, rect_h - 1)

            if self.last_cursor_pos is None:
                self.last_cursor_pos = (target_x, target_y)

            move_dist = math.hypot(target_x - self.last_cursor_pos[0], target_y - self.last_cursor_pos[1])
            if move_dist >= self.deadzone_px or self.drag_on:
                self.last_cursor_pos = (target_x, target_y)

            # Дебаунс указательного пальца (ЛКМ / Drag)
            idx_up, idx_changed = self._index_debouncer.update(bool(f[1]))
            self.index_state = idx_up

            if idx_changed and not idx_up:
                self.index_down_time = now

            if (
                not idx_up
                and not self.drag_on
                and self.index_down_time is not None
                and (now - self.index_down_time) >= self.drag_hold_threshold
                and (now - self.last_click) > self.click_debounce
            ):
                win_input.mouse_down("left")
                self.drag_on = True

            if idx_changed and idx_up:
                if self.drag_on:
                    win_input.mouse_up("left")
                    self.drag_on = False
                    self.last_click = now
                elif self.index_down_time is not None and (now - self.last_click) > self.click_debounce:
                    win_input.mouse_click("left")
                    self.last_click = now
                self.index_down_time = None

            # Дебаунс среднего пальца (ПКМ) с гистерезисом и отдельной защитой от двойного срабатывания
            mid_raw, mid_req_override = self._eval_middle_finger(lm, f, size, hand_steady)
            mid_up, mid_changed = self._middle_debouncer.update(
                mid_raw,
                required_override=mid_req_override,
            )
            rmb_cooldown_ok = (
                self._last_right_click is None
                or (now - self._last_right_click) > self.click_debounce
            )
            rmb_triggered = False
            if mid_changed and not mid_up and idx_up and not self.drag_on and rmb_cooldown_ok:
                win_input.mouse_click("right")
                self._last_right_click = now
                self._rmb_feedback_until = now + self.rmb_feedback_sec
                self._rmb_freeze_until = now + self.rmb_move_freeze_sec
                rmb_triggered = True

            # Не отправляем MOVE в кадре ПКМ и на время удержания RIGHTDOWN -> RIGHTUP,
            # чтобы контекстное меню Windows / браузера не сбрасывалось и не переходило в right-drag.
            rmb_holding = (
                rmb_triggered
                or now < self._rmb_freeze_until
                or win_input.is_click_pending("right")
            )
            if (idx_up or self.drag_on) and not rmb_holding:
                win_input.move_mouse(self.last_cursor_pos[0], self.last_cursor_pos[1])

            if self.drag_on:
                status_text = "DRAG"
                status_color = self._bgr("drag")
            elif now < self._rmb_feedback_until:
                status_text = "RMB"
                status_color = self._bgr("rmb")
            elif idx_up:
                status_text = "MOVE"
                status_color = self._bgr("move")
            else:
                status_text = "CLICK"
                status_color = self._bgr("click")

            cv2.putText(frame, status_text, (20, 80), cv2.FONT_HERSHEY_SIMPLEX, 1.0, status_color, 2)
            cv2.circle(frame, (int(tx * w), int(ty * h)), 8, self._bgr("move"), -1)
            if now < self._rmb_feedback_until:
                cv2.circle(frame, (int(tx * w), int(ty * h)), 15, self._bgr("rmb"), 2)
        else:
            if now < self._rmb_feedback_until:
                cv2.putText(frame, "RMB", (20, 80), cv2.FONT_HERSHEY_SIMPLEX, 1.0, self._bgr("rmb"), 2)
            # Краткая потеря позы указательной руки — ждём grace period перед сбросом drag
            if self._pointer_lost_since is None:
                self._pointer_lost_since = now
            elif (now - self._pointer_lost_since) >= self.tracking_grace_sec:
                self._reset_pointer_only()

    def _handle_music(self, lm, f: list[bool], frame, w: int, h: int, now: float):
        self._active_mode = "MUSIC"
        wrist_x = int(lm[TIP.WRIST].x * w)
        wrist_y = int(lm[TIP.WRIST].y * h)

        if f[1] and not f[2] and not f[3] and not f[4]:
            self._music_hold_action = None
            self._music_vol_frames += 1
            self._gesture_state = f"Громкость: {int(round(self.current_volume * 100))}%"

            if self.volume and self._music_vol_frames >= 3:
                if not self._music_vol_synced:
                    self.sync_system_volume()
                    self._music_vol_synced = True

                target = self.pinch_dist(lm) / (self.hand_size(lm) * 1.2)
                target = float(np.clip(target, 0.0, 1.0))
                self.current_volume = (
                    self.current_volume * (1.0 - self.music_smooth_alpha)
                    + target * self.music_smooth_alpha
                )
                try:
                    self.volume.SetMasterVolumeLevelScalar(self.current_volume, None)
                except Exception:
                    pass

                p1 = (int(lm[TIP.THUMB_TIP].x * w), int(lm[TIP.THUMB_TIP].y * h))
                p2 = (int(lm[TIP.INDEX_FINGER_TIP].x * w), int(lm[TIP.INDEX_FINGER_TIP].y * h))
                vol_color = self._bgr("music_vol")
                cv2.line(frame, p1, p2, vol_color, 3)
                cv2.putText(
                    frame,
                    f"Vol: {int(round(self.current_volume * 100))}%",
                    (wrist_x - 50, wrist_y - 50),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.95,
                    vol_color,
                    2,
                )
        else:
            self._music_vol_frames = 0
            self._music_vol_synced = False

            action = None
            if f[0] and f[4] and not f[1] and not f[2] and not f[3]:
                action = "prev"
            elif f[1] and f[2] and not f[3] and not f[4]:
                action = "next"
            elif all(f[1:]):
                action = "play"

            if action and (now - self.last_music_action) > self.music_cooldown:
                if self._music_hold_action != action:
                    self._music_hold_action = action
                    self._music_hold_start = now

                elapsed = now - self._music_hold_start
                hold_needed = max(0.05, self.gesture_hold_sec)

                if elapsed >= hold_needed:
                    self.last_music_action = now
                    self._music_hold_action = None
                    win_input.press_media_key(action)
                    self._music_feedback_text = action.upper()
                    self._music_feedback_until = now + 0.6
                    self._gesture_state = f"Музыка: {action.upper()}"
                else:
                    self._gesture_state = f"Удержание: {action.upper()}"
                    self._draw_hold_progress(frame, action.upper(), elapsed / hold_needed, wrist_x, wrist_y)
            else:
                self._music_hold_action = None
                self._gesture_state = "Зона музыки (ожидание жеста)"

            if now < self._music_feedback_until and self._music_feedback_text:
                cv2.putText(
                    frame,
                    self._music_feedback_text,
                    (wrist_x - 50, wrist_y - 50),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    1.3,
                    self._bgr("music_cmd"),
                    3,
                )

    def _handle_documents(self, lm, f: list[bool], frame, w: int, h: int, now: float):
        self._active_mode = "DOCS"
        size = self.hand_size(lm)
        wrist_x = int(lm[TIP.WRIST].x * w)
        wrist_y = lm[TIP.WRIST].y

        if self.is_cross_gesture(lm, size):
            self._scroll_frames += 1
            if self._scroll_frames >= 2:
                if self.scroll_prev is not None:
                    dy = wrist_y - self.scroll_prev
                    if abs(dy) > 0.004:
                        self.scroll_accum += dy
                        if abs(self.scroll_accum) > 0.04:
                            win_input.mouse_scroll(-int(self.scroll_accum / self.scroll_sensitivity))
                            self.scroll_accum = 0.0
                    else:
                        self.scroll_accum = 0.0
                self.scroll_prev = wrist_y
            self.zoom_anchor = None
            self._gesture_state = "Документы: SCROLL"
            cv2.putText(
                frame,
                "SCROLL",
                (wrist_x - 50, int(wrist_y * h) - 50),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.95,
                self._bgr("docs_scroll"),
                2,
            )

        elif f[1] and not f[2] and not f[3] and not f[4]:
            d = self.pinch_dist(lm) / size
            if self.zoom_anchor is None:
                self.zoom_anchor = d
            if (now - self.last_zoom) > self.zoom_cooldown:
                if d > self.zoom_anchor + self.zoom_threshold:
                    win_input.send_zoom(zoom_in=True)
                    self.last_zoom = now
                    self.zoom_anchor = d
                elif d < self.zoom_anchor - self.zoom_threshold:
                    win_input.send_zoom(zoom_in=False)
                    self.last_zoom = now
                    self.zoom_anchor = d
            self.scroll_prev = None
            self.scroll_accum = 0.0
            self._scroll_frames = 0
            self._gesture_state = "Документы: ZOOM"
            cv2.putText(
                frame,
                "ZOOM",
                (wrist_x - 50, int(wrist_y * h) - 50),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.95,
                self._bgr("docs_zoom"),
                2,
            )
        else:
            self.scroll_prev = None
            self.scroll_accum = 0.0
            self._scroll_frames = 0
            self.zoom_anchor = None
            self._gesture_state = "Зона документов (ожидание жеста)"
