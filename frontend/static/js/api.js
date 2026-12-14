/* Shared helpers: API client, token handling, form utilities.
 *
 * Token strategy
 *  - access token  : short-lived, kept in sessionStorage and sent as "Authorization: Bearer"
 *  - refresh token : httpOnly cookie set by the backend (JS can never read it).
 *                    On a 401 we call POST /auth/refresh once and retry the request.
 */
(function () {
  "use strict";

  var API = window.APP_CONFIG.apiBase;
  var TOKEN_KEY = "access_token";
  var STORE_KEY = "active_store_id";

  // ---- storage (wrapped: can throw in private mode) ----------------------
  function store(key, value) {
    try {
      if (value === null || value === undefined) sessionStorage.removeItem(key);
      else sessionStorage.setItem(key, value);
    } catch (e) { /* ignore */ }
  }
  function load(key) {
    try { return sessionStorage.getItem(key); } catch (e) { return null; }
  }
  function persist(key, value) {
    try {
      if (value === null || value === undefined) localStorage.removeItem(key);
      else localStorage.setItem(key, value);
    } catch (e) { /* ignore */ }
  }
  function readPersist(key) {
    try { return localStorage.getItem(key); } catch (e) { return null; }
  }

  var getToken = function () { return load(TOKEN_KEY); };
  var setToken = function (t) { store(TOKEN_KEY, t); updateNav(); };
  var clearToken = function () { store(TOKEN_KEY, null); updateNav(); };

  function getActiveStoreId() {
    var raw = readPersist(STORE_KEY);
    if (!raw) return null;
    var id = parseInt(raw, 10);
    return Number.isFinite(id) ? id : null;
  }
  function setActiveStoreId(id) {
    if (id === null || id === undefined || id === "") persist(STORE_KEY, null);
    else persist(STORE_KEY, String(id));
  }
  function authHeaders(extra) {
    var headers = Object.assign({ Accept: "application/json" }, extra || {});
    var token = getToken();
    if (token) headers.Authorization = "Bearer " + token;
    var storeId = getActiveStoreId();
    if (storeId) headers["X-Store-Id"] = String(storeId);
    return headers;
  }

  // ---- fetch wrapper ------------------------------------------------------
  /* Returns {ok, status, data}. Never throws on HTTP errors. */
  async function request(path, opts) {
    opts = opts || {};
    var attempt = async function () {
      var headers = authHeaders(opts.body !== undefined ? { "Content-Type": "application/json" } : {});
      if (!opts.auth) delete headers.Authorization;
      if (!opts.auth) delete headers["X-Store-Id"];
      else if (opts.auth && !getToken()) delete headers.Authorization;
      var res;
      try {
        res = await fetch(API + path, {
          method: opts.method || (opts.body !== undefined ? "POST" : "GET"),
          headers: headers,
          body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
          credentials: "include", // send/receive the refresh cookie
        });
      } catch (e) {
        return { ok: false, status: 0, data: { error: "Cannot reach the server at " + API + ". Is the backend running?" } };
      }
      var data = {};
      try { data = await res.json(); } catch (e) { /* non-JSON body */ }
      return { ok: res.ok, status: res.status, data: data };
    };

    var result = await attempt();
    if (opts.auth && result.status === 401 && !opts._retried) {
      if (await refreshAccessToken()) {
        opts._retried = true;
        result = await attempt();
      }
    }
    return result;
  }

  async function requestUpload(path, formData, opts) {
    opts = opts || {};
    async function attempt() {
      var headers = authHeaders();
      if (opts.auth === false) {
        delete headers.Authorization;
        delete headers["X-Store-Id"];
      }
      var response;
      try {
        response = await fetch(API + path, {
          method: opts.method || "POST",
          headers: headers,
          body: formData,
          credentials: "include",
        });
      } catch (e) {
        return { ok: false, status: 0, data: { error: "Cannot reach the server at " + API + ". Is the backend running?" } };
      }
      var data = {};
      try { data = await response.json(); } catch (e) { /* non-JSON body */ }
      return { ok: response.ok, status: response.status, data: data };
    }
    var result = await attempt();
    if (opts.auth !== false && result.status === 401 && !opts._retried) {
      if (await refreshAccessToken()) {
        opts._retried = true;
        result = await attempt();
      }
    }
    return result;
  }

  async function download(path) {
    async function attempt() {
      var headers = authHeaders({ Accept: "*/*" });
      try {
        var response = await fetch(API + path, { headers: headers, credentials: "include" });
        if (!response.ok) {
          var data = {};
          try { data = await response.json(); } catch (e) { /* non-JSON body */ }
          return { ok: false, status: response.status, data: data };
        }
        return {
          ok: true,
          status: response.status,
          blob: await response.blob(),
          filename: ((response.headers.get("Content-Disposition") || "").match(/filename="?([^";]+)"?/i) || [])[1],
        };
      } catch (e) {
        return { ok: false, status: 0, data: { error: "Cannot reach the server at " + API + ". Is the backend running?" } };
      }
    }
    var result = await attempt();
    if (result.status === 401 && await refreshAccessToken()) result = await attempt();
    return result;
  }

  var refreshing = null;
  function refreshAccessToken() {
    if (!refreshing) {
      refreshing = (async function () {
        var res;
        try {
          res = await fetch(API + "/auth/refresh", { method: "POST", credentials: "include" });
        } catch (e) { return false; }
        if (!res.ok) { clearToken(); return false; }
        var data = await res.json();
        setToken(data.access_token);
        return true;
      })().finally(function () { refreshing = null; });
    }
    return refreshing;
  }

  /* Make sure we have a usable session; otherwise go to /login. Returns true if signed in. */
  async function requireAuth() {
    if (getToken()) return true;
    if (await refreshAccessToken()) return true;
    window.location.href = "/login?next=" + encodeURIComponent(location.pathname + location.search);
    return false;
  }

  /* Called after any successful login-type response. */
  function finishLogin(data, fallbackUrl) {
    setToken(data.access_token);
    var next = new URLSearchParams(location.search).get("next");
    // only allow same-site relative paths
    window.location.href = next && /^\/[^/\\]/.test(next) ? next : fallbackUrl;
  }

  async function logout() {
    await request("/auth/logout", { method: "POST" });
    clearToken();
    setActiveStoreId(null);
    window.location.href = "/login";
  }

  // ---- UI helpers ---------------------------------------------------------
  function $(sel, root) { return (root || document).querySelector(sel); }

  function showAlert(el, kind, text) {
    if (!el) return;
    el.className = "alert alert-" + kind;
    el.textContent = text;
    el.hidden = false;
  }
  function hideAlert(el) { if (el) el.hidden = true; }

  function clearFieldErrors(form) {
    form.querySelectorAll(".field-error").forEach(function (n) { n.textContent = ""; });
    form.querySelectorAll(".invalid").forEach(function (n) { n.classList.remove("invalid"); });
  }

  /* Map backend {errors:{field:msg}} onto the matching inputs. Returns true if any matched. */
  function showFieldErrors(form, errors) {
    var matched = false;
    Object.keys(errors || {}).forEach(function (name) {
      var input = form.querySelector('[name="' + name + '"]');
      var slot = form.querySelector('[data-error-for="' + name + '"]');
      if (input) input.classList.add("invalid");
      if (slot) { slot.textContent = errors[name]; matched = true; }
    });
    return matched;
  }

  /* Generic error display for a failed API result. */
  function reportError(form, alertEl, res) {
    var d = res.data || {};
    if (d.errors && showFieldErrors(form, d.errors)) {
      showAlert(alertEl, "error", "Please fix the highlighted fields.");
    } else if (d.errors) {
      showAlert(alertEl, "error", Object.values(d.errors).join(" "));
    } else {
      showAlert(alertEl, "error", d.error || "Something went wrong (HTTP " + res.status + ").");
    }
  }

  /* Read a form into a plain object; blanks are dropped (backend treats them as missing). */
  function formObject(form) {
    var out = {};
    new FormData(form).forEach(function (v, k) {
      if (k === "cf-turnstile-response") return;
      v = typeof v === "string" ? v.trim() : v;
      if (v !== "") out[k] = v;
    });
    return out;
  }

  /* Disable the submit button while a request is in flight. */
  async function withBusy(form, fn) {
    var btn = form.querySelector('button[type="submit"]');
    var label = btn && btn.textContent;
    if (btn) { btn.disabled = true; btn.textContent = "Please wait…"; }
    try { return await fn(); }
    finally { if (btn) { btn.disabled = false; btn.textContent = label; } }
  }

  /* Fill a <select> with store types from GET /auth/register. */
  async function loadStoreTypes(select) {
    var res = await request("/auth/register");
    select.innerHTML = "";
    var first = document.createElement("option");
    first.value = ""; first.textContent = res.ok ? "Select store type…" : "Could not load store types";
    select.appendChild(first);
    if (!res.ok) return false;
    res.data.store_types.forEach(function (t) {
      var o = document.createElement("option");
      o.value = t.id; o.textContent = t.name;
      select.appendChild(o);
    });
    return true;
  }

  var NAV_PATHS = {
    dashboard: "/dashboard",
    products: "/products",
    customers: "/customers",
    orders: "/orders",
    "customer-notify": "/customer-notify",
    sales: "/sales",
    tools: "/tools",
    packing: "/packing",
    shipping: "/shipping",
    whatsapp: "/whatsapp",
    settings: "/settings",
    notifications: "/notifications",
  };

  function setNotificationBadge(count) {
    var badge = document.getElementById("notifications-badge");
    var bell = document.getElementById("notifications-bell");
    if (!badge) return;
    var n = Math.max(0, Number(count) || 0);
    if (n <= 0) {
      badge.hidden = true;
      badge.textContent = "0";
      if (bell) bell.setAttribute("aria-label", "Notifications");
      return;
    }
    badge.hidden = false;
    badge.textContent = n > 99 ? "99+" : String(n);
    if (bell) bell.setAttribute("aria-label", "Notifications, " + n + " unread");
  }

  async function refreshNotificationBadge() {
    if (!getToken()) {
      setNotificationBadge(0);
      return;
    }
    var res = await request("/notifications/summary", { auth: true });
    if (!res.ok) return;
    setNotificationBadge((res.data.summary && res.data.summary.unread_count) || 0);
  }

  function markActiveNav() {
    var path = location.pathname.replace(/\/$/, "") || "/";
    document.querySelectorAll(".module-nav-item[data-nav]").forEach(function (link) {
      var key = link.getAttribute("data-nav");
      var target = NAV_PATHS[key] || "";
      var on = path === target || (target !== "/" && path.indexOf(target) === 0);
      link.classList.toggle("active", on);
      if (on) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    });
  }

  function initials(name) {
    var parts = String(name || "").trim().split(/\s+/).filter(Boolean);
    if (!parts.length) return "S";
    if (parts.length === 1) return parts[0].slice(0, 1).toUpperCase();
    return (parts[0].slice(0, 1) + parts[parts.length - 1].slice(0, 1)).toUpperCase();
  }

  function closeStoreMenu() {
    var storeBtn = document.getElementById("store-switcher-btn");
    var storeMenu = document.getElementById("store-switcher-dropdown");
    if (storeMenu) storeMenu.hidden = true;
    if (storeBtn) storeBtn.setAttribute("aria-expanded", "false");
  }

  function renderStoreOptions(stores, activeId) {
    var list = document.getElementById("store-switcher-list");
    if (!list) return;
    list.replaceChildren();
    if (!stores.length) {
      var empty = document.createElement("p");
      empty.className = "hint";
      empty.style.margin = "8px 10px";
      empty.textContent = "No stores yet.";
      list.appendChild(empty);
      return;
    }
    stores.forEach(function (item) {
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "store-option" + (item.id === activeId ? " active" : "");
      btn.setAttribute("role", "option");
      btn.setAttribute("aria-selected", item.id === activeId ? "true" : "false");
      btn.dataset.storeId = String(item.id);

      var meta = document.createElement("span");
      meta.className = "store-option-meta";
      var name = document.createElement("span");
      name.className = "store-option-name";
      name.textContent = item.name || "Untitled store";
      meta.appendChild(name);
      if (item.type) {
        var type = document.createElement("span");
        type.className = "store-option-type";
        type.textContent = item.type;
        meta.appendChild(type);
      }
      btn.appendChild(meta);

      if (item.id === activeId) {
        var check = document.createElement("span");
        check.className = "store-option-check";
        check.setAttribute("aria-hidden", "true");
        check.textContent = "✓";
        btn.appendChild(check);
      }

      btn.addEventListener("click", function () {
        if (item.id === getActiveStoreId()) {
          closeStoreMenu();
          return;
        }
        setActiveStoreId(item.id);
        window.location.reload();
      });
      list.appendChild(btn);
    });
  }

  async function hydrateChrome() {
    if (!getToken()) return;
    var res = await request("/auth/me", { auth: true });
    if (!res.ok) return;
    var seller = res.data.seller || {};
    var store = res.data.store || {};
    var stores = Array.isArray(res.data.stores) ? res.data.stores : [];
    if (!stores.length && store.id) stores = [{ id: store.id, name: store.name, type: store.type }];
    var activeId = store.id || getActiveStoreId();
    if (activeId && stores.some(function (row) { return row.id === activeId; })) {
      setActiveStoreId(activeId);
    } else if (stores[0]) {
      setActiveStoreId(stores[0].id);
      activeId = stores[0].id;
    } else {
      setActiveStoreId(null);
      activeId = null;
    }
    var plan = (res.data.subscription && res.data.subscription.plan) || "Store owner";
    var nameEl = document.getElementById("nav-user-name");
    var roleEl = document.getElementById("nav-user-role");
    var avatarEl = document.getElementById("nav-user-avatar");
    var storeEl = document.getElementById("nav-store-name");
    if (nameEl) nameEl.textContent = seller.name || seller.email || "Seller";
    if (roleEl) roleEl.textContent = plan;
    if (avatarEl) avatarEl.textContent = initials(seller.name || seller.email || "S");
    if (storeEl) storeEl.textContent = store.name || "Your store";
    renderStoreOptions(stores, activeId);
    if (activeId) refreshNotificationBadge();
    else setNotificationBadge(0);
  }

  function openAddStoreDialog() {
    var dialog = document.getElementById("store-add-dialog");
    var form = document.getElementById("store-add-form");
    var alertEl = document.getElementById("store-add-alert");
    if (!dialog || !form) return;
    hideAlert(alertEl);
    form.reset();
    loadStoreTypes(form.elements.store_type_id);
    dialog.hidden = false;
  }

  function closeAddStoreDialog() {
    var dialog = document.getElementById("store-add-dialog");
    if (dialog) dialog.hidden = true;
  }

  function currentTheme() {
    return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
  }

  function syncThemeToggle() {
    var btn = document.getElementById("theme-toggle");
    if (!btn) return;
    var dark = currentTheme() === "dark";
    btn.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
    btn.title = dark ? "Switch to light mode" : "Switch to dark mode";
    btn.setAttribute("aria-pressed", dark ? "true" : "false");
  }

  function setTheme(theme) {
    var next = theme === "dark" ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", next);
    try { localStorage.setItem("theme", next); } catch (e) { /* ignore */ }
    syncThemeToggle();
  }

  function bindThemeToggle() {
    syncThemeToggle();
    var btn = document.getElementById("theme-toggle");
    if (!btn) return;
    btn.addEventListener("click", function () {
      setTheme(currentTheme() === "dark" ? "light" : "dark");
    });
  }

  function bindChromeMenus() {
    var userBtn = document.getElementById("user-menu-btn");
    var userMenu = document.getElementById("user-menu-dropdown");
    var storeBtn = document.getElementById("store-switcher-btn");
    var storeMenu = document.getElementById("store-switcher-dropdown");
    var addBtn = document.getElementById("store-add-btn");
    var addDialog = document.getElementById("store-add-dialog");
    var addForm = document.getElementById("store-add-form");
    var addCancel = document.getElementById("store-add-cancel");
    var addAlert = document.getElementById("store-add-alert");

    if (userBtn && userMenu) {
      userBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        closeStoreMenu();
        var open = userMenu.hidden;
        userMenu.hidden = !open;
        userBtn.setAttribute("aria-expanded", open ? "true" : "false");
      });
      userMenu.addEventListener("click", function (e) { e.stopPropagation(); });
    }

    if (storeBtn && storeMenu) {
      storeBtn.addEventListener("click", function (e) {
        e.stopPropagation();
        if (userMenu) {
          userMenu.hidden = true;
          if (userBtn) userBtn.setAttribute("aria-expanded", "false");
        }
        var open = storeMenu.hidden;
        storeMenu.hidden = !open;
        storeBtn.setAttribute("aria-expanded", open ? "true" : "false");
      });
      storeMenu.addEventListener("click", function (e) { e.stopPropagation(); });
    }

    document.addEventListener("click", function () {
      if (userMenu) {
        userMenu.hidden = true;
        if (userBtn) userBtn.setAttribute("aria-expanded", "false");
      }
      closeStoreMenu();
    });

    if (addBtn) {
      addBtn.addEventListener("click", function () {
        closeStoreMenu();
        openAddStoreDialog();
      });
    }
    if (addCancel) addCancel.addEventListener("click", closeAddStoreDialog);
    if (addDialog) {
      addDialog.addEventListener("click", function (e) {
        if (e.target === addDialog) closeAddStoreDialog();
      });
    }
    if (addForm) {
      addForm.addEventListener("submit", function (event) {
        event.preventDefault();
        withBusy(addForm, async function () {
          hideAlert(addAlert);
          clearFieldErrors(addForm);
          var body = formObject(addForm);
          if (body.store_type_id) body.store_type_id = parseInt(body.store_type_id, 10);
          var res = await request("/settings/stores", { auth: true, body: body });
          if (!res.ok) {
            reportError(addForm, addAlert, res);
            return;
          }
          if (res.data.store && res.data.store.id) setActiveStoreId(res.data.store.id);
          window.location.reload();
        });
      });
    }
  }

  function updateNav() {
    var authed = !!getToken();
    document.querySelectorAll("[data-guest]").forEach(function (n) { n.hidden = authed; });
    document.querySelectorAll("[data-authed]").forEach(function (n) { n.hidden = !authed; });
    markActiveNav();
    if (authed) hydrateChrome();
  }

  // ---- Google Identity Services ------------------------------------------
  /* Renders the Google button into `container` and calls onCredential(idToken). */
  function initGoogle(container, onCredential) {
    var clientId = window.APP_CONFIG.googleClientId;
    if (!container) return;
    if (!clientId) { container.closest("[data-google]").hidden = true; return; }
    var s = document.createElement("script");
    s.src = "https://accounts.google.com/gsi/client";
    s.async = true; s.defer = true;
    s.onload = function () {
      google.accounts.id.initialize({
        client_id: clientId,
        callback: function (resp) { onCredential(resp.credential); },
      });
      google.accounts.id.renderButton(container, { theme: "outline", size: "large", width: 320, text: "continue_with" });
    };
    document.head.appendChild(s);
  }

  /* Shared handler for POST /auth/google, used by login and register pages. */
  async function handleGoogleCredential(credential, alertEl) {
    var res = await request("/auth/google", { body: { credential: credential } });
    if (res.status === 200) {
      finishLogin(res.data, "/dashboard");
    } else if (res.status === 202) {
      store("google_signup", JSON.stringify({
        token: res.data.signup_token, name: res.data.name, email: res.data.email,
      }));
      window.location.href = "/google-complete";
    } else if (res.status === 403 && res.data.needs_phone_verification) {
      store("pending_phone", res.data.number);
      window.location.href = "/verify-phone";
    } else {
      showAlert(alertEl, "error", res.data.error || "Google sign-in failed.");
    }
  }

  // ---- boot ----------------------------------------------------------------
  document.addEventListener("DOMContentLoaded", function () {
    bindThemeToggle();
    bindChromeMenus();
    updateNav();
    var btn = document.getElementById("logout-btn");
    if (btn) btn.addEventListener("click", logout);
  });

  window.App = {
    request: request, requireAuth: requireAuth, refreshAccessToken: refreshAccessToken,
    requestUpload: requestUpload, download: download,
    finishLogin: finishLogin, logout: logout,
    getToken: getToken, setToken: setToken, clearToken: clearToken,
    getActiveStoreId: getActiveStoreId, setActiveStoreId: setActiveStoreId,
    store: store, load: load, $: $,
    showAlert: showAlert, hideAlert: hideAlert,
    clearFieldErrors: clearFieldErrors, showFieldErrors: showFieldErrors, reportError: reportError,
    formObject: formObject, withBusy: withBusy, loadStoreTypes: loadStoreTypes,
    initGoogle: initGoogle, handleGoogleCredential: handleGoogleCredential,
    setNotificationBadge: setNotificationBadge, refreshNotificationBadge: refreshNotificationBadge,
  };
})();
