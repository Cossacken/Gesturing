/* ==========================================================================
   GESTURING (GestureHUD) — Cyberpunk Boot Preloader
   Simulates the real CV startup sequence, progress bar, glitch exit,
   skip button/ESC, and replay support.
   ========================================================================== */
(function () {
  "use strict";

  const BOOT_STEPS = [
    { text: "INIT CV ENGINE...", status: "OK", phase: "Инициализация OpenCV видеопотока...", progress: 22, delay: 220 },
    { text: "LOAD MEDIAPIPE HANDS...", status: "OK", phase: "Загрузка нейросети 21 точки кисти...", progress: 48, delay: 420 },
    { text: "ONE-EURO FILTER READY...", status: "OK", phase: "Калибровка адаптивного сглаживания...", progress: 72, delay: 420 },
    { text: "ANTI-PHANTOM SHIELD: ON", status: "ACTIVE", phase: "Активация защиты от ложных рук...", progress: 90, delay: 380 },
    { text: "WIN32 SENDINPUT HOOK: 40B", status: "READY", phase: "GestureHUD готов к работе", progress: 100, delay: 340 }
  ];

  const preloaderEl = document.getElementById("boot-preloader");
  const logListEl = document.getElementById("boot-log-list");
  const progressFillEl = document.getElementById("boot-progress-fill");
  const progressBarEl = document.getElementById("boot-progressbar");
  const percentEl = document.getElementById("boot-percent");
  const phaseLabelEl = document.getElementById("boot-phase-label");
  const statusPillEl = document.getElementById("boot-status-pill");
  const skipBtnEl = document.getElementById("btn-skip-intro");

  let activeTimers = [];
  let isClosing = false;
  let isActive = false;

  const prefersReducedMotion = () =>
    window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function clearAllTimers() {
    activeTimers.forEach((id) => window.clearTimeout(id));
    activeTimers = [];
  }

  function schedule(fn, ms) {
    const id = window.setTimeout(fn, ms);
    activeTimers.push(id);
    return id;
  }

  function setProgress(value) {
    const clamped = Math.max(0, Math.min(100, Math.round(value)));
    if (progressFillEl) progressFillEl.style.width = clamped + "%";
    if (percentEl) percentEl.textContent = clamped + "%";
    if (progressBarEl) progressBarEl.setAttribute("aria-valuenow", String(clamped));
  }

  function appendLogLine(text, status) {
    if (!logListEl) return;
    const li = document.createElement("li");

    const left = document.createElement("span");
    const prefix = document.createElement("span");
    prefix.className = "log-prefix";
    prefix.textContent = ">";
    left.appendChild(prefix);
    left.appendChild(document.createTextNode(text));

    const right = document.createElement("span");
    right.className = "log-ok";
    right.textContent = "[" + status + "]";

    li.appendChild(left);
    li.appendChild(right);
    logListEl.appendChild(li);
  }

  function finishPreloader(immediate) {
    if (!preloaderEl || isClosing) return;
    isClosing = true;
    isActive = false;
    clearAllTimers();

    const reduced = prefersReducedMotion() || Boolean(immediate);
    if (reduced) {
      preloaderEl.classList.remove("is-exiting");
      preloaderEl.classList.add("is-hidden");
      document.body.classList.remove("is-preloading");
      isClosing = false;
      return;
    }

    preloaderEl.classList.add("is-exiting");
    schedule(() => {
      preloaderEl.classList.remove("is-exiting");
      preloaderEl.classList.add("is-hidden");
      document.body.classList.remove("is-preloading");
      isClosing = false;
    }, 460);
  }

  function runBootSequence() {
    if (!preloaderEl) return;
    clearAllTimers();
    isClosing = false;
    isActive = true;

    preloaderEl.classList.remove("is-hidden", "is-exiting");
    document.body.classList.add("is-preloading");

    if (logListEl) logListEl.innerHTML = "";
    if (statusPillEl) {
      statusPillEl.textContent = "BOOTING";
      statusPillEl.classList.remove("boot-pill--ready");
    }
    if (phaseLabelEl) phaseLabelEl.textContent = "Инициализация компьютерного зрения...";
    setProgress(4);

    const reduced = prefersReducedMotion();
    const speedFactor = reduced ? 0.35 : 1;
    let elapsed = 0;

    BOOT_STEPS.forEach((step, idx) => {
      elapsed += Math.round(step.delay * speedFactor);
      schedule(() => {
        appendLogLine(step.text, step.status);
        setProgress(step.progress);
        if (phaseLabelEl) phaseLabelEl.textContent = step.phase;

        if (idx === BOOT_STEPS.length - 1) {
          if (statusPillEl) {
            statusPillEl.textContent = "ONLINE";
            statusPillEl.classList.add("boot-pill--ready");
          }
          schedule(() => finishPreloader(false), reduced ? 240 : 480);
        }
      }, elapsed);
    });
  }

  if (skipBtnEl) {
    skipBtnEl.addEventListener("click", () => finishPreloader(false));
  }

  document.addEventListener("keydown", (event) => {
    if (!isActive) return;
    if (event.key === "Escape" || event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      finishPreloader(false);
    }
  });

  window.GesturePreloader = {
    replay: runBootSequence,
    skip: () => finishPreloader(false)
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", runBootSequence);
  } else {
    runBootSequence();
  }
})();
