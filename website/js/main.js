/* ==========================================================================
   GESTURING (GestureHUD) — Main UI Controller
   - Scroll reveal animations
   - Navigation spy & mobile menu
   - Intro replay & live GitHub Release metadata
   ========================================================================== */
(function () {
  "use strict";

  /* 1. Scroll Reveal (respects prefers-reduced-motion) */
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

  /* 4. Live GitHub Release Metadata (auto-updates version & file size) */
  function initLatestReleaseMeta() {
    const pill = document.getElementById("release-meta-pill");
    const downloadLink = document.getElementById("btn-download-release");
    if (!pill || !window.fetch) return;

    const apiUrl = "https://api.github.com/repos/Cossacken/Gesturing/releases/latest";

    window
      .fetch(apiUrl, { headers: { Accept: "application/vnd.github+json" } })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!data || !data.tag_name) return;
        const assets = Array.isArray(data.assets) ? data.assets : [];
        const zipAsset =
          assets.find((a) => /GestureHUD.*\.zip$/i.test(a.name)) ||
          assets.find((a) => /\.zip$|\.exe$/i.test(a.name));

        const parts = ["● " + data.tag_name, "Portable ZIP"];
        if (zipAsset && typeof zipAsset.size === "number" && zipAsset.size > 0) {
          const mb = (zipAsset.size / (1024 * 1024)).toFixed(1);
          parts.push(mb + " МБ");
        }
        pill.textContent = parts.join(" · ");

        if (downloadLink && zipAsset && zipAsset.browser_download_url) {
          downloadLink.href = zipAsset.browser_download_url;
        }
      })
      .catch(() => {
        // Keep static verified fallback metadata silently when offline
      });
  }

  /* 5. Footer Year */
  function initFooterYear() {
    const el = document.getElementById("footer-year");
    if (el) el.textContent = String(new Date().getFullYear());
  }

  document.addEventListener("DOMContentLoaded", () => {
    initScrollReveal();
    initNavigation();
    initReplayIntro();
    initLatestReleaseMeta();
    initFooterYear();
  });
})();
