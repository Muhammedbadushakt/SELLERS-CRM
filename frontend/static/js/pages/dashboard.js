(function () {
  var alertEl = App.$("#alert");
  var setupCard = App.$("#setup-card");
  var setupForm = App.$("#setup-form");

  function row(dl, k, v) {
    var dt = document.createElement("dt"); dt.textContent = k;
    var dd = document.createElement("dd"); dd.textContent = (v === null || v === undefined || v === "") ? "—" : v;
    dl.appendChild(dt); dl.appendChild(dd);
  }

  function showTokenInfo() {
    var t = App.getToken();
    App.$("#token-info").textContent = t ? "access_token: " + t.slice(0, 24) + "…" : "no access token";
  }

  async function load() {
    if (!(await App.requireAuth())) return;
    var res = await App.request("/auth/me", { auth: true });
    if (!res.ok) {
      if (res.status === 401) { App.clearToken(); window.location.href = "/login"; return; }
      App.showAlert(alertEl, "error", res.data.error || "Could not load your account.");
      return;
    }
    var s = res.data.seller, st = res.data.store;
    var dl = App.$("#account");
    dl.innerHTML = "";
    row(dl, "Name", s.name);
    row(dl, "Email", s.email);
    row(dl, "Mobile", s.number);
    row(dl, "Phone verified", s.phone_verified ? "Yes" : "No");
    if (st) {
      row(dl, "Store", st.name);
      row(dl, "Store type", st.type);
      row(dl, "Address", st.address);
      row(dl, "Owner", st.owner_name);
      row(dl, "Contact", st.contact_number);
    }

    if (st && st.setup_missing.length) {
      setupCard.hidden = false;
      App.$("#setup-hint").textContent =
        "Required before you can add products or orders. Missing: " + st.setup_missing.join(", ") + ".";
      setupForm.address.value = st.address || "";
      setupForm.owner_name.value = st.owner_name || "";
      setupForm.contact_number.value = st.contact_number || "";
    } else {
      setupCard.hidden = true;
    }
    showTokenInfo();
  }

  setupForm.addEventListener("submit", function (e) {
    e.preventDefault();
    App.clearFieldErrors(setupForm);
    App.hideAlert(alertEl);
    App.withBusy(setupForm, async function () {
      var res = await App.request("/auth/store-setup", {
        auth: true,
        body: {
          address: setupForm.address.value.trim(),
          owner_name: setupForm.owner_name.value.trim(),
          contact_number: setupForm.contact_number.value.trim(),
        },
      });
      if (res.ok) { App.showAlert(alertEl, "ok", res.data.message); load(); }
      else App.reportError(setupForm, alertEl, res);
    });
  });

  App.$("#refresh-btn").addEventListener("click", async function () {
    var ok = await App.refreshAccessToken();
    App.showAlert(alertEl, ok ? "ok" : "error", ok ? "Access token refreshed from the cookie." : "Refresh failed. Please log in again.");
    showTokenInfo();
  });

  App.$("#expire-btn").addEventListener("click", async function () {
    App.setToken("not.a.real.token");
    showTokenInfo();
    var res = await App.request("/auth/me", { auth: true }); // 401 -> silent refresh -> retry
    App.showAlert(alertEl, res.ok ? "ok" : "error",
      res.ok ? "Bad token was rejected, refreshed automatically, and the request succeeded." : "Auto-refresh failed: " + (res.data.error || res.status));
    showTokenInfo();
  });

  load();
})();
