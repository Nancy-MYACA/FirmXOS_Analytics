/**
 * api.js — Calls this app's own /api endpoints (never GHL directly).
 * A 401 means the session ended: send the person to the login page.
 */

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

export class ApiClient {
  constructor() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    this.csrfToken = meta ? meta.content : "";
  }

  async get(path, params, { signal } = {}) {
    const query = params ? `?${params.toString()}` : "";
    return this._send(`${path}${query}`, { method: "GET", signal });
  }

  async post(path) {
    return this._send(path, { method: "POST", headers: { "X-CSRFToken": this.csrfToken } });
  }

  async _send(url, options) {
    let response;
    try {
      response = await fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" }, ...options });
    } catch (err) {
      if (err.name === "AbortError") throw err;
      throw new ApiError("Could not reach the dashboard server.", 0);
    }
    if (response.status === 401) {
      window.location.assign(`/auth/login?next=${encodeURIComponent(window.location.pathname + window.location.search)}`);
      throw new ApiError("Session ended — redirecting to login.", 401);
    }
    let body = null;
    try { body = await response.json(); } catch (e) { body = null; }
    if (!response.ok) {
      throw new ApiError((body && body.message) || `Request failed (${response.status}).`, response.status);
    }
    return body;
  }
}
