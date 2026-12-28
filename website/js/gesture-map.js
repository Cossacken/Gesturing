/* ==========================================================================
   GESTURING (GestureHUD) — Interactive Gesture & Zone Map
   Covers all 3 modules from gesture_core.py & qt_hud_app.py:
   1. Cursor & Windows (enable_mouse)
   2. Music & Volume (enable_music)
   3. Documents & Browser (enable_docs)
   ========================================================================== */
(function () {
  "use strict";

  const GESTURE_MODULES = {
    cursor: {
      moduleTag: "ENABLE_MOUSE · ПРИОРИТЕТНЫЙ РЕЖИМ",
      gestures: [
        {
          id: "cursor-activate",
          name: "Активация курсора",
          tag: "LOCK · 3 КАДРА",
          short: "На первой руке сомкните большой и мизинец, остальные 3 пальца вверх.",
          desc: "Переводит GestureHUD в приоритетный режим управления курсором. Подтверждается за 3 стабильных кадра; при краткой потере руки действует запас tracking_grace_sec (0.22 с), а после выхода — пост-курсорная пауза 0.40 с против ложных срабатываний музыки.",
          zone: "pad",
          zoneLabel: "ZONE: CENTRAL PAD (70%)",
          holdCmd: "CURSOR ACTIVE",
          holdMs: 360,
          holdLabel: "3 кадра (~0.15 с)",
          triggerText: "✓ Режим курсора активирован (grace 0.22 с)",
          fingers: [
            { name: "Большой", state: "pinch" },
            { name: "Указательный", state: "up" },
            { name: "Средний", state: "up" },
            { name: "Безымянный", state: "up" },
            { name: "Мизинец", state: "pinch" }
          ],
          specs: ["is_activation_gesture", "grace: 0.22 с", "post-cooldown: 0.40 с"]
        },
        {
          id: "cursor-move",
          name: "Перемещение курсора",
          tag: "MOVE · ONE-EURO",
          short: "На второй руке согните безымянный и мизинец — ведите большим пальцем внутри рамки.",
          desc: "Координаты кончика большого пальца (THUMB_TIP) проецируются из центральной бирюзовой рамки pad_size через адаптивный 2D One-Euro фильтр на выбранный монитор (или на все мониторы через Virtual Desktop).",
          zone: "pad",
          zoneLabel: "ZONE: CENTRAL PAD (70%)",
          holdCmd: "MOVE (ONE-EURO)",
          holdMs: 520,
          holdLabel: "Непрерывно",
          triggerText: "✓ Плавное ведение курсора · deadzone 3 px",
          fingers: [
            { name: "Большой (курсор)", state: "pinch" },
            { name: "Указательный", state: "up" },
            { name: "Средний", state: "up" },
            { name: "Безымянный", state: "down" },
            { name: "Мизинец", state: "down" }
          ],
          specs: ["OneEuroFilter2D", "pad_size: 70%", "deadzone: 3 px"]
        },
        {
          id: "cursor-lmb",
          name: "ЛКМ (левый клик)",
          tag: "CLICK · DEBOUNCE",
          short: "Быстро опустите и поднимите указательный палец на ведущей руке.",
          desc: "Сгибание и отпускание указательного пальца быстрее порога Drag (0.28 с) отправляет нативный клик SendInput. Встроенный двухкадровый дебаунсер отсекает случайные микродвижения.",
          zone: "pad",
          zoneLabel: "ZONE: CENTRAL PAD (70%)",
          holdCmd: "LMB CLICK",
          holdMs: 320,
          holdLabel: "2 кадра (< 0.28 с)",
          triggerText: "✓ Отправлен нативный левый клик (SendInput)",
          fingers: [
            { name: "Большой", state: "up" },
            { name: "Указательный (кивок)", state: "pinch" },
            { name: "Средний", state: "up" },
            { name: "Безымянный", state: "down" },
            { name: "Мизинец", state: "down" }
          ],
          specs: ["_BoolDebouncer: 2 кадра", "click_debounce: 0.25 с", "win_input.mouse_click"]
        },
        {
          id: "cursor-drag",
          name: "Перетаскивание (Drag)",
          tag: "DRAG · ≥ 0.28 С",
          short: "Опустите и удерживайте указательный палец дольше 0.28 с для захвата объекта.",
          desc: "После удержания указательного пальца ≥ 0.28 с зажимается левая кнопка мыши (mouse_down) — можно переносить окна, выделять текст и перетаскивать файлы. Поднятие пальца безопасно отпускает захват.",
          zone: "pad",
          zoneLabel: "ZONE: CENTRAL PAD (70%)",
          holdCmd: "HOLD → LMB DRAG",
          holdMs: 900,
          holdLabel: "≥ 0.28 с",
          triggerText: "✓ Зажата ЛКМ — режим перетаскивания активен",
          fingers: [
            { name: "Большой", state: "up" },
            { name: "Указательный (удержание)", state: "pinch" },
            { name: "Средний", state: "up" },
            { name: "Безымянный", state: "down" },
            { name: "Мизинец", state: "down" }
          ],
          specs: ["drag_hold_threshold: 0.28 с", "Защита в finally:", "Безопасный сброс"]
        },
        {
          id: "cursor-rmb",
          name: "ПКМ (правый клик)",
          tag: "RMB · ГИСТЕРЕЗИС",
          short: "Опустите и поднимите средний палец при поднятом указательном.",
          desc: "Кивок средним пальцем вызывает контекстное меню. Алгоритм учитывает сухожильную связь с безымянным пальцем и на 0.06 с замораживает перемещение курсора, чтобы контекстное меню Windows не сбивалось.",
          zone: "pad",
          zoneLabel: "ZONE: CENTRAL PAD (70%)",
          holdCmd: "RMB CLICK",
          holdMs: 360,
          holdLabel: "1–2 кадра",
          triggerText: "✓ Правый клик + freeze движения 0.06 с",
          fingers: [
            { name: "Большой", state: "up" },
            { name: "Указательный", state: "up" },
            { name: "Средний (кивок)", state: "pinch" },
            { name: "Безымянный", state: "down" },
            { name: "Мизинец", state: "down" }
          ],
          specs: ["rmb_move_freeze: 0.06 с", "rmb_feedback: 0.40 с", "Гистерезис кивка"]
        },
        {
          id: "cursor-alttab",
          name: "Переключение окон",
          tag: "ALT+TAB / SHIFT",
          short: "При активном курсоре покажите «Шаку» (большой + мизинец) и удержите ~0.2 с.",
          desc: "Половина кадра определяет направление переключения: «Шака» в правой половине отправляет Alt+Tab (вперёд), в левой половине — Alt+Shift+Tab (назад). Работает одинаково для обеих рук.",
          zone: "split",
          zoneLabel: "ZONE: ЛЕВАЯ / ПРАВАЯ ПОЛОВИНЫ КАДРА",
          holdCmd: "ALT+TAB / ALT+SHIFT+TAB",
          holdMs: 800,
          holdLabel: "gesture_hold × 0.8 (~0.18 с)",
          triggerText: "✓ Окно переключено (cooldown 1.0 с)",
          fingers: [
            { name: "Большой", state: "up" },
            { name: "Указательный", state: "down" },
            { name: "Средний", state: "down" },
            { name: "Безымянный", state: "down" },
            { name: "Мизинец", state: "up" }
          ],
          specs: ["is_switch_gesture", "x > 0.5 → Alt+Tab", "x ≤ 0.5 → Alt+Shift+Tab"]
        }
      ]
    },

    music: {
      moduleTag: "ENABLE_MUSIC · ЛЕВАЯ ВЕРХНЯЯ ЗОНА",
      gestures: [
        {
          id: "music-volume",
          name: "Громкость Windows",
          tag: "PYCAW · PINCH",
          short: "Поднят только указательный — сводите и разводите большой и указательный пальцы.",
          desc: "После прогрева в 3 кадра GestureHUD считывает реальную системную громкость Windows через pycaw и плавно регулирует её пропорционально расстоянию щипка (сглаживание music_smooth_alpha).",
          zone: "music",
          zoneLabel: "ZONE: MUSIC (x < X_ZONE, y < Y_ZONE)",
          holdCmd: "SYNC VOLUME (PYCAW)",
          holdMs: 550,
          holdLabel: "3 кадра прогрева",
          triggerText: "✓ Громкость синхронизирована с микшером Windows",
          fingers: [
            { name: "Большой (щипок)", state: "pinch" },
            { name: "Указательный (щипок)", state: "pinch" },
            { name: "Средний", state: "down" },
            { name: "Безымянный", state: "down" },
            { name: "Мизинец", state: "down" }
          ],
          specs: ["pycaw MasterVolume", "Прогрев: 3 кадра", "x < X_ZONE, y < Y_ZONE"]
        },
        {
          id: "music-play",
          name: "Play / Pause",
          tag: "MEDIA · HOLD",
          short: "Откройте ладонь (4 пальца вверх) в левой верхней зоне и удержите до заполнения шкалы.",
          desc: "Короткое удержание защищает плеер от случайных взмахов руки. По заполнении бирюзовой шкалы отправляется системная медиа-клавиша VK_MEDIA_PLAY_PAUSE.",
          zone: "music",
          zoneLabel: "ZONE: MUSIC (x < X_ZONE, y < Y_ZONE)",
          holdCmd: "HOLD → PLAY / PAUSE",
          holdMs: 850,
          holdLabel: "gesture_hold_sec (0.22 с)",
          triggerText: "✓ Команда PLAY / PAUSE выполнена",
          fingers: [
            { name: "Большой", state: "up" },
            { name: "Указательный", state: "up" },
            { name: "Средний", state: "up" },
            { name: "Безымянный", state: "up" },
            { name: "Мизинец", state: "up" }
          ],
          specs: ["4 пальца вверх", "hold_bar: 0.22 с", "VK_MEDIA_PLAY_PAUSE"]
        },
        {
          id: "music-next",
          name: "Следующий трек",
          tag: "NEXT · VICTORY",
          short: "Покажите жест «Виктория» (указательный + средний) и удержите шкалу.",
          desc: "Переключает композицию вперёд в Spotify, Яндекс Музыке, YouTube или любом плеере Windows, поддерживающем стандартные мультимедийные клавиши.",
          zone: "music",
          zoneLabel: "ZONE: MUSIC (x < X_ZONE, y < Y_ZONE)",
          holdCmd: "HOLD → NEXT TRACK",
          holdMs: 850,
          holdLabel: "gesture_hold_sec (0.22 с)",
          triggerText: "✓ Команда NEXT TRACK выполнена",
          fingers: [
            { name: "Большой", state: "down" },
            { name: "Указательный", state: "up" },
            { name: "Средний", state: "up" },
            { name: "Безымянный", state: "down" },
            { name: "Мизинец", state: "down" }
          ],
          specs: ["Жест «Виктория»", "hold_bar: 0.22 с", "VK_MEDIA_NEXT_TRACK"]
        },
        {
          id: "music-prev",
          name: "Предыдущий трек",
          tag: "PREV · SHAKA",
          short: "Покажите «Шаку» (большой + мизинец) любой рукой и удержите шкалу.",
          desc: "Алгоритм инвариантен к левой и правой руке: возврат к предыдущему треку срабатывает стабильно независимо от того, какой рукой вы пользуетесь.",
          zone: "music",
          zoneLabel: "ZONE: MUSIC (x < X_ZONE, y < Y_ZONE)",
          holdCmd: "HOLD → PREV TRACK",
          holdMs: 850,
          holdLabel: "gesture_hold_sec (0.22 с)",
          triggerText: "✓ Команда PREV TRACK выполнена",
          fingers: [
            { name: "Большой", state: "up" },
            { name: "Указательный", state: "down" },
            { name: "Средний", state: "down" },
            { name: "Безымянный", state: "down" },
            { name: "Мизинец", state: "up" }
          ],
          specs: ["Левая или правая рука", "hold_bar: 0.22 с", "VK_MEDIA_PREV_TRACK"]
        }
      ]
    },

    docs: {
      moduleTag: "ENABLE_DOCS · ПРАВАЯ ВЕРХНЯЯ ЗОНА",
      gestures: [
        {
          id: "docs-scroll",
          name: "Прокрутка страниц (Scroll)",
          tag: "SCROLL · ЩЕПОТКА",
          short: "Сомкните кончики большого, указательного и среднего, безымянный и мизинец согнуты — двигайте кистью вверх/вниз.",
          desc: "Жест «щепотка» (is_cross_gesture) захватывает вертикальное движение запястья и преобразует его в нативную прокрутку колеса мыши win_input.mouse_scroll — удобно для PDF, браузера и кода.",
          zone: "docs",
          zoneLabel: "ZONE: DOCUMENTS (x ≥ X_ZONE, y < Y_ZONE)",
          holdCmd: "SCROLL LOCK",
          holdMs: 520,
          holdLabel: "2 кадра захвата",
          triggerText: "✓ Прокрутка активна — двигайте кистью вверх/вниз",
          fingers: [
            { name: "Большой (щепотка)", state: "pinch" },
            { name: "Указательный (щепотка)", state: "pinch" },
            { name: "Средний (щепотка)", state: "pinch" },
            { name: "Безымянный", state: "down" },
            { name: "Мизинец", state: "down" }
          ],
          specs: ["is_cross_gesture", "win_input.mouse_scroll", "Настраиваемая чувствительность"]
        },
        {
          id: "docs-zoom",
          name: "Масштаб (Ctrl + / Ctrl -)",
          tag: "ZOOM · PINCH DELTA",
          short: "Поднят только указательный — разводите или сводите с большим пальцем для увеличения/уменьшения.",
          desc: "Отслеживает дельту расстояния щипка относительно стартового якоря (zoom_anchor) и отправляет сочетания Ctrl+= или Ctrl+- с настраиваемым порогом и задержкой.",
          zone: "docs",
          zoneLabel: "ZONE: DOCUMENTS (x ≥ X_ZONE, y < Y_ZONE)",
          holdCmd: "ZOOM (CTRL+ / CTRL-)",
          holdMs: 700,
          holdLabel: "zoom_cooldown (0.55 с)",
          triggerText: "✓ Масштаб обновлён (Ctrl + / Ctrl -)",
          fingers: [
            { name: "Большой (дельта)", state: "pinch" },
            { name: "Указательный (дельта)", state: "pinch" },
            { name: "Средний", state: "down" },
            { name: "Безымянный", state: "down" },
            { name: "Мизинец", state: "down" }
          ],
          specs: ["zoom_threshold: 0.05", "zoom_cooldown: 0.55 с", "win_input.send_zoom"]
        }
      ]
    }
  };

  const tabBtns = Array.from(document.querySelectorAll("[data-module-tab]"));
  const gestureListEl = document.getElementById("gesture-list");
  const zoneActiveBadgeEl = document.getElementById("zone-active-badge");
  const detailBadgeEl = document.getElementById("detail-badge");
  const detailTitleEl = document.getElementById("detail-title");
  const detailDescEl = document.getElementById("detail-desc");
  const detailFingersEl = document.getElementById("detail-fingers");
  const detailSpecsEl = document.getElementById("detail-specs");
  const holdHudEl = document.getElementById("zone-hold-hud");
  const holdCmdEl = document.getElementById("zone-hold-cmd");
  const holdTimeEl = document.getElementById("zone-hold-time");
  const holdFillEl = document.getElementById("zone-hold-fill");
  const holdStatusEl = document.getElementById("zone-hold-status");
  const replayHoldBtn = document.getElementById("btn-replay-hold");

  const musicZoneEl = document.querySelector('[data-zone-id="music"]');
  const docsZoneEl = document.querySelector('[data-zone-id="docs"]');
  const padZoneEl = document.querySelector('[data-zone-id="pad"]');
  const splitLeftEl = document.getElementById("zone-split-left");
  const splitRightEl = document.getElementById("zone-split-right");

  if (!gestureListEl || !tabBtns.length) return;

  let currentModuleKey = "cursor";
  let currentGesture = GESTURE_MODULES.cursor.gestures[0];
  let holdRafId = null;

  function stopHoldAnimation() {
    if (holdRafId !== null) {
      window.cancelAnimationFrame(holdRafId);
      holdRafId = null;
    }
  }

  function runHoldAnimation(gesture) {
    stopHoldAnimation();
    if (!holdFillEl || !holdHudEl) return;

    const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (holdCmdEl) holdCmdEl.textContent = gesture.holdCmd;
    if (holdTimeEl) holdTimeEl.textContent = gesture.holdLabel;

    if (reduced) {
      holdFillEl.style.width = "100%";
      holdHudEl.classList.add("is-triggered");
      if (holdStatusEl) holdStatusEl.textContent = gesture.triggerText;
      return;
    }

    holdHudEl.classList.remove("is-triggered");
    holdFillEl.style.width = "0%";
    if (holdStatusEl) holdStatusEl.textContent = "Удержание жеста...";

    const startTs = performance.now();
    const duration = gesture.holdMs || 700;

    function tick(now) {
      const progress = Math.min(1, (now - startTs) / duration);
      holdFillEl.style.width = (progress * 100).toFixed(1) + "%";

      if (progress < 1) {
        holdRafId = window.requestAnimationFrame(tick);
      } else {
        holdRafId = null;
        holdHudEl.classList.add("is-triggered");
        if (holdStatusEl) holdStatusEl.textContent = gesture.triggerText;
      }
    }

    holdRafId = window.requestAnimationFrame(tick);
  }

  function highlightZone(zoneKey) {
    if (musicZoneEl) musicZoneEl.classList.toggle("is-zone-active", zoneKey === "music");
    if (docsZoneEl) docsZoneEl.classList.toggle("is-zone-active", zoneKey === "docs");

    if (padZoneEl) {
      padZoneEl.classList.toggle("is-zone-active", zoneKey === "pad");
      padZoneEl.classList.toggle("is-zone-dimmed", zoneKey === "music" || zoneKey === "docs");
    }

    const showSplit = zoneKey === "split";
    if (splitLeftEl) splitLeftEl.classList.toggle("is-visible", showSplit);
    if (splitRightEl) splitRightEl.classList.toggle("is-visible", showSplit);
  }

  function selectGesture(gesture, animateHold) {
    currentGesture = gesture;
    const mod = GESTURE_MODULES[currentModuleKey];

    if (zoneActiveBadgeEl) zoneActiveBadgeEl.textContent = gesture.zoneLabel;
    if (detailBadgeEl) detailBadgeEl.textContent = mod.moduleTag;
    if (detailTitleEl) detailTitleEl.textContent = gesture.name;
    if (detailDescEl) detailDescEl.textContent = gesture.desc;

    if (detailFingersEl) {
      detailFingersEl.innerHTML = "";
      gesture.fingers.forEach((f) => {
        const chip = document.createElement("span");
        chip.className = "finger-chip" + (f.state === "up" ? " is-up" : f.state === "pinch" ? " is-pinch" : "");
        const icon = f.state === "up" ? "▲ " : f.state === "pinch" ? "◆ " : "▽ ";
        chip.textContent = icon + f.name;
        detailFingersEl.appendChild(chip);
      });
    }

    if (detailSpecsEl) {
      detailSpecsEl.innerHTML = "";
      gesture.specs.forEach((s) => {
        const pill = document.createElement("span");
        pill.className = "spec-pill";
        pill.textContent = s;
        detailSpecsEl.appendChild(pill);
      });
    }

    // Highlight selected list button
    gestureListEl.querySelectorAll(".gesture-item").forEach((el) => {
      const isSel = el.getAttribute("data-gesture-id") === gesture.id;
      el.classList.toggle("is-selected", isSel);
      el.setAttribute("aria-pressed", String(isSel));
    });

    highlightZone(gesture.zone);
    if (animateHold) {
      runHoldAnimation(gesture);
    }
  }

  function renderModule(moduleKey, animateFirst) {
    const mod = GESTURE_MODULES[moduleKey];
    if (!mod) return;
    currentModuleKey = moduleKey;

    tabBtns.forEach((btn) => {
      const active = btn.getAttribute("data-module-tab") === moduleKey;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", String(active));
    });

    gestureListEl.setAttribute("aria-labelledby", "tab-" + moduleKey);
    gestureListEl.innerHTML = "";

    mod.gestures.forEach((g) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "gesture-item";
      btn.setAttribute("data-gesture-id", g.id);

      const top = document.createElement("div");
      top.className = "gesture-item__top";

      const name = document.createElement("span");
      name.className = "gesture-item__name";
      name.textContent = g.name;

      const tag = document.createElement("span");
      tag.className = "gesture-item__tag";
      tag.textContent = g.tag;

      const short = document.createElement("span");
      short.className = "gesture-item__short";
      short.textContent = g.short;

      top.appendChild(name);
      top.appendChild(tag);
      btn.appendChild(top);
      btn.appendChild(short);

      btn.addEventListener("click", () => selectGesture(g, true));
      gestureListEl.appendChild(btn);
    });

    selectGesture(mod.gestures[0], animateFirst);
  }

  tabBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.getAttribute("data-module-tab");
      renderModule(key, true);
    });
  });

  /* Clicking directly on zones in the schematic switches module */
  if (musicZoneEl) {
    musicZoneEl.addEventListener("click", () => renderModule("music", true));
  }
  if (docsZoneEl) {
    docsZoneEl.addEventListener("click", () => renderModule("docs", true));
  }
  if (padZoneEl) {
    padZoneEl.addEventListener("click", () => renderModule("cursor", true));
  }

  if (replayHoldBtn) {
    replayHoldBtn.addEventListener("click", () => {
      if (currentGesture) runHoldAnimation(currentGesture);
    });
  }

  renderModule("cursor", true);
})();
