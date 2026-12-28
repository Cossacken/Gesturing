/* ==========================================================================
   GESTURING (GestureHUD) — Main UI Controller
   - Studio logo slot loader (website/assets/studio-logo.png + SVG fallback)
   - Scroll reveal animations
   - Navigation spy & mobile menu
   - Intro replay & Release modal
   ========================================================================== */
(function () {
  "use strict";

  /* 1. Studio Logo Slot Auto-Upgrade
     Put website/assets/studio-logo.png in place — both Preloader and Footer
     slots automatically switch from the SVG fallback badge to the studio PNG. */
  function initStudioLogoSlots() {
    const slots = Array.from(document.querySelectorAll("[data-studio-slot]"));
    if (!slots.length) return;

    const logoSrc = "./assets/studio-logo.png";

    function applyLogoImage(src) {
      slots.forEach((slot) => {
        const img = slot.querySelector(".studio-logo-slot__img");
        const fallback = slot.querySelector(".studio-logo-slot__fallback");
        if (!img || !fallback) return;
        img.src = src;
        img.hidden = false;
        fallback.hidden = true;
      });
    }

    // Check smoothly without throwing console errors if file isn't added yet.
    const probe = new Image();
    probe.onload = function () {
      if (probe.naturalWidth > 0) {
        applyLogoImage(logoSrc);
      }
    };
    probe.onerror = function () {
      // Keep crisp vector SVG fallback visible until studio-logo.png is provided.
    };
    probe.src = logoSrc;
  }

  /* 2. Scroll Reveal (respects prefers-reduced-motion) */
  function initScrollReveal() {
    const elements = Array.from(document.querySelectorAll(".reveal"));
    if (!elements.length) return;

    const reduced =
      window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    if (reduced || !("IntersectionObserver" in window)) {
      elements.forEach((el) => el.classList.add("is-visible"));
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.02, rootMargin: "0px 0px 40px 0px" }
    );

    elements.forEach((el) => observer.observe(el));
  }

  /* 3. Mobile Navigation Burger & Scroll Spy */
  function initNavigation() {
    const burger = document.getElementById("nav-burger");
    const nav = document.getElementById("site-nav");
    const navLinks = Array.from(document.querySelectorAll(".site-nav .nav-link"));

    if (burger && nav) {
      burger.addEventListener("click", () => {
        const open = nav.classList.toggle("is-open");
        burger.setAttribute("aria-expanded", String(open));
      });

      navLinks.forEach((link) => {
        link.addEventListener("click", () => {
          nav.classList.remove("is-open");
          burger.setAttribute("aria-expanded", "false");
        });
      });

      document.addEventListener("click", (e) => {
        if (!nav.classList.contains("is-open")) return;
        if (!nav.contains(e.target) && !burger.contains(e.target)) {
          nav.classList.remove("is-open");
          burger.setAttribute("aria-expanded", "false");
        }
      });
    }

    // Active section highlight
    const sections = navLinks
      .map((link) => document.querySelector(link.getAttribute("href")))
      .filter(Boolean);

    if (!sections.length || !("IntersectionObserver" in window)) return;

    const spy = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) return;
          const id = "#" + entry.target.id;
          navLinks.forEach((link) => {
            link.classList.toggle("is-active", link.getAttribute("href") === id);
          });
        });
      },
      { rootMargin: "-35% 0px -55% 0px" }
    );

    sections.forEach((sec) => spy.observe(sec));
  }

  /* 4. Replay Intro Buttons */
  function initReplayIntro() {
    const replayBtns = Array.from(document.querySelectorAll("[data-replay-intro]"));
    replayBtns.forEach((btn) => {
      btn.addEventListener("click", () => {
        if (window.GesturePreloader && typeof window.GesturePreloader.replay === "function") {
          window.GesturePreloader.replay();
        }
      });
    });
  }

  /* 5. Release Stub Modal */
  function initReleaseModal() {
    const openBtn = document.getElementById("btn-download-release");
    const modal = document.getElementById("release-modal");
    const closeBtn = document.getElementById("release-modal-close");
    const okBtn = document.getElementById("release-modal-ok");

    if (!openBtn || !modal) return;

    function openModal() {
      modal.hidden = false;
      document.body.classList.add("is-modal-open");
      if (okBtn) okBtn.focus();
    }

    function closeModal() {
      modal.hidden = true;
      document.body.classList.remove("is-modal-open");
      openBtn.focus();
    }

    openBtn.addEventListener("click", openModal);
    if (closeBtn) closeBtn.addEventListener("click", closeModal);
    if (okBtn) okBtn.addEventListener("click", closeModal);

    modal.addEventListener("click", (e) => {
      if (e.target === modal) closeModal();
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !modal.hidden) {
        closeModal();
      }
    });
  }

  /* 6. Footer Year */
  function initFooterYear() {
    const el = document.getElementById("footer-year");
    if (el) el.textContent = String(new Date().getFullYear());
  }

  document.addEventListener("DOMContentLoaded", () => {
    initStudioLogoSlots();
    initScrollReveal();
    initNavigation();
    initReplayIntro();
    initReleaseModal();
    initFooterYear();
  });
})();
