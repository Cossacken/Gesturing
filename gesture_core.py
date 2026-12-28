import cv2
import mediapipe as mp
import pyautogui
import numpy as np
import time
import threading
from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
from comtypes import CLSCTX_ALL

TIP = mp.solutions.hands.HandLandmark
SCREEN_W, SCREEN_H = pyautogui.size()
pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0


class GestureController:
    def __init__(self):
        # --- ВКЛЮЧЕНИЕ МОДУЛЕЙ (ЧЕКБОКСЫ) ---
        self.enable_mouse = True
        self.enable_music = True
        self.enable_docs = True

        # --- ОБЩИЕ НАСТРОЙКИ ---
        self.X_ZONE = 0.5
        self.Y_ZONE = 0.5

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
            "drag": (255, 23, 50),
            "alt_tab": (255, 23, 50),
            "music_vol": (234, 255, 0),
            "music_cmd": (234, 255, 0),
            "docs_scroll": (234, 255, 0),
            "docs_zoom": (234, 255, 0),
        }

        # Внутренние переменные
        self.running = False
        self.thread = None
        self.cap = None
        self.latest_frame = None
        self._frame_lock = threading.Lock()

        # Состояния музыки и документов
        self.last_music_action = 0.0
        self.last_zoom = 0.0
        self.scroll_prev = None
        self.scroll_accum = 0.0
        self.zoom_anchor = None

        # Состояния курсора
        self.mouse_active = False
        self.mouse_smooth = None
        self.last_cursor_pos = None
        self.index_state = False
        self.index_candidate = None
        self.index_candidate_frames = 0
        self.index_down_time = None
        self.middle_was_up = False
        self.drag_on = False
        self.last_click = 0.0
        self.switch_prev = {}
        self.last_switch = 0.0

        try:
            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            self.volume = interface.QueryInterface(IAudioEndpointVolume)
        except Exception as e:
            print(f"Ошибка инициализации звука: {e}")
            self.volume = None

    def _bgr(self, key):
        """Переводит цвет из self.colors (RGB/RGBA) в кортеж BGR (B, G, R) для OpenCV."""
        col = self.colors.get(key, (0, 253, 255))
        r, g, b = col[0], col[1], col[2]
        return (int(b), int(g), int(r))

    def get_telemetry(self):
        """Возвращает текущее состояние контроллера для отображения в интерфейсе."""
        mode = "IDLE"
        gesture_state = "Ожидание жеста"

        if self.enable_mouse and self.mouse_active:
            mode = "CURSOR"
            if self.drag_on:
                gesture_state = "DRAG (зажата ЛКМ)"
            elif not self.index_state:
                gesture_state = "CLICK / жест пальцев"
            else:
                gesture_state = "MOVE (наведение)"
        elif self.enable_music or self.enable_docs:
            gesture_state = "Готов (поднимите руку выше линии)"

        return {
            "running": self.running,
            "mode": mode,
            "mouse_active": self.mouse_active,
            "gesture_state": gesture_state,
            "sensitivity": self.mouse_sensitivity,
            "volume_pct": int(round(self.current_volume * 100)),
            "enable_mouse": self.enable_mouse,
            "enable_music": self.enable_music,
            "enable_docs": self.enable_docs,
        }

    def get_pad_bounds(self):
        half = float(np.clip(self.pad_size, 0.25, 0.96)) / 2.0
        center = 0.5
        return center - half, center + half, center - half, center + half

    def release_drag(self):
        if self.drag_on:
            try:
                pyautogui.mouseUp(button="left")
            except Exception:
                pass
            self.drag_on = False
        self.index_down_time = None

    def reset_mouse_state(self):
        self.release_drag()
        self.mouse_active = False
        self.mouse_smooth = None
        self.last_cursor_pos = None
        self.index_state = False
        self.index_candidate = None
        self.index_candidate_frames = 0
        self.index_down_time = None
        self.middle_was_up = False

    def fingers_up(self, lm):
        def up(tip, pip):
            return lm[tip].y < lm[pip].y
        return [
            lm[TIP.THUMB_TIP].x > lm[TIP.THUMB_IP].x,
            up(TIP.INDEX_FINGER_TIP, TIP.INDEX_FINGER_PIP),
            up(TIP.MIDDLE_FINGER_TIP, TIP.MIDDLE_FINGER_PIP),
            up(TIP.RING_FINGER_TIP, TIP.RING_FINGER_PIP),
            up(TIP.PINKY_TIP, TIP.PINKY_PIP),
        ]

    def hand_size(self, lm):
        return max(
            float(np.hypot(
                lm[TIP.WRIST].x - lm[TIP.MIDDLE_FINGER_MCP].x,
                lm[TIP.WRIST].y - lm[TIP.MIDDLE_FINGER_MCP].y
            )),
            1e-5
        )

    def pinch_dist(self, lm):
        return float(np.hypot(
            lm[TIP.THUMB_TIP].x - lm[TIP.INDEX_FINGER_TIP].x,
            lm[TIP.THUMB_TIP].y - lm[TIP.INDEX_FINGER_TIP].y
        ))

    def is_cross_gesture(self, lm, size):
        d1 = np.hypot(lm[TIP.THUMB_TIP].x - lm[TIP.INDEX_FINGER_TIP].x,
                      lm[TIP.THUMB_TIP].y - lm[TIP.INDEX_FINGER_TIP].y)
        d2 = np.hypot(lm[TIP.INDEX_FINGER_TIP].x - lm[TIP.MIDDLE_FINGER_TIP].x,
                      lm[TIP.INDEX_FINGER_TIP].y - lm[TIP.MIDDLE_FINGER_TIP].y)
        tips_close = (d1 + d2) / (2 * size) < 0.5
        ring_down = lm[TIP.RING_FINGER_TIP].y > lm[TIP.RING_FINGER_PIP].y
        pinky_down = lm[TIP.PINKY_TIP].y > lm[TIP.PINKY_PIP].y
        return tips_close and ring_down and pinky_down

    def is_activation_gesture(self, lm, size):
        d = np.hypot(lm[TIP.THUMB_TIP].x - lm[TIP.PINKY_TIP].x,
                     lm[TIP.THUMB_TIP].y - lm[TIP.PINKY_TIP].y)
        f = self.fingers_up(lm)
        return (d / size < 0.6) and f[1] and f[2] and f[3]

    def is_switch_gesture(self, lm, f, size):
        pinky_up = f[4]
        others_down = not f[1] and not f[2] and not f[3]
        thumb_out = np.hypot(
            lm[TIP.THUMB_TIP].x - lm[TIP.INDEX_FINGER_MCP].x,
            lm[TIP.THUMB_TIP].y - lm[TIP.INDEX_FINGER_MCP].y
        ) / size > 0.45
        return pinky_up and others_down and thumb_out

    def get_latest_frame(self):
        with self._frame_lock:
            if self.latest_frame is None:
                return None
            return self.latest_frame.copy()

    def start(self):
        if not self.running:
            self.running = True
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()

    def stop(self):
        self.running = False
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=2.0)
        self.reset_mouse_state()
        with self._frame_lock:
            self.latest_frame = None

    def _run(self):
        self.cap = cv2.VideoCapture(0)
        self.cap.set(cv2.CAP_PROP_FPS, 60)
        hands = mp.solutions.hands.Hands(
            max_num_hands=2,
            model_complexity=1,
            min_detection_confidence=0.7,
            min_tracking_confidence=0.6
        )
        draw = mp.solutions.drawing_utils

        try:
            while self.running and self.cap.isOpened():
                ok, frame = self.cap.read()
                if not ok:
                    break
                frame = cv2.flip(frame, 1)
                h, w = frame.shape[:2]
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                res = hands.process(rgb)

                if not self.enable_mouse:
                    self.reset_mouse_state()

                if self.enable_music or self.enable_docs:
                    if self.enable_music and self.enable_docs:
                        cv2.line(
                            frame,
                            (int(w * self.X_ZONE), 0),
                            (int(w * self.X_ZONE), h),
                            self._bgr("x_zone"),
                            2
                        )
                    cv2.line(
                        frame,
                        (0, int(h * self.Y_ZONE)),
                        (w, int(h * self.Y_ZONE)),
                        self._bgr("y_zone"),
                        1
                    )
                    if self.enable_music:
                        cv2.putText(
                            frame,
                            "MUSIC",
                            (20, h - 20),
                            cv2.FONT_HERSHEY_SIMPLEX,
                            0.9,
                            self._bgr("zone_labels"),
                            2
                        )
                    if self.enable_docs:
                        cv2.putText(
                            frame,
                            "DOCUMENTS",
                            (w - 220, h - 20),
                            cv2.FONT_HERSHEY_SIMPLEX,
                            0.9,
                            self._bgr("zone_labels"),
                            2
                        )

                pad_l, pad_r, pad_t, pad_b = self.get_pad_bounds()
                if self.enable_mouse:
                    cv2.rectangle(
                        frame,
                        (int(w * pad_l), int(h * pad_t)),
                        (int(w * pad_r), int(h * pad_b)),
                        self._bgr("pad_rect"),
                        2
                    )

                if res.multi_hand_landmarks:
                    detected_hands = []
                    for i, hand in enumerate(res.multi_hand_landmarks):
                        label = res.multi_handedness[i].classification[0].label if res.multi_handedness else f"Hand_{i}"
                        draw.draw_landmarks(frame, hand, mp.solutions.hands.HAND_CONNECTIONS)
                        lm = hand.landmark
                        detected_hands.append({
                            "label": label,
                            "lm": lm,
                            "f": self.fingers_up(lm),
                            "size": self.hand_size(lm),
                        })

                    if self.enable_mouse:
                        activator_idx = None
                        for idx, item in enumerate(detected_hands):
                            if self.is_activation_gesture(item["lm"], item["size"]):
                                activator_idx = idx
                                break

                        if activator_idx is not None:
                            self.mouse_active = True
                            cv2.putText(
                                frame,
                                f"CURSOR ACTIVE  sens x{self.mouse_sensitivity:.1f}",
                                (20, 40),
                                cv2.FONT_HERSHEY_SIMPLEX,
                                0.9,
                                self._bgr("cursor_active"),
                                2
                            )
                            self._handle_window_switch(detected_hands, frame)

                            if len(detected_hands) >= 2:
                                other_idx = 1 if activator_idx == 0 else 0
                                pointer_hand = detected_hands[other_idx]
                            else:
                                pointer_hand = detected_hands[activator_idx]

                            self._handle_mouse(pointer_hand, frame, w, h, pad_l, pad_r, pad_t, pad_b)
                        else:
                            self.reset_mouse_state()

                    for item in detected_hands:
                        if self.enable_mouse and self.mouse_active:
                            continue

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
                                0.9,
                                self._bgr("raise_hand"),
                                2
                            )
                            continue

                        if hand_x < self.X_ZONE and self.enable_music:
                            self._handle_music(lm, f, frame, w, h)
                        elif hand_x >= self.X_ZONE and self.enable_docs:
                            self._handle_documents(lm, f, frame, w, h)
                else:
                    self.reset_mouse_state()

                with self._frame_lock:
                    self.latest_frame = frame
        finally:
            self.reset_mouse_state()
            if self.cap:
                self.cap.release()
                self.cap = None
            hands.close()

    def _update_index_debounced(self, raw_up, required_frames=2):
        if raw_up == self.index_state:
            self.index_candidate = None
            self.index_candidate_frames = 0
            return self.index_state, False

        if self.index_candidate == raw_up:
            self.index_candidate_frames += 1
        else:
            self.index_candidate = raw_up
            self.index_candidate_frames = 1

        if self.index_candidate_frames >= required_frames:
            self.index_state = raw_up
            self.index_candidate = None
            self.index_candidate_frames = 0
            return self.index_state, True

        return self.index_state, False

    def _handle_window_switch(self, detected_hands, frame):
        now = time.time()
        for item in detected_hands:
            label = item["label"]
            lm_s = item["lm"]
            f_s = item["f"]
            size_s = item["size"]

            shown = self.is_switch_gesture(lm_s, f_s, size_s)
            prev = self.switch_prev.get(label, False)

            if shown and not prev and now - self.last_switch > 1.0:
                hand_x = sum(p.x for p in lm_s) / len(lm_s)
                if hand_x > 0.5:
                    pyautogui.hotkey("alt", "tab")
                    cv2.putText(
                        frame,
                        "ALT+TAB",
                        (20, 120),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        1.0,
                        self._bgr("alt_tab"),
                        2
                    )
                else:
                    pyautogui.hotkey("alt", "shift", "tab")
                    cv2.putText(
                        frame,
                        "ALT+SHIFT+TAB",
                        (20, 120),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        1.0,
                        self._bgr("alt_tab"),
                        2
                    )
                self.last_switch = now

            self.switch_prev[label] = shown

    def _handle_mouse(self, pointer_hand, frame, w, h, pad_l, pad_r, pad_t, pad_b):
        lm = pointer_hand["lm"]
        f = pointer_hand["f"]
        now = time.time()

        if not f[3] and not f[4]:
            tx, ty = lm[TIP.THUMB_TIP].x, lm[TIP.THUMB_TIP].y
            if self.mouse_smooth is None:
                self.mouse_smooth = (tx, ty)

            dist = float(np.hypot(tx - self.mouse_smooth[0], ty - self.mouse_smooth[1]))
            speed_factor = float(np.clip(dist * 18.0, 0.15, 0.85))
            sens_boost = float(np.clip(0.8 + (self.mouse_sensitivity - 1.0) * 0.25, 0.75, 1.35))
            alpha = float(np.clip(speed_factor * sens_boost, 0.15, 0.90))

            self.mouse_smooth = (
                self.mouse_smooth[0] * (1.0 - alpha) + tx * alpha,
                self.mouse_smooth[1] * (1.0 - alpha) + ty * alpha,
            )

            nx = (self.mouse_smooth[0] - pad_l) / max(pad_r - pad_l, 1e-4)
            ny = (self.mouse_smooth[1] - pad_t) / max(pad_b - pad_t, 1e-4)

            nx = 0.5 + (nx - 0.5) * self.mouse_sensitivity
            ny = 0.5 + (ny - 0.5) * self.mouse_sensitivity

            target_x = float(np.clip(nx, 0.0, 1.0)) * SCREEN_W
            target_y = float(np.clip(ny, 0.0, 1.0)) * SCREEN_H

            if self.last_cursor_pos is None:
                self.last_cursor_pos = (target_x, target_y)

            move_dist = float(np.hypot(target_x - self.last_cursor_pos[0], target_y - self.last_cursor_pos[1]))
            if move_dist >= self.deadzone_px or self.drag_on:
                self.last_cursor_pos = (target_x, target_y)

            idx_up, idx_changed = self._update_index_debounced(bool(f[1]), required_frames=2)

            if idx_changed and not idx_up:
                self.index_down_time = now

            if (
                not idx_up
                and not self.drag_on
                and self.index_down_time is not None
                and (now - self.index_down_time) >= self.drag_hold_threshold
                and (now - self.last_click) > self.click_debounce
            ):
                pyautogui.mouseDown(button="left")
                self.drag_on = True

            if idx_changed and idx_up:
                if self.drag_on:
                    pyautogui.mouseUp(button="left")
                    self.drag_on = False
                    self.last_click = now
                elif self.index_down_time is not None and (now - self.last_click) > self.click_debounce:
                    pyautogui.mouseDown(button="left")
                    time.sleep(0.025)
                    pyautogui.mouseUp(button="left")
                    self.last_click = now
                self.index_down_time = None

            if idx_up or self.drag_on:
                pyautogui.moveTo(self.last_cursor_pos[0], self.last_cursor_pos[1], duration=0)

            if self.drag_on:
                status_text = "DRAG"
                status_color = self._bgr("drag")
            elif idx_up:
                status_text = "MOVE"
                status_color = self._bgr("move")
            else:
                status_text = "CLICK"
                status_color = self._bgr("click")

            cv2.putText(frame, status_text, (20, 80), cv2.FONT_HERSHEY_SIMPLEX, 1.0, status_color, 2)
            cv2.circle(frame, (int(tx * w), int(ty * h)), 8, self._bgr("move"), -1)

            if self.middle_was_up and not f[2] and (now - self.last_click) > self.click_debounce:
                pyautogui.click(button="right")
                self.last_click = now

            self.middle_was_up = bool(f[2])
        else:
            self.release_drag()
            self.mouse_smooth = None
            self.last_cursor_pos = None
            self.index_state = False
            self.index_candidate = None
            self.index_candidate_frames = 0
            self.index_down_time = None
            self.middle_was_up = False

    def _handle_music(self, lm, f, frame, w, h):
        if f[1] and not f[2] and not f[3] and not f[4]:
            if self.volume:
                target = self.pinch_dist(lm) / (self.hand_size(lm) * 1.2)
                target = float(np.clip(target, 0.0, 1.0))
                self.current_volume = self.current_volume * (1 - self.music_smooth_alpha) + target * self.music_smooth_alpha
                self.volume.SetMasterVolumeLevelScalar(self.current_volume, None)

                p1 = (int(lm[TIP.THUMB_TIP].x * w), int(lm[TIP.THUMB_TIP].y * h))
                p2 = (int(lm[TIP.INDEX_FINGER_TIP].x * w), int(lm[TIP.INDEX_FINGER_TIP].y * h))
                vol_color = self._bgr("music_vol")
                cv2.line(frame, p1, p2, vol_color, 3)
                cv2.putText(
                    frame,
                    f"Vol: {int(self.current_volume * 100)}%",
                    (int(lm[TIP.WRIST].x * w) - 50, int(lm[TIP.WRIST].y * h) - 50),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    1,
                    vol_color,
                    2
                )
        else:
            now = time.time()
            if now - self.last_music_action > self.music_cooldown:
                action = None
                if f[0] and f[4] and not f[1] and not f[2] and not f[3]:
                    action = "prev"
                elif f[1] and f[2] and not f[3] and not f[4]:
                    action = "next"
                elif all(f[1:]):
                    action = "play"

                if action:
                    self.last_music_action = now
                    pyautogui.press({"play": "playpause", "next": "nexttrack", "prev": "prevtrack"}[action])
                    cv2.putText(
                        frame,
                        action.upper(),
                        (int(lm[TIP.WRIST].x * w) - 50, int(lm[TIP.WRIST].y * h) - 50),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        1.5,
                        self._bgr("music_cmd"),
                        3
                    )

    def _handle_documents(self, lm, f, frame, w, h):
        size = self.hand_size(lm)
        wrist_y = lm[TIP.WRIST].y
        now = time.time()

        if self.is_cross_gesture(lm, size):
            if self.scroll_prev is not None:
                dy = wrist_y - self.scroll_prev
                if abs(dy) > 0.004:
                    self.scroll_accum += dy
                    if abs(self.scroll_accum) > 0.04:
                        pyautogui.scroll(-int(self.scroll_accum / self.scroll_sensitivity))
                        self.scroll_accum = 0.0
                else:
                    self.scroll_accum = 0.0
            self.scroll_prev = wrist_y
            self.zoom_anchor = None
            cv2.putText(
                frame,
                "SCROLL",
                (int(lm[TIP.WRIST].x * w) - 50, int(wrist_y * h) - 50),
                cv2.FONT_HERSHEY_SIMPLEX,
                1,
                self._bgr("docs_scroll"),
                2
            )

        elif f[1] and not f[2] and not f[3] and not f[4]:
            d = self.pinch_dist(lm) / size
            if self.zoom_anchor is None:
                self.zoom_anchor = d
            if now - self.last_zoom > self.zoom_cooldown:
                if d > self.zoom_anchor + self.zoom_threshold:
                    pyautogui.hotkey('ctrl', '=')
                    self.last_zoom = now
                    self.zoom_anchor = d
                elif d < self.zoom_anchor - self.zoom_threshold:
                    pyautogui.hotkey('ctrl', '-')
                    self.last_zoom = now
                    self.zoom_anchor = d
            self.scroll_prev = None
            cv2.putText(
                frame,
                "ZOOM",
                (int(lm[TIP.WRIST].x * w) - 50, int(wrist_y * h) - 50),
                cv2.FONT_HERSHEY_SIMPLEX,
                1,
                self._bgr("docs_zoom"),
                2
            )
        else:
            self.scroll_prev = None
            self.scroll_accum = 0.0
            self.zoom_anchor = None