/** login.js — show/hide password on the login page. */
(function () {
  "use strict";
  const button = document.getElementById("togglePassword");
  const input = document.getElementById("password");
  if (!button || !input) return;
  button.addEventListener("click", () => {
    input.type = input.type === "password" ? "text" : "password";
    button.setAttribute("aria-label", input.type === "password" ? "Show password" : "Hide password");
  });
})();
