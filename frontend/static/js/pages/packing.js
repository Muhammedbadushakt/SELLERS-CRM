(function () {
  "use strict";
  var root = document.querySelector("[data-protected-page]");
  var alertEl = App.$("#shipping-alert");
  var packingOrders = [];
  var selectedPackingOrder = null;
  var packingSearch = "";
  var CODE39 = { "0":"nnnwwnwnn", "1":"wnnwnnnnw", "2":"nnwwnnnnw", "3":"wnwwnnnnn", "4":"nnnwwnnnw", "5":"wnnwwnnnn", "6":"nnwwwnnnn", "7":"nnnwnnwnw", "8":"wnnwnnwnn", "9":"nnwwnnwnn", "A":"wnnnnwnnw", "B":"nnwnnwnnw", "C":"wnwnnwnnn", "D":"nnnnwwnnw", "E":"wnnnwwnnn", "F":"nnwnwwnnn", "G":"nnnnnwwnw", "H":"wnnnnwwnn", "I":"nnwnnwwnn", "J":"nnnnwwwnn", "K":"wnnnnnnww", "L":"nnwnnnnww", "M":"wnwnnnnwn", "N":"nnnnwnnww", "O":"wnnnwnnwn", "P":"nnwnwnnwn", "Q":"nnnnnnwww", "R":"wnnnnnwwn", "S":"nnwnnnwwn", "T":"nnnnwnwwn", "U":"wwnnnnnnw", "V":"nwwnnnnnw", "W":"wwwnnnnnn", "X":"nwnnwnnnw", "Y":"wwnnwnnnn", "Z":"nwwnwnnnn", "-":"nwnnnnwnw", ".":"wwnnnnwnn", " ":"nwwnnnwnn", "$":"nwnwnwnnn", "/":"nwnwnnnwn", "+":"nwnnnwnwn", "%":"nnnwnwnwn", "*":"nwnnwnwnn" };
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

  function barcodeData(value) {
    var encoded = "*" + String(value || "0").toUpperCase().replace(/[^A-Z0-9. $/+%-]/g, "-") + "*";
    var x = 8;
    var bars = "";
    for (var c = 0; c < encoded.length; c += 1) {
      var pattern = CODE39[encoded[c]] || CODE39["-"];
      for (var i = 0; i < pattern.length; i += 1) {
        var width = pattern[i] === "w" ? 3 : 1;
        if (i % 2 === 0) bars += '<rect x="' + x + '" y="0" width="' + width + '" height="40"/>';
        x += width;
      }
      if (c < encoded.length - 1) x += 1;
    }
    return "data:image/svg+xml;charset=utf-8," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + (x + 8) + ' 40"><g fill="#111">' + bars + "</g></svg>");
  }

  function barcodeImage(value, alt) {
    var image = document.createElement("img");
    image.className = "packing-barcode-image";
    image.src = barcodeData(value);
    image.alt = alt || ("Barcode " + value);
    return image;
  }

  function selectPackingOrder(order) {
    selectedPackingOrder = order;
    var label = order.shipping_label || {};
    App.$("#packing-order-title").textContent = order.order_number + " · " + ((order.customer || {}).name || "Customer");
    App.$("#packing-order-subtitle").textContent = "Status: " + order.status.replace(/_/g, " ") + " · Ship to " +
      [order.shipping.address, order.shipping.city, order.shipping.state, order.shipping.pincode, order.shipping.country].filter(Boolean).join(", ");
    var details = App.$("#packing-order-details");
    details.replaceChildren();
    var customer = order.customer || {};
    var rows = [
      ["Order date", date(order.created_at)], ["Order total", (order.currency || "INR") + " " + (order.total_amount || "0")],
      ["Customer", customer.name], ["Phone", customer.phone], ["Email", customer.email],
      ["Shipping address", [order.shipping.address, order.shipping.city, order.shipping.state, order.shipping.pincode, order.shipping.country].filter(Boolean).join(", ")],
      ["Payment", [order.payment_method, order.payment_status].filter(Boolean).join(" · ")],
      ["Courier / tracking", (label.carrier || {}).courier_name || (label.carrier || {}).service_name || (label.carrier || {}).provider
        ? [(label.carrier || {}).courier_name || (label.carrier || {}).service_name || (label.carrier || {}).provider, (label.carrier || {}).tracking_number].filter(Boolean).join(" · ") : "Demo shipment label"],
      ["Parcel", [label.parcel && label.parcel.weight ? label.parcel.weight + " " + (label.parcel.weight_unit || "kg") : "", label.parcel && label.parcel.length ? [label.parcel.length, label.parcel.width, label.parcel.height].filter(Boolean).join(" × ") + " " + (label.parcel.dimension_unit || "cm") : "", label.package_type].filter(Boolean).join(" · ") || "See shipping label"]
    ];
    var info = node("dl", "packing-info-grid");
    rows.forEach(function (row) {
      if (!row[1]) return;
      info.appendChild(node("dt", "", row[0]));
      info.appendChild(node("dd", "", row[1]));
    });
    details.appendChild(info);
    details.appendChild(node("h3", "", "Items"));
    (order.items || []).forEach(function (item) {
      details.appendChild(node("p", "packing-detail-item", (item.product_name || "Product") + (item.variation ? " · " + item.variation : "") + " — Qty " + item.quantity + (item.sku ? " · SKU " + item.sku : "")));
    });
    var barcodes = label.barcodes || {};
    var barcodeWrap = node("div", "packing-detail-barcodes");
    [["Order barcode", barcodes.order && barcodes.order.value || order.order_number], ["Shipment barcode", barcodes.shipment && barcodes.shipment.value || "DEMO-AWB-" + String(order.id).padStart(10, "0")]].forEach(function (entry) {
      var block = node("div", "packing-detail-barcode");
      block.appendChild(node("strong", "", entry[0]));
      block.appendChild(barcodeImage(entry[1], entry[0]));
      block.appendChild(node("small", "", entry[1]));
      barcodeWrap.appendChild(block);
    });
    details.appendChild(barcodeWrap);
    var checklist = order.packing_checklist || [];
    if (checklist.length) {
      details.appendChild(node("h3", "", "Packing checks"));
      checklist.forEach(function (task) { details.appendChild(node("p", "hint", (task.completed ? "✓ " : "○ ") + task.label)); });
    }
    var dialog = App.$("#packing-order-dialog");
    if (!dialog.open) dialog.showModal();
    renderPackingQueue();
  }

  function orderSearchText(order) {
    var label = order.shipping_label || {};
    var codes = label.barcodes || {};
    var values = [order.id, order.order_number, order.status, order.total_amount, order.payment_status, order.notes, order.created_at,
      (order.customer || {}).name, (order.customer || {}).email, (order.customer || {}).phone,
      order.shipping && order.shipping.name, order.shipping && order.shipping.email, order.shipping && order.shipping.phone,
      order.shipping && order.shipping.address, order.shipping && order.shipping.city,
      order.shipping && order.shipping.state, order.shipping && order.shipping.pincode,
      codes.order && codes.order.value, codes.shipment && codes.shipment.value];
    (order.items || []).forEach(function (item) { values.push(item.product_name, item.sku, item.barcode, item.variation); });
    (order.shipments || []).forEach(function (shipment) { values.push(shipment.tracking_number, shipment.courier_name, shipment.provider); });
    return values.filter(Boolean).join(" ").toLowerCase();
  }

  function renderPackingQueue() {
    var container = App.$("#packing-queue");
    container.replaceChildren();
    var needle = packingSearch.trim().toLowerCase();
    var visible = packingOrders.filter(function (order) { return !needle || orderSearchText(order).includes(needle); });
    visible.forEach(function (order) {
      var card = node("article", "packing-queue-card");
      var main = node("button", "packing-queue-select", "");
      main.type = "button";
      main.appendChild(node("strong", "", order.order_number));
      main.appendChild(node("span", "", (order.customer || {}).name || "Customer"));
      main.appendChild(node("span", "hint", (order.items || []).length + " product lines · " + order.status.replace(/_/g, " ")));
      main.addEventListener("click", function () { selectPackingOrder(order); });
      card.appendChild(main);
      var label = order.shipping_label || {};
      var barcodes = label.barcodes || {};
      var barcodeValue = barcodes.order && barcodes.order.value || order.order_number;
      var barcode = node("div", "packing-queue-barcode");
      barcode.appendChild(barcodeImage(barcodeValue, "Order barcode " + barcodeValue));
      barcode.appendChild(node("small", "", barcodeValue));
      card.appendChild(barcode);
      var packed = node("button", "btn btn-small packing-mark-packed", "Mark packed");
      packed.type = "button";
      packed.addEventListener("click", function () { updatePacked(order); });
      card.appendChild(packed);
      container.appendChild(card);
    });
    App.$("#packing-queue-count").textContent = visible.length + " of " + packingOrders.length + " orders ready to pack";
    if (!visible.length) container.appendChild(node("div", "empty-state", packingOrders.length ? "No ready-to-pack orders match this search." : "No orders are ready to pack."));
  }

  async function loadPackingQueue() {
    var result = await App.request("/order/?status=ready_to_pack&per_page=100", { auth: true });
    if (!result.ok) {
      error(alertEl, result);
      return;
    }
    packingOrders = result.data.orders || [];
    if (selectedPackingOrder) {
      selectedPackingOrder = packingOrders.find(function (order) { return order.id === selectedPackingOrder.id; }) || null;
      if (selectedPackingOrder && App.$("#packing-order-dialog").open) selectPackingOrder(selectedPackingOrder);
      else selectedPackingOrder = null;
    }
    renderPackingQueue();
  }

  async function findPackingOrder(value) {
    var needle = String(value || "").trim().toUpperCase();
    if (!needle) return;
    var exact = packingOrders.find(function (order) {
      var label = order.shipping_label || {};
      var barcodes = label.barcodes || {};
      return String(order.order_number).toUpperCase() === needle || String(order.id) === needle ||
        String(barcodes.order && barcodes.order.value || "").toUpperCase() === needle ||
        String(barcodes.shipment && barcodes.shipment.value || "").toUpperCase() === needle ||
        (order.shipments || []).some(function (shipment) { return String(shipment.tracking_number || "").toUpperCase() === needle; });
    });
    if (exact) {
      App.$("#packing-scan-input").value = "";
      packingSearch = "";
      renderPackingQueue();
      App.hideAlert(alertEl);
      if (App.$("#packing-skip-confirm").checked) await updatePacked(exact);
      else selectPackingOrder(exact);
      focusPackingSearch();
      return;
    }
    var result = await App.request("/order/?search=" + encodeURIComponent(value.trim()) + "&per_page=10", { auth: true });
    var matches = result.ok ? (result.data.orders || []) : [];
    var found = matches.find(function (order) { return order.status === "ready_to_pack" && orderSearchText(order).includes(value.trim().toLowerCase()); });
    if (found && found.status === "ready_to_pack") {
      packingOrders.unshift(found);
      if (App.$("#packing-skip-confirm").checked) await updatePacked(found);
      else selectPackingOrder(found);
      App.hideAlert(alertEl);
    } else {
      App.showAlert(alertEl, "error", found ? "This order is " + found.status.replace(/_/g, " ") + ", so it cannot be packed yet." : "No ready-to-pack order matched that barcode.");
    }
    App.$("#packing-scan-input").value = "";
    focusPackingSearch();
  }

  async function printShippingLabel() {
    if (!selectedPackingOrder) return;
    var printWindow = window.open("about:blank", "_blank");
    if (!printWindow) { App.showAlert(alertEl, "error", "Allow pop-ups to print the shipping label."); return; }
    var result = await App.download("/order/" + selectedPackingOrder.id + "/documents/shipping-label");
    if (!result.ok) { printWindow.close(); error(alertEl, result); return; }
    var url = URL.createObjectURL(result.blob);
    printWindow.location.href = url;
    window.setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
  }

  async function updatePacked(order) {
    if (!order) return;
    var label = order.shipping_label || {};
    var result = await App.request("/order/" + order.id + "/packing-complete", {
      method: "POST", auth: true,
      body: { parcel: label.parcel || {}, channels: [], package_type: label.package_type || "",
        packing_material: label.packing_material || "", packing_notes: label.packing_notes || "" }
    });
    if (!result.ok) { error(alertEl, result); focusPackingSearch(); return; }
    selectedPackingOrder = null;
    var dialog = App.$("#packing-order-dialog");
    if (dialog.open) dialog.close();
    App.showAlert(alertEl, "ok", order.order_number + " marked packed.");
    await loadPackingQueue();
    var requestedOrderId = new URLSearchParams(window.location.search).get("order_id");
    if (requestedOrderId === String(order.id)) { window.location.href = "/shipping?order_id=" + order.id; return; }
    focusPackingSearch();
  }

  function focusPackingSearch() {
    window.requestAnimationFrame(function () {
      var input = App.$("#packing-scan-input");
      if (input && !App.$("#packing-order-dialog").open) input.focus({ preventScroll: true });
    });
  }

  function bindEvents() {
    App.$("#packing-scan-form").addEventListener("submit", function (event) { event.preventDefault(); findPackingOrder(App.$("#packing-scan-input").value); });
    App.$("#packing-scan-input").addEventListener("input", function (event) { packingSearch = event.currentTarget.value; renderPackingQueue(); });
    App.$("#packing-skip-confirm").addEventListener("change", function (event) { try { window.localStorage.setItem("packingSkipReview", event.currentTarget.checked ? "1" : "0"); } catch (_) {} focusPackingSearch(); });
    App.$("#packing-refresh-btn").addEventListener("click", loadPackingQueue);
    App.$("#packing-print-label").addEventListener("click", printShippingLabel);
    App.$("#packing-dialog-packed").addEventListener("click", function () { updatePacked(selectedPackingOrder); });
    App.$("#packing-dialog-close").addEventListener("click", function () { App.$("#packing-order-dialog").close(); });
    App.$("#packing-order-dialog").addEventListener("close", focusPackingSearch);
    try { App.$("#packing-skip-confirm").checked = window.localStorage.getItem("packingSkipReview") === "1"; } catch (_) {}
  }
  async function init() {
    if (!(await App.requireAuth())) return;
    var account = await App.request("/auth/me", { auth: true });
    if (!account.ok) { App.clearToken(); window.location.href = "/login?next=%2Fpacking"; return; }
    root.hidden = false;
    if (!account.data.store) { App.$(".packing-station").hidden = true; App.$("#shipping-store-notice").hidden = false; return; }
    bindEvents();
    await loadPackingQueue();
    var requested = new URLSearchParams(window.location.search).get("order_id");
    if (requested) { var requestedOrder = packingOrders.find(function (order) { return String(order.id) === requested; }); if (requestedOrder) selectPackingOrder(requestedOrder); }
    focusPackingSearch();
  }
  init();
})();
