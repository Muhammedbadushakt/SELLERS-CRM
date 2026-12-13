(function () {
  "use strict";

  var page = document.querySelector("[data-protected-page]");
  var alertEl = App.$("#customers-alert");
  var filterForm = App.$("#customer-filters");
  var filterModalForm = App.$("#customer-filter-form");
  var editForm = App.$("#customer-edit-form");
  var rows = [];
  var currentPage = 1;
  var totalPages = 1;
  var totalCustomers = 0;
  var editingCustomerId = null;
  var profileCustomerId = null;
  var profileContext = { source: "general" };
  var profileShowAll = false;
  var profileCustomerCache = null;
  var insightPeriod = null;
  var activeInsightFilter = "__all__";
  var debounceTimer = null;
  var postalDirectory = PincodeDirectory.createClient();
  var numberFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
  var currencyFormat = new Intl.NumberFormat(undefined, {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2
  });

  function node(tag, className, value) {
    var item = document.createElement(tag);
    if (className) item.className = className;
    if (value !== undefined && value !== null) item.textContent = String(value);
    return item;
  }

  function display(value) {
    return value === null || value === undefined || value === "" ? "—" : String(value);
  }

  function amount(value) {
    var parsed = Number(value);
    return currencyFormat.format(Number.isFinite(parsed) ? parsed : 0);
  }

  function formatDate(value) {
    if (!value) return "—";
    var parsed = new Date(value);
    return Number.isNaN(parsed.getTime()) ? "—" : parsed.toLocaleDateString();
  }

  function safeUrl(value) {
    if (!value) return "";
    try {
      var url = new URL(value, window.location.href);
      return url.protocol === "https:" || url.protocol === "http:" ? url.href : "";
    } catch (error) {
      return "";
    }
  }

  function showError(message) {
    App.showAlert(alertEl, "error", message || "The request could not be completed.");
  }

  function requestError(result) {
    return (result.data && result.data.error) || "The request could not be completed.";
  }

  function bindPincodeLookup(form) {
    var pincode = form.elements.pincode;
    var city = form.elements.city;
    var state = form.elements.state;
    var district = form.elements.district;
    var status = form.querySelector("[data-pincode-status]");
    var timer = null;
    var requestId = 0;
    var controller = null;
    var autoFilled = { city: "", state: "", district: "" };

    function setStatus(stateName, message) {
      if (!status) return;
      status.className = "hint order-postal-status" + (stateName ? " is-" + stateName : "");
      status.textContent = message || "";
    }

    function normalizePincodeInput() {
      return String(pincode.value || "").trim();
    }

    function canAutofill(field, key, valueBeforeLookup) {
      if (!field) return false;
      var current = field.value.trim();
      return !current || current === autoFilled[key] || current === valueBeforeLookup;
    }

    pincode.addEventListener("input", function () {
      window.clearTimeout(timer);
      if (controller) controller.abort();
      controller = null;
      var value = normalizePincodeInput();
      var currentRequestId = ++requestId;
      if (!/^\d{6}$/.test(value)) {
        var partialPin = value.length < 6 && /^\d+$/.test(value);
        setStatus(partialPin ? "" : value ? "error" : "", value ? (partialPin ? "Enter all 6 digits." : "PIN codes must contain exactly 6 digits.") : "");
        return;
      }
      setStatus("loading", "Looking up PIN code…");
      controller = new AbortController();
      var signal = controller.signal;
      timer = window.setTimeout(async function () {
        try {
          var result = await postalDirectory.pincode(value, { signal: signal });
          if (currentRequestId !== requestId || normalizePincodeInput() !== value) return;
          var office = PincodeDirectory.cityOffice(result.offices);
          var location = { city: office ? office.officeName : "", state: result.state, district: result.district };
          var filled = [];
          [["city", city], ["state", state], ["district", district]].forEach(function (entry) {
            var key = entry[0];
            var field = entry[1];
            if (canAutofill(field, key, "") && location[key]) {
              field.value = location[key];
              autoFilled[key] = field.value;
              filled.push(key);
            }
          });
          if (!result.offices.length) {
            setStatus("empty", "No post offices were found for this PIN. Enter the location details manually.");
          } else if (filled.length) {
            setStatus("success", "Address location filled from the PIN directory. You can edit it if needed.");
          } else if (office) {
            setStatus("success", "PIN found. Existing city/state/district values were kept.");
          } else {
            setStatus("success", "PIN found, but no non-BO office name was available for City.");
          }
        } catch (error) {
          if (currentRequestId !== requestId || (error && error.name === "AbortError")) return;
          setStatus("error", error.message || "The PIN lookup failed. Check your connection and try again.");
        }
      }, 250);
    });

    form._resetPincodeAutofill = function () {
      window.clearTimeout(timer);
      if (controller) controller.abort();
      controller = null;
      requestId += 1;
      autoFilled = { city: "", state: "", district: "" };
      setStatus("", "");
    };
  }

  function queryString(values) {
    var params = new URLSearchParams();
    Object.keys(values).forEach(function (key) {
      if (values[key] !== "" && values[key] !== null && values[key] !== undefined) {
        params.set(key, values[key]);
      }
    });
    return params.toString();
  }

  function filterValues() {
    var values = {};
    new FormData(filterForm).forEach(function (value, key) {
      values[key] = typeof value === "string" ? value.trim() : value;
    });
    var searchInput = App.$("#customer-search-input");
    if (searchInput) values.search = searchInput.value.trim();
    return values;
  }

  function listQuery() {
    var values = filterValues();
    values.page = currentPage;
    values.per_page = 25;
    values.period = App.$("#insights-period-select").value;
    return queryString(values);
  }

  function filtersActive() {
    var values = filterValues();
    return Boolean(
      values.type ||
      values.city ||
      values.start_date ||
      values.end_date ||
      (values.sort && values.sort !== "recently_added")
    );
  }

  function syncFilterUi() {
    var active = filtersActive();
    App.$("#customer-clear-filter-btn").hidden = !active;
    App.$("#customer-filter-btn").classList.toggle("filters-active", active);
  }

  function updateSearchVisibility() {
    var searchBtn = App.$("#customer-search-btn");
    var searchShell = App.$("#customer-search-shell");
    var showSearch = activeInsightFilter === "__all__" || totalCustomers > 1;
    searchBtn.hidden = !showSearch;
    if (!showSearch) {
      searchShell.hidden = true;
      searchBtn.setAttribute("aria-expanded", "false");
    }
  }

  function setListTitle() {
    var titles = {
      __all__: "Total customers",
      __period_new__: "New customers",
      repeat: "Repeat customers",
      pending: "Pending payment customers"
    };
    App.$("#customer-list-title").textContent = titles[activeInsightFilter] || "Customer directory";
  }

  function openDialog(id) {
    var dialog = document.getElementById(id);
    if (dialog && typeof dialog.showModal === "function") dialog.showModal();
  }

  function closeDialog(id) {
    var dialog = document.getElementById(id);
    if (dialog && dialog.open) dialog.close();
  }

  function applyInsightFilter(filter) {
    activeInsightFilter = filter === null || filter === undefined ? "__all__" : filter;
    if (activeInsightFilter === "__all__") {
      filterForm.elements.type.value = "";
      filterForm.elements.start_date.value = "";
      filterForm.elements.end_date.value = "";
    } else if (activeInsightFilter === "__period_new__") {
      filterForm.elements.type.value = "";
      filterForm.elements.start_date.value = insightPeriod ? insightPeriod.start : "";
      filterForm.elements.end_date.value = insightPeriod ? insightPeriod.end : "";
    } else {
      filterForm.elements.type.value = activeInsightFilter;
      filterForm.elements.start_date.value = "";
      filterForm.elements.end_date.value = "";
    }
    setListTitle();
    syncInsightActiveState();
    syncFilterUi();
    currentPage = 1;
    loadCustomers();
    App.$("#customer-list-title").scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function syncInsightActiveState() {
    document.querySelectorAll("#customer-insights .customer-insight-option").forEach(function (card) {
      var active = card.dataset.filter === activeInsightFilter;
      card.classList.toggle("is-active", active);
      card.setAttribute("aria-selected", active ? "true" : "false");
    });
  }

  function insightIcon(paths) {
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

  function createInsightOption(title, filter, iconPaths) {
    var card = node("button", "customer-insight-option");
    card.type = "button";
    card.dataset.filter = filter === null ? "__all__" : filter;
    card.setAttribute("role", "tab");
    card.setAttribute("aria-selected", card.dataset.filter === activeInsightFilter ? "true" : "false");
    card.setAttribute("aria-label", title);
    var iconWrap = node("span", "customer-insight-option-icon");
    iconWrap.appendChild(insightIcon(iconPaths));
    card.appendChild(iconWrap);
    card.appendChild(node("span", "customer-insight-option-label", title));
    if (card.dataset.filter === activeInsightFilter) card.classList.add("is-active");
    card.addEventListener("click", function () {
      applyInsightFilter(card.dataset.filter);
    });
    return card;
  }

  function renderInsights(insights) {
    insightPeriod = insights.period || null;
    var container = App.$("#customer-insights");
    container.replaceChildren();
    [
      createInsightOption("Total customers", null, [
        "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2",
        "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z",
        "M22 21v-2a4 4 0 0 0-3-3.87",
        "M16 3.13a4 4 0 0 1 0 7.75"
      ]),
      createInsightOption("New customers", "__period_new__", [
        "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2",
        "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z",
        "M19 8v6",
        "M22 11h-6"
      ]),
      createInsightOption("Repeat customers", "repeat", [
        "M17 1l4 4-4 4",
        "M3 11V9a4 4 0 0 1 4-4h14",
        "M7 23l-4-4 4-4",
        "M21 13v2a4 4 0 0 1-4 4H3"
      ]),
      createInsightOption("Pending payment", "pending", [
        "M12 1v22",
        "M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"
      ])
    ].forEach(function (card) { container.appendChild(card); });

    var period = insights.period || {};
    App.$("#insights-period").textContent = period.start && period.end
      ? "Browse by segment · " + formatDate(period.start) + " – " + formatDate(period.end)
      : "Browse by segment";
  }

    function locationLine(customer) {
    return [customer.city, customer.state, customer.pincode].filter(Boolean).join(", ");
  }

  function detailFieldsForSelection(customer) {
    var location = locationLine(customer);
    if (activeInsightFilter === "__period_new__") {
      return [
        { label: "Phone", value: display(customer.phone) },
        { label: "Email", value: display(customer.email) },
        { label: "Location", value: location || "—" },
        { label: "Added", value: formatDate(customer.created_at) }
      ];
    }
    if (activeInsightFilter === "repeat") {
      return [
        { label: "Phone", value: display(customer.phone) },
        { label: "Orders", value: numberFormat.format(customer.completed_orders || customer.order_count || 0) },
        { label: "Purchase value", value: amount(customer.purchase_value) },
        { label: "Last purchase", value: formatDate(customer.last_purchase_at) }
      ];
    }
    if (activeInsightFilter === "pending") {
      return [
        { label: "Phone", value: display(customer.phone) },
        { label: "Pending estimate", value: amount(customer.pending_amount) },
        { label: "Pending orders", value: numberFormat.format(customer.pending_order_count || 0) },
        { label: "Last order", value: formatDate(customer.last_order_at || customer.last_purchase_at) }
      ];
    }
    return [
      { label: "Phone", value: display(customer.phone) },
      { label: "Location", value: location || "—" },
      { label: "Orders", value: numberFormat.format(customer.order_count || 0) },
      { label: "Purchase value", value: amount(customer.purchase_value) },
      { label: "Last purchase", value: formatDate(customer.last_purchase_at) },
      { label: "Segment", value: display(customer.customer_type) }
    ];
  }

  function renderRows(customers) {
    var list = App.$("#customer-name-list");
    list.replaceChildren();
    customers.forEach(function (customer) {
      var card = node("button", "customer-detail-card");
      card.type = "button";
      card.dataset.customerId = customer.id;

      var heading = node("div", "customer-detail-card-heading");
      heading.appendChild(node("strong", "customer-detail-card-name", customer.name));
      heading.appendChild(node("span", "customer-detail-card-id", display(customer.customer_id)));
      card.appendChild(heading);

      var details = node("div", "customer-detail-card-grid");
      detailFieldsForSelection(customer).forEach(function (field) {
        var item = node("div", "customer-detail-field");
        item.appendChild(node("span", "customer-detail-label", field.label));
        item.appendChild(node("span", "customer-detail-value", field.value));
        details.appendChild(item);
      });
      card.appendChild(details);
      card.addEventListener("click", function () {
        openProfile(customer.id, { source: "directory", filter: activeInsightFilter });
      });
      list.appendChild(card);
    });
    App.$("#customer-empty").hidden = customers.length > 0;
  }

  async function loadCustomers() {
    var result = await App.request("/customer/?" + listQuery(), { auth: true });
    if (!result.ok) {
      showError(requestError(result));
      return;
    }
    App.hideAlert(alertEl);
    rows = result.data.customers || [];
    var pagination = result.data.pagination || {};
    currentPage = pagination.page || 1;
    totalPages = pagination.pages || 1;
    totalCustomers = pagination.total || 0;
    renderRows(rows);
    App.$("#customer-count").textContent = numberFormat.format(totalCustomers) + " customers";
    App.$("#customer-pagination").textContent = "Page " + currentPage + " of " + totalPages;
    App.$("#customer-prev").disabled = currentPage <= 1;
    App.$("#customer-next").disabled = currentPage >= totalPages;
    updateSearchVisibility();
    syncFilterUi();
    if (result.data.insights) renderInsights(result.data.insights);
  }

  async function loadInsights() {
    var params = new URLSearchParams({ period: App.$("#insights-period-select").value });
    var result = await App.request("/customer/insights?" + params.toString(), { auth: true });
    if (!result.ok) {
      showError(requestError(result));
      return;
    }
    renderInsights(result.data.insights || {});
  }

  function setEditForm(customer) {
    editForm.reset();
    if (typeof editForm._resetPincodeAutofill === "function") editForm._resetPincodeAutofill();
    App.hideAlert(App.$("#customer-form-alert"));
    editingCustomerId = customer ? customer.id : null;
    App.$("#customer-edit-title").textContent = customer ? "Edit customer" : "Add customer";
    editForm.elements.name.value = customer ? customer.name || "" : "";
    editForm.elements.phone.value = customer ? customer.phone || "" : "";
    editForm.elements.alternative_phone.value = customer ? customer.alternative_phone || "" : "";
    editForm.elements.email.value = customer ? customer.email || "" : "";
    editForm.elements.address.value = customer ? customer.address || "" : "";
    editForm.elements.pincode.value = customer ? customer.pincode || "" : "";
    editForm.elements.city.value = customer ? customer.city || "" : "";
    editForm.elements.district.value = "";
    editForm.elements.state.value = customer ? customer.state || "" : "";
    editForm.elements.landmark.value = "";
    editForm.elements.notes.value = customer ? customer.notes || "" : "";
    editForm.elements.order_updates_opt_out.checked = customer ? Boolean(customer.order_updates_opt_out) : false;
    openDialog("customer-edit-dialog");
  }

  async function saveCustomer(event) {
    event.preventDefault();
    var data = {};
    new FormData(editForm).forEach(function (value, key) {
      data[key] = String(value).trim();
    });
    data.address = [data.address, data.landmark, data.district].filter(Boolean).join(", ");
    delete data.landmark;
    delete data.district;
    data.order_updates_opt_out = editForm.elements.order_updates_opt_out.checked;
    var customerBeingEdited = editingCustomerId;
    var result = await App.request(
      customerBeingEdited ? "/customer/" + customerBeingEdited : "/customer/",
      { method: customerBeingEdited ? "PATCH" : "POST", body: data, auth: true }
    );
    if (!result.ok) {
      App.showAlert(App.$("#customer-form-alert"), "error", requestError(result));
      return;
    }
    closeDialog("customer-edit-dialog");
    App.showAlert(alertEl, "ok", customerBeingEdited ? "Customer updated." : "Customer added.");
    currentPage = 1;
    await loadCustomers();
    if (customerBeingEdited && profileCustomerId === customerBeingEdited && App.$("#customer-profile-dialog").open) {
      await openProfile(customerBeingEdited);
    }
  }

  function appendMetric(container, label, value) {
    var item = node("div", "customer-profile-metric");
    item.appendChild(node("span", "hint", label));
    item.appendChild(node("strong", "", value));
    container.appendChild(item);
  }

  function renderAddress(address, container) {
    var card = node("article", "customer-address-card");
    var heading = node("div", "customer-address-heading");
    heading.appendChild(node("strong", "", address.label || "Address"));
    if (address.is_default) heading.appendChild(node("span", "customer-segment segment-repeat", "Default"));
    card.appendChild(heading);
    card.appendChild(node("p", "", address.recipient_name + " · " + address.phone));
    card.appendChild(node("p", "hint", [
      address.address_line, address.locality, address.city, address.district,
      address.state, address.pincode, address.country
    ].filter(Boolean).join(", ")));
    var actions = node("div", "customer-address-actions");
    var edit = node("button", "text-button", "Edit");
    edit.type = "button";
    edit.dataset.action = "edit-address";
    edit.dataset.addressId = address.id;
    actions.appendChild(edit);
    var remove = node("button", "text-button text-danger", "Delete");
    remove.type = "button";
    remove.dataset.action = "delete-address";
    remove.dataset.addressId = address.id;
    actions.appendChild(remove);
    card.appendChild(actions);
    container.appendChild(card);
  }

  function renderNote(note, container) {
    var card = node("article", "customer-note-card");
    var copy = node("div");
    copy.appendChild(node("p", "", note.note));
    copy.appendChild(node("span", "hint", "Updated " + formatDate(note.updated_at || note.created_at)));
    card.appendChild(copy);
    var actions = node("div", "customer-note-actions");
    var edit = node("button", "text-button", "Edit");
    edit.type = "button";
    edit.dataset.action = "edit-note";
    edit.dataset.noteId = note.id;
    edit.dataset.noteText = note.note;
    var remove = node("button", "text-button text-danger", "Delete");
    remove.type = "button";
    remove.dataset.action = "delete-note";
    remove.dataset.noteId = note.id;
    actions.appendChild(edit);
    actions.appendChild(remove);
    card.appendChild(actions);
    container.appendChild(card);
  }

  function renderOrders(orders, container) {
    if (!orders.length) {
      container.appendChild(node("div", "empty-state", "No orders are linked to this customer yet."));
      return;
    }
    var wrapper = node("div", "table-wrap");
    var table = node("table", "customer-table customer-orders-table");
    var thead = document.createElement("thead");
    var header = document.createElement("tr");
    ["Order", "Date", "Items", "Total", "Payment", "Status", "Delivery"].forEach(function (label) {
      header.appendChild(node("th", "", label));
    });
    thead.appendChild(header);
    table.appendChild(thead);
    var body = document.createElement("tbody");
    orders.forEach(function (order) {
      var tr = document.createElement("tr");
      tr.appendChild(node("td", "", order.order_number || ("#" + order.id)));
      tr.appendChild(node("td", "", formatDate(order.date)));
      tr.appendChild(node("td", "", order.items.map(function (item) {
        return item.product_name + " × " + item.quantity;
      }).join(", ") || "—"));
      tr.appendChild(node("td", "", amount(order.total_amount)));
      tr.appendChild(node("td", "", display(order.payment_status)));
      tr.appendChild(node("td", "", display(order.status)));
      var shipping = order.shipping || {};
      var delivery = node("td");
      delivery.appendChild(node("span", "", [shipping.address, shipping.city].filter(Boolean).join(", ") || "—"));
      (order.shipments || []).forEach(function (shipment) {
        var tracking = [shipment.courier, shipment.tracking_number, shipment.tracking_status].filter(Boolean).join(" · ");
        if (tracking) delivery.appendChild(node("span", "contact-secondary", tracking));
        var trackingUrl = safeUrl(shipment.tracking_url);
        if (trackingUrl) {
          var link = node("a", "contact-secondary", "Track shipment");
          link.href = trackingUrl;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          delivery.appendChild(link);
        }
      });
      tr.appendChild(delivery);
      body.appendChild(tr);
    });
    table.appendChild(body);
    wrapper.appendChild(table);
    container.appendChild(wrapper);
  }

  function profileContextLabel() {
    if (profileContext.source === "directory") {
      var labels = {
        __all__: "Total customers",
        __period_new__: "New customers",
        repeat: "Repeat customers",
        pending: "Pending payment customers"
      };
      return labels[profileContext.filter] || "Customer directory";
    }
    return "Customer profile";
  }

  function essentialProfileFields(customer) {
    var location = locationLine(customer);
    var fields = [
      { label: "Phone", value: display(customer.phone) },
      { label: "Email", value: display(customer.email) }
    ];
    if (profileContext.filter === "__period_new__") {
      return fields.concat([
        { label: "Location", value: location || "—" },
        { label: "Added", value: formatDate(customer.created_at), highlight: true },
        { label: "Segment", value: display(customer.customer_type) }
      ]);
    }
    if (profileContext.filter === "repeat") {
      return fields.concat([
        { label: "Completed orders", value: numberFormat.format(customer.completed_orders || 0), highlight: true },
        { label: "Purchase value", value: amount(customer.purchase_value) },
        { label: "Last purchase", value: formatDate(customer.last_purchase_at) }
      ]);
    }
    if (profileContext.filter === "pending") {
      return fields.concat([
        { label: "Pending estimate", value: amount(customer.pending_amount), highlight: true },
        { label: "Pending orders", value: numberFormat.format(customer.pending_order_count || 0), highlight: true },
        { label: "Last order", value: formatDate(customer.last_order_at || customer.last_purchase_at) }
      ]);
    }
    return fields.concat([
      { label: "Location", value: location || "—" },
      { label: "Orders", value: numberFormat.format(customer.order_count || 0) },
      { label: "Purchase value", value: amount(customer.purchase_value) },
      { label: "Last purchase", value: formatDate(customer.last_purchase_at) },
      { label: "Segment", value: display(customer.customer_type) }
    ]);
  }

  function profileEssentialsMarkup() {
    return [
      '<div class="customer-profile-essentials">',
      '<div class="customer-profile-context"><span class="customer-profile-context-label">Viewing from</span><strong id="profile-context-label"></strong></div>',
      '<div class="customer-profile-essential-grid" id="profile-essential-grid"></div>',
      '<div class="customer-profile-essential-actions">',
      '<button class="btn btn-ghost btn-small" type="button" data-action="edit-profile">Edit profile</button>',
      '<button class="btn btn-small" type="button" data-action="toggle-profile-details" id="profile-toggle-details">Show all details</button>',
      '</div></div>',
      '<div id="profile-full-details" class="customer-profile-full" hidden></div>'
    ].join("");
  }

  function profileFullMarkup() {
    return [
      '<div class="customer-profile-metrics" id="profile-metrics"></div>',
      '<section class="customer-profile-section"><div class="section-heading"><div><h3>Contact and delivery profile</h3></div></div><p id="profile-contact" class="customer-contact-summary"></p></section>',
      '<section class="customer-profile-section"><div class="section-heading"><div><h3>Order history</h3><p class="hint">Delivery details reflect each order snapshot.</p></div></div><div id="profile-orders"></div></section>',
      '<section class="customer-data-notice"><strong>Payment, returns and communication</strong><p id="profile-data-limits"></p></section>',
      '<section class="customer-profile-section"><div class="section-heading"><div><h3>Delivery addresses</h3><p class="hint">Changing a saved address does not change existing orders.</p></div></div><div id="profile-addresses" class="customer-address-list"></div>',
      '<button class="btn btn-ghost btn-small" type="button" id="open-address-form-btn" data-action="open-address-form">+ Add delivery address</button>',
      '<form id="address-form" class="customer-address-form" hidden><div class="customer-address-form-heading"><h4 id="address-form-title">Add delivery address</h4>',
      '<button class="text-button" type="button" data-action="close-address-form">Hide</button></div>',
      '<div class="customer-address-form-grid">',
      '<label class="field"><span>Label</span><input name="label" maxlength="50" value="Home"></label>',
      '<label class="field"><span>Recipient *</span><input name="recipient_name" maxlength="150" required></label>',
      '<label class="field"><span>Phone *</span><input name="phone" type="tel" required></label>',
      '<label class="field"><span>Address *</span><input name="address_line" maxlength="255" required></label>',
      '<label class="field"><span>Landmark</span><input name="landmark" maxlength="255"></label>',
      '<label class="field"><span>City</span><input name="city" maxlength="100"></label>',
      '<label class="field"><span>District</span><input name="district" maxlength="100"></label>',
      '<label class="field"><span>State</span><input name="state" maxlength="100"></label>',
      '<label class="field"><span>PIN code *</span><input name="pincode" maxlength="6" inputmode="numeric" pattern="[0-9]{6}" autocomplete="postal-code" required><small class="hint" data-pincode-status aria-live="polite"></small></label>',
      '<label class="field"><span>Country</span><input name="country" maxlength="100" value="India"></label>',
      '<label class="customer-default-check"><input name="is_default" type="checkbox"> Set as default address</label></div>',
      '<div class="dialog-actions"><button class="btn btn-ghost" type="button" data-action="close-address-form">Cancel</button><button class="btn btn-small" type="submit">Save address</button></div></form></section>',
      '<section class="customer-profile-section"><div class="section-heading"><div><h3>Private customer notes</h3><p class="hint">Visible only to your store team.</p></div></div><div id="profile-notes" class="customer-note-list"></div>',
      '<form id="note-form" class="customer-note-form"><label class="field"><span>Add a note</span><textarea name="note" rows="2" maxlength="10000" required></textarea></label><button class="btn btn-small" type="submit">Add note</button></form></section>',
      '<div class="customer-profile-footer"><button class="btn btn-ghost text-danger" type="button" data-action="archive-customer">Archive customer</button></div>'
    ].join("");
  }

  function setAddressFormOpen(open) {
    var form = App.$("#address-form");
    var openBtn = App.$("#open-address-form-btn");
    if (!form) return;
    form.hidden = !open;
    if (openBtn) openBtn.hidden = open;
  }

  function fillAddressForm(addressForm, address) {
    addressForm.reset();
    if (typeof addressForm._resetPincodeAutofill === "function") addressForm._resetPincodeAutofill();
    addressForm.dataset.addressId = address ? address.id : "";
    App.$("#address-form-title").textContent = address ? "Edit delivery address" : "Add delivery address";
    ["label", "recipient_name", "phone", "address_line", "landmark", "city", "district", "state", "pincode", "country"].forEach(function (key) {
      var value = address && key === "landmark" ? (address.landmark || address.locality) : address && address[key];
      addressForm.elements[key].value = value || (key === "label" ? "Home" : key === "country" ? "India" : "");
    });
    addressForm.elements.is_default.checked = address ? Boolean(address.is_default) : false;
    setAddressFormOpen(true);
  }

  function fillFullProfileDetails(container, customer) {
    container.innerHTML = profileFullMarkup();
    var metrics = App.$("#profile-metrics", container);
    appendMetric(metrics, "Orders", numberFormat.format(customer.order_count || 0));
    appendMetric(metrics, "Completed", numberFormat.format(customer.completed_orders || 0));
    appendMetric(metrics, "Purchase value", amount(customer.purchase_value));
    appendMetric(metrics, "Pending estimate", amount(customer.pending_amount));

    var contact = App.$("#profile-contact", container);
    contact.textContent = [
      customer.phone,
      customer.alternative_phone ? "Alt: " + customer.alternative_phone : "",
      customer.email,
      customer.address,
      [customer.city, customer.state, customer.pincode].filter(Boolean).join(", ")
    ].filter(Boolean).join(" · ") || "No contact details saved.";
    renderOrders(customer.orders || [], App.$("#profile-orders", container));
    App.$("#profile-data-limits", container).textContent = customer.message || "Payment transactions, returns and customer communication are not recorded by the current system.";

    var addressList = App.$("#profile-addresses", container);
    if (customer.addresses && customer.addresses.length) {
      customer.addresses.forEach(function (address) { renderAddress(address, addressList); });
    } else {
      addressList.appendChild(node("div", "empty-state", "No saved delivery addresses."));
    }
    var noteList = App.$("#profile-notes", container);
    if (customer.customer_notes && customer.customer_notes.length) {
      customer.customer_notes.forEach(function (note) { renderNote(note, noteList); });
    } else {
      noteList.appendChild(node("div", "empty-state", "No private notes yet."));
    }
  }

  function renderProfile(customer) {
    profileCustomerCache = customer;
    App.$("#profile-name").textContent = customer.name;
    App.$("#profile-subtitle").textContent = customer.customer_id + " · Added " + formatDate(customer.created_at);
    var content = App.$("#profile-content");
    content.innerHTML = profileEssentialsMarkup();
    App.$("#profile-context-label", content).textContent = profileContextLabel();

    var grid = App.$("#profile-essential-grid", content);
    essentialProfileFields(customer).forEach(function (field) {
      var item = node("div", "customer-profile-essential-field" + (field.highlight ? " is-highlight" : ""));
      item.appendChild(node("span", "customer-detail-label", field.label));
      item.appendChild(node("strong", "customer-detail-value", field.value));
      grid.appendChild(item);
    });

    var full = App.$("#profile-full-details", content);
    var toggle = App.$("#profile-toggle-details", content);
    if (profileShowAll) {
      full.hidden = false;
      toggle.textContent = "Show essentials only";
      fillFullProfileDetails(full, customer);
      bindProfileForms(full, customer);
    } else {
      full.hidden = true;
      full.replaceChildren();
      toggle.textContent = "Show all details";
    }
    bindProfileShell(content, customer);
  }

  function bindProfileShell(content, customer) {
    content.onclick = function (event) {
      var button = event.target.closest("[data-action='edit-profile'], [data-action='toggle-profile-details']");
      if (!button || !content.contains(button)) return;
      if (button.dataset.action === "edit-profile") {
        setEditForm(customer);
      } else if (button.dataset.action === "toggle-profile-details") {
        profileShowAll = !profileShowAll;
        renderProfile(customer);
      }
    };
  }

  async function openProfile(customerId, context) {
    profileCustomerId = Number(customerId);
    if (context) {
      profileContext = context;
      profileShowAll = false;
    } else if (!profileContext) {
      profileContext = { source: "general" };
    }
    var result = await App.request("/customer/" + profileCustomerId, { auth: true });
    if (!result.ok) {
      showError(requestError(result));
      return;
    }
    App.hideAlert(alertEl);
    renderProfile(result.data.customer);
    if (!App.$("#customer-profile-dialog").open) openDialog("customer-profile-dialog");
  }

  async function mutateProfile(path, method, body, successMessage) {
    var result = await App.request(path, { method: method, body: body, auth: true });
    if (!result.ok) {
      App.showAlert(App.$("#profile-alert"), "error", requestError(result));
      return false;
    }
    App.hideAlert(App.$("#profile-alert"));
    if (successMessage) App.showAlert(App.$("#profile-alert"), "ok", successMessage);
    var refreshed = await App.request("/customer/" + profileCustomerId, { auth: true });
    if (!refreshed.ok) {
      App.showAlert(App.$("#profile-alert"), "error", requestError(refreshed));
      return false;
    }
    renderProfile(refreshed.data.customer);
    return true;
  }

  function bindProfileForms(content, customer) {
    var addressForm = App.$("#address-form", content);
    bindPincodeLookup(addressForm);
    addressForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      var data = {};
      new FormData(addressForm).forEach(function (value, key) { data[key] = String(value).trim(); });
      data.locality = data.landmark || "";
      delete data.landmark;
      data.is_default = addressForm.elements.is_default.checked;
      var addressId = addressForm.dataset.addressId;
      var path = "/customer/" + customer.id + "/addresses" + (addressId ? "/" + addressId : "");
      var ok = await mutateProfile(path, addressId ? "PATCH" : "POST", data, "Address saved.");
      if (ok) {
        setAddressFormOpen(false);
        var savedForm = App.$("#address-form", App.$("#profile-content"));
        if (savedForm) savedForm.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    });
    App.$("#note-form", content).addEventListener("submit", async function (event) {
      event.preventDefault();
      var note = App.$("#note-form", content).elements.note.value.trim();
      if (!note) return;
      var ok = await mutateProfile("/customer/" + customer.id + "/notes", "POST", { note: note }, "Private note added.");
      if (ok) App.$("#note-form", App.$("#profile-content")).elements.note.value = "";
    });
    content.onclick = async function (event) {
      var button = event.target.closest("[data-action]");
      if (!button || !content.contains(button)) return;
      var action = button.dataset.action;
      if (action === "open-address-form") {
        fillAddressForm(addressForm, null);
        addressForm.scrollIntoView({ behavior: "smooth", block: "center" });
        addressForm.elements.recipient_name.focus();
      } else if (action === "close-address-form") {
        fillAddressForm(addressForm, null);
        setAddressFormOpen(false);
      } else if (action === "edit-address") {
        var address = (customer.addresses || []).find(function (entry) {
          return String(entry.id) === button.dataset.addressId;
        });
        if (address) {
          fillAddressForm(addressForm, address);
          addressForm.scrollIntoView({ behavior: "smooth", block: "center" });
          addressForm.elements.recipient_name.focus();
        }
      } else if (action === "delete-address") {
        if (window.confirm("Delete this saved address? Existing order delivery details will remain unchanged.")) {
          await mutateProfile("/customer/" + customer.id + "/addresses/" + button.dataset.addressId, "DELETE", undefined, "Address deleted.");
        }
      } else if (action === "edit-note") {
        var updated = window.prompt("Edit private note", button.dataset.noteText || "");
        if (updated !== null && updated.trim()) {
          await mutateProfile("/customer/" + customer.id + "/notes/" + button.dataset.noteId, "PATCH", { note: updated.trim() }, "Private note updated.");
        }
      } else if (action === "delete-note") {
        if (window.confirm("Delete this private note?")) {
          await mutateProfile("/customer/" + customer.id + "/notes/" + button.dataset.noteId, "DELETE", undefined, "Private note deleted.");
        }
      } else if (action === "archive-customer") {
        if (window.confirm("Archive this customer? Existing order records will be preserved.")) {
          var archived = await App.request("/customer/" + customer.id, { method: "DELETE", auth: true });
          if (!archived.ok) {
            App.showAlert(App.$("#profile-alert"), "error", requestError(archived));
            return;
          }
          closeDialog("customer-profile-dialog");
          App.showAlert(alertEl, "ok", "Customer archived. Existing order records were preserved.");
          await loadCustomers();
        }
      }
    };
  }

  async function downloadExport(format) {
    var filters = filterValues();
    var values = {
      format: format,
      search: filters.search,
      type: filters.type,
      city: filters.city,
      start_date: filters.start_date,
      end_date: filters.end_date
    };
    var result = await App.download("/customer/export?" + queryString(values));
    if (!result.ok) {
      showError(requestError(result));
      return;
    }
    var url = URL.createObjectURL(result.blob);
    var link = document.createElement("a");
    link.href = url;
    link.download = result.filename || ("customers." + (format === "xlsx" ? "xlsx" : "csv"));
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  function fillFilterModal() {
    var values = filterValues();
    filterModalForm.elements.type.value = values.type || "";
    filterModalForm.elements.city.value = values.city || "";
    filterModalForm.elements.sort.value = values.sort || "recently_added";
    filterModalForm.elements.start_date.value = values.start_date || "";
    filterModalForm.elements.end_date.value = values.end_date || "";
  }

  function applyFilterModal() {
    filterForm.elements.type.value = filterModalForm.elements.type.value;
    filterForm.elements.city.value = filterModalForm.elements.city.value.trim();
    filterForm.elements.sort.value = filterModalForm.elements.sort.value || "recently_added";
    filterForm.elements.start_date.value = filterModalForm.elements.start_date.value;
    filterForm.elements.end_date.value = filterModalForm.elements.end_date.value;
    if (filterForm.elements.type.value) {
      activeInsightFilter = filterForm.elements.type.value;
    } else if (filterForm.elements.start_date.value || filterForm.elements.end_date.value) {
      activeInsightFilter = "__period_new__";
    } else {
      activeInsightFilter = "__all__";
    }
    setListTitle();
    syncInsightActiveState();
    syncFilterUi();
    currentPage = 1;
    loadCustomers();
  }

  function resetFilters() {
    filterForm.elements.type.value = "";
    filterForm.elements.city.value = "";
    filterForm.elements.sort.value = "recently_added";
    filterForm.elements.start_date.value = "";
    filterForm.elements.end_date.value = "";
    App.$("#customer-search-input").value = "";
    if (filterModalForm) {
      filterModalForm.reset();
      filterModalForm.elements.sort.value = "recently_added";
    }
    activeInsightFilter = "__all__";
    setListTitle();
    syncInsightActiveState();
    syncFilterUi();
    currentPage = 1;
    loadCustomers();
  }

  function setExportMenuOpen(open) {
    var button = App.$("#export-customers-btn");
    var menu = App.$("#export-customers-menu");
    button.setAttribute("aria-expanded", open ? "true" : "false");
    menu.hidden = !open;
  }

  function bindEvents() {
    App.$("#add-customer-btn").addEventListener("click", function () { setEditForm(null); });
    bindPincodeLookup(editForm);
    editForm.addEventListener("submit", saveCustomer);

    App.$("#export-customers-btn").addEventListener("click", function (event) {
      event.stopPropagation();
      setExportMenuOpen(App.$("#export-customers-menu").hidden);
    });
    App.$("#export-csv-btn").addEventListener("click", function () {
      setExportMenuOpen(false);
      downloadExport("csv");
    });
    App.$("#export-xlsx-btn").addEventListener("click", function () {
      setExportMenuOpen(false);
      downloadExport("xlsx");
    });
    document.addEventListener("click", function (event) {
      if (!event.target.closest(".customer-menu")) setExportMenuOpen(false);
    });

    App.$("#customer-prev").addEventListener("click", function () {
      if (currentPage > 1) { currentPage -= 1; loadCustomers(); }
    });
    App.$("#customer-next").addEventListener("click", function () {
      if (currentPage < totalPages) { currentPage += 1; loadCustomers(); }
    });

    App.$("#customer-search-btn").addEventListener("click", function () {
      var shell = App.$("#customer-search-shell");
      var open = shell.hidden;
      shell.hidden = !open;
      App.$("#customer-search-btn").setAttribute("aria-expanded", open ? "true" : "false");
      if (open) App.$("#customer-search-input").focus();
    });
    App.$("#customer-search-input").addEventListener("input", function () {
      window.clearTimeout(debounceTimer);
      debounceTimer = window.setTimeout(function () { currentPage = 1; loadCustomers(); }, 250);
    });

    App.$("#customer-filter-btn").addEventListener("click", function () {
      fillFilterModal();
      openDialog("customer-filter-dialog");
    });
    App.$("#customer-clear-filter-btn").addEventListener("click", resetFilters);
    App.$("#customer-reset-filters-btn").addEventListener("click", function () {
      filterModalForm.reset();
      filterModalForm.elements.sort.value = "recently_added";
    });
    filterModalForm.addEventListener("submit", function (event) {
      event.preventDefault();
      applyFilterModal();
      closeDialog("customer-filter-dialog");
    });

    App.$("#insights-period-select").addEventListener("change", loadInsights);
    document.querySelectorAll("[data-close-customer-dialog]").forEach(function (button) {
      button.addEventListener("click", function () { closeDialog(button.dataset.closeCustomerDialog); });
    });
    document.querySelectorAll(".customer-dialog").forEach(function (dialog) {
      dialog.addEventListener("click", function (event) {
        if (event.target === dialog) dialog.close();
      });
    });
  }

  async function init() {
    if (!(await App.requireAuth())) return;
    var account = await App.request("/auth/me", { auth: true });
    if (!account.ok) {
      App.clearToken();
      window.location.href = "/login?next=%2Fcustomers";
      return;
    }
    page.hidden = false;
    if (!account.data.store) {
      App.$("#customer-store-notice").hidden = false;
      App.$("#customer-count").textContent = "No store is connected to this account.";
      App.$("#add-customer-btn").disabled = true;
      return;
    }
    bindEvents();
    setListTitle();
    await loadCustomers();
  }

  init();
})();
