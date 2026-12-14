(function () {
  "use strict";

  var page = App.$(".customer-notify-page");
  var alertEl = App.$("#customer-notify-alert");
  var list = App.$("#customer-notify-list");
  var statusFilter = "pending";
  var channelFilter = "all";
  var whatsappReady = false;
  var messages = [];
  var selected = new Set();
  var invoiceObjectUrl = null;

  function node(tag, className, text) {
    var el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function showError(response) {
    App.showAlert(alertEl, "error", (response.data && response.data.error) || "Could not complete the request.");
  }

  function visibleMessages() {
    return channelFilter === "all" ? messages : messages.filter(function (row) { return row.channel === channelFilter; });
  }

  function canSend(row) {
    return row.sending_status === "pending" && (row.channel !== "whatsapp" || whatsappReady);
  }

  async function openInvoice(orderId) {
    if (!orderId) return;
    var response = await App.download("/order/" + orderId + "/documents/invoice");
    if (!response.ok) { showError(response); return; }
    var dialog = App.$("#customer-invoice-dialog");
    var frame = App.$("#customer-invoice-frame");
    if (invoiceObjectUrl) URL.revokeObjectURL(invoiceObjectUrl);
    invoiceObjectUrl = URL.createObjectURL(response.blob);
    frame.src = invoiceObjectUrl;
    dialog.showModal();
  }

  window.openCustomerInvoice = openInvoice;

  function updateSelection() {
    var sendButton = App.$("#customer-notify-send-selected");
    sendButton.disabled = selected.size === 0;
    sendButton.textContent = selected.size ? "Send selected (" + selected.size + ")" : "Send selected";
    var selectable = visibleMessages().filter(canSend);
    var all = App.$("#customer-notify-select-all");
    all.disabled = selectable.length === 0;
    all.checked = selectable.length > 0 && selectable.every(function (row) { return selected.has(row.id); });
  }

  function render() {
    list.replaceChildren();
    var visible = visibleMessages();
    App.$("#customer-notify-count").textContent = visible.length + " message" + (visible.length === 1 ? "" : "s") +
      (statusFilter === "pending" ? " waiting to send" : "") + " · " + (channelFilter === "all" ? "all channels" : channelFilter);
    if (!visible.length) {
      list.appendChild(node("p", "attention-clear", statusFilter === "pending" ?
        "No " + channelFilter + " updates are waiting. New order status updates with matching contact details will appear here." : "No messages found for this filter."));
      updateSelection();
      return;
    }
    visible.forEach(function (row) {
      var card = node("article", "customer-message-card");
      var heading = node("div", "customer-message-heading");
      var title = node("div", "customer-message-title");
      title.appendChild(node("strong", "", (row.order_number || "Order") + " · " + (row.customer_name || "Customer")));
      title.appendChild(node("p", "hint", row.channel.toUpperCase() + " to " + row.recipient + " · " + String(row.order_stage || "").replace(/_/g, " ")));
      heading.appendChild(title);
      var state = node("span", "order-status-badge " + (row.sending_status === "failed" ? "status-out" : ""), row.sending_status.replace(/_/g, " "));
      heading.appendChild(state);
      card.appendChild(heading);
      var details = document.createElement("details");
      details.className = "customer-message-preview";
      details.appendChild(node("summary", "", "View message"));
      details.appendChild(node("p", "", row.message));
      card.appendChild(details);
      if (row.failure_reason) card.appendChild(node("p", "hint customer-message-error", row.failure_reason));
      var actions = node("div", "customer-message-actions");
      if (row.channel === "whatsapp" && !whatsappReady && row.sending_status !== "sent") {
        var setup = node("a", "btn btn-small customer-whatsapp-setup", "Set up WhatsApp to send");
        setup.href = "/whatsapp";
        actions.appendChild(setup);
      } else if (row.sending_status === "pending") {
        var checkLabel = node("label", "customer-message-select");
        var check = document.createElement("input");
        check.type = "checkbox";
        check.checked = selected.has(row.id);
        check.setAttribute("aria-label", "Select " + row.channel + " update for " + (row.order_number || "order"));
        check.addEventListener("change", function () {
          if (check.checked) selected.add(row.id); else selected.delete(row.id);
          updateSelection();
        });
        checkLabel.appendChild(check);
        checkLabel.appendChild(node("span", "", "Select"));
        actions.appendChild(checkLabel);
        var sendOne = node("button", "btn btn-small", "Send via " + row.channel);
        sendOne.type = "button";
        sendOne.addEventListener("click", function () { sendMessages([row.id]); });
        actions.appendChild(sendOne);
      } else if (row.sending_status === "failed") {
        var retry = node("button", "btn btn-small btn-ghost", "Retry this message");
        retry.type = "button";
        retry.addEventListener("click", function () { retryMessage(row.id); });
        actions.appendChild(retry);
      }
      card.appendChild(actions);
      list.appendChild(card);
    });
    updateSelection();
  }

  async function loadMessages() {
    var response = await App.request("/order/communications?status=" + encodeURIComponent(statusFilter), { auth: true });
    if (!response.ok) { showError(response); return; }
    messages = response.data.messages || [];
    var allowed = new Set(visibleMessages().filter(canSend).map(function (row) { return row.id; }));
    selected.forEach(function (id) { if (!allowed.has(id)) selected.delete(id); });
    render();
  }

  async function sendMessages(ids) {
    if (!ids.length) return;
    var byId = new Map(messages.map(function (row) { return [row.id, row]; }));
    if (ids.some(function (id) { var row = byId.get(id); return row && row.channel === "whatsapp" && !whatsappReady; })) {
      window.location.href = "/whatsapp";
      return;
    }
    var button = App.$("#customer-notify-send-selected");
    button.disabled = true;
    var totals = { sent: 0, queued: 0, failed: 0 };
    for (var offset = 0; offset < ids.length; offset += 100) {
      var response = await App.request("/order/communications/send", {
        method: "POST", auth: true, body: { message_ids: ids.slice(offset, offset + 100) }
      });
      if (!response.ok) { showError(response); button.disabled = false; await loadMessages(); return; }
      var batch = response.data.summary || {};
      totals.sent += batch.sent || 0;
      totals.queued += batch.queued || 0;
      totals.failed += batch.failed || 0;
    }
    selected.clear();
    App.showAlert(alertEl, "ok", "Finished: " + totals.sent + " sent, " + totals.queued +
      " queued for WhatsApp, " + totals.failed + " failed.");
    await loadMessages();
  }

  async function retryMessage(id) {
    var response = await App.request("/order/communications/" + id + "/retry", { method: "POST", auth: true, body: {} });
    if (!response.ok) { showError(response); return; }
    var item = (response.data.results || [])[0] || {};
    App.showAlert(alertEl, "ok", "Retry result: " + (item.sending_status || "unknown") +
      (item.failure_reason ? " · " + item.failure_reason : ""));
    await loadMessages();
  }

  async function init() {
    if (!(await App.requireAuth())) return;
    var account = await App.request("/auth/me", { auth: true });
    if (!account.ok) {
      App.clearToken();
      window.location.href = "/login?next=%2Fcustomer-notify";
      return;
    }
    // base.html also hides the protected main shell. This page has its own
    // protected wrapper, so reveal both after authentication succeeds.
    var protectedShell = document.querySelector("main[data-protected-page]");
    if (protectedShell) protectedShell.hidden = false;
    page.hidden = false;
    if (!account.data.store) {
      App.$("#customer-notify-store-notice").hidden = false;
      return;
    }
    var whatsappStatus = await App.request("/whatsapp/status", { auth: true });
    whatsappReady = !!(whatsappStatus.ok && whatsappStatus.data.connected && whatsappStatus.data.cloud_api_configured);
    App.$("#customer-notify-status").addEventListener("change", function (event) {
      statusFilter = event.currentTarget.value;
      selected.clear();
      loadMessages();
    });
    App.$("#customer-notify-channel").addEventListener("change", function (event) {
      channelFilter = event.currentTarget.value;
      selected.clear();
      render();
    });
    App.$("#customer-notify-refresh").addEventListener("click", loadMessages);
    App.$("#customer-invoice-print").addEventListener("click", function () {
      var frame = App.$("#customer-invoice-frame");
      if (frame.contentWindow) frame.contentWindow.print();
    });
    App.$("#customer-invoice-close").addEventListener("click", function () {
      App.$("#customer-invoice-dialog").close();
    });
    App.$("#customer-invoice-dialog").addEventListener("close", function () {
      App.$("#customer-invoice-frame").src = "about:blank";
      if (invoiceObjectUrl) URL.revokeObjectURL(invoiceObjectUrl);
      invoiceObjectUrl = null;
    });
    App.$("#customer-notify-send-selected").addEventListener("click", function () { sendMessages(Array.from(selected)); });
    App.$("#customer-notify-select-all").addEventListener("change", function (event) {
      visibleMessages().filter(canSend).forEach(function (row) {
        if (event.currentTarget.checked) selected.add(row.id); else selected.delete(row.id);
      });
      render();
    });
    await loadMessages();
  }

  init();
})();
