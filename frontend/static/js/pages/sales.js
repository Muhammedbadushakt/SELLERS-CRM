(function () {
  "use strict";

  var page = App.$("#sales-page");
  var alertEl = App.$("#sales-alert");
  var selectedPeriod;
  var selectedRange;
  var editingExpense = null;
  var lastSummary = null;
  var paymentOrders = [];
  var paymentStoreName = "Our store";
  var paymentAccountDetails = "";
  var pendingPaymentQr;

  function element(tag, className, value) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (value !== undefined && value !== null) node.textContent = String(value);
    return node;
  }

  function money(value) {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: "INR" })
      .format(Number(value) || 0);
  }

  function dateLabel(value) {
    if (!value) return "—";
    return new Date(value + "T00:00:00").toLocaleDateString();
  }

  function localDate() {
    var now = new Date();
    return new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  }

  function queryString(extra) {
    var params = new URLSearchParams();
    params.set("period", selectedPeriod);
    if (selectedPeriod === "custom" && selectedRange) {
      params.set("date_from", selectedRange.from);
      params.set("date_to", selectedRange.to);
    }
    Object.keys(extra || {}).forEach(function (key) {
      if (extra[key] !== "" && extra[key] !== undefined && extra[key] !== null) params.set(key, extra[key]);
    });
    return params.toString();
  }

  function showError(message) {
    App.showAlert(alertEl, "error", message);
  }

  function setMetric(id, value) {
    App.$("#" + id).textContent = value;
  }

  function renderComparison(data) {
    function line(label, item) {
      var value = Number(item.difference);
      var favorable = label === "Expenses" ? value < 0 : value > 0;
      var row = element("span", "sales-comparison-item " + (value === 0 ? "is-neutral" : favorable ? "is-positive" : "is-negative"));
      row.appendChild(element("span", "sales-comparison-label", label));
      row.appendChild(element("strong", "", (value > 0 ? "+" : value < 0 ? "−" : "") + money(Math.abs(value))));
      row.appendChild(element("small", "", item.percentage === null ? "No baseline" : Number(item.percentage).toFixed(1) + "%"));
      row.title = label + " compared with the previous period";
      return row;
    }
    var comparison = App.$("#sales-comparison");
    comparison.replaceChildren();
    [line("Sales", data.sales), line("Orders", data.orders),
      line("Expenses", data.expenses), line("Profit", data.profit)].forEach(function (item) {
      comparison.appendChild(item);
    });
  }

  function renderBreakdown(target, values, monetary) {
    var container = App.$(target);
    container.replaceChildren();
    var entries = Object.entries(values || {});
    if (!entries.length) {
      container.appendChild(element("p", "hint", "No records for this period."));
      return;
    }
    entries.forEach(function (entry) {
      var row = element("div", "sales-breakdown-row");
      row.appendChild(element("span", "", entry[0].replace(/_/g, " ")));
      row.appendChild(element("strong", "", monetary ? money(entry[1]) : entry[1]));
      container.appendChild(row);
    });
  }

  function bucketTrend(trend, granularity) {
    var buckets = {};
    (trend || []).forEach(function (point) {
      var day = new Date(point.date + "T00:00:00");
      var key;
      if (granularity === "monthly") {
        key = point.date.slice(0, 7) + "-01";
      } else if (granularity === "weekly") {
        var monday = new Date(day);
        monday.setDate(day.getDate() - ((day.getDay() + 6) % 7));
        key = monday.toISOString().slice(0, 10);
      } else {
        key = point.date;
      }
      if (!buckets[key]) buckets[key] = { sales: 0, orders: 0 };
      buckets[key].sales += Number(point.sales) || 0;
      buckets[key].orders += Number(point.orders) || 0;
    });
    return Object.keys(buckets).sort().map(function (key) {
      return { label: key, sales: buckets[key].sales, orders: buckets[key].orders };
    }).slice(-40);
  }

  function renderTrend(trend) {
    var chart = App.$("#sales-chart");
    chart.replaceChildren();
    var points = bucketTrend(trend, App.$("#sales-granularity").value);
    if (!points.length) {
      chart.appendChild(element("p", "hint", "No valid sales orders in this period."));
      return;
    }
    var svgNS = "http://www.w3.org/2000/svg";
    var width = 720;
    var height = 228;
    var left = 62;
    var right = 12;
    var top = 14;
    var bottom = 34;
    var plotWidth = width - left - right;
    var plotHeight = height - top - bottom;
    var max = Math.max.apply(null, points.map(function (point) { return point.sales; }).concat([1]));
    var svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("viewBox", "0 0 " + width + " " + height);
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("aria-hidden", "true");
    function svgNode(tag, attrs, content) {
      var node = document.createElementNS(svgNS, tag);
      Object.keys(attrs || {}).forEach(function (key) { node.setAttribute(key, attrs[key]); });
      if (content !== undefined) node.textContent = content;
      return node;
    }
    for (var tick = 0; tick <= 4; tick += 1) {
      var y = top + plotHeight * tick / 4;
      var value = max * (4 - tick) / 4;
      svg.appendChild(svgNode("line", { x1: left, x2: width - right, y1: y, y2: y, class: "sales-chart-gridline" }));
      svg.appendChild(svgNode("text", { x: left - 9, y: y + 4, "text-anchor": "end", class: "sales-chart-axis-label" }, compactMoney(value)));
    }
    var coords = points.map(function (point, index) {
      return {
        x: left + (points.length === 1 ? plotWidth / 2 : plotWidth * index / (points.length - 1)),
        y: top + plotHeight * (1 - point.sales / max),
        point: point
      };
    });
    var barWidth = Math.max(12, Math.min(42, plotWidth / points.length * 0.66));
    coords.forEach(function (coord) {
      var bar = svgNode("rect", {
        x: coord.x - barWidth / 2, y: coord.y, width: barWidth,
        height: Math.max(2, top + plotHeight - coord.y), rx: 8,
        class: "sales-chart-bar"
      });
      bar.appendChild(svgNode("title", {}, coord.point.label + " · " + money(coord.point.sales) + " · " + coord.point.orders + " orders"));
      svg.appendChild(bar);
    });
    var labelStep = Math.max(1, Math.ceil(points.length / 6));
    coords.forEach(function (coord, index) {
      if (index % labelStep === 0 || index === coords.length - 1) {
        svg.appendChild(svgNode("text", { x: coord.x, y: height - 8, "text-anchor": "middle", class: "sales-chart-axis-label" }, shortDateLabel(coord.point.label)));
      }
    });
    chart.appendChild(svg);
    chart.setAttribute("aria-label", "Sales trend chart. " + points.length + " periods, from " + money(points[0].sales) + " to " + money(points[points.length - 1].sales) + ".");
  }

  function compactMoney(value) {
    var amount = Number(value) || 0;
    if (amount >= 1000000) return "₹" + (amount / 1000000).toFixed(1) + "m";
    if (amount >= 1000) return "₹" + (amount / 1000).toFixed(1) + "k";
    return "₹" + Math.round(amount);
  }

  function shortDateLabel(value) {
    var date = new Date(value + "T00:00:00");
    return date.toLocaleDateString(undefined, App.$("#sales-granularity").value === "monthly"
      ? { month: "short", year: "2-digit" } : { month: "short", day: "numeric" });
  }

  function sortedProducts(products) {
    var sort = App.$("#product-sales-sort").value;
    return products.slice().sort(function (a, b) {
      if (sort === "sales") return Number(b.sales_value) - Number(a.sales_value);
      if (sort === "sales_low") return Number(a.sales_value) - Number(b.sales_value);
      if (sort === "profit" || sort === "profit_low") {
        var ap = a.estimated_profit === null ? -Infinity : Number(a.estimated_profit);
        var bp = b.estimated_profit === null ? -Infinity : Number(b.estimated_profit);
        return sort === "profit" ? bp - ap : ap - bp;
      }
      return b.quantity_sold - a.quantity_sold;
    });
  }

  function safeImage(url) {
    if (!url) return "";
    try {
      var parsed = new URL(url, window.location.href);
      return ["http:", "https:"].includes(parsed.protocol) ? parsed.href : "";
    } catch (_error) {
      return "";
    }
  }

  function renderProducts(rows) {
    var container = App.$("#product-performance-rows");
    container.replaceChildren();
    var products = sortedProducts(rows || []);
    App.$("#product-sales-empty").hidden = products.length > 0;
    var maxSales = Math.max.apply(null, products.map(function (product) { return Number(product.sales_value) || 0; }).concat([1]));
    products.forEach(function (product) {
      var row = element("article", "product-performance-card");
      var heading = element("div", "product-performance-heading");
      var title = element("div", "product-performance-title");
      var imageUrl = safeImage(product.image_url);
      if (imageUrl) {
        var image = element("img", "product-thumb");
        image.src = imageUrl;
        image.alt = "";
        title.appendChild(image);
      }
      var name = element("a", "sales-product-link", product.name);
      if (product.id) name.href = "/products?search=" + encodeURIComponent(product.name);
      else name = element("span", "", product.name);
      title.appendChild(name);
      if (product.category) title.appendChild(element("small", "hint", product.category));
      heading.append(title, element("strong", "product-performance-sales", money(product.sales_value)));
      var meter = element("div", "product-performance-track");
      var fill = element("span");
      fill.style.width = Math.max(2, (Number(product.sales_value) || 0) / maxSales * 100) + "%";
      meter.appendChild(fill);
      var details = element("div", "product-performance-details");
      details.append(
        productMetric("Units sold", product.quantity_sold),
        productMetric("Recorded cost", product.recorded_cost === null ? "Not recorded" : money(product.recorded_cost)),
        productMetric("Est. product profit", product.estimated_profit === null ? "—" : money(product.estimated_profit),
          product.estimated_profit === null ? "" : Number(product.estimated_profit) >= 0 ? "is-positive" : "is-negative")
      );
      row.append(heading, meter, details);
      container.appendChild(row);
    });
  }

  function productMetric(label, value, stateClass) {
    var metric = element("div", "product-performance-metric" + (stateClass ? " " + stateClass : ""));
    metric.append(element("span", "", label), element("strong", "", value));
    return metric;
  }

  function renderOutstanding(rows) {
    var container = App.$("#outstanding-orders");
    container.replaceChildren();
    var visible = (rows || []).slice(0, 12);
    visible.forEach(function (order) {
      var row = element("div", "outstanding-order");
      var info = element("div");
      info.appendChild(element("strong", "", order.order_number));
      info.appendChild(element("span", "hint", (order.customer || "Customer") + " · " +
        (order.cod ? "COD not collected" : "Customer balance")));
      var link = element("a", "text-button", "View");
      link.href = "/orders";
      row.append(info, element("strong", "", money(order.amount_due)), link);
      container.appendChild(row);
    });
    if (!visible.length) container.appendChild(element("p", "hint", "No outstanding customer balances in this period."));
    if (rows && rows.length > visible.length) {
      container.appendChild(element("p", "hint", "Showing " + visible.length + " of " + rows.length + " orders. View all in Orders."));
    }
  }

  function paymentTemplate() {
    return App.$("#payment-request-template").value.trim() ||
      "Hi {customer_name}, there is a remaining payment of {amount_due} for order {order_number}. Please complete it at your earliest convenience. Thank you, {store_name}.";
  }

  function renderPaymentMessage(order) {
    var values = {
      customer_name: order.customer_name || "Customer",
      order_number: order.order_number,
      amount_due: money(order.amount_due),
      store_name: paymentStoreName,
      payment_details: paymentAccountDetails || "Please contact us for payment details."
    };
    return paymentTemplate().replace(/\{([a-z_]+)\}/gi, function (match, key) {
      return Object.prototype.hasOwnProperty.call(values, key.toLowerCase()) ? values[key.toLowerCase()] : match;
    });
  }

  function renderPaymentQueue() {
    var container = App.$("#payment-followup-orders");
    container.replaceChildren();
    App.$("#payment-followup-empty").hidden = paymentOrders.length > 0;
    paymentOrders.forEach(function (order) {
      var card = element("article", "payment-followup-card" + (order.delivered_unpaid ? " is-delivered-unpaid" : ""));
      var heading = element("div", "payment-followup-heading");
      var identity = element("div", "payment-followup-identity");
      identity.appendChild(element("strong", "", order.customer_name));
      identity.appendChild(element("span", "hint", order.order_number + " · " + order.payment_method.replace(/_/g, " ")));
      var badge = element("span", "order-status-badge " + (order.delivered_unpaid ? "order-status-delivered" : "order-status-partially-paid"), order.delivered_unpaid ? "Delivered · unpaid" : order.order_status.replace(/_/g, " "));
      heading.append(identity, badge);
      card.appendChild(heading);
      var contact = [order.email || "No email", order.phone || "No phone"].join(" · ");
      card.appendChild(element("p", "hint payment-followup-contact", contact));
      var customMessageLabel = element("label", "field payment-custom-message-field");
      customMessageLabel.appendChild(element("span", "", "Message for this customer (editable before sending)"));
      var customMessage = element("textarea", "payment-custom-message");
      customMessage.rows = 4;
      customMessage.maxLength = 5000;
      customMessage.value = renderPaymentMessage(order);
      customMessageLabel.appendChild(customMessage);
      card.appendChild(customMessageLabel);
      var footer = element("div", "payment-followup-footer");
      footer.appendChild(element("strong", "payment-followup-amount", money(order.amount_due) + " due"));
      var send = element("button", "btn btn-small", "Send payment request");
      send.type = "button";
      send.disabled = order.opted_out || (!order.email_available && !order.whatsapp_available);
      if (order.opted_out) send.title = "Customer has opted out of order messages";
      send.addEventListener("click", function () { sendPaymentRequest(order, send, customMessage.value); });
      footer.appendChild(send);
      card.appendChild(footer);
      container.appendChild(card);
    });
  }

  function renderSalesOrderDetails(order) {
    var content = App.$("#sales-order-view-content");
    content.replaceChildren();
    var heading = element("div", "section-heading");
    var title = element("div");
    title.append(element("h3", "", order.order_number), element("p", "hint", [order.status, order.payment_status].filter(Boolean).map(function (value) { return value.replace(/_/g, " "); }).join(" · ")));
    heading.appendChild(title);
    content.appendChild(heading);
    var info = element("div", "sales-order-view-grid");
    [
      ["Customer", order.customer && order.customer.name],
      ["Phone", order.customer && order.customer.phone],
      ["Email", order.customer && order.customer.email],
      ["Delivery address", [order.shipping && order.shipping.address, order.shipping && order.shipping.city, order.shipping && order.shipping.state, order.shipping && order.shipping.pincode].filter(Boolean).join(", ")],
      ["Payment method", order.payment_method],
      ["Order total", money(order.total_amount)],
      ["Paid", money(order.amount_paid)],
      ["Amount due", money(order.amount_due)]
    ].forEach(function (pair) {
      var field = element("div", "sales-order-view-field");
      field.append(element("span", "hint", pair[0]), element("strong", "", pair[1] || "—"));
      info.appendChild(field);
    });
    content.appendChild(info);
    var items = element("section", "sales-order-view-items");
    items.appendChild(element("h4", "", "Products"));
    (order.items || []).forEach(function (item) {
      items.appendChild(element("p", "", item.product_name + " × " + item.quantity + " · " + money(item.line_total)));
    });
    if (!order.items || !order.items.length) items.appendChild(element("p", "hint", "No products recorded."));
    content.appendChild(items);
    App.$("#sales-orders-view-list").hidden = true;
    App.$("#sales-order-view-details").hidden = false;
  }

  async function openSalesOrdersView() {
    var dialog = App.$("#sales-orders-dialog");
    var list = App.$("#sales-orders-view-list");
    list.replaceChildren(element("p", "hint", "Loading orders…"));
    list.hidden = false;
    App.$("#sales-order-view-details").hidden = true;
    App.hideAlert(App.$("#sales-orders-alert"));
    dialog.showModal();
    var result = await App.request("/order/?page=1&per_page=25", { auth: true });
    if (!result.ok) {
      list.replaceChildren();
      App.showAlert(App.$("#sales-orders-alert"), "error", (result.data && result.data.error) || "Could not load orders.");
      return;
    }
    var orders = result.data.orders || [];
    list.replaceChildren();
    if (!orders.length) {
      list.appendChild(element("p", "hint", "No orders found."));
      return;
    }
    orders.forEach(function (order) {
      var row = element("article", "sales-order-view-row");
      var copy = element("div", "sales-order-view-copy");
      copy.append(element("strong", "", order.order_number), element("span", "hint", (order.customer && order.customer.name || "Customer") + " · " + String(order.status || "").replace(/_/g, " ")));
      row.appendChild(copy);
      row.appendChild(element("strong", "", money(order.total_amount)));
      var view = element("button", "btn btn-small btn-ghost", "View details");
      view.type = "button";
      view.addEventListener("click", async function () {
        view.disabled = true;
        var detail = await App.request("/order/" + order.id, { auth: true });
        view.disabled = false;
        if (!detail.ok) {
          App.showAlert(App.$("#sales-orders-alert"), "error", (detail.data && detail.data.error) || "Could not load order details.");
          return;
        }
        App.hideAlert(App.$("#sales-orders-alert"));
        renderSalesOrderDetails(detail.data.order);
      });
      row.appendChild(view);
      list.appendChild(row);
    });
  }

  async function loadPaymentQueue() {
    var result = await App.request("/sales/payments", { auth: true });
    if (!result.ok) {
      App.showAlert(App.$("#sales-payments-alert"), "error", (result.data && result.data.error) || "Could not load payment follow-ups.");
      return;
    }
    paymentOrders = result.data.orders || [];
    paymentStoreName = result.data.store_name || "Our store";
    paymentAccountDetails = result.data.payment_account_details || "";
    if (!App.$("#payment-request-template").value.trim()) {
      App.$("#payment-request-template").value = result.data.payment_request_message || paymentTemplate();
    }
    App.$("#payment-followup-total").textContent = money(result.data.total_due);
    App.$("#payment-followup-count").textContent = result.data.count + " unpaid customer order" + (result.data.count === 1 ? "" : "s");
    App.$("#payment-delivered-count").textContent = result.data.delivered_unpaid_count + " delivered and unpaid";
    App.$("#payment-account-details-preview").textContent = paymentAccountDetails || "No payment account details saved.";
    App.$("#payment-account-details-input").value = paymentAccountDetails;
    var qr = App.$("#payment-account-qr-preview");
    qr.src = result.data.payment_qr_image || "";
    qr.hidden = !result.data.payment_qr_image;
    renderPaymentQueue();
  }

  async function savePaymentTemplate() {
    var qrImage = pendingPaymentQr;
    var file = App.$("#payment-account-qr-file").files[0];
    if (file) {
      if (file.size > 1024 * 1024) {
        App.showAlert(App.$("#sales-payments-alert"), "error", "Payment QR images must be no larger than 1 MB.");
        return;
      }
      try {
        qrImage = await new Promise(function (resolve, reject) {
          var reader = new FileReader();
          reader.onload = function () { resolve(reader.result); };
          reader.onerror = function () { reject(new Error("Could not read the payment QR image.")); };
          reader.readAsDataURL(file);
        });
      } catch (error) {
        App.showAlert(App.$("#sales-payments-alert"), "error", error.message);
        return;
      }
    }
    var body = {
      payment_request_message: App.$("#payment-request-template").value.trim(),
      payment_account_details: App.$("#payment-account-details-input").value.trim()
    };
    if (qrImage !== undefined) body.payment_qr_image = qrImage;
    var response = await App.request("/sales/payments/settings", {
      method: "PATCH", auth: true,
      body: body
    });
    if (!response.ok) {
      App.showAlert(App.$("#sales-payments-alert"), "error", (response.data && response.data.error) || "Could not save the payment message.");
      return;
    }
    pendingPaymentQr = undefined;
    App.$("#payment-account-qr-file").value = "";
    paymentAccountDetails = body.payment_account_details;
    App.$("#payment-account-details-preview").textContent = paymentAccountDetails || "No payment account details saved.";
    if (qrImage !== undefined) {
      App.$("#payment-account-qr-preview").src = qrImage || "";
      App.$("#payment-account-qr-preview").hidden = !qrImage;
    }
    App.showAlert(App.$("#sales-payments-alert"), "ok", "Payment message and account options saved.");
  }

  async function sendPaymentRequest(order, button, customMessage) {
    var channels = [];
    if (App.$("#payment-channel-email").checked && order.email_available) channels.push("email");
    if (App.$("#payment-channel-whatsapp").checked && order.whatsapp_available) channels.push("whatsapp");
    if (!channels.length) {
      App.showAlert(App.$("#sales-payments-alert"), "error", "Select a channel available for this customer.");
      return;
    }
    button.disabled = true;
    var requestKey = "payment-request:" + order.id + ":" + Date.now() + ":" + Math.random().toString(36).slice(2, 10);
    var result = await App.request("/sales/payments/" + order.id + "/request", {
      method: "POST", auth: true,
      body: { message: customMessage.trim(), channels: channels, idempotency_key: requestKey }
    });
    button.disabled = false;
    if (!result.ok) {
      App.showAlert(App.$("#sales-payments-alert"), "error", (result.data && result.data.error) || "Could not send the payment request.");
      return;
    }
    var results = result.data.results || [];
    var sent = results.filter(function (row) { return row.sending_status === "sent"; }).length;
    var queued = results.filter(function (row) { return row.sending_status === "queued"; }).length;
    var failed = results.filter(function (row) { return row.sending_status === "failed"; }).length;
    App.showAlert(App.$("#sales-payments-alert"), failed ? "error" : "ok", "Payment request for " + order.order_number + ": " + sent + " sent, " + queued + " queued, " + failed + " failed.");
  }

  function renderSummary(data) {
    lastSummary = data;
    var period = data.period;
    App.$("#sales-period-caption").textContent =
      dateLabel(period.date_from) + " – " + dateLabel(period.date_to) + " · " + period.timezone;
    setMetric("metric-sales", money(data.summary.total_sales));
    setMetric("metric-sales-detail", data.summary.valid_orders + " valid orders · " +
      money(data.summary.discounts) + " discounts · cancelled/failed excluded");
    setMetric("metric-expenses", money(data.summary.total_expenses));
    setMetric("metric-expenses-detail", data.summary.expense_count + " recorded expenses");
    setMetric("metric-profit", money(data.summary.estimated_profit));
    App.$("#metric-profit").classList.toggle("is-positive", Number(data.summary.estimated_profit) >= 0);
    App.$("#metric-profit").classList.toggle("is-negative", Number(data.summary.estimated_profit) < 0);
    App.$("#metric-refunds").classList.toggle("is-negative", Number(data.summary.total_refunds) > 0);
    setMetric("metric-profit-detail", data.summary.profit_estimate_incomplete
      ? "Incomplete: costs missing for " + data.summary.missing_product_cost_units + " sold units"
      : "Recorded costs only; not final accounting profit");
    var best = data.summary.highest_selling_product;
    setMetric("metric-best-product", best ? best.name : "No sales recorded");
    setMetric("metric-best-detail", best ? best.quantity_sold + " units · " + money(best.sales_value) : "Try another reporting period");
    setMetric("metric-refunds", money(data.summary.total_refunds));
    setMetric("metric-refund-detail", data.summary.refunded_order_count + " orders · " +
      money(data.summary.completed_refunds) + " completed · " + money(data.summary.pending_refunds) + " pending");
    setMetric("metric-collect", money(data.summary.money_to_collect));
    setMetric("metric-collect-detail", money(data.summary.customer_payments_pending) + " customer · " +
      money(data.summary.cod_pending) + " COD pending");
    var margin = Number(data.summary.total_sales) > 0
      ? Number(data.summary.estimated_profit) / Number(data.summary.total_sales) * 100 : 0;
    var marginLabel = margin.toFixed(1) + "%";
    setMetric("sales-margin-value", marginLabel);
    setMetric("sales-orders-count", data.summary.valid_orders);
    setMetric("sales-refunds-value", money(data.summary.total_refunds));
    var meter = App.$("#sales-profit-meter");
    meter.dataset.performance = margin >= 0 ? "positive" : "negative";
    App.$("#sales-profit-meter-fill").style.width = Math.max(0, Math.min(100, Math.abs(margin))) + "%";
    App.$(".sales-profit-meter-track").setAttribute("aria-label", "Estimated profit margin " + marginLabel);
    App.$("#sales-margin-note").textContent = data.summary.profit_estimate_incomplete
      ? "Estimate is incomplete because some product costs are missing."
      : "Estimated profit as a share of sales for this period.";
    App.$("#profit-method-note").textContent = data.summary.profit_calculation +
      (data.summary.profit_estimate_incomplete ? " Some sold products have no recorded cost." : "");
    renderComparison(data.comparison);
    renderTrend(data.summary.trend);
    renderBreakdown("#sales-status-breakdown", data.summary.sales_by_status, false);
    renderBreakdown("#sales-payment-breakdown", data.summary.sales_by_payment_method, true);
    renderBreakdown("#sales-delivery-breakdown", data.summary.sales_by_delivery_method, true);
    renderProducts(data.summary.product_performance);
    setMetric("cod-pending-value", money(data.summary.cod_pending));
    setMetric("refund-status-value", money(data.summary.pending_refunds) + " pending · " +
      money(data.summary.completed_refunds) + " completed");
    setMetric("settlement-value", data.summary.courier_settlements.available
      ? money(data.summary.courier_settlements.pending_amount) : "Not tracked");
    App.$("#settlement-note").textContent = data.summary.courier_settlements.message;
    App.$("#advisor-locked").hidden = Boolean(data.access.advisor_enabled);
    App.$("#advisor-content").hidden = !data.access.advisor_enabled;
  }

  async function loadExpenses() {
    var query = queryString({
      category: App.$("#expense-category-filter").value,
      sort: App.$("#expense-sort").value,
      per_page: 50
    });
    var result = await App.request("/sales/expenses?" + query, { auth: true });
    if (!result.ok) {
      showError((result.data && result.data.error) || "Could not load expenses.");
      return;
    }
    var rows = result.data.expenses || [];
    var tbody = App.$("#expense-rows");
    tbody.replaceChildren();
    App.$("#expense-empty").hidden = rows.length > 0;
    App.$("#expense-total-label").textContent = "Filtered total: " + money(result.data.total_amount) +
      " · " + result.data.pagination.total + " records";
    rows.forEach(function (expense) {
      var row = element("tr");
      row.appendChild(element("td", "", expense.category_label));
      row.appendChild(element("td", "", money(expense.amount)));
      row.appendChild(element("td", "", dateLabel(expense.expense_date)));
      row.appendChild(element("td", "", expense.note || "—"));
      row.appendChild(element("td", "", expense.created_at ? new Date(expense.created_at).toLocaleDateString() : "—"));
      var actions = element("td", "expense-actions");
      var view = element("button", "text-button", "Details");
      view.type = "button";
      view.addEventListener("click", function () {
        window.alert(expense.category_label + "\n" + money(expense.amount) + "\n" +
          dateLabel(expense.expense_date) + (expense.note ? "\n" + expense.note : ""));
      });
      var edit = element("button", "text-button", "Edit");
      edit.type = "button";
      edit.addEventListener("click", function () { openExpense(expense); });
      var remove = element("button", "text-button danger-text", "Delete");
      remove.type = "button";
      remove.addEventListener("click", async function () {
        if (!window.confirm("Delete this expense? This cannot be undone.")) return;
        var deleted = await App.request("/sales/expenses/" + expense.id, { method: "DELETE", auth: true });
        if (!deleted.ok) {
          showError((deleted.data && deleted.data.error) || "Could not delete the expense.");
          return;
        }
        await reload();
        App.showAlert(alertEl, "ok", "Expense deleted.");
      });
      actions.append(view, edit, remove);
      row.appendChild(actions);
      tbody.appendChild(row);
    });
  }

  async function reload() {
    if (selectedPeriod === "custom") {
      selectedRange = { from: App.$("#sales-date-from").value, to: App.$("#sales-date-to").value };
      if (!selectedRange.from || !selectedRange.to) return;
    }
    var result = await App.request("/sales/?" + queryString(), { auth: true });
    if (result.status === 403) {
      App.$("#sales-locked").hidden = false;
      App.$("#sales-content").hidden = true;
      return;
    }
    if (!result.ok) {
      showError((result.data && result.data.error) || "Could not load sales data.");
      return;
    }
    App.$("#sales-locked").hidden = true;
    App.$("#sales-content").hidden = false;
    renderSummary(result.data);
    await Promise.all([loadExpenses(), loadPaymentQueue()]);
  }

  function openExpense(expense) {
    editingExpense = expense || null;
    var form = App.$("#expense-form");
    form.reset();
    form.elements.expense_date.value = expense ? expense.expense_date : localDate();
    if (expense) {
      form.elements.category.value = expense.category;
      form.elements.custom_category.value = expense.custom_category || "";
      form.elements.amount.value = expense.amount;
      form.elements.note.value = expense.note || "";
    }
    App.$("#expense-dialog-title").textContent = expense ? "Edit expense" : "Add expense";
    App.$("#save-expense-btn").textContent = expense ? "Save changes" : "Save expense";
    App.$("#custom-expense-field").hidden = form.elements.category.value !== "other";
    App.hideAlert(App.$("#expense-form-alert"));
    App.$("#expense-dialog").showModal();
  }

  function downloadReport(format) {
    var href = "/sales/export?" + queryString({ format: format });
    App.download(href).then(function (result) {
      if (!result.ok) {
        showError((result.data && result.data.error) || "Could not export the report.");
        return;
      }
      var url = URL.createObjectURL(result.blob);
      var link = document.createElement("a");
      link.href = url;
      link.download = result.filename || "business-report." + format;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
    });
  }

  async function runAdvisor(question) {
    var payload = { period: selectedPeriod };
    if (selectedPeriod === "custom" && selectedRange) {
      payload.date_from = selectedRange.from;
      payload.date_to = selectedRange.to;
    }
    if (question) payload.question = question;
    var analyseButton = App.$("#analyse-business-btn");
    var askButton = App.$("#advisor-question-form").querySelector('button[type="submit"]');
    analyseButton.disabled = true;
    askButton.disabled = true;
    analyseButton.textContent = question ? "Thinking…" : "Analysing…";
    App.$("#advisor-answer").textContent = "Reviewing your store data…";
    var result = await App.request("/sales/advisor", { method: "POST", auth: true, body: payload });
    analyseButton.disabled = false;
    askButton.disabled = false;
    analyseButton.textContent = "Analyse my business";
    if (!result.ok) {
      showError((result.data && result.data.error) || "Could not analyse this period.");
      return;
    }
    var target = App.$("#advisor-insights");
    target.replaceChildren();
    (result.data.insights || []).forEach(function (insight) {
      var card = element("article", "advisor-insight");
      card.appendChild(element("h3", "", insight.title));
      card.appendChild(element("p", "", insight.observation));
      card.appendChild(element("p", "", "Why it matters: " + insight.why_it_matters));
      card.appendChild(element("p", "", "Suggested action: " + insight.suggested_action));
      card.appendChild(element("small", "hint", "Data used: " + insight.data_used));
      target.appendChild(card);
    });
    App.$("#advisor-answer").textContent = result.data.answer || result.data.disclaimer;
  }

  function bindEvents() {
    App.$("#sales-period").addEventListener("change", function () {
      selectedPeriod = this.value;
      var custom = selectedPeriod === "custom";
      App.$("#sales-from-field").hidden = !custom;
      App.$("#sales-to-field").hidden = !custom;
      if (custom) {
        var today = localDate();
        App.$("#sales-date-to").value = today;
        App.$("#sales-date-from").value = today.slice(0, 8) + "01";
      } else {
        reload();
      }
    });
    ["#sales-date-from", "#sales-date-to"].forEach(function (selector) {
      App.$(selector).addEventListener("change", reload);
    });
    App.$("#sales-granularity").addEventListener("change", function () {
      if (lastSummary) renderTrend(lastSummary.summary.trend);
    });
    App.$("#product-sales-sort").addEventListener("change", function () {
      if (lastSummary) renderProducts(lastSummary.summary.product_performance);
    });
    App.$("#expense-category-filter").addEventListener("change", loadExpenses);
    App.$("#expense-sort").addEventListener("change", loadExpenses);
    App.$("#add-expense-btn").addEventListener("click", function () { openExpense(null); });
    App.$("#expense-form").elements.category.addEventListener("change", function () {
      App.$("#custom-expense-field").hidden = this.value !== "other";
    });
    App.$("#expense-form").addEventListener("submit", async function (event) {
      event.preventDefault();
      var data = App.formObject(this);
      data.amount = Number(data.amount);
      var save = App.$("#save-expense-btn");
      save.disabled = true;
      var result = await App.request(editingExpense ? "/sales/expenses/" + editingExpense.id : "/sales/expenses", {
        method: editingExpense ? "PATCH" : "POST", auth: true, body: data
      });
      save.disabled = false;
      if (!result.ok) {
        App.showAlert(App.$("#expense-form-alert"), "error", (result.data && result.data.error) || "Could not save expense.");
        return;
      }
      App.$("#expense-dialog").close();
      await reload();
      App.showAlert(alertEl, "ok", editingExpense ? "Expense updated." : "Expense saved.");
    });
    App.$("#export-xlsx-btn").addEventListener("click", function () { downloadReport("xlsx"); });
    App.$("#export-csv-btn").addEventListener("click", function () { downloadReport("csv"); });
    App.$("#analyse-business-btn").addEventListener("click", function () { runAdvisor(""); });
    App.$("#advisor-question-form").addEventListener("submit", function (event) {
      event.preventDefault();
      runAdvisor(this.elements.question.value.trim());
    });
    document.querySelectorAll("[data-close-dialog]").forEach(function (button) {
      button.addEventListener("click", function () {
        var dialog = document.getElementById(button.dataset.closeDialog);
        if (dialog && dialog.open) dialog.close();
      });
    });
    App.$("#expense-dialog").addEventListener("click", function (event) {
      if (event.target === this) this.close();
    });
    App.$("#sales-orders-dialog").addEventListener("click", function (event) {
      if (event.target === this) this.close();
    });
    App.$("#payment-queue-refresh").addEventListener("click", loadPaymentQueue);
    App.$("#save-payment-request-template").addEventListener("click", savePaymentTemplate);
    App.$("#sales-view-orders").addEventListener("click", openSalesOrdersView);
    App.$("#sales-order-view-back").addEventListener("click", function () {
      App.$("#sales-order-view-details").hidden = true;
      App.$("#sales-orders-view-list").hidden = false;
    });
    App.$("#remove-payment-account-qr").addEventListener("click", function () {
      pendingPaymentQr = "";
      App.$("#payment-account-qr-file").value = "";
      App.$("#payment-account-qr-preview").src = "";
      App.$("#payment-account-qr-preview").hidden = true;
    });
  }

  async function init() {
    if (!(await App.requireAuth())) return;
    document.querySelector("[data-protected-page]").hidden = false;
    page.hidden = false;
    selectedPeriod = App.$("#sales-period").value;
    bindEvents();
    await reload();
  }

  init();
})();
