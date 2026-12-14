(function () {
  "use strict";

  var dialog = App.$("#customer-history-dialog");
  if (!dialog) return;
  var list = App.$("#customer-history-list");
  var alertEl = App.$("#customer-history-alert");

  function node(tag, className, value) {
    var el = document.createElement(tag);
    if (className) el.className = className;
    if (value !== undefined && value !== null) el.textContent = String(value);
    return el;
  }

  function showError(response) {
    App.showAlert(alertEl, "error", (response.data && response.data.error) || "Could not load sent messages.");
  }

  async function loadHistory() {
    var response = await App.request("/order/communications?status=history", { auth: true });
    if (!response.ok) { showError(response); return; }
    var messages = response.data.messages || [];
    list.replaceChildren();
    App.$("#customer-history-count").textContent = messages.length + " sent or queued message" + (messages.length === 1 ? "" : "s");
    if (!messages.length) {
      list.appendChild(node("p", "attention-clear", "No sent customer messages yet."));
      return;
    }
    messages.forEach(function (row) {
      var card = node("article", "customer-message-card");
      var heading = node("div", "customer-message-heading");
      var title = node("div", "customer-message-title");
      title.appendChild(node("strong", "", (row.order_number || "Order") + " · " + (row.customer_name || "Customer")));
      title.appendChild(node("p", "hint", row.channel.toUpperCase() + " to " + row.recipient + " · " + String(row.order_stage || "").replace(/_/g, " ")));
      heading.appendChild(title);
      heading.appendChild(node("span", "order-status-badge", row.sending_status.replace(/_/g, " ")));
      card.appendChild(heading);
      var details = document.createElement("details");
      details.className = "customer-message-preview";
      details.appendChild(node("summary", "", "View message"));
      details.appendChild(node("p", "", row.message));
      card.appendChild(details);
      var date = row.initiated_at ? new Date(row.initiated_at).toLocaleString() : "";
      card.appendChild(node("p", "hint", date + (row.delivery_status ? " · Delivery: " + row.delivery_status : "")));
      if (row.order_id && window.openCustomerInvoice) {
        var actions = node("div", "customer-message-actions");
        var invoice = node("button", "btn btn-small btn-ghost", "Print invoice");
        invoice.type = "button";
        invoice.addEventListener("click", function () { window.openCustomerInvoice(row.order_id); });
        actions.appendChild(invoice);
        card.appendChild(actions);
      }
      list.appendChild(card);
    });
  }

  async function exportReport() {
    var response = await App.download("/order/communications/export?format=xlsx");
    if (!response.ok) { showError(response); return; }
    var url = URL.createObjectURL(response.blob);
    var link = document.createElement("a");
    link.href = url;
    link.download = response.filename || "customer-messages.xlsx";
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  App.$("#customer-history-close").addEventListener("click", function () { dialog.close(); });
  App.$("#customer-history-refresh").addEventListener("click", loadHistory);
  App.$("#customer-history-export").addEventListener("click", exportReport);
  App.$("#customer-notify-history").addEventListener("click", function () {
    App.hideAlert(alertEl);
    dialog.showModal();
    loadHistory();
  });
  dialog.addEventListener("click", function (event) {
    if (event.target === dialog) dialog.close();
  });
})();
