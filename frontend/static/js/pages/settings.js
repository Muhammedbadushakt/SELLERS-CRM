(function () {
  "use strict";

  var alertEl = App.$("#settings-alert");
  var loading = App.$("#settings-loading");
  var sellerForm = App.$("#seller-settings-form");
  var storeForm = App.$("#store-settings-form");
  var passwordForm = App.$("#password-settings-form");
  var protectedPage = document.querySelector("[data-protected-page]");
  var pendingPaymentQr = undefined;

  function showPaymentQr(source) {
    var preview = App.$("#settings-payment-qr-preview");
    var image = App.$("#settings-payment-qr-image");
    image.src = source || "";
    preview.hidden = !source;
  }

  function readPaymentQr(file) {
    if (!file) return Promise.resolve(null);
    if (!["image/png", "image/jpeg", "image/webp"].includes(file.type) || file.size > 1024 * 1024) {
      return Promise.reject(new Error("Choose a PNG, JPEG, or WebP payment QR image under 1 MB."));
    }
    return new Promise(function (resolve, reject) {
      var reader = new FileReader();
      reader.onload = function () { resolve(reader.result); };
      reader.onerror = function () { reject(new Error("Could not read the selected payment QR image.")); };
      reader.readAsDataURL(file);
    });
  }

  function iconSvg(paths) {
    var svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("width", "22");
    svg.setAttribute("height", "22");
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "1.8");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.setAttribute("aria-hidden", "true");
    paths.forEach(function (d) {
      var path = document.createElementNS("http://www.w3.org/2000/svg", "path");
      path.setAttribute("d", d);
      svg.appendChild(path);
    });
    return svg;
  }

  function providerIconPaths(providerId) {
    if (providerId === "indiapost") {
      return ["M4 4h16v16H4z", "M4 9h16", "M9 4v16"];
    }
    return [
      "M14 18V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v11a1 1 0 0 0 1 1h2",
      "M15 18H9",
      "M19 18h2a1 1 0 0 0 1-1v-3.65a1 1 0 0 0-.22-.624l-3.48-4.35A1 1 0 0 0 17.52 8H14",
      "M17 18a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
      "M7 18a2 2 0 1 0 0-4 2 2 0 0 0 0 4z"
    ];
  }

  function populateStoreTypes(types, selectedId) {
    var select = storeForm.elements.store_type_id;
    select.replaceChildren(new Option("Select a store type", ""));
    (types || []).forEach(function (type) {
      select.add(new Option(type.name, type.id, false, Number(type.id) === Number(selectedId)));
    });
  }

  function populateTimezones(current) {
    var common = [
      "Asia/Kolkata", "Asia/Dubai", "Asia/Singapore", "Asia/Tokyo",
      "Australia/Sydney", "Europe/London", "Europe/Paris",
      "America/Los_Angeles", "America/Chicago", "America/New_York", "UTC"
    ];
    var list = App.$("#settings-timezones");
    list.replaceChildren();
    if (current && !common.includes(current)) common.unshift(current);
    common.forEach(function (name) { list.appendChild(new Option(name)); });
  }

  function showFormError(form, response) {
    App.reportError(form, alertEl, response);
  }

  function showSettingsSection(sectionId) {
    document.querySelectorAll("[data-settings-section]").forEach(function (tile) {
      var active = tile.getAttribute("data-settings-section") === sectionId;
      tile.classList.toggle("is-active", active);
      tile.setAttribute("aria-pressed", active ? "true" : "false");
    });
    document.querySelectorAll("[data-settings-panel]").forEach(function (panel) {
      var active = panel.getAttribute("data-settings-panel") === sectionId;
      panel.classList.toggle("is-active", active);
      panel.hidden = !active;
    });
    if (sectionId === "whatsapp") loadWhatsAppSetup();
    if (sectionId === "courier") loadCourierSetup();
  }

  function showProfilePanel(panelId) {
    document.querySelectorAll("[data-profile-panel]").forEach(function (tile) {
      var active = tile.getAttribute("data-profile-panel") === panelId;
      tile.classList.toggle("is-active", active);
      tile.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll("[data-profile-content]").forEach(function (panel) {
      var active = panel.getAttribute("data-profile-content") === panelId;
      panel.classList.toggle("is-active", active);
      panel.hidden = !active;
    });
  }

  function sectionFromHash() {
    var hash = (window.location.hash || "").replace("#", "");
    if (hash === "courier-setup" || hash === "courier") return { section: "courier" };
    if (hash === "whatsapp-setup" || hash === "whatsapp") return { section: "whatsapp" };
    if (hash === "store") return { section: "profile", profile: "store" };
    if (hash === "password") return { section: "profile", profile: "password" };
    if (hash === "contact" || hash === "login") return { section: "profile", profile: "contact" };
    if (hash === "seller" || hash === "profile") return { section: "profile", profile: "seller" };
    return { section: "profile", profile: "seller" };
  }

  async function loadSettings() {
    if (!(await App.requireAuth())) return;
    protectedPage.hidden = false;
    var result = await App.request("/settings/", { auth: true });
    loading.hidden = true;
    if (!result.ok) {
      if (result.status === 401) {
        App.clearToken();
        window.location.href = "/login";
        return;
      }
      App.showAlert(alertEl, "error", (result.data && result.data.error) || "Could not load settings.");
      return;
    }

    var seller = result.data.seller;
    var store = result.data.store;
    sellerForm.elements.name.value = seller.name || "";
    App.$("#seller-email").value = seller.email || "";
    App.$("#seller-phone").value = seller.number || "";
    App.$("#email-verification-note").textContent = "Email changes require verification.";
    App.$("#phone-verification-note").textContent =
      seller.phone_verified ? "Phone verified." : "Phone verification is incomplete.";
    var subscription = result.data.subscription || {};
    App.$("#seller-plan").value = subscription.plan || "No active plan";
    App.$("#subscription-expiry").textContent = subscription.end_date
      ? "Active through " + new Date(subscription.end_date).toLocaleDateString()
      : "Choose a plan to activate a subscription.";

    storeForm.elements.store_name.value = store.name || "";
    storeForm.elements.address.value = store.address || "";
    storeForm.elements.owner_name.value = store.owner_name || "";
    storeForm.elements.contact_number.value = store.contact_number || "";
    storeForm.elements.timezone.value = store.timezone || "Asia/Kolkata";
    storeForm.elements.payment_account_details.value = store.payment_account_details || "";
    storeForm.elements.payment_request_message.value = store.payment_request_message || "";
    pendingPaymentQr = undefined;
    showPaymentQr(store.payment_qr_image);
    populateStoreTypes(result.data.store_types, store.type_id);
    populateTimezones(store.timezone || "Asia/Kolkata");
  }

  function courierStatusLabel(status) {
    if (status === "configured") return "Connected";
    if (status === "partially_configured") return "Partial setup";
    return "Not connected";
  }

  async function loadWhatsAppSetup() {
    var copy = App.$("#whatsapp-setup-copy");
    var badge = App.$("#whatsapp-setup-badge");
    var details = App.$("#whatsapp-setup-details");
    if (!copy || !badge || !details) return;

    copy.textContent = "Checking connection status…";
    badge.textContent = "Checking";
    badge.className = "order-status-badge order-status-draft";
    details.replaceChildren();

    var result = await App.request("/whatsapp/status", { auth: true });
    if (!result.ok) {
      copy.textContent = "Could not load WhatsApp connection status.";
      badge.textContent = "Unavailable";
      return;
    }

    var data = result.data || {};
    var connected = !!(data.cloud_api_configured && data.seller_phone_verified);
    badge.textContent = connected ? "Connected" : (data.cloud_api_configured ? "Needs phone verify" : "Not connected");
    badge.className = "order-status-badge" + (connected ? "" : " order-status-draft");
    copy.textContent = connected
      ? "WhatsApp is ready for this seller. Message intake uses your verified business number."
      : "Connect Meta WhatsApp Cloud API credentials and verify your seller phone to link this account.";

    [
      ["Seller phone", data.seller_phone || "Not set"],
      ["Phone verified", data.seller_phone_verified ? "Yes" : "No"],
      ["Meta Cloud API", data.cloud_api_configured ? "Configured" : "Missing credentials"],
      ["Webhook callback", data.webhook_url || "—"]
    ].forEach(function (entry) {
      var term = document.createElement("dt");
      term.textContent = entry[0];
      var value = document.createElement("dd");
      value.textContent = entry[1];
      details.appendChild(term);
      details.appendChild(value);
    });
  }

  async function loadCourierSetup() {
    var container = App.$("#courier-setup-list");
    if (!container) return;
    var result = await App.request("/shipping/providers", { auth: true });
    if (!result.ok) {
      container.replaceChildren();
      container.appendChild(Object.assign(document.createElement("p"), {
        className: "hint",
        textContent: "Could not load courier connection status."
      }));
      return;
    }
    container.replaceChildren();
    (result.data.providers || []).forEach(function (provider) {
      var card = document.createElement("article");
      card.className = "courier-setup-card";

      var head = document.createElement("div");
      head.className = "courier-setup-card-head";

      var titleWrap = document.createElement("div");
      titleWrap.className = "courier-setup-title";
      var icon = document.createElement("span");
      icon.className = "settings-connect-icon";
      icon.appendChild(iconSvg(providerIconPaths(provider.id)));
      titleWrap.appendChild(icon);
      var titleBlock = document.createElement("div");
      var title = document.createElement("h3");
      title.textContent = provider.name;
      titleBlock.appendChild(title);
      var sub = document.createElement("p");
      sub.className = "hint";
      sub.textContent = provider.id === "dtdc"
        ? "Connect your DTDC seller / partner account"
        : "Connect your India Post seller account";
      titleBlock.appendChild(sub);
      titleWrap.appendChild(titleBlock);
      head.appendChild(titleWrap);

      var badge = document.createElement("span");
      badge.className = "order-status-badge" + (provider.status === "configured" ? "" : " order-status-draft");
      badge.textContent = courierStatusLabel(provider.status);
      head.appendChild(badge);
      card.appendChild(head);

      var message = document.createElement("p");
      message.className = "hint";
      message.textContent = provider.message || "";
      card.appendChild(message);

      if (provider.id === "indiapost") {
        var needs = document.createElement("p");
        needs.className = "hint";
        needs.textContent = "Needs customer ID, booking office ID, contract number, service code, source PIN, and optional pickup credentials.";
        card.appendChild(needs);
      } else if (provider.id === "dtdc") {
        var dtdcNeeds = document.createElement("p");
        dtdcNeeds.className = "hint";
        dtdcNeeds.textContent = "Needs your partner API contract and credentials before live booking and labels are available.";
        card.appendChild(dtdcNeeds);
      }

      var actions = document.createElement("div");
      actions.className = "courier-setup-actions";
      var site = document.createElement("a");
      site.className = "btn btn-small btn-ghost";
      site.href = provider.website || "#";
      site.target = "_blank";
      site.rel = "noopener noreferrer";
      site.textContent = "Official site";
      actions.appendChild(site);
      var shipping = document.createElement("a");
      shipping.className = "btn btn-small";
      shipping.href = "/shipping";
      shipping.textContent = "Open shipping tools";
      actions.appendChild(shipping);
      card.appendChild(actions);
      container.appendChild(card);
    });
  }

  document.querySelectorAll("[data-settings-section]").forEach(function (tile) {
    tile.addEventListener("click", function () {
      var section = tile.getAttribute("data-settings-section");
      showSettingsSection(section);
      var hash = section === "courier" ? "courier-setup" : section === "whatsapp" ? "whatsapp-setup" : "profile";
      if (history.replaceState) history.replaceState(null, "", "#" + hash);
      else window.location.hash = hash;
    });
  });

  document.querySelectorAll("[data-profile-panel]").forEach(function (tile) {
    tile.addEventListener("click", function () {
      var panel = tile.getAttribute("data-profile-panel");
      showProfilePanel(panel);
      if (history.replaceState) history.replaceState(null, "", "#" + panel);
      else window.location.hash = panel;
    });
  });

  var refreshWhatsApp = App.$("#whatsapp-refresh-status-btn");
  if (refreshWhatsApp) {
    refreshWhatsApp.addEventListener("click", function () {
      loadWhatsAppSetup();
    });
  }

  sellerForm.addEventListener("submit", function (event) {
    event.preventDefault();
    App.clearFieldErrors(sellerForm);
    App.hideAlert(alertEl);
    App.withBusy(sellerForm, async function () {
      var response = await App.request("/settings/", {
        method: "PATCH",
        auth: true,
        body: { name: sellerForm.elements.name.value.trim() }
      });
      if (!response.ok) {
        showFormError(sellerForm, response);
        return;
      }
      App.showAlert(alertEl, "ok", "Seller profile saved.");
      sellerForm.elements.name.value = response.data.seller.name;
    });
  });

  storeForm.addEventListener("submit", function (event) {
    event.preventDefault();
    App.clearFieldErrors(storeForm);
    App.hideAlert(alertEl);
    App.withBusy(storeForm, async function () {
      if (storeForm.elements["payment_qr_file"].files[0]) {
        try { pendingPaymentQr = await readPaymentQr(storeForm.elements["payment_qr_file"].files[0]); }
        catch (error) { App.showAlert(alertEl, "error", error.message); return; }
      }
      var body = {
        store_name: storeForm.elements.store_name.value.trim(),
        store_type_id: storeForm.elements.store_type_id.value,
        address: storeForm.elements.address.value.trim(),
        owner_name: storeForm.elements.owner_name.value.trim(),
        contact_number: storeForm.elements.contact_number.value.trim(),
        timezone: storeForm.elements.timezone.value.trim(),
        payment_account_details: storeForm.elements.payment_account_details.value.trim(),
        payment_request_message: storeForm.elements.payment_request_message.value.trim()
      };
      if (pendingPaymentQr !== undefined) body.payment_qr_image = pendingPaymentQr;
      var response = await App.request("/settings/", {
        method: "PATCH",
        auth: true,
        body: body
      });
      if (!response.ok) {
        showFormError(storeForm, response);
        return;
      }
      App.showAlert(alertEl, "ok", "Store settings saved.");
      storeForm.elements.timezone.value = response.data.store.timezone;
      pendingPaymentQr = undefined;
      storeForm.elements.payment_qr_file.value = "";
      showPaymentQr(response.data.store.payment_qr_image);
    });
  });

  App.$("#settings-payment-qr-file").addEventListener("change", async function (event) {
    if (!event.currentTarget.files[0]) return;
    try { pendingPaymentQr = await readPaymentQr(event.currentTarget.files[0]); showPaymentQr(pendingPaymentQr); }
    catch (error) { event.currentTarget.value = ""; App.showAlert(alertEl, "error", error.message); }
  });
  App.$("#settings-payment-qr-remove").addEventListener("click", function () {
    pendingPaymentQr = "";
    App.$("#settings-payment-qr-file").value = "";
    showPaymentQr("");
  });

  passwordForm.addEventListener("submit", function (event) {
    event.preventDefault();
    App.clearFieldErrors(passwordForm);
    App.hideAlert(alertEl);
    App.withBusy(passwordForm, async function () {
      var response = await App.request("/settings/password", {
        method: "POST",
        auth: true,
        body: App.formObject(passwordForm)
      });
      if (!response.ok) {
        showFormError(passwordForm, response);
        return;
      }
      passwordForm.reset();
      App.showAlert(alertEl, "ok", response.data.message || "Password updated.");
    });
  });

  loadSettings().then(function () {
    var route = sectionFromHash();
    showSettingsSection(route.section);
    if (route.section === "profile") showProfilePanel(route.profile || "seller");
    if (route.section === "courier" || route.section === "whatsapp") {
      var section = App.$("#" + (route.section === "courier" ? "courier-setup" : "settings-panel-whatsapp"));
      if (section) section.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  });

  window.addEventListener("hashchange", function () {
    var route = sectionFromHash();
    showSettingsSection(route.section);
    if (route.section === "profile") showProfilePanel(route.profile || "seller");
  });
})();
