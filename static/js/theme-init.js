/**
 * theme-init.js — loaded synchronously in <head> so a saved light-mode choice
 * is on <html> before CSS paints. Dark is the default (no attribute).
 * Same storage key as every other FirmXOS app, so the choice carries over.
 */
(function () {
  "use strict";
  try {
    if (localStorage.getItem("firmxos-theme") === "light") {
      document.documentElement.setAttribute("data-theme", "light");
    }
  } catch (e) { /* storage unavailable: stay on dark */ }
})();
