/* ==========================================================================
   GESTURING (GestureHUD) — Interactive HUD Simulator (Canvas)
   Mirrors GestureController: pad_size frame, X_ZONE/Y_ZONE, OneEuroFilter2D,
   21-landmark MediaPipe hand skeleton, smoothed trail, MOVE/CLICK/DRAG/RMB,
   PAUSED (Ctrl+Alt+G), and live Sens/Vol meters.
   ========================================================================== */
(function () {
  "use strict";

  const canvas = document.getElementById("hud-sim-canvas");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");

  const modePillEl = document.getElementById("sim-mode-pill");
  const actionBadgeEl = document.getElementById("sim-action-badge");
  const sourcePillEl = document.getElementById("sim-source-pill");
  const gestureLiveEl = document.getElementById("sim-gesture-live");
  const fpsReadoutEl = document.getElementById("sim-fps-readout");
  const pauseBtnEl = document.getElementById("sim-pause-btn");
  const autoBtnEl = document.getElementById("sim-auto-btn");
  const sensSliderEl = document.getElementById("sim-sens-slider");
  const volSliderEl = document.getElementById("sim-vol-slider");
  const sensValEl = document.getElementById("sim-sens-val");
  const volValEl = document.getElementById("sim-vol-val");
  const quickTriggerBtns = Array.from(document.querySelectorAll("[data-sim-trigger]"));

  /* Real 2D One-Euro Filter (same formula as gesture_core.py) */
  class LowPass {
    constructor() {
      this.y = null;
    }
    reset() {
      this.y = null;
    }
    apply(v, alpha) {
      this.y = this.y === null ? v : alpha * v + (1 - alpha) * this.y;
      return this.y;
    }
  }

  class OneEuroFilter2D {
    constructor(minCutoff = 1.6, beta = 0.08, dCutoff = 1.0) {
      this.minCutoff = minCutoff;
      this.beta = beta;
      this.dCutoff = dCutoff;
      this.fx = new LowPass();
      this.fy = new LowPass();
      this.fdx = new LowPass();
      this.fdy = new LowPass();
      this.lastT = null;
      this.lastRaw = null;
    }
    static alpha(cutoff, dt) {
      const tau = 1 / (2 * Math.PI * Math.max(cutoff, 1e-4));
      return 1 / (1 + tau / Math.max(dt, 1e-4));
    }
    filter(x, y, t, betaScale = 1.0) {
      if (this.lastT === null || this.lastRaw === null) {
        this.lastT = t;
        this.lastRaw = [x, y];
        return [this.fx.apply(x, 1), this.fy.apply(y, 1)];
      }
      const dt = Math.max(0.001, Math.min(0.2, t - this.lastT));
      this.lastT = t;
      const rawDx = (x - this.lastRaw[0]) / dt;
      const rawDy = (y - this.lastRaw[1]) / dt;
      this.lastRaw = [x, y];

      const ad = OneEuroFilter2D.alpha(this.dCutoff, dt);
      const edx = this.fdx.apply(rawDx, ad);
      const edy = this.fdy.apply(rawDy, ad);
      const speed = Math.hypot(edx, edy);
      const cutoff = this.minCutoff + this.beta * betaScale * speed;
      const a = OneEuroFilter2D.alpha(cutoff, dt);
      return [this.fx.apply(x, a), this.fy.apply(y, a)];
    }
  }

  const filter = new OneEuroFilter2D(1.5, 0.09, 1.0);

  /* MediaPipe 21-landmark connections */
  const HAND_CONNECTIONS = [
    [0, 1], [1, 2], [2, 3], [3, 4],
    [0, 5], [5, 6], [6, 7], [7, 8],
    [5, 9], [9, 10], [10, 11], [11, 12],
    [9, 13], [13, 14], [14, 15], [15, 16],
    [13, 17], [17, 18], [18, 19], [19, 20],
    [0, 17]
  ];

  /* Simulator State */
  const state = {
    padSize: 0.70,
    sensitivity: 1.2,
    volume: 64,
    paused: false,
    autoDemo: true,
    pointerInside: false,
    rawX: 0.5,
    rawY: 0.5,
    smoothX: 0.5,
    smoothY: 0.5,
    mappedX: 0.5,
    mappedY: 0.5,
    trail: [],
    ripples: [],
    lmbDown: false,
    lmbDownAt: 0,
    dragActive: false,
    dragStart: null,
    clickUntil: 0,
    rmbUntil: 0,
    forcedMode: null,
    forcedUntil: 0,
    lastFrameTs: performance.now(),
    fps: 60
  };

  function syncSliderFill(slider, pct) {
    if (slider) slider.style.setProperty("--fill", pct + "%");
  }

  function updateMetersUI() {
    if (sensValEl) sensValEl.textContent = "x" + state.sensitivity.toFixed(1);
    if (volValEl) volValEl.textContent = Math.round(state.volume) + "%";
    if (sensSliderEl) {
      const val = Math.round(state.sensitivity * 10);
      sensSliderEl.value = String(val);
      const pct = ((val - 5) / (30 - 5)) * 100;
      syncSliderFill(sensSliderEl, pct.toFixed(1));
    }
    if (volSliderEl) {
      const val = Math.round(state.volume);
      volSliderEl.value = String(val);
      syncSliderFill(volSliderEl, val);
    }
  }

  function setPaused(paused) {
    state.paused = Boolean(paused);
    if (state.paused) {
      state.lmbDown = false;
      state.dragActive = false;
      state.dragStart = null;
    }
    if (pauseBtnEl) {
      pauseBtnEl.textContent = state.paused ? "▶" : "⏸";
      pauseBtnEl.setAttribute("aria-pressed", String(state.paused));
      pauseBtnEl.classList.toggle("is-amber", state.paused);
    }
    if (modePillEl) {
      modePillEl.textContent = state.paused ? "PAUSED" : "CURSOR";
      modePillEl.classList.toggle("is-paused", state.paused);
    }
  }

  function setAutoDemo(enabled) {
    state.autoDemo = Boolean(enabled);
    if (autoBtnEl) {
      autoBtnEl.classList.toggle("is-active", state.autoDemo);
      autoBtnEl.setAttribute("aria-pressed", String(state.autoDemo));
    }
    if (sourcePillEl) {
      sourcePillEl.textContent = state.autoDemo
        ? "АВТО-ДЕМО · НАВЕДИТЕ КУРСОР"
        : "LIVE TRACKING · ONE-EURO";
      sourcePillEl.classList.toggle("is-live", !state.autoDemo);
    }
  }

  function spawnRipple(x, y, color, maxR) {
    state.ripples.push({ x, y, color, maxR: maxR || 28, start: performance.now(), dur: 460 });
  }

  function getActiveAction(now) {
    if (state.paused) return "PAUSED";
    if (state.forcedMode && now < state.forcedUntil) return state.forcedMode;
    if (state.dragActive) return "DRAG";
    if (now < state.rmbUntil) return "RMB";
    if (now < state.clickUntil || state.lmbDown) return "CLICK";
    return "MOVE";
  }

  let lastRenderedBadge = "";
  function updateBadgeUI(action) {
    if (action === lastRenderedBadge) return;
    lastRenderedBadge = action;

    if (actionBadgeEl) {
      actionBadgeEl.textContent = action;
      actionBadgeEl.className = "sim-action-badge sim-action-badge--" + action.toLowerCase();
    }

    const gestureMap = {
      MOVE: "Жест: MOVE (наведение)",
      CLICK: "Жест: CLICK (ЛКМ указательным)",
      DRAG: "Жест: DRAG (зажата ЛКМ ≥ 0.28 с)",
      RMB: "Жест: RMB (ПКМ средним пальцем)",
      PAUSED: "Жест: Пауза (Ctrl+Alt+G)"
    };
    if (gestureLiveEl) {
      gestureLiveEl.textContent = gestureMap[action] || gestureMap.MOVE;
    }

    quickTriggerBtns.forEach((btn) => {
      const trig = btn.getAttribute("data-sim-trigger");
      const active = trig === action.toLowerCase();
      btn.classList.toggle("is-active", active && (trig === "move" || trig === "rmb"));
      btn.classList.toggle("is-crimson", active && (trig === "click" || trig === "drag"));
    });
  }

  /* Build stylized 21-point pointer hand anchored so THUMB_TIP (4) tracks (tx, ty) */
  function buildPointerHand(tx, ty, scale, indexBend, middleBend) {
    // Base offsets relative to thumb tip (index 4)
    const raw = [
      [18, 92],   // 0 wrist
      [11, 64],   // 1 thumb CMC
      [6, 40],    // 2 thumb MCP
      [3, 18],    // 3 thumb IP
      [0, 0],     // 4 thumb TIP (exact anchor!)

      [14, 24],   // 5 index MCP
      [12, -16],  // 6 index PIP
      [11, -44],  // 7 index DIP
      [10, -68],  // 8 index TIP

      [33, 22],   // 9 middle MCP
      [34, -20],  // 10 middle PIP
      [35, -50],  // 11 middle DIP
      [36, -74],  // 12 middle TIP

      [50, 30],   // 13 ring MCP
      [52, 16],   // 14 ring PIP (curled in pointer pose)
      [48, 34],   // 15 ring DIP
      [44, 48],   // 16 ring TIP

      [64, 42],   // 17 pinky MCP
      [64, 34],   // 18 pinky PIP (curled)
      [58, 48],   // 19 pinky DIP
      [53, 59]    // 20 pinky TIP
    ];

    // Apply live finger bend for CLICK / DRAG (index) and RMB (middle)
    if (indexBend > 0) {
      raw[6][1] += 18 * indexBend;
      raw[7][1] += 44 * indexBend;
      raw[8][1] += 76 * indexBend;
      raw[8][0] -= 4 * indexBend;
    }
    if (middleBend > 0) {
      raw[10][1] += 20 * middleBend;
      raw[11][1] += 48 * middleBend;
      raw[12][1] += 80 * middleBend;
    }

    return raw.map(([dx, dy]) => [tx + dx * scale, ty + dy * scale]);
  }

  /* Secondary activator hand on the left edge (thumb + pinky close, 3 fingers up) */
  function buildActivatorHand(cx, cy, scale) {
    const raw = [
      [0, 74],    // 0 wrist
      [-20, 52],  // 1
      [-28, 30],  // 2
      [-16, 18],  // 3
      [2, 16],    // 4 thumb tip meets pinky!

      [-18, 12],  // 5 index MCP
      [-22, -22], // 6
      [-24, -46], // 7
      [-25, -66], // 8 index UP

      [-2, 8],    // 9 middle MCP
      [-2, -28],  // 10
      [-2, -54],  // 11
      [-2, -74],  // 12 middle UP

      [14, 12],   // 13 ring MCP
      [18, -22],  // 14
      [21, -44],  // 15
      [23, -62],  // 16 ring UP

      [28, 24],   // 17 pinky MCP
      [22, 18],   // 18
      [12, 17],   // 19
      [4, 17]     // 20 pinky tip meets thumb!
    ];
    return raw.map(([dx, dy]) => [cx + dx * scale, cy + dy * scale]);
  }

  function drawHandSkeleton(points, lineColor, jointColor, tipColor) {
    ctx.save();
    ctx.strokeStyle = lineColor;
    ctx.lineWidth = 1.8;
    ctx.lineCap = "round";

    ctx.beginPath();
    for (let i = 0; i < HAND_CONNECTIONS.length; i++) {
      const [a, b] = HAND_CONNECTIONS[i];
      ctx.moveTo(points[a][0], points[a][1]);
      ctx.lineTo(points[b][0], points[b][1]);
    }
    ctx.stroke();

    for (let i = 0; i < points.length; i++) {
      const isTip = i === 4 || i === 8 || i === 12 || i === 16 || i === 20;
      ctx.beginPath();
      ctx.arc(points[i][0], points[i][1], isTip ? 3.5 : 2.3, 0, Math.PI * 2);
      ctx.fillStyle = isTip ? tipColor : jointColor;
      ctx.fill();
    }
    ctx.restore();
  }

  function resizeCanvas() {
    const rect = canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const targetW = Math.round(rect.width * dpr);
    const targetH = Math.round(rect.height * dpr);
    if (canvas.width !== targetW || canvas.height !== targetH) {
      canvas.width = targetW;
      canvas.height = targetH;
    }
  }

  function updateAutoDemo(now) {
    const t = now * 0.001;
    // Smooth figure-8 trajectory inside central pad_size
    state.rawX = 0.54 + Math.sin(t * 0.95) * 0.22;
    state.rawY = 0.48 + Math.sin(t * 1.9) * 0.16;

    // Cycle demo gestures gracefully every 9 seconds
    const cycle = t % 9;
    if (cycle > 2.4 && cycle < 2.85) {
      if (state.clickUntil < now) {
        state.clickUntil = now + 350;
        spawnRipple(state.smoothX * canvas.width, state.smoothY * canvas.height, "#ff1732", 26);
      }
      state.dragActive = false;
      state.dragStart = null;
    } else if (cycle > 4.6 && cycle < 6.1) {
      if (!state.dragActive) {
        state.dragActive = true;
        state.dragStart = [state.smoothX, state.smoothY];
      }
    } else if (cycle > 7.2 && cycle < 7.75) {
      state.dragActive = false;
      state.dragStart = null;
      if (state.rmbUntil < now) {
        state.rmbUntil = now + 420;
        spawnRipple(state.smoothX * canvas.width, state.smoothY * canvas.height, "#00fdff", 32);
      }
    } else if (cycle <= 4.6 || cycle >= 6.1) {
      state.dragActive = false;
      state.dragStart = null;
    }
  }

  function drawFrame(now) {
    resizeCanvas();
    const w = canvas.width;
    const h = canvas.height;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);

    // FPS smoothing
    const dtMs = Math.max(1, now - state.lastFrameTs);
    state.lastFrameTs = now;
    const instFps = 1000 / dtMs;
    state.fps = state.fps * 0.9 + instFps * 0.1;

    if (!state.paused) {
      if (state.autoDemo && !state.pointerInside) {
        updateAutoDemo(now);
      }

      // Check real 0.28s drag threshold (drag_hold_threshold)
      if (state.lmbDown && !state.dragActive && now - state.lmbDownAt >= 280) {
        state.dragActive = true;
        state.dragStart = [state.smoothX, state.smoothY];
      }

      const betaScale = Math.max(0.6, Math.min(1.8, 0.8 + (state.sensitivity - 1.0) * 0.3));
      const [sx, sy] = filter.filter(state.rawX, state.rawY, now * 0.001, betaScale);
      state.smoothX = sx;
      state.smoothY = sy;

      // Map inside pad_size with sensitivity (mirrors gesture_core.py)
      const margin = (1 - state.padSize) * 0.5;
      const nx = (sx - margin) / state.padSize;
      const ny = (sy - margin) / state.padSize;
      state.mappedX = Math.max(0, Math.min(1, 0.5 + (nx - 0.5) * state.sensitivity));
      state.mappedY = Math.max(0, Math.min(1, 0.5 + (ny - 0.5) * state.sensitivity));

      state.trail.push({ x: sx * w, y: sy * h, t: now });
      if (state.trail.length > 26) state.trail.shift();
    }

    const action = getActiveAction(now);
    updateBadgeUI(action);

    // 1. Dark viewport background (#0a0e16)
    ctx.fillStyle = "#0a0e16";
    ctx.fillRect(0, 0, w, h);

    // Subtle telemetry grid
    ctx.strokeStyle = "rgba(0, 253, 255, 0.055)";
    ctx.lineWidth = 1;
    const step = 32 * dpr;
    ctx.beginPath();
    for (let x = step; x < w; x += step) {
      ctx.moveTo(x, 0);
      ctx.lineTo(x, h);
    }
    for (let y = step; y < h; y += step) {
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
    }
    ctx.stroke();

    // 2. X_ZONE & Y_ZONE lines (red, matching gesture_core.py)
    ctx.strokeStyle = "rgba(255, 23, 50, 0.35)";
    ctx.lineWidth = 1.4 * dpr;
    ctx.beginPath();
    ctx.moveTo(w * 0.5, 0);
    ctx.lineTo(w * 0.5, h);
    ctx.moveTo(0, h * 0.5);
    ctx.lineTo(w, h * 0.5);
    ctx.stroke();

    // Corner module labels
    ctx.font = `700 ${11 * dpr}px "JetBrains Mono", monospace`;
    ctx.fillStyle = "rgba(255, 23, 50, 0.45)";
    ctx.fillText("MUSIC", 14 * dpr, h - 38 * dpr);
    const docsText = "DOCUMENTS";
    ctx.fillText(docsText, w - ctx.measureText(docsText).width - 14 * dpr, h - 38 * dpr);

    // 3. Central pad_size rectangle (cyan)
    const padL = w * (1 - state.padSize) * 0.5;
    const padT = h * (1 - state.padSize) * 0.5;
    const padW = w * state.padSize;
    const padH = h * state.padSize;

    ctx.fillStyle = action === "DRAG"
      ? "rgba(255, 23, 50, 0.06)"
      : "rgba(0, 253, 255, 0.035)";
    ctx.fillRect(padL, padT, padW, padH);

    ctx.strokeStyle = action === "DRAG"
      ? "rgba(255, 23, 50, 0.72)"
      : "rgba(0, 253, 255, 0.52)";
    ctx.lineWidth = 1.6 * dpr;
    ctx.strokeRect(padL, padT, padW, padH);

    // Corner brackets on pad_size
    const br = 12 * dpr;
    ctx.strokeStyle = "#00fdff";
    ctx.lineWidth = 2.4 * dpr;
    ctx.beginPath();
    // TL
    ctx.moveTo(padL, padT + br); ctx.lineTo(padL, padT); ctx.lineTo(padL + br, padT);
    // TR
    ctx.moveTo(padL + padW - br, padT); ctx.lineTo(padL + padW, padT); ctx.lineTo(padL + padW, padT + br);
    // BL
    ctx.moveTo(padL, padT + padH - br); ctx.lineTo(padL, padT + padH); ctx.lineTo(padL + br, padT + padH);
    // BR
    ctx.moveTo(padL + padW - br, padT + padH); ctx.lineTo(padL + padW, padT + padH); ctx.lineTo(padL + padW, padT + padH - br);
    ctx.stroke();

    ctx.font = `600 ${10 * dpr}px "JetBrains Mono", monospace`;
    ctx.fillStyle = "rgba(0, 253, 255, 0.78)";
    ctx.fillText(`PAD_SIZE ${Math.round(state.padSize * 100)}% · SENS x${state.sensitivity.toFixed(1)}`, padL + 8 * dpr, padT + 16 * dpr);

    // 4. Secondary activator hand silhouette on left side
    const actScale = (h / 420) * 0.78;
    const actHand = buildActivatorHand(w * 0.13, h * 0.56, actScale);
    drawHandSkeleton(
      actHand,
      state.paused ? "rgba(148, 163, 184, 0.28)" : "rgba(0, 253, 255, 0.32)",
      "rgba(0, 253, 255, 0.45)",
      state.paused ? "#94a3b8" : "#00fdff"
    );
    ctx.font = `600 ${9 * dpr}px "JetBrains Mono", monospace`;
    ctx.fillStyle = state.paused ? "rgba(250, 204, 21, 0.7)" : "rgba(0, 253, 255, 0.65)";
    ctx.fillText("HAND 1: LOCK", w * 0.04, h * 0.78);

    // 5. Drag selection box (when DRAG is active)
    const px = state.smoothX * w;
    const py = state.smoothY * h;
    if (action === "DRAG" && state.dragStart) {
      const sx0 = state.dragStart[0] * w;
      const sy0 = state.dragStart[1] * h;
      ctx.save();
      ctx.fillStyle = "rgba(255, 23, 50, 0.16)";
      ctx.strokeStyle = "#ff1732";
      ctx.lineWidth = 1.6 * dpr;
      ctx.setLineDash([6 * dpr, 4 * dpr]);
      ctx.fillRect(sx0, sy0, px - sx0, py - sy0);
      ctx.strokeRect(sx0, sy0, px - sx0, py - sy0);
      ctx.restore();
    }

    // 6. Smoothed One-Euro Trail
    if (state.trail.length > 1) {
      for (let i = 1; i < state.trail.length; i++) {
        const ratio = i / state.trail.length;
        ctx.beginPath();
        ctx.moveTo(state.trail[i - 1].x, state.trail[i - 1].y);
        ctx.lineTo(state.trail[i].x, state.trail[i].y);
        ctx.strokeStyle =
          action === "DRAG" || action === "CLICK"
            ? `rgba(255, 23, 50, ${ratio * 0.85})`
            : action === "RMB"
              ? `rgba(0, 253, 255, ${ratio * 0.9})`
              : `rgba(0, 253, 255, ${ratio * 0.72})`;
        ctx.lineWidth = (1 + ratio * 3.2) * dpr;
        ctx.stroke();
      }
    }

    // 7. Pointer Hand Skeleton (21 landmarks)
    const indexBend = action === "CLICK" || action === "DRAG" ? 1 : 0;
    const middleBend = action === "RMB" ? 1 : 0;
    const handScale = (h / 400) * 0.95;
    const pointerHand = buildPointerHand(px, py, handScale, indexBend, middleBend);
    drawHandSkeleton(
      pointerHand,
      action === "DRAG" ? "rgba(255, 23, 50, 0.88)" : "rgba(0, 253, 255, 0.78)",
      "#e2e8f0",
      action === "DRAG" || action === "CLICK" ? "#ff1732" : "#eaff00"
    );

    // 8. Thumb Tip Tracking Dot + Mapped Screen Reticle
    ctx.beginPath();
    ctx.arc(px, py, 6.5 * dpr, 0, Math.PI * 2);
    ctx.fillStyle = action === "DRAG" || action === "CLICK" ? "#ff1732" : "#eaff00";
    ctx.fill();

    if (action === "RMB") {
      ctx.beginPath();
      ctx.arc(px, py, 16 * dpr, 0, Math.PI * 2);
      ctx.strokeStyle = "#00fdff";
      ctx.lineWidth = 2.2 * dpr;
      ctx.stroke();
    }

    // Crosshair indicator for mapped screen coordinates
    const mx = padL + state.mappedX * padW;
    const my = padT + state.mappedY * padH;
    ctx.strokeStyle = "rgba(0, 253, 255, 0.55)";
    ctx.lineWidth = 1.2 * dpr;
    ctx.beginPath();
    ctx.moveTo(mx - 8 * dpr, my);
    ctx.lineTo(mx + 8 * dpr, my);
    ctx.moveTo(mx, my - 8 * dpr);
    ctx.lineTo(mx, my + 8 * dpr);
    ctx.stroke();

    // 9. Ripples on Click / RMB
    state.ripples = state.ripples.filter((r) => now - r.start < r.dur);
    state.ripples.forEach((r) => {
      const p = (now - r.start) / r.dur;
      ctx.beginPath();
      ctx.arc(r.x, r.y, (6 + p * r.maxR) * dpr, 0, Math.PI * 2);
      ctx.strokeStyle = r.color;
      ctx.globalAlpha = 1 - p;
      ctx.lineWidth = 2 * dpr;
      ctx.stroke();
      ctx.globalAlpha = 1;
    });

    // 10. Live coordinates readout inside viewport
    ctx.font = `500 ${10 * dpr}px "JetBrains Mono", monospace`;
    ctx.fillStyle = "rgba(226, 232, 240, 0.78)";
    const coordStr = `SCREEN: ${Math.round(state.mappedX * 1920)}×${Math.round(state.mappedY * 1080)}  VOL: ${Math.round(state.volume)}%`;
    ctx.fillText(coordStr, padL + 8 * dpr, padT + padH - 8 * dpr);

    // 11. PAUSED banner (1:1 with gesture_core.py)
    if (state.paused) {
      ctx.fillStyle = "rgba(36, 12, 20, 0.88)";
      ctx.fillRect(0, 0, w, 46 * dpr);
      ctx.strokeStyle = "#facc15";
      ctx.lineWidth = 1.5 * dpr;
      ctx.beginPath();
      ctx.moveTo(0, 46 * dpr);
      ctx.lineTo(w, 46 * dpr);
      ctx.stroke();

      ctx.font = `700 ${13 * dpr}px "JetBrains Mono", monospace`;
      ctx.fillStyle = "#facc15";
      ctx.fillText("PAUSED  (Ctrl+Alt+G to resume)", 16 * dpr, 28 * dpr);
    }

    if (fpsReadoutEl && Math.round(now / 250) !== Math.round((now - dtMs) / 250)) {
      fpsReadoutEl.textContent = `${Math.round(state.fps)} FPS · Рук: ${state.paused ? 0 : 2} · pad ${Math.round(state.padSize * 100)}%`;
    }

    window.requestAnimationFrame(drawFrame);
  }

  /* Pointer Event Handlers */
  function getNormPos(event) {
    const rect = canvas.getBoundingClientRect();
    const x = Math.max(0.05, Math.min(0.95, (event.clientX - rect.left) / rect.width));
    const y = Math.max(0.05, Math.min(0.95, (event.clientY - rect.top) / rect.height));
    return [x, y];
  }

  canvas.addEventListener("pointerenter", (e) => {
    state.pointerInside = true;
    setAutoDemo(false);
    const [x, y] = getNormPos(e);
    state.rawX = x;
    state.rawY = y;
  });

  canvas.addEventListener("pointermove", (e) => {
    state.pointerInside = true;
    if (state.autoDemo) setAutoDemo(false);
    const [x, y] = getNormPos(e);
    state.rawX = x;
    state.rawY = y;
  });

  canvas.addEventListener("pointerleave", () => {
    state.pointerInside = false;
    state.lmbDown = false;
    state.dragActive = false;
    state.dragStart = null;
  });

  canvas.addEventListener("pointerdown", (e) => {
    if (state.paused) return;
    setAutoDemo(false);
    const [x, y] = getNormPos(e);
    state.rawX = x;
    state.rawY = y;

    if (e.button === 2) {
      state.rmbUntil = performance.now() + 450;
      spawnRipple(state.smoothX * canvas.width, state.smoothY * canvas.height, "#00fdff", 34);
    } else {
      state.lmbDown = true;
      state.lmbDownAt = performance.now();
      state.clickUntil = performance.now() + 260;
      spawnRipple(state.smoothX * canvas.width, state.smoothY * canvas.height, "#ff1732", 26);
    }
  });

  window.addEventListener("pointerup", () => {
    if (state.lmbDown) {
      state.lmbDown = false;
      state.dragActive = false;
      state.dragStart = null;
    }
  });

  canvas.addEventListener("contextmenu", (e) => {
    e.preventDefault();
    if (state.paused) return;
    state.rmbUntil = performance.now() + 450;
    spawnRipple(state.smoothX * canvas.width, state.smoothY * canvas.height, "#00fdff", 34);
  });

  canvas.addEventListener(
    "wheel",
    (e) => {
      if (state.paused) return;
      e.preventDefault();
      const delta = e.deltaY < 0 ? 4 : -4;
      state.volume = Math.max(0, Math.min(100, state.volume + delta));
      updateMetersUI();
    },
    { passive: false }
  );

  /* Quick Trigger Buttons (also handy on mobile) */
  quickTriggerBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      if (state.paused) setPaused(false);
      const mode = btn.getAttribute("data-sim-trigger");
      const now = performance.now();
      state.forcedMode = mode.toUpperCase();
      state.forcedUntil = now + (mode === "drag" ? 1400 : 750);

      if (mode === "click") {
        state.dragActive = false;
        state.clickUntil = now + 500;
        spawnRipple(state.smoothX * canvas.width, state.smoothY * canvas.height, "#ff1732", 28);
      } else if (mode === "drag") {
        state.dragActive = true;
        state.dragStart = [Math.max(0.22, state.smoothX - 0.14), Math.max(0.22, state.smoothY - 0.1)];
      } else if (mode === "rmb") {
        state.dragActive = false;
        state.rmbUntil = now + 750;
        spawnRipple(state.smoothX * canvas.width, state.smoothY * canvas.height, "#00fdff", 34);
      } else {
        state.dragActive = false;
        state.dragStart = null;
        state.forcedMode = null;
      }
    });
  });

  /* Controls: Pause, Auto, Sliders, Ctrl+Alt+G */
  if (pauseBtnEl) {
    pauseBtnEl.addEventListener("click", () => setPaused(!state.paused));
  }

  if (autoBtnEl) {
    autoBtnEl.addEventListener("click", () => setAutoDemo(!state.autoDemo));
  }

  if (sensSliderEl) {
    sensSliderEl.addEventListener("input", () => {
      state.sensitivity = Number(sensSliderEl.value) / 10;
      updateMetersUI();
    });
  }

  if (volSliderEl) {
    volSliderEl.addEventListener("input", () => {
      state.volume = Number(volSliderEl.value);
      updateMetersUI();
    });
  }

  document.addEventListener("keydown", (e) => {
    if (e.ctrlKey && e.altKey && (e.key === "g" || e.key === "G" || e.code === "KeyG")) {
      e.preventDefault();
      setPaused(!state.paused);
    }
  });

  updateMetersUI();
  setAutoDemo(true);
  window.requestAnimationFrame(drawFrame);
})();
