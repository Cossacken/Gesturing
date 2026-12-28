import ctypes
from types import SimpleNamespace
import time
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from gesture_core import GestureController, TIP, _BoolDebouncer
import win_input


def _pt(x: float, y: float, z: float = 0.0):
    return SimpleNamespace(x=float(x), y=float(y), z=float(z))


def _mirror_landmarks(lm: list) -> list:
    """Зеркально отражает кисть по оси X (проверка инвариантности к левой/правой руке)."""
    return [_pt(1.0 - p.x, p.y, p.z) for p in lm]


def _build_hand_landmarks(
    *,
    thumb_out: bool = True,
    thumb_xy: tuple[float, float] | None = None,
    index_mode: str = "up",
    middle_mode: str = "up",
    ring_mode: str = "down",
    pinky_mode: str = "down",
    pinky_touch_thumb: bool = False,
    dx: float = 0.0,
    dy: float = 0.0,
    left_hand: bool = False,
) -> list:
    """Генерирует 21 синтетическую точку MediaPipe HandLandmark для тестов.

    Режимы пальцев:
      - "up": выпрямленный палец вверх
      - "foreshortened": поднят вверх, но перспективно укорочен к камере
      - "foreshortened_tilted": перспективно укорочен + лёгкий боковой наклон
      - "jitter_down": микро-шум 1–2 px ниже PIP (внутри зоны гистерезиса)
      - "shallow_down": умеренное опускание ниже PIP
      - "down": уверенное сгибание/кивок вниз
      - "slightly_up": лёгкое непроизвольное приподнимание (например, безымянного)
      - "sideways_curled": боковая кисть с поджатым к запястью кончиком (tip.y < pip.y, но палец согнут)
    """
    lm = [_pt(0.5, 0.5) for _ in range(21)]

    wx, wy = 0.50 + dx, 0.80 + dy
    lm[TIP.WRIST] = _pt(wx, wy)

    # Основания (MCP) четырёх пальцев (size = dist(WRIST, MIDDLE_MCP) == 0.20)
    lm[TIP.INDEX_FINGER_MCP] = _pt(wx - 0.05, wy - 0.19)
    lm[TIP.MIDDLE_FINGER_MCP] = _pt(wx + 0.00, wy - 0.20)
    lm[TIP.RING_FINGER_MCP] = _pt(wx + 0.05, wy - 0.19)
    lm[TIP.PINKY_MCP] = _pt(wx + 0.09, wy - 0.17)

    # Большой палец
    lm[TIP.THUMB_CMC] = _pt(wx - 0.06, wy - 0.05)
    lm[TIP.THUMB_MCP] = _pt(wx - 0.10, wy - 0.11)
    if thumb_out:
        lm[TIP.THUMB_IP] = _pt(wx - 0.14, wy - 0.17)
        tx, ty = thumb_xy if thumb_xy is not None else (wx - 0.18, wy - 0.22)
        lm[TIP.THUMB_TIP] = _pt(tx, ty)
    else:
        lm[TIP.THUMB_IP] = _pt(wx - 0.07, wy - 0.15)
        tx, ty = thumb_xy if thumb_xy is not None else (wx - 0.04, wy - 0.16)
        lm[TIP.THUMB_TIP] = _pt(tx, ty)

    def _set_finger(mcp_idx, pip_idx, dip_idx, tip_idx, mode: str):
        mcp = lm[mcp_idx]
        if mode == "up":
            pip = _pt(mcp.x, mcp.y - 0.11)
            dip = _pt(mcp.x, mcp.y - 0.18)
            tip = _pt(mcp.x, mcp.y - 0.25)
        elif mode == "foreshortened":
            # Перспективно укороченный палец: tip чуть выше pip,
            # dist(tip, wrist)/dist(pip, wrist) ≈ 1.02 (< 1.04!),
            # dist(tip, mcp)/dist(pip, mcp) ≈ 1.05 (< 1.06!).
            pip = _pt(mcp.x, mcp.y - 0.10)
            dip = _pt(mcp.x, mcp.y - 0.103)
            tip = _pt(mcp.x, mcp.y - 0.105)
        elif mode == "foreshortened_tilted":
            # Лёгкий боковой наклон + перспективное укорочение:
            # tip чуть выше pip, но смещён к центру кисти (d_tip_w/d_pip_w ≈ 0.99).
            lm[mcp_idx] = _pt(wx + 0.04, wy - 0.18)
            mcp = lm[mcp_idx]
            pip = _pt(mcp.x + 0.03, mcp.y - 0.10)
            dip = _pt(mcp.x + 0.02, mcp.y - 0.104)
            tip = _pt(mcp.x + 0.015, mcp.y - 0.108)
        elif mode == "slightly_up":
            # Лёгкое непроизвольное приподнимание безымянного пальца:
            # проходит базовый fingers_up (tip.y < pip.y, d_tip_w ≈ 1.08*d_pip_w),
            # но ниже порога «явно выпрямленного вверх» безымянного.
            pip = _pt(mcp.x, mcp.y - 0.09)
            dip = _pt(mcp.x, mcp.y - 0.105)
            tip = _pt(mcp.x, mcp.y - 0.115)
        elif mode == "jitter_down":
            # 1–2 px ниже PIP (drop_norm = 0.015 < 0.03), внутри гистерезиса
            pip = _pt(mcp.x, mcp.y - 0.10)
            dip = _pt(mcp.x, mcp.y - 0.099)
            tip = _pt(mcp.x, mcp.y - 0.097)
        elif mode == "shallow_down":
            # Умеренное опускание (drop_norm = 0.075 >= 0.03, < 0.12)
            pip = _pt(mcp.x, mcp.y - 0.10)
            dip = _pt(mcp.x, mcp.y - 0.092)
            tip = _pt(mcp.x, mcp.y - 0.085)
        elif mode == "down":
            # Чёткий кивок/сгибание вниз (drop_norm = 0.30 >= 0.12, d_tip_w/d_pip_w ≈ 0.80)
            pip = _pt(mcp.x, mcp.y - 0.09)
            dip = _pt(mcp.x, mcp.y - 0.06)
            tip = _pt(mcp.x, mcp.y - 0.03)
        elif mode == "sideways_curled":
            # Боковая кисть, кончик поджат к ладони (tip.y < pip.y, но d_tip_w << d_pip_w)
            lm[mcp_idx] = _pt(wx - 0.12, wy - 0.12)
            mcp = lm[mcp_idx]
            pip = _pt(mcp.x - 0.08, mcp.y - 0.02)
            dip = _pt(mcp.x - 0.05, mcp.y - 0.025)
            tip = _pt(mcp.x - 0.02, mcp.y - 0.03)
        else:
            raise ValueError(f"Unknown finger mode: {mode}")

        lm[pip_idx] = pip
        lm[dip_idx] = dip
        lm[tip_idx] = tip

    _set_finger(
        TIP.INDEX_FINGER_MCP,
        TIP.INDEX_FINGER_PIP,
        TIP.INDEX_FINGER_DIP,
        TIP.INDEX_FINGER_TIP,
        index_mode,
    )
    _set_finger(
        TIP.MIDDLE_FINGER_MCP,
        TIP.MIDDLE_FINGER_PIP,
        TIP.MIDDLE_FINGER_DIP,
        TIP.MIDDLE_FINGER_TIP,
        middle_mode,
    )
    _set_finger(
        TIP.RING_FINGER_MCP,
        TIP.RING_FINGER_PIP,
        TIP.RING_FINGER_DIP,
        TIP.RING_FINGER_TIP,
        ring_mode,
    )
    _set_finger(
        TIP.PINKY_MCP,
        TIP.PINKY_PIP,
        TIP.PINKY_DIP,
        TIP.PINKY_TIP,
        pinky_mode,
    )

    if pinky_touch_thumb:
        lm[TIP.THUMB_TIP] = _pt(wx + 0.02, wy - 0.12)
        lm[TIP.PINKY_PIP] = _pt(wx + 0.06, wy - 0.14)
        lm[TIP.PINKY_DIP] = _pt(wx + 0.04, wy - 0.13)
        lm[TIP.PINKY_TIP] = _pt(wx + 0.03, wy - 0.11)

    return _mirror_landmarks(lm) if left_hand else lm


def _make_controller() -> GestureController:
    with patch.object(GestureController, "_init_audio", return_value=None):
        ctrl = GestureController()
    ctrl.running = True
    ctrl.camera_status = "RUNNING"
    ctrl.mouse_active = True
    return ctrl


class TestWinInputRightClick(unittest.TestCase):
    def tearDown(self):
        with patch.object(win_input, "_send_inputs", return_value=1):
            win_input.cancel_pending_clicks(release=False)

    def test_input_struct_size_x64(self):
        self.assertEqual(ctypes.sizeof(win_input.INPUT), 40)

    def test_right_click_splits_down_and_up_non_blocking(self):
        recorded: list[tuple[float, list[int]]] = []

        def fake_send(items):
            recorded.append((time.perf_counter(), [int(item.mi.dwFlags) for item in items]))
            return len(items)

        with patch.object(win_input, "_send_inputs", side_effect=fake_send):
            t0 = time.perf_counter()
            win_input.mouse_click("right", hold_sec=0.025)
            elapsed_call = time.perf_counter() - t0

            # Не блокирует CV-поток
            self.assertLess(elapsed_call, 0.015)
            self.assertTrue(win_input.is_click_pending("right"))
            self.assertEqual(len(recorded), 1)
            self.assertEqual(recorded[0][1], [win_input.MOUSEEVENTF_RIGHTDOWN])

            # Ждём отложенный RIGHTUP
            deadline = time.perf_counter() + 0.30
            while len(recorded) < 2 and time.perf_counter() < deadline:
                time.sleep(0.005)

            self.assertEqual(len(recorded), 2)
            self.assertEqual(recorded[1][1], [win_input.MOUSEEVENTF_RIGHTUP])
            self.assertGreaterEqual(recorded[1][0] - recorded[0][0], 0.015)
            self.assertFalse(win_input.is_click_pending("right"))

    def test_cancel_pending_clicks_releases_once(self):
        flags_sent: list[list[int]] = []

        def fake_send(items):
            flags_sent.append([int(item.mi.dwFlags) for item in items])
            return len(items)

        with patch.object(win_input, "_send_inputs", side_effect=fake_send):
            win_input.mouse_click("right", hold_sec=0.04)
            self.assertTrue(win_input.is_click_pending("right"))
            win_input.cancel_pending_clicks(release=True)
            self.assertFalse(win_input.is_click_pending("right"))

            time.sleep(0.06)
            self.assertEqual(
                flags_sent,
                [[win_input.MOUSEEVENTF_RIGHTDOWN], [win_input.MOUSEEVENTF_RIGHTUP]],
            )

    def test_left_click_default_is_immediate(self):
        flags_sent: list[list[int]] = []

        def fake_send(items):
            flags_sent.append([int(item.mi.dwFlags) for item in items])
            return len(items)

        with patch.object(win_input, "_send_inputs", side_effect=fake_send):
            win_input.mouse_click("left")
            self.assertFalse(win_input.is_click_pending("left"))
            self.assertEqual(
                flags_sent,
                [[win_input.MOUSEEVENTF_LEFTDOWN, win_input.MOUSEEVENTF_LEFTUP]],
            )

    def test_rapid_back_to_back_right_clicks_remain_balanced(self):
        flags_sent: list[list[int]] = []

        def fake_send(items):
            flags_sent.append([int(item.mi.dwFlags) for item in items])
            return len(items)

        with patch.object(win_input, "_send_inputs", side_effect=fake_send):
            win_input.mouse_click("right", hold_sec=0.03)
            win_input.mouse_click("right", hold_sec=0.02)

            deadline = time.perf_counter() + 0.30
            while len(flags_sent) < 4 and time.perf_counter() < deadline:
                time.sleep(0.005)

            self.assertEqual(
                flags_sent,
                [
                    [win_input.MOUSEEVENTF_RIGHTDOWN],
                    [win_input.MOUSEEVENTF_RIGHTUP],
                    [win_input.MOUSEEVENTF_RIGHTDOWN],
                    [win_input.MOUSEEVENTF_RIGHTUP],
                ],
            )
            self.assertFalse(win_input.is_click_pending("right"))


class TestFingersUpGeometry(unittest.TestCase):
    def setUp(self):
        self.ctrl = _make_controller()

    def test_foreshortened_middle_finger_detected_for_both_hands(self):
        for left_hand in (False, True):
            for mid_mode in ("up", "foreshortened", "foreshortened_tilted"):
                lm = _build_hand_landmarks(
                    index_mode="up",
                    middle_mode=mid_mode,
                    ring_mode="down",
                    pinky_mode="down",
                    left_hand=left_hand,
                )
                f = self.ctrl.fingers_up(lm)
                self.assertTrue(f[1], f"index should be up (left={left_hand}, mid={mid_mode})")
                self.assertTrue(f[2], f"middle should be up (left={left_hand}, mid={mid_mode})")
                self.assertFalse(f[3], f"ring should be down (left={left_hand}, mid={mid_mode})")
                self.assertFalse(f[4], f"pinky should be down (left={left_hand}, mid={mid_mode})")

    def test_curled_and_sideways_curled_middle_finger_is_false(self):
        for left_hand in (False, True):
            for mid_mode in ("down", "shallow_down", "sideways_curled"):
                lm = _build_hand_landmarks(
                    index_mode="up",
                    middle_mode=mid_mode,
                    ring_mode="down",
                    pinky_mode="down",
                    left_hand=left_hand,
                )
                f = self.ctrl.fingers_up(lm)
                self.assertFalse(f[2], f"middle should be False (left={left_hand}, mid={mid_mode})")

    def test_activation_and_switch_gestures_both_hands(self):
        for left_hand in (False, True):
            act_lm = _build_hand_landmarks(
                index_mode="up",
                middle_mode="up",
                ring_mode="up",
                pinky_mode="down",
                pinky_touch_thumb=True,
                left_hand=left_hand,
            )
            act_size = self.ctrl.hand_size(act_lm)
            act_f = self.ctrl.fingers_up(act_lm, size=act_size)
            self.assertTrue(self.ctrl.is_activation_gesture(act_lm, act_f, act_size))

            sw_lm = _build_hand_landmarks(
                thumb_out=True,
                index_mode="down",
                middle_mode="down",
                ring_mode="down",
                pinky_mode="up",
                left_hand=left_hand,
            )
            sw_size = self.ctrl.hand_size(sw_lm)
            sw_f = self.ctrl.fingers_up(sw_lm, size=sw_size)
            self.assertTrue(self.ctrl.is_switch_gesture(sw_lm, sw_f, sw_size))

    def test_music_and_docs_finger_masks_preserved(self):
        for left_hand in (False, True):
            # Только указательный (громкость музыки / масштаб документов)
            vol_lm = _build_hand_landmarks(
                index_mode="up",
                middle_mode="down",
                ring_mode="down",
                pinky_mode="down",
                left_hand=left_hand,
            )
            f_vol = self.ctrl.fingers_up(vol_lm)
            self.assertEqual(f_vol[1:], [True, False, False, False])

            # Виктория (следующий трек)
            next_lm = _build_hand_landmarks(
                index_mode="up",
                middle_mode="up",
                ring_mode="down",
                pinky_mode="down",
                left_hand=left_hand,
            )
            f_next = self.ctrl.fingers_up(next_lm)
            self.assertEqual(f_next[1:], [True, True, False, False])

            # Открытая ладонь (Play/Pause)
            play_lm = _build_hand_landmarks(
                index_mode="up",
                middle_mode="up",
                ring_mode="up",
                pinky_mode="up",
                left_hand=left_hand,
            )
            f_play = self.ctrl.fingers_up(play_lm)
            self.assertEqual(f_play[1:], [True, True, True, True])


class TestHandleMouseRMB(unittest.TestCase):
    def setUp(self):
        self.ctrl = _make_controller()
        self.frame = np.zeros((480, 640, 3), dtype=np.uint8)
        self.pad = self.ctrl.get_pad_bounds()

    def _step(self, lm, now: float):
        size = self.ctrl.hand_size(lm)
        pointer_hand = {
            "label": "Right",
            "score": 0.95,
            "lm": lm,
            "f": self.ctrl.fingers_up(lm, size=size),
            "size": size,
        }
        self.ctrl._handle_mouse(pointer_hand, self.frame, 640, 480, *self.pad, now)

    def _mock_win_input(self):
        return patch.multiple(
            win_input,
            get_target_rect=MagicMock(return_value=(0, 0, 1920, 1080)),
            move_mouse=MagicMock(),
            mouse_down=MagicMock(),
            mouse_up=MagicMock(),
            mouse_click=MagicMock(),
            is_click_pending=MagicMock(return_value=False),
            cancel_pending_clicks=MagicMock(),
        )

    def test_foreshortened_middle_arms_and_quick_nod_triggers_rmb_with_telemetry_and_hud(self):
        with self._mock_win_input():
            # 2 кадра с перспективно укороченным средним пальцем — взводим дебаунсер
            lm_up = _build_hand_landmarks(index_mode="up", middle_mode="foreshortened")
            self._step(lm_up, now=10.00)
            self._step(lm_up, now=10.05)
            self.assertEqual(win_input.mouse_click.call_count, 0)
            self.assertTrue(self.ctrl._middle_debouncer.state)

            move_calls_before = win_input.move_mouse.call_count

            # Быстрый 1-кадровый чёткий кивок средним пальцем -> срабатывает ПКМ
            lm_down = _build_hand_landmarks(index_mode="up", middle_mode="down")
            self._step(lm_down, now=10.10)

            win_input.mouse_click.assert_called_once_with("right")
            # В кадре срабатывания ПКМ move_mouse НЕ вызывается
            self.assertEqual(win_input.move_mouse.call_count, move_calls_before)

            # Телеметрия показывает RMB в течение ~0.4 с
            tel_during = self.ctrl.get_telemetry(now=10.20)
            self.assertEqual(tel_during["mode"], "CURSOR")
            self.assertIn("RMB", tel_during["gesture_state"])

            # На кадре нарисована индикация (ненулевые пиксели в области текста (20, 80))
            roi = self.frame[45:90, 15:140]
            self.assertGreater(int(roi.sum()), 0)

            # В окне удержания (10.13 < 10.10 + 0.06) move_mouse заморожен
            self._step(lm_up, now=10.13)
            self.assertEqual(win_input.move_mouse.call_count, move_calls_before)

            # После окна заморозки move_mouse возобновляется
            self._step(lm_up, now=10.20)
            self.assertGreater(win_input.move_mouse.call_count, move_calls_before)

            # После истечения 0.4 с телеметрия возвращается к MOVE
            tel_after = self.ctrl.get_telemetry(now=10.55)
            self.assertEqual(tel_after["gesture_state"], "MOVE (наведение)")

    def test_ring_finger_involuntary_lift_during_middle_bend_does_not_drop_rmb(self):
        with self._mock_win_input():
            lm_up = _build_hand_landmarks(index_mode="up", middle_mode="up", ring_mode="down")
            self._step(lm_up, now=20.00)
            self._step(lm_up, now=20.05)

            # При сгибании среднего пальца безымянный непроизвольно приподнимается (f[3] == True)
            lm_rmb_ring_lift = _build_hand_landmarks(
                index_mode="up",
                middle_mode="down",
                ring_mode="slightly_up",
                pinky_mode="down",
            )
            f_check = self.ctrl.fingers_up(lm_rmb_ring_lift)
            self.assertTrue(f_check[3], "test precondition: ring finger lifted to True")
            self.assertFalse(f_check[4], "test precondition: pinky stays down")

            self._step(lm_rmb_ring_lift, now=20.10)
            win_input.mouse_click.assert_called_once_with("right")
            self.assertIsNone(self.ctrl._pointer_lost_since)

    def test_hysteresis_blocks_tiny_jitter_but_allows_shallow_2frame_bend(self):
        with self._mock_win_input():
            lm_up = _build_hand_landmarks(index_mode="up", middle_mode="foreshortened")
            self._step(lm_up, now=30.00)
            self._step(lm_up, now=30.05)

            # Микро-дрожание прямо под линией PIP — НЕ должно давать ложный ПКМ
            lm_jitter = _build_hand_landmarks(index_mode="up", middle_mode="jitter_down")
            self._step(lm_jitter, now=30.10)
            self._step(lm_jitter, now=30.15)
            self._step(lm_jitter, now=30.20)
            self.assertEqual(win_input.mouse_click.call_count, 0)

            # Умеренное сгибание: 1 кадр недостаточно, 2 кадра -> ПКМ
            lm_shallow = _build_hand_landmarks(index_mode="up", middle_mode="shallow_down")
            self._step(lm_shallow, now=30.25)
            self.assertEqual(win_input.mouse_click.call_count, 0)
            self._step(lm_shallow, now=30.30)
            win_input.mouse_click.assert_called_once_with("right")

    def test_fast_hand_sweep_1frame_glitch_does_not_false_trigger_rmb(self):
        with self._mock_win_input():
            lm_up = _build_hand_landmarks(index_mode="up", middle_mode="up", dx=0.0)
            self._step(lm_up, now=40.00)
            self._step(lm_up, now=40.04)

            # Резкий рывок руки + 1-кадровый сбой среднего пальца -> не срабатывает
            lm_glitch = _build_hand_landmarks(index_mode="up", middle_mode="down", dx=0.10)
            self._step(lm_glitch, now=40.08)
            self.assertEqual(win_input.mouse_click.call_count, 0)

            # Следующий кадр снова вверх -> дебаунсер сбрасывается без ложного клика
            lm_recover = _build_hand_landmarks(index_mode="up", middle_mode="up", dx=0.11)
            self._step(lm_recover, now=40.12)
            self.assertEqual(win_input.mouse_click.call_count, 0)

    def test_closing_fist_does_not_fire_spurious_rmb(self):
        with self._mock_win_input():
            lm_up = _build_hand_landmarks(index_mode="up", middle_mode="up")
            self._step(lm_up, now=50.00)
            self._step(lm_up, now=50.05)

            # Пользователь сгибает одновременно указательный и средний (закрывает кулак / ЛКМ)
            lm_fist = _build_hand_landmarks(index_mode="down", middle_mode="down")
            self._step(lm_fist, now=50.10)
            self._step(lm_fist, now=50.15)
            self.assertEqual(win_input.mouse_click.call_count, 0)

    def test_single_hand_activation_never_enters_pointer_pose(self):
        with self._mock_win_input():
            act_lm = _build_hand_landmarks(
                index_mode="up",
                middle_mode="up",
                ring_mode="up",
                pinky_mode="down",
                pinky_touch_thumb=True,
            )
            self._step(act_lm, now=60.00)
            self._step(act_lm, now=60.05)
            self.assertEqual(win_input.move_mouse.call_count, 0)
            self.assertEqual(win_input.mouse_click.call_count, 0)

    def test_lmb_click_and_drag_not_broken_and_decoupled_from_rmb(self):
        with self._mock_win_input():
            lm_up = _build_hand_landmarks(index_mode="up", middle_mode="up")
            lm_idx_down = _build_hand_landmarks(index_mode="down", middle_mode="up")
            lm_mid_down = _build_hand_landmarks(index_mode="up", middle_mode="down")

            # Взводим указательный и средний
            self._step(lm_up, now=70.00)
            self._step(lm_up, now=70.05)

            # ЛКМ: 2 кадра вниз, затем 2 кадра вверх (< drag_hold_threshold)
            self._step(lm_idx_down, now=70.10)
            self._step(lm_idx_down, now=70.14)
            self._step(lm_up, now=70.18)
            self._step(lm_up, now=70.22)
            win_input.mouse_click.assert_any_call("left")

            # Сразу (через 0.08 с) ПКМ не блокируется недавним ЛКМ
            self._step(lm_mid_down, now=70.30)
            win_input.mouse_click.assert_any_call("right")
            self.assertEqual(win_input.mouse_click.call_count, 2)

            # Повторный ПКМ в пределах click_debounce (0.25 с) игнорируется
            self._step(lm_up, now=70.34)
            self._step(lm_up, now=70.38)
            self._step(lm_mid_down, now=70.42)
            self.assertEqual(win_input.mouse_click.call_count, 2)

            # Drag: опускаем указательный и держим >= 0.28 с, при этом ПКМ не срабатывает
            self._step(lm_up, now=71.00)
            self._step(lm_up, now=71.04)
            self._step(lm_idx_down, now=71.10)
            self._step(lm_idx_down, now=71.14)
            self._step(lm_idx_down, now=71.45)
            win_input.mouse_down.assert_called_once_with("left")
            self.assertTrue(self.ctrl.drag_on)

            # Отпускаем указательный -> завершение Drag
            self._step(lm_up, now=71.50)
            self._step(lm_up, now=71.54)
            win_input.mouse_up.assert_called_once_with("left")
            self.assertFalse(self.ctrl.drag_on)

    def test_rmb_works_for_left_hand_pointer(self):
        with self._mock_win_input():
            lm_up = _build_hand_landmarks(index_mode="up", middle_mode="foreshortened", left_hand=True)
            lm_down = _build_hand_landmarks(index_mode="up", middle_mode="down", left_hand=True)
            self._step(lm_up, now=80.00)
            self._step(lm_up, now=80.05)
            self._step(lm_down, now=80.10)
            win_input.mouse_click.assert_called_once_with("right")

    def test_move_mouse_stays_frozen_while_right_click_pending(self):
        with self._mock_win_input():
            lm_up = _build_hand_landmarks(index_mode="up", middle_mode="up")
            self._step(lm_up, now=90.00)
            self._step(lm_up, now=90.05)
            moves_before = win_input.move_mouse.call_count

            win_input.is_click_pending.return_value = True
            self._step(lm_up, now=90.20)
            self.assertEqual(win_input.move_mouse.call_count, moves_before)

            win_input.is_click_pending.return_value = False
            self._step(lm_up, now=90.25)
            self.assertEqual(win_input.move_mouse.call_count, moves_before + 1)


class TestBoolDebouncer(unittest.TestCase):
    def test_asymmetric_and_override(self):
        db = _BoolDebouncer(required_frames=2, initial=False)
        self.assertEqual(db.update(True), (False, False))
        self.assertEqual(db.update(True), (True, True))
        self.assertEqual(db.update(False, required_override=1), (False, True))


if __name__ == "__main__":
    unittest.main()
