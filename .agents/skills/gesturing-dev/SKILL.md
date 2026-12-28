---
name: gesturing-dev
description: >-
  Project context, architecture, gesture map, conventions, and verification workflow
  for the Gesturing (GestureHUD) PC gesture-control application. Activate this skill
  whenever reading, debugging, modifying, testing, or packaging code in the Gesturing
  repository (D:\Goyda Corp\Goyda Games Studio\Gesturing).
---

# Gesturing (GestureHUD) — Development Guide

## Product Vision & Principles

- **Mission**: An alternative, comfortable everyday PC control method (primarily replacing the mouse) where fine motor finger gestures also stimulate cognitive activity.
- **Role split**: Strategic decisions and roadmap live in the **"Менеджер"** chat. Coding chats execute focused engineering tasks cleanly and report back results.
- **Core UX priorities**: Zero phantom hands, minimal false triggers, smooth low-jitter cursor control, instant recovery from brief tracking drops, and clear visual feedback.

## Repository Structure

Root: `D:\Goyda Corp\Goyda Games Studio\Gesturing` (Git branch: `main`)

- `gesture_core.py` — Computer vision & gesture state machine (`GestureController`, `OneEuroFilter2D`, `_BoolDebouncer`, MediaPipe Hands `0.10.14`, OpenCV, `pycaw` system volume).
- `win_input.py` — Native Windows OS layer via `ctypes` (`SendInput` mouse/keyboard/scroll/media keys, dynamic multi-monitor geometry, camera enumeration, `RegisterHotKey`, HKCU autostart). **Do not re-introduce `pyautogui`.**
- `qt_hud_app.py` — PyQt6 GUI (`GestureHudWindow`, floating `CompactHudWidget`, `GestureGuideDialog`, `QSystemTrayIcon`, `GlobalHotkeyFilter` for `Ctrl+Alt+G`, debounced settings auto-save).
- `settings_suite.json` — Persisted user configuration (all floats rounded to 4 decimals).
- `GestureHUD.spec` — PyInstaller build spec (bundles `icon.ico`, excludes unused heavy global packages).
- `requirements.txt` — Minimal runtime dependencies.
- `run.bat` — One-click Windows launcher using Python 3.11 `pythonw.exe`.
- `icon.ico` — App, executable, and system tray icon.

## Environment & Commands

- **Python interpreter (required for `mediapipe 0.10.14`)**:
  `C:\Users\voshc\AppData\Local\Programs\Python\Python311\python.exe`
- **Launch GUI**:
  `C:\Users\voshc\AppData\Local\Programs\Python\Python311\python.exe qt_hud_app.py`
  (or double-click `run.bat`).
- **Important sandbox note**: Inside the Antigravity terminal sandbox, webcam access (`VideoCapture` / `QMediaDevices`) and desktop `RegisterHotKey` are restricted. Unit tests and Qt offscreen smoke tests run fine in the sandbox; live webcam / desktop input testing requires running outside the sandbox.

## Current Gesture Map

All modules can be toggled individually in UI (`enable_mouse`, `enable_music`, `enable_docs`).

1. **Cursor & Windows (`enable_mouse`, priority mode)**
   - **Activate**: Hold activation gesture (`is_activation_gesture`: thumb+pinky close, index+middle+ring up) for 3 frames. Uses `tracking_grace_sec` (default `0.22s`) before releasing cursor/drag on brief tracking loss, plus `post_cursor_cooldown` (`0.40s`) after exit so lowering hands doesn't trigger Music/Docs.
   - **Move**: Second hand (ring & pinky curled: `not f[3] and not f[4]`), `THUMB_TIP` mapped from central `pad_size` through `OneEuroFilter2D` to selected monitor (`monitor_index`: `-1` = all monitors, `0+` = specific monitor).
   - **LMB Click / Drag**: Index finger (`f[1]`) debounced (2 frames). Bend & release -> LMB click; bend & hold >= `drag_hold_threshold` (`0.28s`) -> LMB drag until released.
   - **RMB Click**: Middle finger (`f[2]`) downward transition in `_handle_mouse`.
   - **Window Switch**: `is_switch_gesture` (shaka: pinky up, thumb out, 3 middle fingers down) held for `gesture_hold_sec * 0.8` -> `Alt+Tab` (right half) / `Alt+Shift+Tab` (left half).
2. **Music (`enable_music`, left of `X_ZONE`, above `Y_ZONE`)**
   - **Volume**: Index-only pinch (3-frame warm-up, syncs real Windows volume on entry, adjusts via `pycaw`).
   - **Play/Pause**: Open 4 fingers + hold (`gesture_hold_sec`).
   - **Next**: Index + middle (peace) + hold.
   - **Prev**: Thumb + pinky (shaka, works with either hand) + hold.
3. **Documents (`enable_docs`, right of `X_ZONE`, above `Y_ZONE`)**
   - **Scroll**: `is_cross_gesture` (thumb+index+middle tips close, ring+pinky down) -> vertical wrist motion -> `win_input.mouse_scroll`.
   - **Zoom**: Index-only pinch delta -> `Ctrl+=` / `Ctrl+-`.

## Engineering & UI Conventions

- **No blocking sleeps in the CV loop**: Never put `time.sleep()` in click/input handlers inside `_run()`; keep frame capture responsive.
- **Handedness independence**: `fingers_up()` must work identically for both left and right hands (no raw `x`-sign assumptions without handedness/geometry invariance).
- **Thread safety**: Guard shared controller state with `_state_lock` (`RLock`) and frames with `_frame_lock`. Ensure `finally:` in `_run()` always resets `self.running = False` and releases drag (`win_input.mouse_up("left")`).
- **Windows `SendInput`**: Keep `ctypes.sizeof(win_input.INPUT) == 40` on x64 Windows. Use `MOUSEEVENTF_VIRTUALDESK` for multi-monitor absolute coordinates.
- **Visual style (`qt_hud_app.py`)**: Preserve the frameless cyberpunk aesthetic — deep crimson background (`#240202` / `rgba(59, 0, 0, ...)`), neon cyan accents (`#00fdff`), crimson danger highlights (`#ff1732`), 45° diagonal chamfered corners (`make_diagonal_chamfer_path`). Update `GestureGuideDialog` whenever gestures change!
- **Settings**: Round floats to 4 decimals before writing `settings_suite.json`; keep backward compatibility with existing keys.
- **Git hygiene**: Always verify changes with Python 3.11 tests before committing; make small, clear commits on `main`. Do not commit `build/`, `dist/`, or `build_env/`.

## Verification Checklist Before Finishing a Task

1. Run syntax/import checks and targeted unit tests with Python 3.11 (including mocked `win_input` and synthetic left/right hand landmarks when touching `gesture_core.py`).
2. Verify `ctypes.sizeof(win_input.INPUT) == 40` if `win_input.py` was edited.
3. Run a PyQt6 smoke test instantiating `GestureHudWindow` and calling `_tick()` if `qt_hud_app.py` was edited (using a temporary settings file so the user's `settings_suite.json` is not clobbered).
4. Commit the verified changes to Git with a clear commit message and summarize what was changed and how to test it live.
