(function () {
  "use strict";

  var alertEl = App.$("#whatsapp-alert");
  var page = App.$(".whatsapp-page");

  function showError(message) {
    App.showAlert(alertEl, "error", message);
  }

  function renderStatus(data) {
    var status = App.$("#whatsapp-status-details");
    status.innerHTML = "";
    [
      ["Seller phone", data.seller_phone || "Not set"],
      ["Phone verified", data.seller_phone_verified ? "Yes" : "No"],
      ["Meta Cloud API", data.cloud_api_configured ? "Configured" : "Missing credentials"],
      ["Webhook callback", data.webhook_url],
      ["Background worker", "Required"],
      ["AI extraction", "Deferred"],
      ["Media imports", "Unavailable (image storage not configured)"],
      ["Carrier labels", "Unavailable through current provider APIs"],
    ].forEach(function (entry) {
      var term = document.createElement("dt");
      term.textContent = entry[0];
      var value = document.createElement("dd");
      value.textContent = entry[1] || "—";
      status.appendChild(term);
      status.appendChild(value);
    });
    App.$("#whatsapp-status-copy").textContent = data.seller_phone_verified
      ? "Messages are accepted only from the verified seller phone shown below."
      : "Verify your account phone before sending WhatsApp commands.";
  }

  async function loadStatus() {
    var result = await App.request("/whatsapp/status", { auth: true });
    if (!result.ok) {
      showError(result.data.error || "Could not load WhatsApp setup.");
      return;
    }
    App.hideAlert(alertEl);
    renderStatus(result.data);
  }

  async function loadDrafts() {
    var target = App.$("#whatsapp-drafts-body");
    target.innerHTML = "";
    var result = await App.request("/whatsapp/drafts", { auth: true });
    if (!result.ok) {
      showError(result.data.error || "Could not load WhatsApp drafts.");
      return;
    }
    if (!result.data.drafts.length) {
      var empty = document.createElement("tr");
      var cell = document.createElement("td");
      cell.colSpan = 5;
      cell.textContent = "No WhatsApp drafts have been received.";
      empty.appendChild(cell);
      target.appendChild(empty);
      return;
    }
    result.data.drafts.forEach(function (draft) {
      var row = document.createElement("tr");
      [
        "#" + draft.id,
        draft.type,
        draft.status,
        JSON.stringify(draft.payload),
        new Date(draft.created_at).toLocaleString(),
      ].forEach(function (value) {
        var cell = document.createElement("td");
        cell.textContent = value || "—";
        row.appendChild(cell);
      });
      target.appendChild(row);
    });
  }

  async function init() {
    if (!(await App.requireAuth())) return;
    var account = await App.request("/auth/me", { auth: true });
    if (!account.ok) {
      App.clearToken();
      window.location.href = "/login?next=%2Fwhatsapp";
      return;
    }
    page.hidden = false;
    App.$("#whatsapp-refresh-btn").addEventListener("click", loadStatus);
    App.$("#whatsapp-load-drafts-btn").addEventListener("click", loadDrafts);
    await Promise.all([loadStatus(), loadDrafts()]);
  }

  init();
})();
