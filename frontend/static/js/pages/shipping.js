(function () {
  "use strict";

  var root = document.querySelector("[data-protected-page]");
  var alertEl = App.$("#shipping-alert");
  var providerData = [];
  var shipments = [];

  function node(tag, className, value) {
    var item = document.createElement(tag);
    if (className) item.className = className;
    if (value !== undefined && value !== null) item.textContent = String(value);
    return item;
  }

  function error(target, response) {
    App.showAlert(target, "error", (response.data && response.data.error) || "The request could not be completed.");
  }

  function date(value) {
    if (!value) return "—";
    var parsed = new Date(value);
    return Number.isNaN(parsed.getTime()) ? "—" : parsed.toLocaleString();
  }

  function providerCard(provider) {
    var card = node("article", "shipping-provider-card");
    var head = node("div", "shipment-card-head");
    head.appendChild(node("h3", "", provider.name));
    var status = provider.status === "configured" ? "Connected"
      : provider.status === "partially_configured" ? "Partial setup" : "Not connected";
    head.appendChild(node("span", "order-status-badge order-status-draft", status));
    card.appendChild(head);
    card.appendChild(node("p", "hint", provider.message));
    var official = node("a", "text-button", "Official website");
    official.href = provider.website;
    official.target = "_blank";
    official.rel = "noopener noreferrer";
    card.appendChild(official);
    return card;
  }

  function createProviderCards(rows) {
    var container = App.$("#shipping-providers");
    container.replaceChildren();
    providerData = rows || [];
    providerData.forEach(function (provider) { container.appendChild(providerCard(provider)); });
  }

  function appendTrackingEvent(event, parent) {
    var row = node("p", "history-row", date(event.occurred_at) + " · " + event.status.replace(/_/g, " ") + " · " + (event.description || "") + (event.location ? " · " + event.location : "") + " · " + event.source);
    parent.appendChild(row);
  }

  function renderShipment(shipment) {
    var card = node("article", "shipment-card");
    var head = node("div", "shipment-card-head");
    var details = node("div");
    details.appendChild(node("strong", "", shipment.order_number + " · " + (shipment.customer.name || "Customer")));
    details.appendChild(node("p", "hint", (shipment.courier_name || shipment.provider) + " · " + (shipment.tracking_number || "No AWB recorded")));
    head.appendChild(details);
    head.appendChild(node("span", "order-status-badge " + (shipment.booking_status === "manual_confirmed" || shipment.booking_status === "booked" ? "" : "order-status-draft"),
      shipment.booking_status.replace(/_/g, " ")));
    card.appendChild(head);
    card.appendChild(node("p", "hint", "Shipment status: " + (shipment.tracking_status || "pending") + " · Delivery to " + [shipment.recipient.city, shipment.recipient.state, shipment.recipient.pincode].filter(Boolean).join(", ")));

    if (shipment.tracking_url) {
      var link = node("a", "text-button", "Open tracking link");
      link.href = shipment.tracking_url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      card.appendChild(link);
    }
    if (shipment.label_url) {
      var label = node("a", "text-button", "Open label");
      label.href = shipment.label_url;
      label.target = "_blank";
      label.rel = "noopener noreferrer";
      card.appendChild(label);
    }
    (shipment.tracking_events || []).forEach(function (event) { appendTrackingEvent(event, card); });

    if (shipment.booking_status === "not_booked") {
      var bookingActions = node("div", "shipment-card-actions");
      var attempt = node("button", "btn btn-small", shipment.provider === "indiapost"
        ? "Submit manifest (no pickup)" : "Book with " + shipment.courier_name);
      attempt.type = "button";
      attempt.dataset.action = "book";
      attempt.dataset.shipmentId = shipment.id;
      attempt.addEventListener("click", async function () {
        var confirmation = shipment.provider === "indiapost"
          ? "Submit this shipment manifest to India Post? Submission is not a confirmed booking."
          : "Send a booking request to " + shipment.courier_name + "?";
        if (!window.confirm(confirmation)) return;
        var result = await App.request("/shipping/" + shipment.id + "/book", { method: "POST", auth: true, body: {} });
        if (!result.ok) error(alertEl, result);
        else App.showAlert(alertEl, "ok", result.data.message || "Booking request submitted.");
        await loadShipments();
      });
      bookingActions.appendChild(attempt);
      if (shipment.provider === "indiapost" && shipment.shipment_reference) {
        var pickupRequest = node("button", "btn btn-small btn-ghost", "Request pickup and booking");
        pickupRequest.type = "button";
        pickupRequest.addEventListener("click", async function () {
          if (!window.confirm("Request India Post to pick up and book this article?")) return;
          var pickupResult = await App.request("/shipping/" + shipment.id + "/pickup", {
            method: "POST", auth: true, body: {}
          });
          if (!pickupResult.ok) error(alertEl, pickupResult);
          else App.showAlert(alertEl, "ok", pickupResult.data.message);
          await loadShipments();
        });
        bookingActions.appendChild(pickupRequest);
      }
      card.appendChild(bookingActions);
      var manual = document.createElement("form");
      manual.className = "shipment-manual-form";
      manual.innerHTML = '<label class="field"><span>Externally booked AWB *</span><input name="tracking_number" maxlength="150" required></label><label class="field"><span>Tracking URL (if supplied)</span><input name="tracking_url" type="url" placeholder="https://"></label><label class="field"><span>Label URL (if available)</span><input name="label_url" type="url" placeholder="https://"></label><button class="btn btn-small btn-ghost" type="submit">Record external booking</button>';
      manual.addEventListener("submit", async function (event) {
        event.preventDefault();
        if (!window.confirm("Confirm that this shipment was actually booked outside this application?")) return;
        var form = event.currentTarget;
        var body = {};
        new FormData(form).forEach(function (value, key) { body[key] = String(value).trim(); });
        var result = await App.request("/shipping/" + shipment.id + "/manual-confirmation", { method: "POST", auth: true, body: body });
        if (!result.ok) error(alertEl, result);
        else App.showAlert(alertEl, "ok", "External booking recorded. No courier API call was made.");
        await loadShipments();
      });
      card.appendChild(manual);
    }

    if (shipment.booking_status === "manual_confirmed" || shipment.booking_status === "booked") {
      var trackingForm = document.createElement("form");
      trackingForm.className = "shipment-track-form";
      trackingForm.innerHTML = '<label class="field"><span>Verified status</span><select name="status"><option value="pickup_requested">Pickup requested</option><option value="picked_up">Picked up</option><option value="in_transit">In transit</option><option value="out_for_delivery">Out for delivery</option><option value="delivered">Delivered</option><option value="delivery_issue">Delivery issue</option><option value="returned_to_seller">Returned to seller</option></select></label><label class="field"><span>Location (optional)</span><input name="location" maxlength="255"></label><label class="field"><span>Details (optional)</span><input name="description" maxlength="1000"></label><button class="btn btn-small btn-ghost" type="submit">Save verified update</button>';
      trackingForm.addEventListener("submit", async function (event) {
        event.preventDefault();
        var form = event.currentTarget;
        var body = {};
        new FormData(form).forEach(function (value, key) { body[key] = String(value).trim(); });
        var result = await App.request("/shipping/" + shipment.id + "/tracking", { method: "POST", auth: true, body: body });
        if (!result.ok) error(alertEl, result);
        else App.showAlert(alertEl, "ok", "Seller-entered tracking update saved.");
        await loadShipments();
      });
      card.appendChild(trackingForm);
    }
    if (shipment.provider === "indiapost" && shipment.tracking_number &&
        ["booking_requested", "pickup_requested", "booked"].includes(shipment.booking_status)) {
      var eventDateLabel = node("label", "field");
      eventDateLabel.appendChild(node("span", "", "India Post event date"));
      var eventDateInput = document.createElement("input");
      eventDateInput.type = "date";
      eventDateInput.value = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
      eventDateLabel.appendChild(eventDateInput);
      card.appendChild(eventDateLabel);
      var refresh = node("button", "btn btn-small btn-ghost", "Fetch India Post latest event");
      refresh.type = "button";
      refresh.addEventListener("click", async function () {
        var result = await App.request("/shipping/" + shipment.id + "/refresh-tracking", {
          method: "POST", auth: true, body: { event_date: eventDateInput.value }
        });
        if (!result.ok) error(alertEl, result);
        else App.showAlert(alertEl, "ok", result.data.message);
        await loadShipments();
      });
      card.appendChild(refresh);
    }
    return card;
  }

  async function loadReadyToShip() {
    var result = await App.request("/order/?status=packed&per_page=100", { auth: true });
    if (!result.ok) { error(alertEl, result); return; }
    var orders = result.data.orders || [];
    var list = App.$("#ready-to-ship-list"); list.replaceChildren();
    orders.forEach(function (order) {
      var card = node("article", "shipment-card");
      var head = node("div", "shipment-card-head");
      var info = node("div"); info.appendChild(node("strong", "", order.order_number + " ? " + ((order.customer || {}).name || "Customer")));
      info.appendChild(node("p", "hint", [order.shipping && order.shipping.address, order.shipping && order.shipping.city, order.shipping && order.shipping.pincode].filter(Boolean).join(", ")));
      head.appendChild(info); head.appendChild(node("span", "order-status-badge", "Packed")); card.appendChild(head);
      var action = node("button", "btn btn-small", "Confirm shipment handoff"); action.type = "button";
      action.addEventListener("click", async function () {
        if (!window.confirm("Confirm that " + order.order_number + " has been handed to the courier? This moves the order to Shipped and queues the customer update.")) return;
        var updated = await App.request("/order/" + order.id + "/status", { method: "POST", auth: true, body: { status: "shipped" } });
        if (!updated.ok) { error(alertEl, updated); return; }
        App.showAlert(alertEl, "ok", order.order_number + " marked shipped. Customer update queued in Customer Notify.");
        await loadReadyToShip();
      });
      card.appendChild(action); list.appendChild(card);
    });
    App.$("#ready-to-ship-count").textContent = orders.length + " packed orders awaiting shipment";
    App.$("#ready-to-ship-empty").hidden = orders.length > 0;
    var requested = new URLSearchParams(window.location.search).get("order_id");
    if (requested) { var requestedCard = Array.from(list.children).find(function (card) { return card.textContent.includes(orders.find(function (o) { return String(o.id) === requested; })?.order_number || "\u0000"); }); if (requestedCard) requestedCard.scrollIntoView({ behavior: "smooth", block: "center" }); }
  }

  async function loadShipments() {
    var result = await App.request("/shipping/", { auth: true });
    if (!result.ok) {
      error(alertEl, result);
      return;
    }
    shipments = result.data.shipments || [];
    await loadReadyToShip();
    createProviderCards(result.data.providers);
    var list = App.$("#shipment-list");
    list.replaceChildren();
    shipments.forEach(function (shipment) { list.appendChild(renderShipment(shipment)); });
    App.$("#shipment-empty").hidden = shipments.length > 0;
    App.$("#shipment-count").textContent = shipments.length + " shipment records";
  }

  function bindEvents() {
    App.$("#indiapost-pincode-form").addEventListener("submit", async function (event) {
      event.preventDefault();
      var form = event.currentTarget;
      var resultBox = App.$("#indiapost-pincode-result");
      resultBox.hidden = false;
      resultBox.textContent = "Checking with India Post…";
      var result = await App.request("/shipping/indiapost/pincode", {
        method: "POST", auth: true, body: { pincode: form.elements.pincode.value.trim() }
      });
      resultBox.textContent = JSON.stringify(result.data, null, 2);
      if (!result.ok) error(alertEl, result);
      else App.hideAlert(alertEl);
    });
    App.$("#indiapost-tariff-form").addEventListener("submit", async function (event) {
      event.preventDefault();
      var form = event.currentTarget;
      var body = {};
      new FormData(form).forEach(function (value, key) { body[key] = String(value).trim(); });
      var resultBox = App.$("#indiapost-tariff-result");
      resultBox.hidden = false;
      resultBox.textContent = "Requesting tariff from India Post…";
      var result = await App.request("/shipping/indiapost/tariff", {
        method: "POST", auth: true, body: body
      });
      resultBox.textContent = JSON.stringify(result.data, null, 2);
      if (!result.ok) error(alertEl, result);
      else App.hideAlert(alertEl);
    });
    App.$("#shipment-draft-form").addEventListener("submit", async function (event) {
      event.preventDefault();
      var form = event.currentTarget;
      var fields = {};
      new FormData(form).forEach(function (value, key) { fields[key] = String(value).trim(); });
      var parcel = { weight: fields.weight, weight_unit: "kg", dimension_unit: "cm" };
      ["length", "width", "height"].forEach(function (key) { if (fields[key]) parcel[key] = fields[key]; });
      var result = await App.request("/shipping/orders/" + fields.order_id + "/shipments", {
        method: "POST", auth: true,
        body: {
          provider: fields.provider,
          shipment_reference: fields.shipment_reference,
          parcels: [parcel]
        }
      });
      if (!result.ok) {
        error(alertEl, result);
        return;
      }
      form.reset();
      App.showAlert(alertEl, "ok", result.data.message);
      await loadShipments();
    });
  }

  async function init() {
    if (!(await App.requireAuth())) return;
    var account = await App.request("/auth/me", { auth: true });
    if (!account.ok) {
      App.clearToken();
      window.location.href = "/login?next=%2Fshipping";
      return;
    }
    root.hidden = false;
    if (!account.data.store) {
      App.$(".shipping-provider-panel").hidden = true;
      App.$("#shipment-draft-form").hidden = true;
      App.$("#ready-to-ship-list").closest(".shipping-provider-panel").hidden = true;
      App.$("#shipment-count").textContent = "No store is connected to this account.";
      App.$("#shipping-store-notice").hidden = false;
      return;
    }
    bindEvents();
    await loadShipments();
  }

  init();
})();
