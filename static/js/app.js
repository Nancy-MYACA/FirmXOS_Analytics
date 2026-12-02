/**
 * app.js — Page chrome shared by every page: sidebar toggle, day/night toggle,
 * flash messages. Loaded from base.html.
 */
(function () {
  "use strict";

  function initSidebar() {
    const toggle = document.getElementById("sidebarToggle");
    const sidebar = document.getElementById("sidebar");
    const main = document.getElementById("main");
    if (!toggle || !sidebar) return;
    toggle.addEventListener("click", () => sidebar.classList.toggle("open"));
    if (main) {
      main.addEventListener("click", (e) => {
        if (window.innerWidth <= 768 && sidebar.classList.contains("open") && !toggle.contains(e.target)) {
          sidebar.classList.remove("open");
        }
      });
    }
  }

  function initThemeToggle() {
    const button = document.getElementById("themeToggle");
    if (!button) return;
    button.addEventListener("click", () => {
      const root = document.documentElement;
      const next = root.getAttribute("data-theme") === "light" ? "dark" : "light";
      if (next === "light") root.setAttribute("data-theme", "light");
      else root.removeAttribute("data-theme");
      try { localStorage.setItem("firmxos-theme", next); } catch (e) { /* not persisted */ }
    });
  }

  function initFlash() {
    document.addEventListener("click", (e) => {
      const close = e.target.closest(".flash__close");
      if (close) close.parentElement.remove();
    });
    setTimeout(() => {
      document.querySelectorAll(".flash-container .flash").forEach((el) => {
        el.classList.add("flash--fading");
        setTimeout(() => el.remove(), 400);
      });
    }, 5000);
  }

  initSidebar();
  initThemeToggle();
  initFlash();
})();
