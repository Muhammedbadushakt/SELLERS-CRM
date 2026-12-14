(function () {
  "use strict";

  var root = document.querySelector("[data-protected-page]");
  var alertEl = App.$("#orders-alert");
  var filterForm = App.$("#order-filter-form");
  var filterModalForm = App.$("#order-filter-modal-form");
  var createForm = App.$("#order-create-form");
  var rows = [];
  var selectedOrderIds = new Set();
  var products = [];
  var productSearchSequence = 0;
  var selectedItems = [];
  var selectedCustomer = null;
  var currentOrder = null;
  var activeStatus = "";
  var currentPage = 1;
  var totalPages = 1;
  var searchTimer = null;
  var customerTimer = null;
  var productTimer = null;
  var viewMode = "table";
  var shippingProviders = [];
  var postalDirectory = PincodeDirectory.createClient();
  var postalRequestControllers = {};
  var postalRequestIds = {};
  var postalAutofilled = { state: "", district: "", city: "" };
  var pincodeLookupTimer = null;
  var draftShipping = {
    provider: "",
    service: "SP",
    weight: "",
    length: "",
    width: "",
    height: "",
    charge: "0",
    eta: "",
    pincodeChecked: false,
    tariffChecked: false
  };
  try {
    var savedView = localStorage.getItem("orders_view_mode");
    if (savedView === "table" || savedView === "grid") viewMode = savedView;
  } catch (e) { /* ignore */ }
  var numberFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
  var currency = new Intl.NumberFormat(undefined, { style: "currency", currency: "INR", maximumFractionDigits: 2 });
  var statuses = [
    ["", "All"], ["new", "New"],
    ["packed", "Packed"], ["shipped", "Shipped"],
    ["delivered", "Delivered"], ["failed", "Failed"], ["cancelled", "Cancelled"],
    ["needs_attention", "Needs Attention"], ["cancelled_returned", "Cancelled / Returned"]
  ];

  function el(tag, className, value) {
    var item = document.createElement(tag);
    if (className) item.className = className;
    if (value !== undefined && value !== null) item.textContent = String(value);
    return item;
  }

  function updateDeliveryFields() {
    var isDelivery = createForm.elements.delivery_method.value === "delivery";
    createForm.querySelectorAll(".order-delivery-field").forEach(function (field) {
      field.hidden = !isDelivery;
    });
    ["address_line", "pincode"].forEach(function (name) {
      createForm.elements[name].required = isDelivery;
    });
    App.$("#saved-address-field").hidden = !isDelivery || !selectedCustomer || !selectedCustomer.addresses || !selectedCustomer.addresses.length;
    syncSaveAddressAvailability();
  }

  function syncSaveAddressAvailability() {
    var checkbox = createForm.elements.save_address;
    var hint = App.$("#save-address-hint");
    if (!checkbox || !hint) return;
    var missingLocation = !createForm.elements.city.value.trim() || !createForm.elements.state.value.trim();
    checkbox.disabled = createForm.elements.delivery_method.value === "delivery" && missingLocation;
    if (checkbox.disabled) checkbox.checked = false;
    hint.hidden = checkbox.disabled;
  }

  function showError(target, result) {
    App.showAlert(target, "error", (result.data && result.data.error) || "The request could not be completed.");
  }

  function display(value) {
    return value === undefined || value === null || value === "" ? "â€”" : String(value);
  }

  function money(value) {
    var parsed = Number(value);
    return currency.format(Number.isFinite(parsed) ? parsed : 0);
  }

  function date(value) {
    if (!value) return "â€”";
    var parsed = new Date(value);
    return Number.isNaN(parsed.getTime()) ? "â€”" : parsed.toLocaleString();
  }

  function query(values) {
    var params = new URLSearchParams();
    Object.keys(values).forEach(function (key) {
      if (values[key] !== "" && values[key] !== undefined && values[key] !== null) params.set(key, values[key]);
    });
    createForm.elements.delivery_method.addEventListener("change", updateDeliveryFields);
    return params.toString();
  }

  function modal(id, open) {
    var dialog = document.getElementById(id);
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    else if (!open && dialog.open) dialog.close();
  }

  function showNotice(kind, message) {
    App.showAlert(alertEl, kind, message);
  }

  function statusLabel(status) {
    return (status || "").replace(/_/g, " ").replace(/\b\w/g, function (match) { return match.toUpperCase(); });
  }

  function statusBadge(status, payment) {
    var badge = el("span", "order-status-badge order-status-" + String(status || "").replace(/_/g, "-"), statusLabel(status));
    if (payment) badge.classList.add("payment-status-badge");
    return badge;
  }

  function buildStatusNav(summary) {
    var container = App.$("#order-status-nav");
    container.replaceChildren();
    statuses.forEach(function (entry) {
      var btn = el("button", activeStatus === entry[0] ? "order-status-tab active" : "order-status-tab");
      btn.type = "button";
      btn.dataset.status = entry[0];
      btn.appendChild(el("span", "", entry[1]));
      var countKey = entry[0] === "" ? "total_orders" : entry[0];
      if (summary[countKey] !== undefined) btn.appendChild(el("span", "order-tab-count", summary[countKey]));
      btn.addEventListener("click", function () {
        clearSelection();
        activeStatus = entry[0];
        currentPage = 1;
        loadOrders();
      });
      container.appendChild(btn);
    });
  }

  function iconSvg(paths) {
    var svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("width", "18");
    svg.setAttribute("height", "18");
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

  function renderSummary(summary) {
    var container = App.$("#order-summary");
    container.replaceChildren();
    [
      ["Total Orders", summary.total_orders, ""],
      ["Delivered", summary.delivered, "delivered"],
      ["Shipped", summary.shipped, "shipped"],
      ["Processed", summary.processed, "processed"],
      ["Returned", summary.returned, "returned"],
      ["Cancelled", summary.cancelled, "cancelled"],
      ["Failed", summary.failed, "failed"],
      ["Needs Attention", summary.needs_attention, "needs_attention"]
    ].forEach(function (metric) {
      var card = el("button", "order-summary-card");
      card.type = "button";
      if (activeStatus === metric[2]) card.classList.add("is-active");
      card.appendChild(el("span", "summary-label", metric[0]));
      card.appendChild(el("strong", "summary-value", numberFormat.format(metric[1] || 0)));
      card.addEventListener("click", function () {
        clearSelection();
        activeStatus = metric[2];
        currentPage = 1;
        loadOrders();
      });
      container.appendChild(card);
    });
  }

  function action(label, actionName, orderId) {
    var button = el("button", "text-button", label);
    button.type = "button";
    button.dataset.action = actionName;
    button.dataset.orderId = orderId;
    return button;
  }

  function repeatOrderAction(order) {
    var button = el("button", "order-repeat-icon");
    button.type = "button";
    button.dataset.action = "repeat";
    button.dataset.orderId = order.id;
    button.title = "Repeat order " + order.order_number;
    button.setAttribute("aria-label", button.title);
    button.appendChild(iconSvg([
      "M17 1l4 4-4 4", "M3 11V9a4 4 0 0 1 4-4h14", "M7 23l-4-4 4-4", "M21 13v2a4 4 0 0 1-4 4H3"
    ]));
    return button;
  }

  function itemSummary(order) {
    return (order.items || []).map(function (item) {
      return item.product_name + (item.variation ? " (" + item.variation + ")" : "") + " Ã— " + item.quantity;
    }).join(", ");
  }

  function orderSelectControl(order, className) {
    var selectLabel = el("label", className || "order-select-row");
    var selectInput = document.createElement("input");
    selectInput.type = "checkbox";
    selectInput.checked = selectedOrderIds.has(String(order.id));
    selectInput.setAttribute("aria-label", "Select order " + order.order_number);
    selectInput.addEventListener("change", function () {
      if (selectInput.checked && selectedOrderIds.size >= 500) {
        selectInput.checked = false;
        showNotice("error", "Select no more than 500 orders for one export.");
        return;
      }
      if (selectInput.checked) selectedOrderIds.add(String(order.id));
      else selectedOrderIds.delete(String(order.id));
      updateSelectionControl();
    });
    selectLabel.appendChild(selectInput);
    selectLabel.appendChild(el("span", "", "Select"));
    return selectLabel;
  }

  function orderRow(order) {
    var row = document.createElement("tr");
    var orderId = el("td");
    var view = el("button", "order-number-button", order.order_number);
    view.type = "button";
    view.dataset.action = "view";
    view.dataset.orderId = order.id;
    orderId.appendChild(view);
    orderId.appendChild(el("span", "hint order-mini-id", "#" + order.id));
    row.appendChild(orderId);

    var customer = el("td");
    customer.appendChild(el("strong", "", order.customer.name || "Unknown customer"));
    customer.appendChild(el("span", "hint order-mini-id", order.customer.phone || order.customer.email || ""));
    row.appendChild(customer);

    row.appendChild(el("td", "", itemSummary(order)));
    var state = el("td");
    state.appendChild(statusBadge(order.status, false));
    row.appendChild(state);
    var payment = el("td");
    payment.appendChild(statusBadge(order.payment_status, true));
    row.appendChild(payment);
    row.appendChild(el("td", "", money(order.total_amount)));
    row.appendChild(el("td", "", date(order.created_at)));
    var actions = el("td", "order-row-actions");
    actions.appendChild(action("View", "view", order.id));
    actions.appendChild(action("Update", "status", order.id));
    actions.appendChild(repeatOrderAction(order));
    actions.appendChild(orderListToolButtons(order));
    actions.appendChild(orderSelectControl(order));
    row.appendChild(actions);
    return row;
  }

  function orderCard(order) {
    var card = el("article", "order-card");
    var top = el("div", "order-card-top");
    top.appendChild(orderSelectControl(order, "order-select-row"));
    var badges = el("div", "order-card-badges");
    badges.appendChild(statusBadge(order.status, false));
    badges.appendChild(statusBadge(order.payment_status, true));
    top.appendChild(badges);
    card.appendChild(top);

    var title = el("button", "order-number-button order-card-title", order.order_number);
    title.type = "button";
    title.dataset.action = "view";
    title.dataset.orderId = order.id;
    card.appendChild(title);

    var customer = el("div", "order-card-customer");
    customer.appendChild(el("strong", "", order.customer.name || "Unknown customer"));
    customer.appendChild(el("span", "hint", order.customer.phone || order.customer.email || ""));
    card.appendChild(customer);
    card.appendChild(el("p", "order-card-items", itemSummary(order) || "No items"));

    var metrics = el("div", "order-card-metrics");
    var total = el("div");
    total.appendChild(el("span", "", "Total"));
    total.appendChild(el("strong", "", money(order.total_amount)));
    var created = el("div");
    created.appendChild(el("span", "", "Date"));
    created.appendChild(el("strong", "", date(order.created_at)));
    metrics.appendChild(total);
    metrics.appendChild(created);
    card.appendChild(metrics);

    var actions = el("div", "order-card-actions");
    actions.appendChild(action("View", "view", order.id));
    actions.appendChild(action("Update", "status", order.id));
    actions.appendChild(repeatOrderAction(order));
    actions.appendChild(orderListToolButtons(order));
    card.appendChild(actions);
    return card;
  }

  function applyViewMode() {
    var isTable = viewMode === "table";
    var tableShell = App.$("#orders-table-shell");
    var grid = App.$("#orders-grid");
    if (tableShell) tableShell.hidden = !isTable;
    if (grid) {
      grid.hidden = isTable;
      grid.className = "order-grid" + (isTable ? "" : " grid-4");
    }
    document.querySelectorAll(".orders-toolbar .view-btn").forEach(function (button) {
      var active = button.getAttribute("data-view") === viewMode;
      button.classList.toggle("view-selected", active);
      button.setAttribute("aria-pressed", String(active));
    });
  }

  function setView(mode) {
    if (mode !== "table" && mode !== "grid") return;
    viewMode = mode;
    try { localStorage.setItem("orders_view_mode", mode); } catch (e) { /* ignore */ }
    renderOrders({ orders: rows });
  }

  function filtersActive() {
    return Boolean(
      (filterForm.elements.payment_status && filterForm.elements.payment_status.value) ||
      (filterForm.elements.start_date && filterForm.elements.start_date.value) ||
      (filterForm.elements.end_date && filterForm.elements.end_date.value)
    );
  }

  function syncFilterControls() {
    var active = filtersActive();
    App.$("#order-clear-filter-btn").hidden = !active;
    App.$("#order-filter-btn").classList.toggle("filters-active", active);
  }

  function syncFilterModalFromForm() {
    filterModalForm.elements.payment_status.value = filterForm.elements.payment_status.value || "";
    filterModalForm.elements.start_date.value = filterForm.elements.start_date.value || "";
    filterModalForm.elements.end_date.value = filterForm.elements.end_date.value || "";
  }

  function applyFilterModalToForm() {
    filterForm.elements.payment_status.value = filterModalForm.elements.payment_status.value || "";
    filterForm.elements.start_date.value = filterModalForm.elements.start_date.value || "";
    filterForm.elements.end_date.value = filterModalForm.elements.end_date.value || "";
  }

  function clearOrderFilters() {
    filterForm.elements.payment_status.value = "";
    filterForm.elements.start_date.value = "";
    filterForm.elements.end_date.value = "";
    syncFilterModalFromForm();
    syncFilterControls();
    clearSelection();
    currentPage = 1;
    loadOrders();
  }

  function renderOrders(data) {
    rows = data.orders || [];
    renderQuickTools();
    var tbody = App.$("#orders-table-body");
    var grid = App.$("#orders-grid");
    tbody.replaceChildren();
    grid.replaceChildren();
    applyViewMode();
    if (!rows.length) {
      App.$("#orders-empty").hidden = viewMode !== "table";
      if (viewMode === "grid") {
        grid.appendChild(el("div", "empty-state", "No orders match these filters."));
        App.$("#orders-empty").hidden = true;
      }
      updateSelectionControl();
      syncFilterControls();
      return;
    }
    App.$("#orders-empty").hidden = true;
    if (viewMode === "table") {
      rows.forEach(function (order) { tbody.appendChild(orderRow(order)); });
    } else {
      rows.forEach(function (order) { grid.appendChild(orderCard(order)); });
    }
    updateSelectionControl();
    syncFilterControls();
  }

  var QUICK_TOOL_DEFS = [
    ["thank-you", "Thank-you card", [
      "M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"
    ]],
    ["creative", "Create card / poster", [
      "M12 2l3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z"
    ]],
    ["shipping-label", "Print shipping label", [
      "M5 12h14", "M12 5l7 7-7 7"
    ]],
    ["products", "Manage products", [
      "M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z",
      "M3.27 6.96L12 12.01l8.73-5.05", "M12 22.08V12"
    ]]
  ];

  function orderListToolButtons(order) {
    var tools = el("div", "order-list-tools");
    QUICK_TOOL_DEFS.forEach(function (entry) {
      var button = el("button", "order-list-tool");
      button.type = "button";
      button.dataset.orderTool = entry[0];
      button.dataset.orderId = order.id;
      button.title = entry[1];
      button.setAttribute("aria-label", entry[1] + " for order " + order.order_number);
      var icon = el("span", "order-tool-icon");
      icon.appendChild(iconSvg(entry[2]));
      button.appendChild(icon);
      tools.appendChild(button);
    });
    return tools;
  }

  function selectedOrdersFromState() {
    return rows.filter(function (order) { return selectedOrderIds.has(String(order.id)); });
  }

  function renderToolButtons(container, datasetKey, orderContext) {
    container.replaceChildren();
    var selectedCount = selectedOrderIds.size;
    if (!orderContext) {
      container.hidden = selectedCount === 0;
      if (selectedCount === 0) return;
    } else {
      container.hidden = false;
    }
    QUICK_TOOL_DEFS.forEach(function (entry) {
      var button = el("button", "order-tool-card");
      button.type = "button";
      button.dataset[datasetKey] = entry[0];
      var label = entry[1];
      if (!orderContext && selectedCount > 1) {
        label = entry[1] + " (" + selectedCount + ")";
      }
      button.title = label;
      button.setAttribute("aria-label", label);
      button.disabled = false;
      var icon = el("span", "order-tool-icon");
      icon.appendChild(iconSvg(entry[2]));
      button.appendChild(icon);
      button.appendChild(el("span", "order-tool-label", entry[1]));
      if (orderContext) {
        button.addEventListener("click", function () { runQuickTool(entry[0], orderContext); });
      }
      container.appendChild(button);
    });
  }

  function renderQuickTools() {
    renderToolButtons(App.$("#order-quick-tools"), "quickTool", null);
  }

  function selectedOrderIdList(selectedOrder) {
    if (selectedOrder) return [String(selectedOrder.id)];
    return Array.from(selectedOrderIds);
  }

  function runQuickTool(tool, selectedOrder) {
    var ids = selectedOrderIdList(selectedOrder);
    if (!ids.length) return;

    if (tool === "shipping-label") {
      if (ids.length === 1) openDocument(Number(ids[0]), "shipping-label");
      else showNotice("error", "Open one order at a time to print its shipping label.");
      return;
    }

    if (tool === "products") {
      var orders = selectedOrder
        ? [selectedOrder]
        : selectedOrdersFromState();
      var terms = [];
      orders.forEach(function (order) {
        (order.items || []).forEach(function (item) {
          var term = item.sku || item.product_name;
          if (term && terms.indexOf(term) === -1) terms.push(term);
        });
      });
      window.location.href = "/products" + (terms.length ? "?search=" + encodeURIComponent(terms[0]) : "");
      return;
    }

    var params = new URLSearchParams();
    params.set("tool", tool);
    if (ids.length === 1) params.set("order_id", ids[0]);
    else params.set("order_ids", ids.join(","));
    window.location.href = "/tools?" + params.toString();
  }

  function updateSelectionControl() {
    var selectPage = App.$("#select-page-orders");
    selectPage.checked = rows.length > 0 && rows.every(function (order) {
      return selectedOrderIds.has(String(order.id));
    });
    selectPage.disabled = !rows.length;
    var count = selectedOrderIds.size;
    App.$("#order-selection-count").textContent = count + " selected";
    var exportBtn = App.$("#export-orders-btn");
    var exportLabel = count ? "Export selected (" + count + ")" : "Export orders";
    exportBtn.setAttribute("aria-label", exportLabel);
    exportBtn.title = exportLabel;
    renderQuickTools();
  }

  function clearSelection() {
    selectedOrderIds.clear();
    updateSelectionControl();
  }

  async function loadOrders() {
    var values = {};
    new FormData(filterForm).forEach(function (value, key) { values[key] = String(value).trim(); });
    values.page = currentPage;
    values.per_page = 25;
    if (activeStatus) values.status = activeStatus;
    var result = await App.request("/order/?" + query(values), { auth: true });
    if (!result.ok) {
      showError(alertEl, result);
      return;
    }
    App.hideAlert(alertEl);
    renderOrders(result.data);
    var page = result.data.pagination || {};
    currentPage = page.page || 1;
    totalPages = page.pages || 1;
    var searchTerm = App.$("#order-search-input").value.trim();
    App.$("#orders-count").textContent = numberFormat.format(page.total || 0) + " orders" + (searchTerm ? " matching â€œ" + searchTerm + "â€" : "");
    App.$("#orders-page-info").textContent = "Page " + currentPage + " of " + totalPages;
    App.$("#orders-prev").disabled = currentPage <= 1;
    App.$("#orders-next").disabled = currentPage >= totalPages;
    renderSummary(result.data.summary || {});
    buildStatusNav(result.data.summary || {});
  }

  function addInfoGrid(title, pairs, parent) {
    var section = el("section", "order-detail-section");
    section.appendChild(el("h3", "", title));
    var grid = el("dl", "order-info-grid");
    pairs.forEach(function (pair) {
      grid.appendChild(el("dt", "", pair[0]));
      grid.appendChild(el("dd", "", display(pair[1])));
    });
    section.appendChild(grid);
    parent.appendChild(section);
    return section;
  }

  function detailChip(label, value, paths) {
    var chip = el("div", "order-detail-chip");
    var icon = el("span", "order-detail-chip-icon");
    icon.appendChild(iconSvg(paths));
    chip.appendChild(icon);
    var copy = el("div", "order-detail-chip-copy");
    copy.appendChild(el("span", "order-detail-chip-label", label));
    copy.appendChild(el("strong", "order-detail-chip-value", display(value)));
    chip.appendChild(copy);
    return chip;
  }

  function detailActionChip(label, actionName, orderId, paths) {
    var button = el("button", "order-detail-action-chip");
    button.type = "button";
    button.dataset.action = actionName;
    button.dataset.orderId = orderId;
    button.title = label;
    button.setAttribute("aria-label", label);
    var icon = el("span", "order-tool-icon");
    icon.appendChild(iconSvg(paths));
    button.appendChild(icon);
    button.appendChild(el("span", "order-tool-label", label));
    return button;
  }

  function renderDetail(order) {
    currentOrder = order;
    App.$("#order-detail-title").textContent = order.order_number;
    App.$("#order-detail-subtitle").textContent = order.customer.name + " Â· " + date(order.created_at);
    var content = App.$("#order-detail-content");
    content.replaceChildren();

    var essentials = el("div", "order-detail-essentials");

    var statusRow = el("div", "order-detail-status-row");
    statusRow.appendChild(statusBadge(order.status, false));
    statusRow.appendChild(statusBadge(order.payment_status, true));
    essentials.appendChild(statusRow);

    var actions = el("div", "order-detail-action-icons");
    renderToolButtons(actions, "orderTool", order);
    actions.appendChild(detailActionChip("Repeat", "repeat", order.id, [
      "M17 1l4 4-4 4", "M3 11V9a4 4 0 0 1 4-4h14", "M7 23l-4-4 4-4", "M21 13v2a4 4 0 0 1-4 4H3"
    ]));
    essentials.appendChild(actions);

    var meta = el("div", "order-detail-meta");
    meta.appendChild(detailChip("Customer", order.customer.name || "Unknown", [
      "M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2", "M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z"
    ]));
    meta.appendChild(detailChip("Phone", order.customer.phone || "â€”", [
      "M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.127.96.361 1.903.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.907.339 1.85.573 2.81.7A2 2 0 0 1 22 16.92z"
    ]));
    meta.appendChild(detailChip("Delivery", statusLabel(order.delivery_method), [
      "M14 18V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v11a1 1 0 0 0 1 1h2",
      "M15 18H9", "M19 18h2a1 1 0 0 0 1-1v-3.65a1 1 0 0 0-.22-.624l-3.48-4.35A1 1 0 0 0 17.52 8H14",
      "M17 18a2 2 0 1 0 0-4 2 2 0 0 0 0 4z", "M7 18a2 2 0 1 0 0-4 2 2 0 0 0 0 4z"
    ]));
    meta.appendChild(detailChip("Total", money(order.total_amount), [
      "M12 1v22", "M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"
    ]));
    meta.appendChild(detailChip("Paid", money(order.amount_paid), [
      "M22 11.08V12a10 10 0 1 1-5.93-9.14", "M22 4L12 14.01l-3-3"
    ]));
    meta.appendChild(detailChip("Due", money(order.amount_due), [
      "M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z",
      "M12 9v4", "M12 17h.01"
    ]));
    essentials.appendChild(meta);

    var itemsSection = el("section", "order-detail-section");
    itemsSection.appendChild(el("h3", "", "Items"));
    var itemsList = el("ul", "order-detail-items");
    (order.items || []).forEach(function (item) {
      var row = el("li", "order-detail-item");
      var copy = el("div", "order-detail-item-copy");
      copy.appendChild(el("strong", "", item.product_name + (item.variation ? " Â· " + item.variation : "")));
      copy.appendChild(el("span", "hint", "Qty " + item.quantity + " Â· " + money(item.unit_price) + " each"));
      row.appendChild(copy);
      row.appendChild(el("span", "order-detail-item-total", money(item.line_total)));
      itemsList.appendChild(row);
    });
    itemsSection.appendChild(itemsList);
    essentials.appendChild(itemsSection);

    var progress = el("section", "order-detail-section");
    progress.appendChild(el("h3", "", "Next step"));
    var nextStep = order.status === "ready_to_pack" ? ["/packing?order_id=" + order.id, "Continue to packing"]
      : order.status === "packed" ? ["/shipping?order_id=" + order.id, "Continue to shipping"]
      : ["", ""];
    if (nextStep[0]) {
      var advance = el("a", "btn btn-small", nextStep[1]);
      advance.href = nextStep[0];
      progress.appendChild(advance);
      progress.appendChild(el("p", "hint", order.status === "ready_to_pack"
        ? "Review and confirm the order in Packing to move it to Packed."
        : "Confirm courier handoff in Shipping to move the order to Shipped."));
    } else {
      progress.appendChild(el("p", "hint", "Order status: " + String(order.status || "").replace(/_/g, " ") + ". Status changes are confirmed in the Packing or Shipping page."));
    }
    essentials.appendChild(progress);

    content.appendChild(essentials);

    var moreToggle = el("button", "order-more-toggle");
    moreToggle.type = "button";
    moreToggle.setAttribute("aria-expanded", "false");
    moreToggle.setAttribute("aria-controls", "order-more-details");
    var moreIcon = el("span", "order-more-toggle-icon");
    moreIcon.appendChild(iconSvg(["M6 9l6 6 6-6"]));
    moreToggle.appendChild(moreIcon);
    moreToggle.appendChild(el("span", "", "More details"));
    content.appendChild(moreToggle);

    var more = el("div", "order-more-details");
    more.id = "order-more-details";
    more.hidden = true;

    addInfoGrid("Customer and delivery", [
      ["Customer", order.customer.name], ["Phone", order.customer.phone], ["Email", order.customer.email],
      ["Delivery method", statusLabel(order.delivery_method)],
      ["Address", order.shipping.address], ["City / State", [order.shipping.city, order.shipping.state].filter(Boolean).join(", ")],
      ["PIN code", order.shipping.pincode], ["Notes", order.notes]
    ], more);

    addInfoGrid("Payment details", [
      ["Order total", money(order.total_amount)], ["Paid", money(order.amount_paid)],
      ["Amount due", money(order.amount_due)], ["Payment method", statusLabel(order.payment_method)],
      ["Payment status", statusLabel(order.payment_status)]
    ], more);

    var payments = el("section", "order-detail-section");
    payments.appendChild(el("h3", "", "Payment history"));
    (order.payments || []).forEach(function (payment) {
      payments.appendChild(el("p", "history-row", date(payment.payment_date) + " Â· " + payment.kind + " Â· " + money(payment.amount) + " Â· " + payment.payment_method + " Â· " + payment.status));
    });
    if (!order.payments || !order.payments.length) payments.appendChild(el("p", "hint", "No payment records. COD is not counted as collected."));
    var payForm = document.createElement("form");
    payForm.className = "record-payment-form";
    payForm.innerHTML = '<h4>Record payment or refund</h4><label class="field"><span>Type</span><select name="kind"><option value="payment">Payment received</option><option value="refund">Refund</option></select></label><label class="field"><span>Amount</span><input name="amount" type="number" min="0.01" step="0.01" required></label><label class="field"><span>Method</span><select name="payment_method"><option value="cash">Cash</option><option value="upi">UPI</option><option value="bank_transfer">Bank transfer</option><option value="online">Online</option><option value="cod">COD</option><option value="other">Other</option></select></label><label class="field"><span>Reference</span><input name="transaction_reference" maxlength="150"></label><button class="btn btn-small" type="submit">Record</button>';
    payForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      var data = {};
      new FormData(payForm).forEach(function (value, key) { data[key] = String(value).trim(); });
      var result = await App.request("/order/" + order.id + "/payments", { method: "POST", auth: true, body: data });
      if (!result.ok) { showError(App.$("#order-detail-alert"), result); return; }
      await openOrder(order.id, false);
      showNotice("ok", "Payment record saved.");
    });
    payments.appendChild(payForm);
    more.appendChild(payments);

    if (order.status === "delivered" || order.status === "returned") {
      var returnsSection = el("section", "order-detail-section");
      returnsSection.id = "order-returns";
      returnsSection.appendChild(el("h3", "", "Record a return"));
      returnsSection.appendChild(el("p", "hint", "Resellable returns restore available stock. Damaged and inspection-pending items stay unavailable."));
      var returnForm = document.createElement("form");
      returnForm.className = "record-return-form";
      order.items.forEach(function (item) {
        if (!item.returnable_quantity) return;
        var row = el("div", "return-item-row");
        var checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.dataset.orderItemId = item.id;
        checkbox.setAttribute("aria-label", "Return " + item.product_name);
        row.appendChild(checkbox);
        row.appendChild(el("span", "", item.product_name + (item.variation ? " Â· " + item.variation : "") + " Â· Remaining " + item.returnable_quantity));
        var quantity = document.createElement("input");
        quantity.type = "number";
        quantity.min = "1";
        quantity.max = item.returnable_quantity;
        quantity.value = "1";
        quantity.setAttribute("aria-label", "Return quantity for " + item.product_name);
        row.appendChild(quantity);
        var disposition = document.createElement("select");
        disposition.setAttribute("aria-label", "Returned item condition");
        [["resellable", "Resellable"], ["damaged", "Damaged"], ["inspection_pending", "Needs inspection"]].forEach(function (optionData) {
          var option = el("option", "", optionData[1]);
          option.value = optionData[0];
          disposition.appendChild(option);
        });
        row.appendChild(disposition);
        returnForm.appendChild(row);
      });
      var returnNotes = document.createElement("textarea");
      returnNotes.name = "notes";
      returnNotes.maxLength = 1000;
      returnNotes.placeholder = "Return notes (optional)";
      returnNotes.setAttribute("aria-label", "Return notes");
      returnForm.appendChild(returnNotes);
      var returnError = el("div", "alert");
      returnError.hidden = true;
      returnForm.appendChild(returnError);
      var returnButton = el("button", "btn btn-small", "Record return");
      returnButton.type = "submit";
      returnForm.appendChild(returnButton);
      returnForm.addEventListener("submit", async function (event) {
        event.preventDefault();
        var returnedItems = Array.from(returnForm.querySelectorAll("[data-order-item-id]:checked")).map(function (input) {
          var row = input.closest(".return-item-row");
          return {
            order_item_id: Number(input.dataset.orderItemId),
            quantity: Number(row.querySelector('input[type="number"]').value),
            disposition: row.querySelector("select").value
          };
        });
        if (!returnedItems.length) {
          App.showAlert(returnError, "error", "Select at least one item to return.");
          return;
        }
        returnButton.disabled = true;
        var idempotencyKey = window.crypto && window.crypto.randomUUID ? window.crypto.randomUUID() : Date.now() + ":" + Math.random().toString(36).slice(2);
        var result = await App.request("/order/" + order.id + "/returns", {
          method: "POST", auth: true,
          body: { items: returnedItems, notes: returnNotes.value.trim(), idempotency_key: idempotencyKey }
        });
        returnButton.disabled = false;
        if (!result.ok) { showError(returnError, result); return; }
        await openOrder(order.id, false);
        await loadOrders();
        showNotice("ok", "Return recorded. Refunds are recorded separately in payment history.");
      });
      returnsSection.appendChild(returnForm);
      (order.returns || []).forEach(function (returnRecord) {
        returnsSection.appendChild(el("p", "history-row", date(returnRecord.created_at) + " Â· " + (returnRecord.items || []).map(function (item) {
          return item.product_name + " Ã— " + item.quantity + " (" + statusLabel(item.disposition) + ")";
        }).join(", ")));
      });
      more.appendChild(returnsSection);
    }

    var historySection = el("section", "order-detail-section");
    historySection.appendChild(el("h3", "", "Status history"));
    (order.status_history || []).forEach(function (entry) {
      historySection.appendChild(el("p", "history-row", date(entry.changed_at) + " Â· " + statusLabel(entry.previous_status || "created") + " â†’ " + statusLabel(entry.new_status) + (entry.notes ? " Â· " + entry.notes : "")));
    });
    if (!order.status_history || !order.status_history.length) {
      historySection.appendChild(el("p", "hint", "No status changes recorded yet."));
    }
    more.appendChild(historySection);

    var shipmentSection = el("section", "order-detail-section");
    shipmentSection.appendChild(el("h3", "", "Shipping"));
    if (order.shipments && order.shipments.length) {
      order.shipments.forEach(function (shipment) {
        shipmentSection.appendChild(el("p", "", (shipment.courier_name || shipment.provider) + " Â· " + (shipment.tracking_number || "No AWB recorded") + " Â· " + statusLabel(shipment.booking_status) + " Â· " + statusLabel(shipment.tracking_status)));
        (shipment.tracking_events || []).forEach(function (event) {
          shipmentSection.appendChild(el("p", "history-row", date(event.occurred_at) + " Â· " + statusLabel(event.status) + " Â· " + (event.description || "") + " [" + event.source + "]"));
        });
      });
    } else {
      shipmentSection.appendChild(el("p", "hint", "No shipping label or courier booking exists."));
    }
    var shippingLink = el("a", "btn btn-small btn-ghost", "Open shipping workspace");
    shippingLink.href = "/shipping";
    shipmentSection.appendChild(shippingLink);
    more.appendChild(shipmentSection);

    var communicationSection = el("section", "order-detail-section");
    communicationSection.appendChild(el("h3", "", "Customer updates"));
    (order.communications || []).forEach(function (comm) {
      communicationSection.appendChild(el("p", "history-row", date(comm.initiated_at) + " Â· " + comm.channel + " Â· " + comm.sending_status + " Â· " + (comm.failure_reason || "")));
    });
    if (!order.communications || !order.communications.length) communicationSection.appendChild(el("p", "hint", "No customer updates are queued or sent."));
    var notifyLink = el("a", "text-button", "Open Customer Notify");
    notifyLink.href = "/customer-notify";
    communicationSection.appendChild(notifyLink);
    more.appendChild(communicationSection);

    var history = el("section", "order-detail-section");
    history.appendChild(el("h3", "", "Order activity"));
    (order.activities || []).forEach(function (activity) {
      history.appendChild(el("p", "history-row", date(activity.created_at) + " Â· " + activity.description));
    });
    if (!order.activities || !order.activities.length) history.appendChild(el("p", "hint", "No activity recorded yet."));
    more.appendChild(history);

    content.appendChild(more);
    moreToggle.addEventListener("click", function () {
      var open = more.hidden;
      more.hidden = !open;
      moreToggle.setAttribute("aria-expanded", open ? "true" : "false");
      moreToggle.querySelector("span:last-child").textContent = open ? "Hide details" : "More details";
    });

    content.onclick = function (event) {
      var button = event.target.closest("[data-action]");
      if (button) handleOrderAction(button);
    };
  }



  async function openOrder(orderId, showDialog) {
    var result = await App.request("/order/" + orderId, { auth: true });
    if (!result.ok) { showError(alertEl, result); return; }
    renderDetail(result.data.order);
    if (showDialog !== false) modal("order-detail-dialog", true);
  }

  async function openDocument(orderId, type, targetWindow) {
    var documentWindow = targetWindow || window.open("about:blank", "_blank");
    if (!documentWindow) {
      showNotice("error", "Allow pop-ups to open and print this document.");
      return;
    }
    documentWindow.document.title = "Preparing documentâ€¦";
    var result = await App.download("/order/" + orderId + "/documents/" + type);
    if (!result.ok) {
      if (!documentWindow.closed) documentWindow.close();
      showError(alertEl, result);
      return;
    }
    var url = URL.createObjectURL(result.blob);
    if (!documentWindow.closed) documentWindow.location.href = url;
    window.setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
  }

  async function handleOrderAction(button) {
    var orderId = Number(button.dataset.orderId);
    if (button.dataset.action === "view") await openOrder(orderId);
    else if (button.dataset.action === "repeat") {
      await repeatOrder(orderId);
    } else if (button.dataset.action === "status") {
      await openOrder(orderId);
      var select = App.$("#order-detail-content select[name=status]");
      if (select) select.focus();
    }
  }

  function resetDraftShipping() {
    draftShipping = {
      provider: "",
      service: "SP",
      weight: "",
      length: "",
      width: "",
      height: "",
      charge: "0",
      eta: "",
      pincodeChecked: false,
      tariffChecked: false
    };
    var chargePreview = App.$("#order-shipping-charge-preview");
    if (chargePreview) chargePreview.value = "0";
    var weight = App.$("#order-shipping-weight");
    if (weight) weight.value = "";
    var length = App.$("#order-shipping-length");
    if (length) length.value = "";
    var width = App.$("#order-shipping-width");
    if (width) width.value = "";
    var height = App.$("#order-shipping-height");
    if (height) height.value = "";
    var service = App.$("#order-shipping-service");
    if (service) service.value = "SP";
    var eta = App.$("#order-shipping-eta");
    if (eta) eta.value = "";
    var status = App.$("#order-shipping-status");
    if (status) status.textContent = "";
  }

  function syncPaymentShippingCharge() {
    createForm.elements.shipping_charge.value = draftShipping.charge || "0";
    renderDraftItems();
  }

  function clearCreateForm() {
    createForm.reset();
    window.clearTimeout(pincodeLookupTimer);
    cancelPostalRequest();
    syncPincodeLookupButton();
    postalAutofilled = { state: "", district: "", city: "" };
    App.$("#order-pincode-lookup-btn").hidden = true;
    postalStatus("order-pincode-status", "", "");
    createForm.elements.country.value = "India";
    createForm.elements.discount_amount.value = "0";
    createForm.elements.shipping_charge.value = "0";
    createForm.elements.additional_charge.value = "0";
    createForm.elements.initial_payment.value = "0";
    selectedItems = [];
    selectedCustomer = null;
    resetDraftShipping();
    updateDeliveryFields();
    products = [];
    App.$("#selected-customer").textContent = "No existing customer selected. Fill new customer details below.";
    App.hideAlert(App.$("#order-form-alert"));
    App.$("#order-customer-results").replaceChildren();
    App.$("#saved-address-field").hidden = true;
    setStep(1);
    renderDraftItems();
  }

  function setStep(step) {
    document.querySelectorAll("[data-order-step]").forEach(function (section) {
      section.hidden = Number(section.dataset.orderStep) !== step;
    });
    document.querySelectorAll("[data-step-label]").forEach(function (item) {
      item.classList.toggle("step-active", Number(item.dataset.stepLabel) === step);
      item.classList.toggle("step-done", Number(item.dataset.stepLabel) < step);
    });
    if (step === 1) {
      renderDraftItems();
      loadProducts();
      window.setTimeout(focusOrderProductSearch, 40);
    }
    if (step === 3) prepareShippingStep();
    if (step === 4) {
      syncPaymentShippingCharge();
      renderDraftItems();
    }
  }

  function providerIconPaths(providerId) {
    if (providerId === "indiapost") {
      return ["M4 4h16v16H4z", "M4 9h16", "M9 4v16"];
    }
    return [
      "M14 18V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v11a1 1 0 0 0 1 1h2",
      "M15 18H9", "M19 18h2a1 1 0 0 0 1-1v-3.65a1 1 0 0 0-.22-.624l-3.48-4.35A1 1 0 0 0 17.52 8H14",
      "M17 18a2 2 0 1 0 0-4 2 2 0 0 0 0 4z", "M7 18a2 2 0 1 0 0-4 2 2 0 0 0 0 4z"
    ];
  }

  function providerStatusText(status) {
    if (status === "configured") return "Ready";
    if (status === "partially_configured") return "Partial";
    return "Setup needed";
  }

  async function loadShippingProviders() {
    var result = await App.request("/shipping/providers", { auth: true });
    if (!result.ok) {
      shippingProviders = [
        { id: "dtdc", name: "DTDC", status: "not_connected" },
        { id: "indiapost", name: "India Post", status: "partially_configured" }
      ];
      return;
    }
    shippingProviders = result.data.providers || [];
  }

  function renderCourierOptions() {
    var container = App.$("#order-courier-options");
    container.replaceChildren();
    shippingProviders.forEach(function (provider) {
      var button = el("button", "order-courier-option" + (draftShipping.provider === provider.id ? " is-selected" : ""));
      button.type = "button";
      button.dataset.provider = provider.id;
      var icon = el("span", "order-courier-option-icon");
      icon.appendChild(iconSvg(providerIconPaths(provider.id)));
      button.appendChild(icon);
      var copy = el("span", "order-courier-option-copy");
      copy.appendChild(el("strong", "", provider.name));
      copy.appendChild(el("small", "", providerStatusText(provider.status)));
      button.appendChild(copy);
      button.addEventListener("click", function () {
        selectCourier(provider.id);
      });
      container.appendChild(button);
    });
  }

  function selectCourier(providerId) {
    draftShipping.provider = providerId;
    var provider = shippingProviders.find(function (row) { return row.id === providerId; });
    var setup = App.$("#order-courier-setup");
    var fields = App.$("#order-shipping-fields");
    var serviceField = App.$("#order-shipping-service").closest(".field");
    var tariffBtn = App.$("#order-check-tariff-btn");
    renderCourierOptions();
    fields.hidden = false;
    if (serviceField) serviceField.hidden = providerId !== "indiapost";
    if (tariffBtn) tariffBtn.hidden = providerId !== "indiapost";
    if (!provider || provider.status === "not_connected" || (providerId === "dtdc" && !provider.api_ready)) {
      setup.hidden = false;
      setup.innerHTML = (provider ? provider.name : "Courier") +
        " is not fully connected. <a href=\"/settings#courier-setup\">Set up in Settings</a> or continue with a manual charge.";
    } else if (provider.status === "partially_configured") {
      setup.hidden = false;
      setup.innerHTML = provider.name +
        " tools are partially available. <a href=\"/settings#courier-setup\">Review setup</a> Â· <a href=\"/shipping\">Shipping tools</a>";
    } else {
      setup.hidden = true;
      setup.textContent = "";
    }
    App.$("#order-shipping-status").textContent = provider
      ? ("Selected " + provider.name + ". Check PIN and charge before payment.")
      : "";
  }

  async function prepareShippingStep() {
    var isDelivery = createForm.elements.delivery_method.value === "delivery";
    App.$("#order-shipping-skip-hint").hidden = isDelivery;
    App.$("#order-shipping-panel").hidden = !isDelivery;
    if (!isDelivery) {
      draftShipping.provider = "";
      draftShipping.charge = "0";
      App.$("#order-shipping-charge-preview").value = "0";
      return;
    }
    await loadShippingProviders();
    if (!draftShipping.provider && shippingProviders.length) {
      var preferred = shippingProviders.find(function (row) { return row.status === "configured"; }) ||
        shippingProviders.find(function (row) { return row.id === "indiapost"; }) ||
        shippingProviders[0];
      selectCourier(preferred.id);
    } else {
      renderCourierOptions();
      if (draftShipping.provider) selectCourier(draftShipping.provider);
    }
    App.$("#order-shipping-weight").value = draftShipping.weight;
    App.$("#order-shipping-length").value = draftShipping.length;
    App.$("#order-shipping-width").value = draftShipping.width;
    App.$("#order-shipping-height").value = draftShipping.height;
    App.$("#order-shipping-service").value = draftShipping.service;
    App.$("#order-shipping-charge-preview").value = draftShipping.charge;
    App.$("#order-shipping-eta").value = draftShipping.eta || "";
  }

  function readShippingFields() {
    draftShipping.weight = App.$("#order-shipping-weight").value || "";
    draftShipping.length = App.$("#order-shipping-length").value || "";
    draftShipping.width = App.$("#order-shipping-width").value || "";
    draftShipping.height = App.$("#order-shipping-height").value || "";
    draftShipping.service = App.$("#order-shipping-service").value || "SP";
    draftShipping.charge = App.$("#order-shipping-charge-preview").value || "0";
    draftShipping.eta = App.$("#order-shipping-eta").value || "";
  }

  function updateDraftParcelMeasurements() {
    var totals = { weight: 0, length: 0, width: 0, height: 0 };
    var complete = { weight: selectedItems.length > 0, length: selectedItems.length > 0,
      width: selectedItems.length > 0, height: selectedItems.length > 0 };
    selectedItems.forEach(function (item) {
      var quantity = Math.max(1, Number(item.quantity) || 1);
      var values = {
        weight: Number(item.shipping_weight),
        length: Number(item.shipping_length),
        width: Number(item.shipping_width),
        height: Number(item.shipping_height)
      };
      if (Number.isFinite(values.weight) && values.weight > 0) totals.weight += values.weight * quantity;
      else complete.weight = false;
      if (Number.isFinite(values.length) && values.length > 0) totals.length = Math.max(totals.length, values.length);
      else complete.length = false;
      if (Number.isFinite(values.width) && values.width > 0) totals.width = Math.max(totals.width, values.width);
      else complete.width = false;
      if (Number.isFinite(values.height) && values.height > 0) totals.height += values.height * quantity;
      else complete.height = false;
    });
    draftShipping.weight = complete.weight ? totals.weight.toFixed(3) : "";
    draftShipping.length = complete.length ? totals.length.toFixed(1) : "";
    draftShipping.width = complete.width ? totals.width.toFixed(1) : "";
    draftShipping.height = complete.height ? totals.height.toFixed(1) : "";
    ["weight", "length", "width", "height"].forEach(function (key) {
      var input = App.$("#order-shipping-" + key);
      if (input) input.value = draftShipping[key];
    });
    var hint = App.$("#order-parcel-calculation-hint");
    if (hint) {
      var missing = Object.keys(complete).filter(function (key) { return !complete[key]; });
      hint.textContent = missing.length
        ? "Some products are missing " + missing.join(", ") + ". Add package measurements to those products or enter the parcel values here."
        : "Weight is totaled from item quantities; length and width use the largest item, and heights are stacked. Adjust if needed.";
    }
  }

  function extractTariffAmount(payload) {
    var rows = Array.isArray(payload) ? payload : (payload && payload.results) || [payload];
    var row = rows[0] || {};
    var keys = Object.keys(row);
    var baseKey = keys.find(function (key) { return /base|tariff|postage|amount|charge/i.test(key); });
    var taxKey = keys.find(function (key) { return /tax|gst|cess/i.test(key); });
    var base = Number(String(baseKey ? row[baseKey] : 0).replace(/[^\d.]/g, "")) || 0;
    var tax = Number(String(taxKey ? row[taxKey] : 0).replace(/[^\d.]/g, "")) || 0;
    return Math.round((base + tax) * 100) / 100;
  }

  function postalStatus(elementId, state, message) {
    var target = App.$("#" + elementId);
    target.className = "hint order-postal-status" + (state ? " is-" + state : "");
    target.textContent = message || "";
  }

  function beginPostalRequest(channel) {
    if (postalRequestControllers[channel]) postalRequestControllers[channel].abort();
    var controller = new AbortController();
    var id = (postalRequestIds[channel] || 0) + 1;
    postalRequestIds[channel] = id;
    postalRequestControllers[channel] = controller;
    return { channel: channel, id: id, signal: controller.signal };
  }

  function cancelPostalRequest(channel) {
    if (channel) {
      if (postalRequestControllers[channel]) postalRequestControllers[channel].abort();
      postalRequestControllers[channel] = null;
      postalRequestIds[channel] = (postalRequestIds[channel] || 0) + 1;
      return;
    }
    Object.keys(postalRequestControllers).forEach(function (requestChannel) {
      cancelPostalRequest(requestChannel);
    });
  }

  function postalRequestIsCurrent(request) {
    return request.id === postalRequestIds[request.channel];
  }

  function isAbort(error) {
    return error && error.name === "AbortError";
  }

  function clearAutofilledPostalFields() {
    ["state", "district", "city"].forEach(function (name) {
      if (postalAutofilled[name] && createForm.elements[name].value === postalAutofilled[name]) {
        createForm.elements[name].value = "";
      }
    });
    postalAutofilled = { state: "", district: "", city: "" };
  }

  function applyPostalLocation(stateName, districtName) {
    if (typeof stateName === "string" && stateName) {
      createForm.elements.state.value = stateName;
      postalAutofilled.state = stateName;
    }
    if (typeof districtName === "string" && districtName) {
      createForm.elements.district.value = districtName;
      postalAutofilled.district = districtName;
    }
    syncSaveAddressAvailability();
  }

  function applyPostalCity(cityName) {
    if (typeof cityName !== "string" || !cityName.trim()) return false;
    createForm.elements.city.value = cityName;
    postalAutofilled.city = cityName;
    syncSaveAddressAvailability();
    return true;
  }

  function syncPincodeLookupButton() {
    var input = createForm.elements.pincode;
    App.$("#order-pincode-lookup-btn").disabled = !/^\d{6}$/.test(String(input.value).trim());
  }

  function handleOrderPincodeInput() {
    window.clearTimeout(pincodeLookupTimer);
    cancelPostalRequest("pincode");
    clearAutofilledPostalFields();
    var value = String(createForm.elements.pincode.value || "").trim();
    var retryButton = App.$("#order-pincode-lookup-btn");
    retryButton.hidden = true;
    syncPincodeLookupButton();
    if (!value) {
      postalStatus("order-pincode-status", "", "");
      return;
    }
    if (!/^\d{6}$/.test(value)) {
      var partialPin = value.length < 6 && /^\d+$/.test(value);
      postalStatus("order-pincode-status", partialPin ? "" : "error", partialPin
        ? "Enter all 6 digits."
        : "PIN codes must contain exactly 6 digits.");
      return;
    }
    postalStatus("order-pincode-status", "loading", "Checking PIN codeâ€¦");
    pincodeLookupTimer = window.setTimeout(lookupOrderPincodeDirectory, 350);
  }

  async function lookupOrderPincodeDirectory() {
    var pincode;
    try {
      pincode = PincodeDirectory.validatePincode(createForm.elements.pincode.value);
    } catch (error) {
      postalStatus("order-pincode-status", "error", error.message);
      return;
    }
    var request = beginPostalRequest("pincode");
    var button = App.$("#order-pincode-lookup-btn");
    button.hidden = true;
    button.disabled = true;
    postalStatus("order-pincode-status", "loading", "Looking up this PIN codeâ€¦");
    try {
      var result = await postalDirectory.pincode(pincode, { signal: request.signal });
      if (!postalRequestIsCurrent(request)) return;
      clearAutofilledPostalFields();
      applyPostalLocation(result.state, result.district);
      if (!result.offices.length) {
        postalStatus("order-pincode-status", "empty", "No post offices were found. Check the PIN or enter the address details manually.");
        return;
      }
      var officeForCity = PincodeDirectory.cityOffice(result.offices);
      if (officeForCity) {
        applyPostalCity(officeForCity.officeName);
        postalStatus("order-pincode-status", "success", "City, district, and state filled from the PIN directory.");
      } else {
        postalStatus("order-pincode-status", "success", "District and state filled; no non-BO post office name was available for City.");
      }
    } catch (error) {
      if (postalRequestIsCurrent(request) && !isAbort(error)) {
        button.hidden = false;
        postalStatus("order-pincode-status", "error", error.message);
      }
    } finally {
      if (postalRequestIsCurrent(request)) {
        button.disabled = !/^\d{6}$/.test(String(createForm.elements.pincode.value).trim());
        postalRequestControllers.pincode = null;
      }
    }
  }

  async function checkOrderPincode() {
    var pincode = createForm.elements.pincode.value.trim();
    if (!/^\d{6}$/.test(pincode)) {
      App.showAlert(App.$("#order-form-alert"), "error", "Enter a valid 6-digit destination PIN in customer details.");
      return;
    }
    App.$("#order-shipping-status").textContent = "Checking delivery PINâ€¦";
    if (draftShipping.provider === "indiapost") {
      var result = await App.request("/shipping/indiapost/pincode", {
        method: "POST", auth: true, body: { pincode: pincode }
      });
      if (!result.ok) {
        showError(App.$("#order-form-alert"), result);
        App.$("#order-shipping-status").textContent = "PIN check failed.";
        return;
      }
      draftShipping.pincodeChecked = true;
      App.hideAlert(App.$("#order-form-alert"));
      App.$("#order-shipping-status").textContent = "PIN " + pincode + " validated with India Post.";
      return;
    }
    var location = await App.request("/customer/pincode/" + encodeURIComponent(pincode), { auth: true });
    if (!location.ok) {
      showError(App.$("#order-form-alert"), location);
      App.$("#order-shipping-status").textContent = "PIN check failed.";
      return;
    }
    draftShipping.pincodeChecked = true;
    var spot = location.data.location || {};
    App.hideAlert(App.$("#order-form-alert"));
    App.$("#order-shipping-status").textContent = "PIN " + pincode + " Â· " +
      [spot.city || spot.district, spot.state].filter(Boolean).join(", ");
  }

  async function checkOrderTariff() {
    readShippingFields();
    if (draftShipping.provider !== "indiapost") {
      App.$("#order-shipping-status").textContent = "Enter delivery charge manually for this courier.";
      return;
    }
    var destination = createForm.elements.pincode.value.trim();
    if (!/^\d{6}$/.test(destination)) {
      App.showAlert(App.$("#order-form-alert"), "error", "Destination PIN is required for tariff lookup.");
      return;
    }
    var weightGrams = Math.max(1, Math.round(Number(draftShipping.weight || 0) * 1000));
    App.$("#order-shipping-status").textContent = "Fetching India Post chargeâ€¦";
    var result = await App.request("/shipping/indiapost/tariff", {
      method: "POST", auth: true,
      body: {
        service: draftShipping.service,
        destinationpin: destination,
        weight: String(weightGrams),
        length: draftShipping.length || "20",
        breadth: draftShipping.width || "15",
        height: draftShipping.height || "10"
      }
    });
    if (!result.ok) {
      showError(App.$("#order-form-alert"), result);
      App.$("#order-shipping-status").textContent = "Tariff lookup failed. Enter charge manually.";
      return;
    }
    var amount = extractTariffAmount(result.data.results || result.data);
    if (!amount) {
      App.$("#order-shipping-status").textContent = "Tariff returned. Enter charge manually if amount is missing.";
      return;
    }
    draftShipping.charge = String(amount);
    draftShipping.tariffChecked = true;
    App.$("#order-shipping-charge-preview").value = draftShipping.charge;
    if (!draftShipping.eta) {
      var eta = new Date();
      eta.setDate(eta.getDate() + 4);
      draftShipping.eta = eta.toISOString().slice(0, 10);
      App.$("#order-shipping-eta").value = draftShipping.eta;
    }
    App.hideAlert(App.$("#order-form-alert"));
    App.$("#order-shipping-status").textContent = "Estimated charge â‚¹" + draftShipping.charge +
      (draftShipping.eta ? " Â· ETA " + draftShipping.eta : "");
  }

  async function createShipmentDraftForOrder(orderId) {
    if (!draftShipping.provider || createForm.elements.delivery_method.value !== "delivery") return;
    readShippingFields();
    var parcel = {
      weight: draftShipping.weight || "0.5",
      weight_unit: "kg",
      dimension_unit: "cm"
    };
    if (draftShipping.length) parcel.length = draftShipping.length;
    if (draftShipping.width) parcel.width = draftShipping.width;
    if (draftShipping.height) parcel.height = draftShipping.height;
    var result = await App.request("/shipping/orders/" + orderId + "/shipments", {
      method: "POST", auth: true,
      body: { provider: draftShipping.provider, parcels: [parcel] }
    });
    if (!result.ok) {
      showNotice("error", (result.data && result.data.error) || "Order saved, but shipment draft could not be created.");
    }
  }

  async function searchCustomers(term) {
    if (term.length < 2) {
      App.$("#order-customer-results").replaceChildren();
      return;
    }
    var result = await App.request("/customer/?" + query({ search: term, per_page: 10 }), { auth: true });
    if (!result.ok) {
      showError(App.$("#order-form-alert"), result);
      return;
    }
    var container = App.$("#order-customer-results");
    container.replaceChildren();
    (result.data.customers || []).forEach(function (customer) {
      var button = el("button", "customer-picker-option");
      button.type = "button";
      button.appendChild(el("strong", "", customer.name));
      button.appendChild(el("span", "hint", [customer.phone, customer.email].filter(Boolean).join(" Â· ")));
      button.addEventListener("click", function () { selectCustomer(customer); });
      container.appendChild(button);
    });
    if (!result.data.customers || !result.data.customers.length) container.appendChild(el("p", "hint", "No matching customer. Enter new customer details below."));
  }

  function selectCustomer(customer) {
    selectedCustomer = customer;
    createForm.elements.customer_name.value = customer.name || "";
    createForm.elements.customer_phone.value = customer.phone || "";
    createForm.elements.customer_email.value = customer.email || "";
    App.$("#selected-customer").textContent = "Selected " + customer.customer_id + ". Contact details are copied from this customer.";
    App.$("#order-customer-results").replaceChildren();
    var field = App.$("#saved-address-field");
    var select = App.$("#saved-address-select");
    select.replaceChildren();
    var empty = el("option", "", "Enter a new address");
    empty.value = "";
    select.appendChild(empty);
    (customer.addresses || []).forEach(function (address) {
      var option = el("option", "", address.label + " Â· " + address.address_line + ", " + address.city);
      option.value = address.id;
      option.dataset.address = JSON.stringify(address);
      select.appendChild(option);
    });
    field.hidden = !(customer.addresses && customer.addresses.length);
    select.onchange = function () {
      var option = select.options[select.selectedIndex];
      if (!option.value) return;
      var address = JSON.parse(option.dataset.address);
      postalAutofilled = { state: "", district: "", city: "" };
      createForm.elements.customer_name.value = address.recipient_name;
      createForm.elements.customer_phone.value = address.phone;
      createForm.elements.address_line.value = address.address_line;
      createForm.elements.landmark.value = address.landmark || address.locality || "";
      createForm.elements.district.value = address.district || "";
      createForm.elements.city.value = address.city || "";
      createForm.elements.state.value = address.state;
      createForm.elements.pincode.value = address.pincode;
      syncPincodeLookupButton();
      handleOrderPincodeInput();
      createForm.elements.country.value = address.country || "India";
      syncSaveAddressAvailability();
    };
    updateDeliveryFields();
  }

  function addDraftProduct(product, selectedVariation, qty, alertTarget) {
    var alertElLocal = alertTarget || App.$("#order-form-alert");
    if (product.variations && product.variations.length && !selectedVariation) {
      App.showAlert(alertElLocal, "error", "Select a variation for " + product.name + ".");
      return false;
    }
    var quantity = Math.max(1, Number(qty) || 1);
    var available = selectedVariation
      ? (selectedVariation.stock ? selectedVariation.stock.available : selectedVariation.available)
      : (product.stock ? product.stock.available : 0);
    if (quantity > available) {
      App.showAlert(alertElLocal, "error", "Only " + available + " available for " + product.name + ".");
      return false;
    }
    var item = {
      product_id: product.id,
      variation_id: selectedVariation ? selectedVariation.id : null,
      product_name: product.name,
      sku: selectedVariation ? selectedVariation.sku : product.sku,
      barcode: selectedVariation ? selectedVariation.sku : product.sku,
      variation: selectedVariation ? selectedVariation.name + ": " + selectedVariation.value : null,
      unit_price: selectedVariation ? (selectedVariation.selling_price || product.selling_price) : product.selling_price,
      shipping_weight: product.shipping_weight,
      shipping_length: product.shipping_length,
      shipping_width: product.shipping_width,
      shipping_height: product.shipping_height,
      available: available,
      quantity: quantity
    };
    var existing = selectedItems.find(function (row) {
      return row.product_id === item.product_id && row.variation_id === item.variation_id;
    });
    if (existing) {
      if (existing.quantity + quantity > available) {
        App.showAlert(alertElLocal, "error", "Requested quantity exceeds available stock.");
        return false;
      }
      existing.quantity += quantity;
    } else selectedItems.push(item);
    App.hideAlert(alertElLocal);
    renderDraftItems();
    window.setTimeout(focusOrderProductSearch, 0);
    return true;
  }

  function focusOrderProductSearch() {
    var input = App.$("#order-product-search");
    if (!input) return;
    input.focus();
    input.select();
  }

  function renderOrderProductSearchResults(items, term) {
    var container = App.$("#order-product-search-results");
    var hint = App.$("#order-product-results-hint");
    container.replaceChildren();
    if (!term) {
      hint.textContent = "Scan or enter a SKU/barcode to add a product, or browse the catalog.";
      return;
    }
    if (!items.length) {
      hint.textContent = "No products found for “" + term + "”.";
      return;
    }
    hint.textContent = items.length + " matching product" + (items.length === 1 ? "" : "s") + ". Select a product to add it.";
    items.forEach(function (product) {
      var variants = product.variations || [];
      if (variants.length) {
        variants.forEach(function (variant) {
          var button = el("button", "order-product-search-result", "");
          button.type = "button";
          var productLabel = el("span", "order-product-result-name", product.name + " · " + variant.name + ": " + variant.value);
          var meta = el("span", "order-product-result-meta", "SKU " + (variant.sku || variant.barcode || "—") + " · " + money(variant.selling_price == null ? product.selling_price : variant.selling_price) + " · Available " + (variant.stock ? variant.stock.available : variant.available || 0));
          button.appendChild(productLabel);
          button.appendChild(meta);
          button.addEventListener("click", function () {
            if (addDraftProduct(product, variant, 1, App.$("#order-form-alert"))) {
              App.$("#order-product-search").value = "";
              renderOrderProductSearchResults([], "");
            }
          });
          container.appendChild(button);
        });
      } else {
        var button = el("button", "order-product-search-result", "");
        button.type = "button";
        button.appendChild(el("span", "order-product-result-name", product.name));
        button.appendChild(el("span", "order-product-result-meta", "SKU " + (product.sku || product.barcode || "—") + " · " + money(product.selling_price) + " · Available " + (product.stock ? product.stock.available : 0)));
        button.addEventListener("click", function () {
          if (addDraftProduct(product, null, 1, App.$("#order-form-alert"))) {
            App.$("#order-product-search").value = "";
            renderOrderProductSearchResults([], "");
          }
        });
        container.appendChild(button);
      }
    });
  }

  async function loadProducts(searchTerm) {
    var term = (searchTerm == null ? App.$("#order-product-search").value : searchTerm).trim();
    if (!term) { renderOrderProductSearchResults([], ""); return; }
    var requestSequence = ++productSearchSequence;
    var result = await App.request("/product/?" + query({ search: term, per_page: 100 }), { auth: true });
    if (requestSequence !== productSearchSequence || term !== App.$("#order-product-search").value.trim()) return;
    if (!result.ok) { showError(App.$("#order-form-alert"), result); return; }
    var matches = result.data.products || [];
    renderOrderProductSearchResults(matches, term);
    var termKey = term.toUpperCase();
    var productMatch = matches.find(function (product) {
      return String(product.sku || "").toUpperCase() === termKey || String(product.barcode || "").toUpperCase() === termKey;
    });
    var variationMatch = null;
    if (!productMatch) matches.some(function (product) {
      variationMatch = (product.variations || []).find(function (variation) {
        return String(variation.sku || "").toUpperCase() === termKey || String(variation.barcode || "").toUpperCase() === termKey;
      });
      if (variationMatch) productMatch = product;
      return Boolean(variationMatch);
    });
    if (productMatch && termKey) {
      if (variationMatch) addDraftProduct(productMatch, variationMatch, 1, App.$("#order-form-alert"));
      else if (!(productMatch.variations || []).length) addDraftProduct(productMatch, null, 1, App.$("#order-form-alert"));
      else App.showAlert(App.$("#order-form-alert"), "error", "Scan a specific variation SKU/barcode for this product.");
      if (!productMatch.variations.length || variationMatch) {
        App.$("#order-product-search").value = "";
        renderOrderProductSearchResults([], "");
      }
    }
  }

  function code39Barcode(value) {
    var patterns = {"0":"nnnwwnwnn","1":"wnnwnnnnw","2":"nnwwnnnnw","3":"wnwwnnnnn","4":"nnnwwnnnw","5":"wnnwwnnnn","6":"nnwwwnnnn","7":"nnnwnnwnw","8":"wnnwnnwnn","9":"nnwwnnwnn",A:"wnnnnwnnw",B:"nnwnnwnnw",C:"wnwnnwnnn",D:"nnnnwwnnw",E:"wnnnwwnnn",F:"nnwnwwnnn",G:"nnnnnwwnw",H:"wnnnnwwnn",I:"nnwnnwwnn",J:"nnnnwwwnn",K:"wnnnnnnww",L:"nnwnnnnww",M:"wnwnnnnwn",N:"nnnnwnnww",O:"wnnnwnnwn",P:"nnwnwnnwn",Q:"nnnnnnwww",R:"wnnnnnwwn",S:"nnwnnnwwn",T:"nnnnwnww",U:"wwnnnnnnw",V:"nwwnnnnnw",W:"wwwnnnnnn",X:"nwnnwnnnw",Y:"wwnnwnnnn",Z:"nwwnwnnnn","-":"nwnnnnwnw",".":"wwnnnnwnn"," ":"nwwnnnwnn","$":"nwnwnwnnn","/":"nwnwnnnwn","+":"nwnnnwnwn","%":"nnnwnwnwn","*":"nwnnwnwnn"};
    var code = String(value || "").toUpperCase().replace(/[^0-9A-Z. $/+%-]/g, "-");
    var svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    var x = 8, bars = [];
    ("*" + code + "*").split("").forEach(function (character, charIndex, chars) {
      patterns[character].split("").forEach(function (width, index) {
        var w = width === "w" ? 6 : 2;
        if (index % 2 === 0) bars.push('<rect x="' + x + '" y="0" width="' + w + '" height="58"/>');
        x += w;
      });
      if (charIndex < chars.length - 1) x += 2;
    });
    svg.setAttribute("viewBox", "0 0 " + (x + 8) + " 58");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "Scannable product barcode " + code);
    svg.classList.add("order-catalog-barcode-image");
    svg.innerHTML = '<rect width="100%" height="100%" fill="white"/><g fill="#111">' + bars.join("") + "</g>";
    return svg;
  }

  function renderOrderProductCatalog(items) {
    var container = App.$("#order-product-catalog");
    container.replaceChildren();
    items.forEach(function (product) {
      var variants = product.variations || [];
      (variants.length ? variants : [null]).forEach(function (variant) {
        var sku = variant ? variant.sku || variant.barcode : product.sku || product.barcode;
        var card = el("button", "order-catalog-product");
        card.type = "button";
        card.appendChild(el("strong", "", product.name + (variant ? " · " + variant.name + ": " + variant.value : "")));
        card.appendChild(code39Barcode(sku));
        card.appendChild(el("code", "", sku));
        var stock = variant ? (variant.stock ? variant.stock.available : variant.available) : (product.stock ? product.stock.available : 0);
        card.appendChild(el("span", "hint", "Available " + (stock == null ? 0 : stock)));
        card.addEventListener("click", function () {
          showCatalogProductDetails(product, variant);
        });
        container.appendChild(card);
      });
    });
    if (!items.length) container.appendChild(el("p", "empty-state", "No products available."));
  }

  function showCatalogProductDetails(product, variant) {
    var content = App.$("#order-catalog-detail-content");
    content.replaceChildren();
    var sku = variant ? (variant.sku || variant.barcode) : (product.sku || product.barcode);
    var available = variant ? (variant.stock ? variant.stock.available : variant.available) : (product.stock ? product.stock.available : 0);
    var price = variant && variant.selling_price != null ? variant.selling_price : product.selling_price;
    var barcode = code39Barcode(sku);
    barcode.classList.add("order-catalog-detail-barcode");
    content.appendChild(barcode);
    var barcodeCode = el("code", "order-catalog-detail-sku", sku || "No SKU");
    content.appendChild(barcodeCode);
    var details = el("dl", "order-catalog-detail-grid");
    var rows = [
      ["Category", product.category && product.category.name], ["Type", product.product_type],
      ["Variation", variant ? variant.name + ": " + variant.value : "—"],
      ["Price", money(price)], ["Available stock", available == null ? 0 : available],
      ["Weight", product.shipping_weight == null ? "—" : product.shipping_weight + " kg"],
      ["Dimensions", [product.shipping_length, product.shipping_width, product.shipping_height].some(function (value) { return value != null; }) ? [product.shipping_length, product.shipping_width, product.shipping_height].map(function (value) { return value == null ? "—" : value; }).join(" × ") + " cm (L × W × H)" : "—"]
    ];
    rows.forEach(function (row) {
      details.appendChild(el("dt", "", row[0]));
      details.appendChild(el("dd", "", row[1] == null || row[1] === "" ? "—" : String(row[1])));
    });
    content.appendChild(details);
    if (product.description) content.appendChild(el("p", "order-catalog-detail-description", product.description));
    var actions = el("div", "dialog-actions order-catalog-detail-actions");
    var addButton = el("button", "btn", "Add to order");
    addButton.type = "button";
    addButton.addEventListener("click", function () {
      if (addDraftProduct(product, variant, 1, App.$("#order-form-alert"))) {
        modal("order-catalog-product-details", false);
        App.$("#order-catalog-scan").focus({ preventScroll: true });
        App.$("#order-catalog-hint").textContent = "Added " + product.name + (variant ? " · " + variant.name + ": " + variant.value : "") + ". Scan or select another product.";
      }
    });
    actions.appendChild(addButton);
    var closeButton = el("button", "btn btn-ghost", "Back to products");
    closeButton.type = "button";
    closeButton.addEventListener("click", function () { modal("order-catalog-product-details", false); });
    actions.appendChild(closeButton);
    content.appendChild(actions);
    App.$("#order-catalog-detail-title").textContent = product.name;
    App.$("#order-catalog-detail-subtitle").textContent = sku ? "SKU: " + sku : "Product information";
    modal("order-catalog-product-details", true);
  }

  function addCatalogScan(value) {
    var code = String(value || "").trim().toUpperCase();
    if (!code) return;
    var foundProduct = null, foundVariation = null;
    products.some(function (product) {
      if (String(product.sku || "").toUpperCase() === code || String(product.barcode || "").toUpperCase() === code) {
        foundProduct = product;
        return true;
      }
      foundVariation = (product.variations || []).find(function (variation) {
        return String(variation.sku || "").toUpperCase() === code || String(variation.barcode || "").toUpperCase() === code;
      }) || null;
      if (foundVariation) { foundProduct = product; return true; }
      return false;
    });
    var hint = App.$("#order-catalog-hint");
    if (!foundProduct) {
      hint.textContent = "No product matches " + code + ". Scan a barcode shown in the catalog.";
    } else if (foundProduct.variations && foundProduct.variations.length && !foundVariation) {
      hint.textContent = "This product has variations. Scan a variation barcode from its catalog card.";
    } else if (addDraftProduct(foundProduct, foundVariation, 1, App.$("#order-form-alert"))) {
      hint.textContent = "Added " + foundProduct.name + (foundVariation ? " · " + foundVariation.name + ": " + foundVariation.value : "") + ". Scan the next product.";
      renderOrderProductCatalog(products);
    }
    var input = App.$("#order-catalog-scan");
    input.value = "";
    input.focus({ preventScroll: true });
  }

  async function openOrderProductCatalog() {
    var result = await App.request("/product/?" + query({ page: 1, per_page: 100 }), { auth: true });
    if (!result.ok) { showError(App.$("#order-form-alert"), result); return; }
    products = result.data.products || [];
    var pages = result.data.pagination ? result.data.pagination.pages : 1;
    for (var pageIndex = 2; pageIndex <= pages; pageIndex += 1) {
      var pageResult = await App.request("/product/?" + query({ page: pageIndex, per_page: 100 }), { auth: true });
      if (!pageResult.ok) { showError(App.$("#order-form-alert"), pageResult); return; }
      products = products.concat(pageResult.data.products || []);
    }
    renderOrderProductCatalog(products);
    modal("order-product-catalog-dialog", true);
    App.$("#order-catalog-hint").textContent = products.length + " products loaded. Scan a visible SKU barcode to add an item.";
    window.setTimeout(function () { App.$("#order-catalog-scan").focus({ preventScroll: true }); }, 0);
  }
  function renderDraftItems() {
    updateDraftParcelMeasurements();
    var container = App.$("#draft-order-items");
    container.replaceChildren();
    var subtotal = 0;
    selectedItems.forEach(function (item, index) {
      subtotal += Number(item.unit_price) * item.quantity;
      var row = el("div", "draft-order-item");
      row.appendChild(el("code", "order-draft-barcode", item.barcode || item.sku || ""));
      row.appendChild(el("span", "", item.product_name + (item.variation ? " Â· " + item.variation : "") + " Â· " + money(item.unit_price)));
      var quantity = document.createElement("input");
      quantity.type = "number";
      quantity.min = "1";
      quantity.max = item.available;
      quantity.value = item.quantity;
      quantity.setAttribute("aria-label", "Quantity for " + item.product_name);
      quantity.addEventListener("change", function () {
        var value = Math.max(1, Number(quantity.value) || 1);
        if (value > item.available) {
          App.showAlert(App.$("#order-form-alert"), "error", "Requested quantity exceeds available stock.");
          quantity.value = item.quantity;
          return;
        }
        item.quantity = value;
        renderDraftItems();
      });
      row.appendChild(quantity);
      row.appendChild(el("strong", "", money(Number(item.unit_price) * item.quantity)));
      var remove = el("button", "text-button text-danger", "Remove");
      remove.type = "button";
      remove.addEventListener("click", function () {
        selectedItems.splice(index, 1);
        renderDraftItems();
      });
      row.appendChild(remove);
      container.appendChild(row);
    });
    if (!selectedItems.length) container.appendChild(el("p", "empty-state", "No products selected yet. Search inventory to add items."));
    var discount = Number(createForm.elements.discount_amount.value) || 0;
    var shipping = Number(createForm.elements.shipping_charge.value) || 0;
    var additional = Number(createForm.elements.additional_charge.value) || 0;
    var total = Math.max(0, subtotal - discount + shipping + additional);
    var summary = App.$("#order-price-summary");
    summary.replaceChildren();
    [
      ["Product subtotal", subtotal], ["Discount", discount],
      ["Delivery charge", shipping], ["Additional charge", additional], ["Order total", total]
    ].forEach(function (line, index) {
      var row = el("div", index === 4 ? "order-total-line" : "");
      row.appendChild(el("span", "", line[0]));
      row.appendChild(el("strong", "", money(line[1])));
      summary.appendChild(row);
    });
  }

  function validateStepOne() {
    var method = createForm.elements.delivery_method.value;
    var required = ["customer_name", "customer_phone"];
    if (method === "delivery") required = required.concat(["address_line", "pincode"]);
    for (var index = 0; index < required.length; index += 1) {
      if (!createForm.elements[required[index]].value.trim()) {
        createForm.elements[required[index]].focus();
        App.showAlert(App.$("#order-form-alert"), "error", "Complete the required customer and delivery fields.");
        return false;
      }
    }
    return true;
  }

  async function submitOrder(saveDraft) {
    if (!selectedItems.length) {
      App.showAlert(App.$("#order-form-alert"), "error", "Add at least one product.");
      return;
    }
    readShippingFields();
    syncPaymentShippingCharge();
    var method = createForm.elements.delivery_method.value;
    var labelWindow = !saveDraft && method === "delivery" ? window.open("about:blank", "_blank") : null;
    var body = {
      customer_id: selectedCustomer ? selectedCustomer.id : null,
      customer: {
        name: createForm.elements.customer_name.value.trim(),
        phone: createForm.elements.customer_phone.value.trim(),
        email: createForm.elements.customer_email.value.trim()
      },
      delivery_method: method,
      shipping_provider: method === "delivery" ? draftShipping.provider : null,
      shipping_service: method === "delivery" ? draftShipping.service : null,
      parcel: method === "delivery" ? {
        weight: draftShipping.weight,
        length: draftShipping.length,
        width: draftShipping.width,
        height: draftShipping.height
      } : null,
      address_id: method === "delivery" ? (App.$("#saved-address-select").value || null) : null,
      delivery_address: method === "delivery" ? {
        recipient_name: createForm.elements.customer_name.value.trim(),
        phone: createForm.elements.customer_phone.value.trim(),
        address_line: createForm.elements.address_line.value.trim(),
        landmark: createForm.elements.landmark.value.trim(),
        district: createForm.elements.district.value.trim(),
        city: createForm.elements.city.value.trim(),
        state: createForm.elements.state.value.trim(),
        pincode: createForm.elements.pincode.value.trim(),
        country: createForm.elements.country.value.trim(),
        save_address: createForm.elements.save_address.checked
      } : null,
      notes: createForm.elements.notes.value.trim(),
      items: selectedItems.map(function (item) {
        return { product_id: item.product_id, variation_id: item.variation_id, quantity: item.quantity, unit_price: item.unit_price };
      }),
      discount_amount: createForm.elements.discount_amount.value || 0,
      shipping_charge: createForm.elements.shipping_charge.value || 0,
      additional_charge: createForm.elements.additional_charge.value || 0,
      payment_method: createForm.elements.payment_method.value,
      initial_payment: createForm.elements.initial_payment.value || 0,
      transaction_reference: createForm.elements.transaction_reference.value.trim(),
      save_as_draft: Boolean(saveDraft)
    };
    var result = await App.request("/order/", { method: "POST", body: body, auth: true });
    if (!result.ok) {
      if (labelWindow) labelWindow.close();
      showError(App.$("#order-form-alert"), result);
      return;
    }
    var createdOrder = result.data.order;
    modal("order-create-dialog", false);
    showNotice("ok", saveDraft ? "Order saved as a draft." : "Order moved to Ready to pack. Its customer update is queued in Customer Notify.");
    await createShipmentDraftForOrder(createdOrder.id);
    if (labelWindow) await openDocument(createdOrder.id, "shipping-label", labelWindow);
    await loadOrders();
    await openOrder(createdOrder.id);
  }

  async function repeatOrder(orderId) {
    var result = await App.request("/order/" + orderId + "/repeat", { method: "POST", auth: true, body: {} });
    if (!result.ok) { showError(alertEl, result); return; }
    clearCreateForm();
    var data = result.data.order;
    selectedCustomer = null;
    if (data.customer_id) {
      var customerResult = await App.request("/customer/" + data.customer_id, { auth: true });
      if (customerResult.ok) selectCustomer(customerResult.data.customer);
    }
    createForm.elements.delivery_method.value = data.delivery_method || "delivery";
    if (data.delivery_address) {
      Object.keys(data.delivery_address).forEach(function (key) {
        var field = key === "recipient_name" ? "customer_name" : key === "phone" ? "customer_phone" : key;
        if (createForm.elements[field]) createForm.elements[field].value = data.delivery_address[key] || "";
      });
      postalAutofilled = { state: "", district: "", city: "" };
      handleOrderPincodeInput();
      syncSaveAddressAvailability();
    }
    var productResult = await App.request("/product/?per_page=100", { auth: true });
    if (productResult.ok) {
      products = productResult.data.products || [];
      selectedItems = data.items.map(function (item) {
        var product = products.find(function (row) { return row.id === item.product_id; });
        var variation = product && (product.variations || []).find(function (row) { return row.id === item.variation_id; });
        return {
          product_id: item.product_id, variation_id: item.variation_id,
          product_name: product ? product.name : "Product " + item.product_id,
          variation: variation ? variation.name + ": " + variation.value : null,
          unit_price: item.unit_price, quantity: item.quantity,
          available: variation ? variation.stock.available : product && product.stock.available || 0
        };
      });
    }
    renderDraftItems();
    modal("order-detail-dialog", false);
    modal("order-create-dialog", true);
    setStep(2);
  }

  function bindEvents() {
    syncPincodeLookupButton();
    ["city", "state"].forEach(function (name) {
      createForm.elements[name].addEventListener("input", syncSaveAddressAvailability);
    });
    App.$("#order-pincode-lookup-btn").addEventListener("click", lookupOrderPincodeDirectory);
    createForm.elements.pincode.addEventListener("input", handleOrderPincodeInput);
    App.$("#create-order-btn").addEventListener("click", function () {
      clearCreateForm();
      modal("order-create-dialog", true);
    });
    createForm.addEventListener("submit", function (event) {
      event.preventDefault();
      submitOrder(false);
    });
    App.$("#save-order-draft-btn").addEventListener("click", function () { submitOrder(true); });
    document.querySelectorAll("[data-next-order-step]").forEach(function (button) {
      button.addEventListener("click", function () {
        var next = Number(button.dataset.nextOrderStep);
        if (next === 2 && !selectedItems.length) {
          App.showAlert(App.$("#order-form-alert"), "error", "Add at least one product.");
          return;
        }
        if (next === 3 && !validateStepOne()) return;
        if (next === 4) {
          readShippingFields();
          if (createForm.elements.delivery_method.value === "delivery" && !draftShipping.provider) {
            App.showAlert(App.$("#order-form-alert"), "error", "Choose a courier service or change delivery method.");
            return;
          }
        }
        setStep(next);
      });
    });
    document.querySelectorAll("[data-prev-order-step]").forEach(function (button) {
      button.addEventListener("click", function () { setStep(Number(button.dataset.prevOrderStep)); });
    });
    App.$("#order-check-pincode-btn").addEventListener("click", function () {
      checkOrderPincode();
    });
    App.$("#order-check-tariff-btn").addEventListener("click", function () {
      checkOrderTariff();
    });
    App.$("#order-shipping-charge-preview").addEventListener("input", function (event) {
      draftShipping.charge = event.target.value || "0";
    });
    ["order-shipping-weight", "order-shipping-length", "order-shipping-width", "order-shipping-height", "order-shipping-service", "order-shipping-eta"].forEach(function (id) {
      App.$("#" + id).addEventListener("change", readShippingFields);
    });
    App.$("#order-customer-search").addEventListener("input", function (event) {
      window.clearTimeout(customerTimer);
      customerTimer = window.setTimeout(function () { searchCustomers(event.target.value.trim()); }, 250);
    });
    App.$("#order-product-search").addEventListener("input", function () {
      window.clearTimeout(productTimer);
      var term = App.$("#order-product-search").value.trim();
      if (!term) { productSearchSequence += 1; renderOrderProductSearchResults([], ""); return; }
      productTimer = window.setTimeout(function () { loadProducts(term); }, 250);
    });
    App.$("#order-product-search").addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        window.clearTimeout(productTimer);
        loadProducts();
      }
    });
    App.$("#order-open-product-list").addEventListener("click", openOrderProductCatalog);
    App.$("#order-catalog-scan").addEventListener("keydown", function (event) {
      if (event.key !== "Enter") return;
      event.preventDefault();
      addCatalogScan(event.currentTarget.value);
    });
    ["discount_amount", "shipping_charge", "additional_charge"].forEach(function (key) {
      createForm.elements[key].addEventListener("input", renderDraftItems);
    });
    App.$("#order-search-input").addEventListener("input", function () {
      clearSelection();
      App.$("#order-search-clear").hidden = !App.$("#order-search-input").value;
      window.clearTimeout(searchTimer);
      searchTimer = window.setTimeout(function () { currentPage = 1; loadOrders(); }, 250);
    });
    App.$("#order-search-input").addEventListener("keydown", function (event) {
      if (event.key !== "Enter") return;
      event.preventDefault();
      window.clearTimeout(searchTimer);
      currentPage = 1;
      loadOrders();
    });
    App.$("#order-search-clear").addEventListener("click", function () {
      var input = App.$("#order-search-input");
      input.value = "";
      this.hidden = true;
      clearSelection();
      currentPage = 1;
      loadOrders();
      input.focus();
    });
    App.$("#order-filter-btn").addEventListener("click", function () {
      syncFilterModalFromForm();
      modal("order-filter-dialog", true);
    });
    App.$("#order-clear-filter-btn").addEventListener("click", clearOrderFilters);
    App.$("#order-reset-filters-btn").addEventListener("click", function () {
      filterModalForm.reset();
    });
    filterModalForm.addEventListener("submit", function (event) {
      event.preventDefault();
      applyFilterModalToForm();
      syncFilterControls();
      modal("order-filter-dialog", false);
      clearSelection();
      currentPage = 1;
      loadOrders();
    });
    document.querySelectorAll(".orders-toolbar .view-btn").forEach(function (button) {
      button.addEventListener("click", function () {
        setView(button.getAttribute("data-view"));
      });
    });
    App.$("#select-page-orders").addEventListener("change", function (event) {
      if (event.target.checked) {
        var nextSelection = new Set(selectedOrderIds);
        rows.forEach(function (order) { nextSelection.add(String(order.id)); });
        if (nextSelection.size > 500) {
          event.target.checked = false;
          showNotice("error", "Select no more than 500 orders for one export.");
          return;
        }
        selectedOrderIds = nextSelection;
      } else {
        rows.forEach(function (order) { selectedOrderIds.delete(String(order.id)); });
      }
      updateSelectionControl();
      renderOrders({ orders: rows });
    });
    App.$("#orders-prev").addEventListener("click", function () { if (currentPage > 1) { currentPage -= 1; loadOrders(); } });
    App.$("#orders-next").addEventListener("click", function () { if (currentPage < totalPages) { currentPage += 1; loadOrders(); } });
    function handleListAction(event) {
      var toolButton = event.target.closest("[data-order-tool]");
      if (toolButton) {
        var selectedOrder = rows.find(function (order) { return String(order.id) === String(toolButton.dataset.orderId); });
        if (selectedOrder) runQuickTool(toolButton.dataset.orderTool, selectedOrder);
        return;
      }
      var button = event.target.closest("[data-action]");
      if (button) handleOrderAction(button);
    }
    App.$("#orders-table-body").addEventListener("click", handleListAction);
    App.$("#orders-grid").addEventListener("click", handleListAction);
    App.$("#order-quick-tools").addEventListener("click", function (event) {
      var button = event.target.closest("[data-quick-tool]");
      if (!button || button.disabled) return;
      runQuickTool(button.dataset.quickTool, null);
    });
    App.$("#export-orders-btn").addEventListener("click", async function () {
      var filters = {};
      new FormData(filterForm).forEach(function (value, key) { filters[key] = String(value).trim(); });
      filters.format = "xlsx";
      if (activeStatus) filters.status = activeStatus;
      if (selectedOrderIds.size) filters.ids = Array.from(selectedOrderIds).join(",");
      var result = await App.download("/order/export?" + query(filters));
      if (!result.ok) { showError(alertEl, result); return; }
      var url = URL.createObjectURL(result.blob);
      var link = document.createElement("a");
      link.href = url;
      link.download = result.filename || "orders.xlsx";
      link.click();
      URL.revokeObjectURL(url);
    });
    document.querySelectorAll("[data-close-order-dialog]").forEach(function (button) {
      button.addEventListener("click", function () { modal(button.dataset.closeOrderDialog, false); });
    });
    document.querySelectorAll(".order-dialog").forEach(function (dialog) {
      dialog.addEventListener("click", function (event) { if (event.target === dialog) dialog.close(); });
    });
    App.$("#order-product-catalog-dialog").addEventListener("close", function () {
      window.setTimeout(focusOrderProductSearch, 0);
    });
  }

  async function init() {
    if (!(await App.requireAuth())) return;
    var account = await App.request("/auth/me", { auth: true });
    if (!account.ok) {
      App.clearToken();
      window.location.href = "/login?next=%2Forders";
      return;
    }
    root.hidden = false;
    if (!account.data.store) {
      App.$("#orders-store-notice").hidden = false;
      App.$("#create-order-btn").disabled = true;
      return;
    }
    bindEvents();
    applyViewMode();
    await loadOrders();
  }

  init();
})();
