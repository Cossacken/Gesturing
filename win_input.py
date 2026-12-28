"""Нативный слой ввода и системной интеграции для Windows (ctypes / WinAPI).

Заменяет PyAutoGUI на прямой WinAPI SendInput (без блокирующих sleep),
добавляет динамическое определение мониторов, список камер, глобальные
хоткеи и управление автозапуском Windows.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import sys
import threading

try:
    import winreg
except ImportError:
    winreg = None

user32 = ctypes.windll.user32

# --- Типы и константы WinAPI ---
ULONG_PTR = ctypes.c_size_t

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

SM_CXSCREEN = 0
SM_CYSCREEN = 1
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

MONITORINFOF_PRIMARY = 0x00000001

# Виртуальные коды клавиш
VK_TAB = 0x09
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_OEM_PLUS = 0xBB
VK_OEM_MINUS = 0xBD
VK_G = 0x47

# Модификаторы для RegisterHotKey
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312

EXTENDED_VKS = {
    VK_MEDIA_NEXT_TRACK,
    VK_MEDIA_PREV_TRACK,
    VK_MEDIA_PLAY_PAUSE,
}


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("union",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT
user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.GetSystemMetrics.argtypes = (ctypes.c_int,)
user32.GetSystemMetrics.restype = ctypes.c_int
user32.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
user32.UnregisterHotKey.restype = wintypes.BOOL


def _send_inputs(items: list[INPUT]) -> int:
    if not items:
        return 0
    arr = (INPUT * len(items))(*items)
    return int(user32.SendInput(len(items), arr, ctypes.sizeof(INPUT)))


def _make_mouse_input(dx: int = 0, dy: int = 0, mouse_data: int = 0, flags: int = 0) -> INPUT:
    return INPUT(
        type=INPUT_MOUSE,
        mi=MOUSEINPUT(
            dx=int(dx),
            dy=int(dy),
            mouseData=ctypes.c_uint32(int(mouse_data)).value,
            dwFlags=int(flags),
            time=0,
            dwExtraInfo=0,
        ),
    )


def _make_key_input(vk: int, key_up: bool = False) -> INPUT:
    flags = 0
    if vk in EXTENDED_VKS:
        flags |= KEYEVENTF_EXTENDEDKEY
    if key_up:
        flags |= KEYEVENTF_KEYUP
    scan = user32.MapVirtualKeyW(int(vk), 0)
    return INPUT(
        type=INPUT_KEYBOARD,
        ki=KEYBDINPUT(
            wVk=int(vk),
            wScan=int(scan),
            dwFlags=flags,
            time=0,
            dwExtraInfo=0,
        ),
    )


# --- Мониторы и виртуальный экран ---

def get_virtual_screen_rect() -> tuple[int, int, int, int]:
    """Возвращает (left, top, width, height) объединённого виртуального экрана."""
    vx = int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
    vy = int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
    vw = int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
    vh = int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
    if vw <= 0 or vh <= 0:
        vw = max(1, int(user32.GetSystemMetrics(SM_CXSCREEN)))
        vh = max(1, int(user32.GetSystemMetrics(SM_CYSCREEN)))
        vx, vy = 0, 0
    return vx, vy, vw, vh


def get_monitors() -> list[dict]:
    """Возвращает список подключённых мониторов Windows."""
    monitors: list[dict] = []

    MONITORENUMPROC = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )

    def _callback(hmonitor, hdc, lprect, lparam):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
            r = info.rcMonitor
            w = max(1, int(r.right - r.left))
            h = max(1, int(r.bottom - r.top))
            primary = bool(info.dwFlags & MONITORINFOF_PRIMARY)
            monitors.append({
                "left": int(r.left),
                "top": int(r.top),
                "width": w,
                "height": h,
                "primary": primary,
                "device": info.szDevice,
            })
        return True

    cb = MONITORENUMPROC(_callback)
    user32.EnumDisplayMonitors(0, 0, cb, 0)

    if not monitors:
        vx, vy, vw, vh = get_virtual_screen_rect()
        monitors.append({
            "left": vx,
            "top": vy,
            "width": vw,
            "height": vh,
            "primary": True,
            "device": "DISPLAY1",
        })

    # Основной монитор — первым, остальные слева направо
    monitors.sort(key=lambda m: (not m["primary"], m["left"], m["top"]))
    for idx, m in enumerate(monitors):
        m["index"] = idx
        tag = " (основной)" if m["primary"] else ""
        m["name"] = f"Монитор {idx + 1}{tag} — {m['width']}×{m['height']}"
    return monitors


def get_target_rect(monitor_index: int = -1) -> tuple[int, int, int, int]:
    """Возвращает целевую область (left, top, width, height) для курсора.

    monitor_index == -1 -> весь виртуальный экран (все мониторы).
    monitor_index >= 0  -> конкретный монитор (с безопасным откатом на основной).
    """
    if monitor_index == -1:
        return get_virtual_screen_rect()

    monitors = get_monitors()
    if 0 <= monitor_index < len(monitors):
        m = monitors[monitor_index]
        return m["left"], m["top"], m["width"], m["height"]

    m = monitors[0]
    return m["left"], m["top"], m["width"], m["height"]


# --- Действия мыши и клавиатуры ---

def move_mouse(x: float, y: float) -> None:
    """Мгновенно перемещает курсор в абсолютные координаты (поддержка мультимониторов)."""
    vx, vy, vw, vh = get_virtual_screen_rect()
    clamped_x = max(vx, min(vx + vw - 1, int(round(x))))
    clamped_y = max(vy, min(vy + vh - 1, int(round(y))))

    abs_x = int(round((clamped_x - vx) * 65535.0 / max(1, vw - 1)))
    abs_y = int(round((clamped_y - vy) * 65535.0 / max(1, vh - 1)))

    inp = _make_mouse_input(
        dx=abs_x,
        dy=abs_y,
        flags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
    )
    _send_inputs([inp])


_click_lock = threading.Lock()
_pending_release_timers: dict[str, threading.Timer] = {}
DEFAULT_RIGHT_CLICK_HOLD_SEC = 0.025


def _send_mouse_up(btn: str) -> None:
    flag = MOUSEEVENTF_LEFTUP if btn == "left" else MOUSEEVENTF_RIGHTUP
    _send_inputs([_make_mouse_input(flags=flag)])


def is_click_pending(button: str = "right") -> bool:
    """Возвращает True, если кнопка мыши удерживается в ожидании отложенного mouse_up."""
    btn = "left" if button == "left" else "right"
    with _click_lock:
        return btn in _pending_release_timers


def cancel_pending_clicks(release: bool = True) -> None:
    """Отменяет отложенные отпускания кнопок мыши (при необходимости сразу отпуская их)."""
    with _click_lock:
        pending = list(_pending_release_timers.items())
        _pending_release_timers.clear()
    for btn, timer in pending:
        timer.cancel()
        if release:
            _send_mouse_up(btn)


def mouse_down(button: str = "left") -> None:
    flag = MOUSEEVENTF_LEFTDOWN if button == "left" else MOUSEEVENTF_RIGHTDOWN
    _send_inputs([_make_mouse_input(flags=flag)])


def mouse_up(button: str = "left") -> None:
    btn = "left" if button == "left" else "right"
    with _click_lock:
        timer = _pending_release_timers.pop(btn, None)
    if timer is not None:
        timer.cancel()
    _send_mouse_up(btn)


def mouse_click(button: str = "left", hold_sec: float | None = None) -> None:
    """Выполняет клик мыши.

    Для ПКМ по умолчанию разделяет RIGHTDOWN и RIGHTUP короткой паузой (~25 мс)
    в фоновом таймере без блокировки CV-потока, чтобы рабочий стол Windows,
    Проводник и браузеры стабильно открывали контекстное меню.
    """
    btn = "left" if button == "left" else "right"
    if hold_sec is None:
        hold_sec = DEFAULT_RIGHT_CLICK_HOLD_SEC if btn == "right" else 0.0

    if hold_sec <= 0.0:
        if btn == "left":
            down, up = MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP
        else:
            down, up = MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP
        _send_inputs([_make_mouse_input(flags=down), _make_mouse_input(flags=up)])
        return

    with _click_lock:
        prev_timer = _pending_release_timers.pop(btn, None)
    if prev_timer is not None:
        prev_timer.cancel()
        _send_mouse_up(btn)

    mouse_down(btn)

    timer_ref: list[threading.Timer] = []

    def _release() -> None:
        should_release = False
        with _click_lock:
            if timer_ref and _pending_release_timers.get(btn) is timer_ref[0]:
                _pending_release_timers.pop(btn, None)
                should_release = True
        if should_release:
            _send_mouse_up(btn)

    timer = threading.Timer(float(hold_sec), _release)
    timer.daemon = True
    timer_ref.append(timer)
    with _click_lock:
        _pending_release_timers[btn] = timer
    timer.start()


def mouse_scroll(delta: int) -> None:
    """Вертикальная прокрутка колёсиком мыши (положительное — вверх, отрицательное — вниз)."""
    if delta == 0:
        return
    _send_inputs([_make_mouse_input(mouse_data=int(delta), flags=MOUSEEVENTF_WHEEL)])


def press_media_key(action: str) -> None:
    vk_map = {
        "play": VK_MEDIA_PLAY_PAUSE,
        "next": VK_MEDIA_NEXT_TRACK,
        "prev": VK_MEDIA_PREV_TRACK,
    }
    vk = vk_map.get(action)
    if vk is None:
        return
    _send_inputs([_make_key_input(vk, key_up=False), _make_key_input(vk, key_up=True)])


def press_hotkey(*vks: int) -> None:
    """Нажимает комбинацию виртуальных клавиш и отпускает в обратном порядке."""
    if not vks:
        return
    seq = [_make_key_input(vk, key_up=False) for vk in vks]
    seq.extend(_make_key_input(vk, key_up=True) for vk in reversed(vks))
    _send_inputs(seq)


def send_alt_tab(reverse: bool = False) -> None:
    if reverse:
        press_hotkey(VK_MENU, VK_SHIFT, VK_TAB)
    else:
        press_hotkey(VK_MENU, VK_TAB)


def send_zoom(zoom_in: bool) -> None:
    press_hotkey(VK_CONTROL, VK_OEM_PLUS if zoom_in else VK_OEM_MINUS)


# --- Поиск камер ---

def list_cameras(max_probe: int = 5) -> list[tuple[int, str]]:
    """Возвращает список доступных камер [(index, label), ...].

    Сначала пытается получить реальные имена устройств через QtMultimedia
    (без открытия камеры), при отсутствии — проверяет индексы OpenCV.
    """
    cameras: list[tuple[int, str]] = []

    try:
        from PyQt6.QtMultimedia import QMediaDevices

        devices = QMediaDevices.videoInputs()
        for idx, dev in enumerate(devices):
            desc = dev.description().strip() or f"Камера {idx}"
            cameras.append((idx, f"{idx}: {desc}"))
    except Exception:
        pass

    if cameras:
        return cameras

    try:
        import cv2

        # Подавляем лишние предупреждения OpenCV при переборе индексов
        prev_level = None
        if hasattr(cv2, "getLogLevel") and hasattr(cv2, "setLogLevel"):
            try:
                prev_level = cv2.getLogLevel()
                cv2.setLogLevel(0)
            except Exception:
                prev_level = None

        try:
            consecutive_misses = 0
            for idx in range(max_probe):
                cap = cv2.VideoCapture(idx, cv2.CAP_DSHOW)
                if cap.isOpened():
                    consecutive_misses = 0
                    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
                    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
                    res_str = f" ({w}×{h})" if w > 0 and h > 0 else ""
                    cameras.append((idx, f"Камера {idx}{res_str}"))
                else:
                    consecutive_misses += 1
                cap.release()
                if consecutive_misses >= 2 and cameras:
                    break
        finally:
            if prev_level is not None:
                try:
                    cv2.setLogLevel(prev_level)
                except Exception:
                    pass
    except Exception:
        pass

    if not cameras:
        cameras.append((0, "Камера 0 (по умолчанию)"))
    return cameras


# --- Глобальный хоткей (Windows RegisterHotKey) ---

def register_global_hotkey(hotkey_id: int, modifiers: int, vk: int, hwnd: int | None = None) -> bool:
    return bool(user32.RegisterHotKey(hwnd, int(hotkey_id), int(modifiers), int(vk)))


def unregister_global_hotkey(hotkey_id: int, hwnd: int | None = None) -> bool:
    return bool(user32.UnregisterHotKey(hwnd, int(hotkey_id)))


# --- Автозапуск с Windows (HKCU Run, права администратора не нужны) ---

_RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
_APP_REG_NAME = "GestureHUD"


def _get_launch_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    python_exe = sys.executable
    pythonw = os.path.join(os.path.dirname(python_exe), "pythonw.exe")
    if os.path.exists(pythonw):
        python_exe = pythonw
    script_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "qt_hud_app.py"))
    return f'"{python_exe}" "{script_path}" --minimized'


def is_autostart_enabled() -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, _APP_REG_NAME)
            return bool(val)
    except OSError:
        return False


def set_autostart(enabled: bool) -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, _APP_REG_NAME, 0, winreg.REG_SZ, _get_launch_command())
            else:
                try:
                    winreg.DeleteValue(key, _APP_REG_NAME)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False
