(function () {
  "use strict";

  var page = App.$(".customer-notify-page");
  if (!page) return;
  var invoiceRows = [];
  var selectedCustomers = new Set();
  var customerRows = [];
  var customerTimer = null;
  var storeName = "Our store";

  function node(tag, className, text) {
    var element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined && text !== null) element.textContent = String(text);
    return element;
  }

  function showError(response, target) {
    App.showAlert(target, "error", (response.data && response.data.error) || "Could not complete the request.");
  }

  function activateSection(name) {
    document.querySelectorAll("[data-customer-section]").forEach(function (button) {
      var active = button.dataset.customerSection === name;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".customer-workspace-section").forEach(function (section) {
      section.hidden = section.id !== "customer-section-" + name;
    });
    if (name === "invoices") loadInvoices();
  }

  function invoiceDocument(orderId) {
    if (window.openCustomerInvoice) window.openCustomerInvoice(orderId);
  }

  function renderInvoices() {
    var list = App.$("#customer-invoice-queue");
    list.replaceChildren();
    App.$("#customer-invoice-count").textContent = invoiceRows.length + " order" + (invoiceRows.length === 1 ? "" : "s") + " waiting for an invoice";
    if (!invoiceRows.length) {
      list.appendChild(node("p", "attention-clear", "No ready-to-pack orders are waiting for an invoice."));
      return;
    }
    invoiceRows.forEach(function (order) {
      var card = node("article", "customer-message-card invoice-queue-card");
      var heading = node("div", "customer-message-heading");
      var detail = node("div", "customer-message-title");
      detail.appendChild(node("strong", "", order.order_number + " · " + (order.customer_name || "Customer")));
      detail.appendChild(node("p", "hint", (order.email || "No email address") + " · " + order.item_count + " items · ₹" + order.total_amount));
      heading.appendChild(detail);
      heading.appendChild(node("span", "order-status-badge", order.invoice_status.replace(/_/g, " ")));
      card.appendChild(heading);
      if (order.invoice_status === "failed") card.appendChild(node("p", "hint customer-message-error", "The last email failed. You can retry it here."));
      var actions = node("div", "customer-message-actions");
      var print = node("button", "btn btn-small btn-ghost", "Print invoice");
      print.type = "button";
      print.addEventListener("click", function () { invoiceDocument(order.id); });
      actions.appendChild(print);
      var thankYou = node("button", "btn btn-small btn-ghost", "Create thank-you card");
      thankYou.type = "button";
      thankYou.addEventListener("click", function () {
        window.location.href = "/tools?tool=thank-you&order_id=" + encodeURIComponent(order.id);
      });
      actions.appendChild(thankYou);
      var send = node("button", "btn btn-small", order.email ? "Send invoice by email" : "Email unavailable");
      send.type = "button";
      send.disabled = !order.email;
      send.addEventListener("click", async function () {
        send.disabled = true;
        var result = await App.request("/order/invoices/" + order.id + "/send", { method: "POST", auth: true, body: {} });
        if (!result.ok) showError(result, App.$("#customer-notify-alert"));
        else App.showAlert(App.$("#customer-notify-alert"), "ok", "Invoice emailed to " + order.customer_name + ".");
        await loadInvoices();
      });
      actions.appendChild(send);
      card.appendChild(actions);
      list.appendChild(card);
    });
  }

  async function loadInvoices() {
    var response = await App.request("/order/invoices/queue", { auth: true });
    if (!response.ok) { showError(response, App.$("#customer-notify-alert")); return; }
    invoiceRows = response.data.orders || [];
    renderInvoices();
  }

  function posterText(context, text, x, y, maxWidth, lineHeight) {
    var words = String(text || "").split(/\s+/);
    var line = "";
    var lines = [];
    words.forEach(function (word) {
      var next = line ? line + " " + word : word;
      if (context.measureText(next).width > maxWidth && line) { lines.push(line); line = word; }
      else line = next;
    });
    if (line) lines.push(line);
    lines.forEach(function (value, index) { context.fillText(value, x, y + index * lineHeight); });
    return lines.length;
  }

  function drawPoster() {
    var canvas = App.$("#customer-poster-canvas");
    if (!canvas) return;
    var context = canvas.getContext("2d");
    var background = App.$("#poster-background").value;
    var foreground = App.$("#poster-foreground").value;
    context.fillStyle = background;
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.strokeStyle = foreground;
    context.globalAlpha = 0.24;
    context.lineWidth = 4;
    context.strokeRect(48, 48, canvas.width - 96, canvas.height - 96);
    context.globalAlpha = 1;
    context.fillStyle = foreground;
    context.textAlign = "center";
    context.font = "700 62px Georgia, serif";
    posterText(context, App.$("#poster-headline").value || "A little something for you", canvas.width / 2, 420, 690, 76);
    context.font = "30px Arial, sans-serif";
    posterText(context, App.$("#poster-message").value || "Thank you for being part of our community!", canvas.width / 2, 570, 640, 48);
    context.font = "600 26px Arial, sans-serif";
    context.fillText(storeName, canvas.width / 2, 1035);
    context.textAlign = "start";
  }

  function renderCustomers() {
    var target = App.$("#poster-customer-results");
    target.replaceChildren();
    customerRows.forEach(function (customer) {
      var label = node("label", "poster-customer-option");
      var checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.checked = selectedCustomers.has(customer.id);
      checkbox.disabled = !customer.email || customer.order_updates_opt_out;
      checkbox.addEventListener("change", function () {
        if (checkbox.checked) selectedCustomers.add(customer.id); else selectedCustomers.delete(customer.id);
        updatePosterSelection();
      });
      label.appendChild(checkbox);
      var detail = node("span", "", customer.name + " · " + (customer.email || "No email") +
        (customer.order_updates_opt_out ? " · opted out" : ""));
      label.appendChild(detail);
      target.appendChild(label);
    });
    App.$("#poster-select-all").checked = customerRows.length > 0 && customerRows.every(function (customer) {
      return !customer.email || customer.order_updates_opt_out || selectedCustomers.has(customer.id);
    });
    updatePosterSelection();
  }

  function updatePosterSelection() {
    App.$("#poster-selection-count").textContent = selectedCustomers.size + " customer" + (selectedCustomers.size === 1 ? "" : "s") + " selected";
    App.$("#send-poster-btn").disabled = selectedCustomers.size === 0;
  }

  async function loadCustomers() {
    var query = new URLSearchParams({ search: App.$("#poster-customer-search").value.trim(), per_page: "100" });
    var response = await App.request("/customer/?" + query.toString(), { auth: true });
    if (!response.ok) { showError(response, App.$("#customer-poster-alert")); return; }
    customerRows = response.data.customers || [];
    renderCustomers();
  }

  async function sendPoster() {
    var button = App.$("#send-poster-btn");
    var message = App.$("#poster-message").value.trim();
    if (!message) {
      App.showAlert(App.$("#customer-poster-alert"), "error", "Add a message to the poster first.");
      return;
    }
    var imageData = App.$("#customer-poster-canvas").toDataURL("image/png");
    var ids = Array.from(selectedCustomers);
    var token = window.crypto && window.crypto.randomUUID ? window.crypto.randomUUID() : Date.now().toString(36);
    var sent = 0;
    var failed = 0;
    button.disabled = true;
    for (var i = 0; i < ids.length; i += 1) {
      var result = await App.request("/tools/customers/" + ids[i] + "/send-appreciation", {
        method: "POST", auth: true,
        body: {
          kind: "poster", achievement: "recently_added", channels: ["email"],
          message: message, image_data: imageData, idempotency_key: "poster:" + token + ":" + ids[i]
        }
      });
      if (!result.ok) { failed += 1; continue; }
      var emailResult = (result.data.results || []).find(function (row) { return row.channel === "email"; });
      if (emailResult && emailResult.sending_status === "sent") sent += 1; else failed += 1;
    }
    button.disabled = false;
    App.showAlert(App.$("#customer-poster-alert"), failed ? "error" : "ok", "Poster emailed to " + sent + " customer(s); " + failed + " failed.");
    if (sent) loadInvoices();
  }

  async function init() {
    document.querySelectorAll("[data-customer-section]").forEach(function (button) {
      button.addEventListener("click", function () { activateSection(button.dataset.customerSection); });
    });
    App.$("#customer-invoice-refresh").addEventListener("click", loadInvoices);
    App.$("#open-poster-dialog").addEventListener("click", function () {
      App.hideAlert(App.$("#customer-poster-alert"));
      App.$("#customer-poster-dialog").showModal();
      loadCustomers();
      drawPoster();
    });
    App.$("#customer-poster-close").addEventListener("click", function () { App.$("#customer-poster-dialog").close(); });
    App.$("#poster-customer-search").addEventListener("input", function () {
      window.clearTimeout(customerTimer);
      customerTimer = window.setTimeout(loadCustomers, 250);
    });
    App.$("#poster-select-all").addEventListener("change", function (event) {
      customerRows.forEach(function (customer) {
        if (!customer.email || customer.order_updates_opt_out) return;
        if (event.currentTarget.checked) selectedCustomers.add(customer.id); else selectedCustomers.delete(customer.id);
      });
      renderCustomers();
    });
    ["poster-headline", "poster-message", "poster-background", "poster-foreground"].forEach(function (id) {
      App.$("#" + id).addEventListener("input", drawPoster);
    });
    App.$("#send-poster-btn").addEventListener("click", sendPoster);
    var account = await App.request("/auth/me", { auth: true });
    if (account.ok && account.data.store) storeName = account.data.store.name || storeName;
    drawPoster();
  }

  init();
})();
