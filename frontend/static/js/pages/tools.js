(function () {
  "use strict";

  var root = document.querySelector("[data-protected-page]");
  var pageParams = new URLSearchParams(window.location.search);
  var orderIds = (pageParams.get("order_ids") || pageParams.get("order_id") || "")
    .split(",")
    .map(function (value) { return String(value).trim(); })
    .filter(function (value) { return /^\d+$/.test(value); })
    .filter(function (value, index, list) { return list.indexOf(value) === index; });
  var orderIndex = 0;
  var orderId = orderIds[0] || null;
  var activeTool = pageParams.get("tool") || "thank-you";
  var order = null;
  var store = null;
  var logoImage = null;
  var inMemoryDesigns = {};
  var layerBoxes = [];
  var layerPositions = {};
  var layerStyles = {};
  var selectedLayer = "headline";
  var designDrag = null;
  var invoiceLayout = {};
  var invoiceDrag = null;
  var sendRequestKey = null;
  var sendRequestHash = null;
  var capabilities = [];

  function node(tag, className, text) {
    var result = document.createElement(tag);
    if (className) result.className = className;
    if (text !== undefined && text !== null) result.textContent = String(text);
    return result;
  }

  function error(target, result) {
    App.showAlert(target, "error", (result.data && result.data.error) || "The request could not be completed.");
  }

  function money(value) {
    return new Intl.NumberFormat(undefined, { style: "currency", currency: order.currency || "INR" })
      .format(Number(value) || 0);
  }

  function showTool(tool) {
    if (order && activeTool !== tool && (activeTool === "thank-you" || activeTool === "creative")) {
      inMemoryDesigns[activeTool] = designFields();
    }
    activeTool = tool;
    var creative = tool === "thank-you" || tool === "creative";
    App.$("#creative-tool").hidden = !creative;
    App.$("#invoice-tool").hidden = tool !== "invoice";
    App.$("#shipping-label-tool").hidden = tool !== "shipping-label";
    App.$("#creative-heading").textContent = tool === "thank-you" ? "Create a thank-you card" : "Create a special card or poster";
    document.querySelectorAll(".tool-tab").forEach(function (tab) {
      tab.classList.toggle("active", tab.dataset.tool === tool);
    });
    document.body.dataset.printMode = tool;
    if (creative) {
      loadDesign();
      drawDesign();
    } else if (tool === "invoice") {
      loadInvoiceStyle();
      loadInvoiceLayout();
      drawInvoice();
    } else if (tool === "shipping-label") {
      renderShippingLabel();
    }
    writeToolsUrl();
  }

  function designKey() {
    return "seller-order-design:" + order.id + ":" + activeTool;
  }

  function demoTemplates() {
    return [
      { id: "minimal", name: "Minimal", accent: "#1f6f5b", background: "#f7f3ea", frame: "#ffffff", ink: "#20242b" },
      { id: "clothing", name: "Boutique", accent: "#8b4b5c", background: "#fff5f2", frame: "#fffaf7", ink: "#452f36" },
      { id: "jewellery", name: "Jewellery", accent: "#b8892d", background: "#fff8e8", frame: "#fffdf7", ink: "#5c451c" },
      { id: "bakery", name: "Bakery", accent: "#a35d3a", background: "#fff6ea", frame: "#fffaf2", ink: "#593b2d" },
      { id: "handmade", name: "Handmade", accent: "#3f6b54", background: "#f2f8f3", frame: "#fbfff9", ink: "#33473c" },
      { id: "gifts", name: "Gifts", accent: "#6b4f8a", background: "#f8f2ff", frame: "#fffaff", ink: "#493653" },
      { id: "festive", name: "Festive", accent: "#c45c48", background: "#fff1ea", frame: "#fffaf8", ink: "#5a2f28" },
      { id: "ocean", name: "Ocean", accent: "#2f6f9f", background: "#eef6fb", frame: "#f7fbff", ink: "#1f3d52" }
    ];
  }

  function designFields() {
    var form = App.$("#creative-form");
    return {
      template: form.elements.template.value,
      format: form.elements.format.value,
      headline: form.elements.headline.value,
      message: form.elements.message.value,
      accent: form.elements.accent.value,
      background: form.elements.background.value,
      include_customer: form.elements.include_customer.checked,
      include_order: form.elements.include_order.checked,
      logo: logoImage ? logoImage.src : null,
      custom_text: form.elements.custom_text.value,
      layer_positions: layerPositions,
      layer_styles: layerStyles
    };
  }

  function renderDemoTemplates() {
    var gallery = App.$("#demo-template-gallery");
    if (!gallery) return;
    var active = App.$("#creative-form").elements.template.value;
    gallery.replaceChildren();
    demoTemplates().forEach(function (template) {
      var button = node("button", "demo-template-card");
      button.type = "button";
      button.classList.toggle("is-active", template.id === active);
      button.setAttribute("aria-pressed", template.id === active ? "true" : "false");
      var swatch = node("span", "demo-template-swatch");
      swatch.style.background = "linear-gradient(145deg, " + template.background + " 35%, " + template.accent + " 100%)";
      button.appendChild(swatch);
      button.appendChild(node("strong", "demo-template-name", template.name));
      button.addEventListener("click", function () { applyDemoTemplate(template.id); });
      gallery.appendChild(button);
    });
  }

  function applyDemoTemplate(templateId) {
    var template = demoTemplates().find(function (item) { return item.id === templateId; }) || demoTemplates()[0];
    var form = App.$("#creative-form");
    form.elements.template.value = template.id;
    form.elements.accent.value = template.accent;
    form.elements.background.value = template.background;
    if (!form.elements.headline.value.trim()) {
      form.elements.headline.value = activeTool === "thank-you" ? "Thank you!" : "Made with care";
    }
    renderDemoTemplates();
    drawDesign();
  }

  function defaultLayerPositions() {
    return {
      headline: { x: 0.5, y: 0.43 },
      message: { x: 0.5, y: 0.59 },
      store: { x: 0.5, y: 0.81 },
      customer: { x: 0.5, y: 0.85 },
      order: { x: 0.5, y: 0.90 },
      custom: { x: 0.5, y: 0.72 }
    };
  }

  function defaultLayerStyle(layer) {
    var sizes = { headline: 58, message: 30, store: 24, customer: 22, order: 18, custom: 30 };
    var family = layer === "headline" ? "Georgia, serif" : "Arial, sans-serif";
    return { size: sizes[layer] || 30, color: layer === "headline" ? "#20242b" : "#7c3aed", font: family };
  }

  function selectedStyle() {
    return Object.assign(defaultLayerStyle(selectedLayer), layerStyles[selectedLayer] || {});
  }

  function syncLayerControls() {
    var form = App.$("#creative-form");
    form.elements.layer.value = selectedLayer;
    var style = selectedStyle();
    form.elements.font.value = style.font;
    form.elements.font_size.value = style.size;
    form.elements.text_color.value = style.color;
    App.$("#layer-size-value").textContent = style.size;
  }

  function loadDesign() {
    var form = App.$("#creative-form");
    var saved = null;
    if (form.dataset.loadedFor === activeTool) return;
    try {
      saved = JSON.parse(localStorage.getItem(designKey()) || "null");
    } catch (errorValue) {
      App.showAlert(App.$("#tools-alert"), "error", "Could not read the saved design: " + errorValue.message);
    }
    saved = inMemoryDesigns[activeTool] || saved;
    logoImage = null;
    layerPositions = saved && saved.layer_positions ? saved.layer_positions : defaultLayerPositions();
    layerStyles = saved && saved.layer_styles ? saved.layer_styles : {};
    selectedLayer = "headline";
    if (!saved) {
      form.elements.template.value = activeTool === "thank-you" ? "minimal" : "handmade";
      form.elements.format.value = "card";
      form.elements.headline.value = activeTool === "thank-you" ? "Thank you!" : "Made with care";
      form.elements.message.value = activeTool === "thank-you"
        ? "Thank you for supporting " + (store.name || "our small business") + ". We hope you love your order!"
        : "A special note from " + (store.name || "our store") + ".";
      var starter = demoTemplates().find(function (item) {
        return item.id === form.elements.template.value;
      }) || demoTemplates()[0];
      form.elements.accent.value = starter.accent;
      form.elements.background.value = starter.background;
      form.elements.include_customer.checked = true;
      form.elements.include_order.checked = false;
      form.elements.custom_text.value = "";
      form.dataset.loadedFor = activeTool;
      syncLayerControls();
      renderDemoTemplates();
      return;
    }
    form.elements.template.value = saved.template || "minimal";
    form.elements.format.value = saved.format || "card";
    form.elements.headline.value = saved.headline || "";
    form.elements.message.value = saved.message || "";
    form.elements.accent.value = saved.accent || "#1f6f5b";
    form.elements.background.value = saved.background || "#f7f3ea";
    form.elements.include_customer.checked = saved.include_customer !== false;
    form.elements.include_order.checked = Boolean(saved.include_order);
    form.elements.custom_text.value = saved.custom_text || "";
    if (saved.logo) {
      logoImage = new Image();
      logoImage.onload = drawDesign;
      logoImage.src = saved.logo;
    }
    form.dataset.loadedFor = activeTool;
    syncLayerControls();
    renderDemoTemplates();
  }

  function wrappedLines(context, text, maxWidth, maxLines) {
    var words = String(text || "").split(/\s+/);
    var line = "";
    var lines = [];
    words.forEach(function (word) {
      var test = line ? line + " " + word : word;
      if (line && context.measureText(test).width > maxWidth) {
        if (lines.length < maxLines) lines.push(line);
        line = word;
      } else {
        line = test;
      }
    });
    if (line && lines.length < maxLines) lines.push(line);
    return lines;
  }

  function drawTextLayer(context, fields, layer, text, maxWidth, maxLines, virtualHeight, skipSelection) {
    if (!text) return;
    var position = layerPositions[layer] || defaultLayerPositions()[layer];
    var style = Object.assign(defaultLayerStyle(layer), layerStyles[layer] || {});
    var x = position.x * 1200;
    var y = position.y * virtualHeight;
    var lineHeight = Number(style.size) * 1.22;
    context.font = (layer === "headline" ? "bold " : "") + style.size + "px " + style.font;
    context.fillStyle = style.color || fields.accent;
    context.textAlign = "center";
    var lines = wrappedLines(context, text, maxWidth, maxLines);
    lines.forEach(function (line, index) {
      context.fillText(line, x, y + index * lineHeight);
    });
    layerBoxes.push({
      name: layer,
      x: x - maxWidth / 2,
      y: y - lineHeight,
      width: maxWidth,
      height: lineHeight * Math.max(lines.length, 1)
    });
    if (!skipSelection && selectedLayer === layer) {
      context.save();
      context.strokeStyle = fields.accent;
      context.lineWidth = 2;
      context.setLineDash([9, 7]);
      context.strokeRect(x - maxWidth / 2, y - lineHeight, maxWidth, lineHeight * Math.max(lines.length, 1));
      context.restore();
    }
  }

  function drawDesign(skipSelection) {
    if (!order) return;
    var canvas = App.$("#creative-canvas");
    var poster = App.$("#creative-form").elements.format.value === "poster";
    canvas.width = poster ? 900 : 1200;
    canvas.height = poster ? 1400 : 800;
    var context = canvas.getContext("2d");
    var scale = canvas.width / 1200;
    var virtualHeight = canvas.height / scale;
    var center = 600;
    layerBoxes = [];
    context.scale(scale, scale);
    var fields = designFields();
    var templateMeta = demoTemplates().find(function (item) {
      return item.id === fields.template;
    }) || demoTemplates()[0];
    var style = { frame: templateMeta.frame, ink: templateMeta.ink };
    context.clearRect(0, 0, 1200, virtualHeight);
    context.fillStyle = fields.background;
    context.fillRect(0, 0, 1200, virtualHeight);
    context.fillStyle = style.frame;
    context.fillRect(45, 45, 1110, virtualHeight - 90);
    context.strokeStyle = fields.accent;
    context.lineWidth = 5;
    context.strokeRect(70, 70, 1060, virtualHeight - 140);
    context.textAlign = "center";
    context.fillStyle = fields.accent;
    var logoY = virtualHeight * 0.22;
    if (logoImage && logoImage.complete && logoImage.naturalWidth) {
      var logoSize = 116;
      context.save();
      context.beginPath();
      context.arc(center, logoY, logoSize / 2, 0, Math.PI * 2);
      context.clip();
      context.drawImage(logoImage, center - logoSize / 2, logoY - logoSize / 2, logoSize, logoSize);
      context.restore();
    } else {
      context.font = "600 24px Arial";
      context.fillText(store.name || "Your store", center, logoY);
    }
    drawTextLayer(context, fields, "headline",
      fields.headline || (activeTool === "thank-you" ? "Thank you!" : "Made with care"), 900, 2, virtualHeight, skipSelection);
    drawTextLayer(context, fields, "message", fields.message, 850, 5, virtualHeight, skipSelection);
    drawTextLayer(context, fields, "store", store.name || "Your store", 900, 1, virtualHeight, skipSelection);
    if (fields.include_customer) {
      drawTextLayer(context, fields, "customer", "For " + (order.customer.name || "our customer"), 900, 1, virtualHeight, skipSelection);
    }
    if (fields.include_order) {
      drawTextLayer(context, fields, "order", "Order " + order.order_number, 900, 1, virtualHeight, skipSelection);
    }
    drawTextLayer(context, fields, "custom", fields.custom_text, 900, 2, virtualHeight, skipSelection);
    context.setTransform(1, 0, 0, 1, 0, 0);
    App.$("#creative-preview-caption").textContent = fields.template + " · " + canvas.width + " × " + canvas.height;
    App.$("#design-recipient").textContent =
      "To " + (order.customer.name || "customer") + " · " + (order.customer.email || "No email address on the order");
  }

  function saveDesign() {
    try {
      localStorage.setItem(designKey(), JSON.stringify(designFields()));
      App.showAlert(App.$("#tools-alert"), "ok", "Design saved in this browser for this order.");
    } catch (errorValue) {
      App.showAlert(App.$("#tools-alert"), "error", "Could not save this design in browser storage: " + errorValue.message);
    }
  }

  function downloadDesign() {
    var canvas = App.$("#creative-canvas");
    var link = document.createElement("a");
    var filename = activeTool === "thank-you" && App.$("#creative-form").elements.format.value !== "poster"
      ? "thank-you-" + order.order_number + ".png"
      : "design-" + order.order_number + ".png";
    try {
      drawDesign(true);
      canvas.toBlob(function (blob) {
        drawDesign();
        if (!blob) {
          App.showAlert(App.$("#tools-alert"), "error", "Could not create the design image. Try downloading again.");
          return;
        }
        var url = URL.createObjectURL(blob);
        link.href = url;
        link.download = filename;
        link.style.display = "none";
        document.body.appendChild(link);
        link.click();
        link.remove();
        window.setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
      }, "image/png");
    } catch (errorValue) {
      drawDesign();
      App.showAlert(App.$("#tools-alert"), "error", "Could not download the design: " + errorValue.message);
    }
  }

  function openSendDesignDialog() {
    App.hideAlert(App.$("#send-design-alert"));
    App.$("#design-recipient").textContent =
      "To " + (order.customer.name || "customer") + " · " + (order.customer.email || "No email address on the order");
    var dialog = App.$("#send-design-dialog");
    if (dialog && typeof dialog.showModal === "function") dialog.showModal();
  }

  function closeSendDesignDialog() {
    var dialog = App.$("#send-design-dialog");
    if (dialog && dialog.open) dialog.close();
  }

  async function sendDesign() {
    drawDesign(true);
    var imageData = App.$("#creative-canvas").toDataURL("image/png");
    drawDesign();
    var encodedLength = imageData.length - "data:image/png;base64,".length;
    var padding = imageData.endsWith("==") ? 2 : (imageData.endsWith("=") ? 1 : 0);
    var imageBytes = Math.floor(encodedLength * 3 / 4) - padding;
    if (imageBytes > 2 * 1024 * 1024) {
      App.showAlert(App.$("#send-design-alert"), "error", "The PNG is larger than the 2 MB email limit. Simplify the design or use a smaller logo.");
      return;
    }
    var message = App.$("#creative-form").elements.message.value.trim();
    var channels = App.$("#design-email").checked ? ["email"] : [];
    if (App.$("#design-whatsapp").checked) channels.push("whatsapp");
    if (!channels.length) {
      App.showAlert(App.$("#send-design-alert"), "error", "Select Email to send the design. WhatsApp is unavailable until its Business integration is connected.");
      return;
    }
    if (!order.customer.email) {
      App.showAlert(App.$("#send-design-alert"), "error", "This order does not have a customer email address.");
      return;
    }
    var signature = JSON.stringify([activeTool, message, imageData, channels]);
    if (sendRequestHash !== signature) {
      sendRequestHash = signature;
      sendRequestKey = window.crypto && window.crypto.randomUUID
        ? window.crypto.randomUUID()
        : Date.now() + ":" + Math.random().toString(36).slice(2);
    }
    var button = App.$("#send-design-btn");
    button.disabled = true;
    var result = await App.request("/tools/orders/" + order.id + "/send-design", {
      method: "POST",
      auth: true,
      body: {
        kind: App.$("#creative-form").elements.format.value === "poster" ? "poster" :
          (activeTool === "thank-you" ? "thank_you_card" : "special_card"),
        channels: channels,
        message: message || "A personalised design from " + store.name + ".",
        image_data: imageData,
        idempotency_key: sendRequestKey
      }
    });
    button.disabled = false;
    if (!result.ok) {
      error(App.$("#send-design-alert"), result);
      return;
    }
    var lines = result.data.results.map(function (row) {
      return row.channel + ": " + row.sending_status + (row.failure_reason ? " (" + row.failure_reason + ")" : "");
    });
    var ok = result.data.results.some(function (row) { return row.sending_status === "sent"; });
    App.showAlert(App.$("#send-design-alert"), ok ? "ok" : "error", lines.join(" · "));
    App.showAlert(App.$("#tools-alert"), ok ? "ok" : "error", lines.join(" · "));
    if (ok) closeSendDesignDialog();
  }

  function invoiceStyle() {
    var form = App.$("#invoice-form");
    return {
      title: form.elements.title.value,
      accent: form.elements.accent.value,
      note: form.elements.note.value,
      footer: form.elements.footer.value,
      show_payment: form.elements.show_payment.checked
    };
  }

  function loadInvoiceStyle() {
    var form = App.$("#invoice-form");
    var saved = null;
    try {
      saved = JSON.parse(localStorage.getItem("seller-invoice-style:" + order.id) || "null");
    } catch (errorValue) {
      App.showAlert(App.$("#tools-alert"), "error", "Could not read the saved invoice style: " + errorValue.message);
    }
    if (!saved || form.dataset.loaded === "true") return;
    form.elements.title.value = saved.title || "Invoice";
    form.elements.accent.value = saved.accent || "#263b80";
    form.elements.note.value = saved.note || "";
    form.elements.footer.value = saved.footer || "Thank you for your order.";
    form.elements.show_payment.checked = saved.show_payment !== false;
    form.dataset.loaded = "true";
  }

  function appendInvoiceRow(body, cells, header) {
    var row = node(header ? "th" : "td");
    cells.forEach(function (value) {
      row.appendChild(node(header ? "th" : "td", "", value));
    });
    body.appendChild(row);
  }

  function drawInvoice() {
    if (!order) return;
    var style = invoiceStyle();
    var preview = App.$("#invoice-preview");
    preview.replaceChildren();
    var heading = node("div", "invoice-brand");
    heading.dataset.editorLayer = "brand";
    heading.style.borderColor = style.accent;
    var storeHeading = node("div");
    storeHeading.appendChild(node("h2", "", store.name || "Store"));
    storeHeading.appendChild(node("p", "hint", [store.address, store.contact_number].filter(Boolean).join(" · ")));
    heading.appendChild(storeHeading);
    var invoiceHeading = node("div", "invoice-title");
    invoiceHeading.appendChild(node("h1", "", style.title || "Invoice"));
    invoiceHeading.appendChild(node("strong", "", order.order_number));
    invoiceHeading.appendChild(node("p", "hint", "Date: " + new Date(order.created_at).toLocaleDateString()));
    heading.appendChild(invoiceHeading);
    preview.appendChild(heading);
    var customer = node("section", "invoice-customer");
    customer.dataset.editorLayer = "customer";
    customer.appendChild(node("h3", "", "Bill to"));
    customer.appendChild(node("p", "", order.customer.name || "Customer"));
    customer.appendChild(node("p", "hint", [order.customer.phone, order.customer.email].filter(Boolean).join(" · ")));
    var address = order.shipping;
    customer.appendChild(node("p", "hint", [
      address.address, address.city, address.state, address.pincode, address.country
    ].filter(Boolean).join(", ")));
    preview.appendChild(customer);
    var table = node("table", "invoice-items");
    table.dataset.editorLayer = "items";
    var thead = node("thead");
    var headerRow = node("tr");
    ["Product", "Qty", "Unit price", "Total"].forEach(function (text) {
      headerRow.appendChild(node("th", "", text));
    });
    thead.appendChild(headerRow);
    table.appendChild(thead);
    var tbody = node("tbody");
    order.items.forEach(function (item) {
      var row = node("tr");
      [item.product_name + (item.variation ? " · " + item.variation : ""), item.quantity, money(item.unit_price), money(item.line_total)]
        .forEach(function (text) { row.appendChild(node("td", "", text)); });
      tbody.appendChild(row);
    });
    table.appendChild(tbody);
    preview.appendChild(table);
    var totals = node("dl", "invoice-totals");
    totals.dataset.editorLayer = "totals";
    [
      ["Subtotal", money(order.subtotal)],
      ["Discount", "-" + money(order.discount_amount)],
      ["Delivery charge", money(order.shipping_charge)],
      ["Additional charges", money(order.additional_charge)],
      ["Order total", money(order.total_amount)]
    ].forEach(function (line, index) {
      totals.appendChild(node("dt", index === 4 ? "invoice-total" : "", line[0]));
      totals.appendChild(node("dd", index === 4 ? "invoice-total" : "", line[1]));
    });
    preview.appendChild(totals);
    if (style.show_payment) {
      var payment = node("p", "invoice-payment", "Payment: " + order.payment_method + " · " + order.payment_status +
        " · Paid " + money(order.amount_paid) + " · Due " + money(order.amount_due));
      payment.dataset.editorLayer = "payment";
      preview.appendChild(payment);
    }
    if (style.note) {
      var note = node("p", "invoice-note", style.note);
      note.dataset.editorLayer = "note";
      preview.appendChild(note);
    }
    var footer = node("p", "invoice-footer", style.footer);
    footer.dataset.editorLayer = "footer";
    preview.appendChild(footer);
    preview.style.setProperty("--invoice-accent", style.accent);
    Object.keys(invoiceLayout).forEach(function (layer) {
      var element = preview.querySelector('[data-editor-layer="' + layer + '"]');
      if (!element) return;
      element.style.position = "relative";
      element.style.left = (invoiceLayout[layer].x || 0) * preview.clientWidth + "px";
      element.style.top = (invoiceLayout[layer].y || 0) * preview.clientHeight + "px";
    });
  }

  function loadInvoiceLayout() {
    try {
      invoiceLayout = JSON.parse(localStorage.getItem("seller-invoice-layout:" + order.id) || "{}");
    } catch (errorValue) {
      invoiceLayout = {};
      App.showAlert(App.$("#tools-alert"), "error", "Could not read the saved invoice layout: " + errorValue.message);
    }
  }

  function resetInvoiceLayout() {
    invoiceLayout = {};
    try {
      localStorage.removeItem("seller-invoice-layout:" + order.id);
      drawInvoice();
      App.showAlert(App.$("#tools-alert"), "ok", "Invoice layout reset.");
    } catch (errorValue) {
      App.showAlert(App.$("#tools-alert"), "error", "Could not reset the invoice layout: " + errorValue.message);
    }
  }

  function saveInvoiceStyle() {
    try {
      localStorage.setItem("seller-invoice-style:" + order.id, JSON.stringify(invoiceStyle()));
      App.showAlert(App.$("#tools-alert"), "ok", "Print style saved in this browser for this order.");
    } catch (errorValue) {
      App.showAlert(App.$("#tools-alert"), "error", "Could not save print style: " + errorValue.message);
    }
  }

  function renderShippingLabel() {
    var content = App.$("#shipping-label-content");
    content.replaceChildren();
    if (order.delivery_method !== "delivery") {
      content.appendChild(node("p", "hint", "This order uses " + order.delivery_method.replace(/_/g, " ") + ". A courier shipping label may not be required."));
      return;
    }
    var actualLabel = (order.shipments || []).slice().reverse().find(function (shipment) {
      return shipment.label_url && (shipment.booking_status === "booked" || shipment.booking_status === "manual_confirmed");
    });
    if (actualLabel) {
      var details = node("dl", "order-info-grid");
      [
        ["Courier", actualLabel.courier_name || actualLabel.provider],
        ["AWB", actualLabel.tracking_number],
        ["Tracking", actualLabel.tracking_url],
        ["Booking", actualLabel.booking_status],
        ["Charge", actualLabel.shipping_charge ? money(actualLabel.shipping_charge) : "Not provided"]
      ].forEach(function (line) {
        details.appendChild(node("dt", "", line[0]));
        details.appendChild(node("dd", "", line[1] || "Not available"));
      });
      content.appendChild(details);
      var link = node("a", "btn", "Open carrier label");
      link.href = actualLabel.label_url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      content.appendChild(link);
      content.appendChild(node("p", "hint", "The carrier label is an external document. Open it to print or save a copy; this editor does not alter it."));
      return;
    }
    content.appendChild(node("p", "hint", "No confirmed courier label exists for this order. A parcel draft is not a booked shipment, so no shipping label can be printed yet."));
    var connect = node("a", "btn", "Connect Shipping Service");
    connect.href = "/shipping";
    content.appendChild(connect);
    content.appendChild(node("p", "hint", "DTDC and India Post booking are not connected in this application yet. No courier label, price, or tracking data has been generated."));
  }

  function bindEvents() {
    document.querySelectorAll(".tool-tab").forEach(function (tab) {
      tab.addEventListener("click", function () { showTool(tab.dataset.tool); });
    });
    var creativeForm = App.$("#creative-form");
    creativeForm.addEventListener("input", drawDesign);
    creativeForm.elements.layer.addEventListener("change", function () {
      selectedLayer = creativeForm.elements.layer.value;
      syncLayerControls();
      drawDesign();
    });
    ["font", "font_size", "text_color"].forEach(function (name) {
      creativeForm.elements[name].addEventListener("input", function () {
        layerStyles[selectedLayer] = {
          font: creativeForm.elements.font.value,
          size: Number(creativeForm.elements.font_size.value),
          color: creativeForm.elements.text_color.value
        };
        App.$("#layer-size-value").textContent = creativeForm.elements.font_size.value;
        drawDesign();
      });
    });
    App.$("#add-text-btn").addEventListener("click", function () {
      selectedLayer = "custom";
      creativeForm.elements.layer.value = selectedLayer;
      syncLayerControls();
      drawDesign();
      creativeForm.elements.custom_text.focus();
    });
    App.$("#creative-canvas").addEventListener("pointerdown", function (event) {
      var canvas = event.currentTarget;
      var bounds = canvas.getBoundingClientRect();
      var x = (event.clientX - bounds.left) * canvas.width / bounds.width * 1200 / canvas.width;
      var poster = canvas.height > canvas.width;
      var virtualHeight = poster ? canvas.height * 1200 / canvas.width : canvas.height;
      var y = (event.clientY - bounds.top) * virtualHeight / bounds.height;
      var hit = layerBoxes.slice().reverse().find(function (box) {
        return x >= box.x && x <= box.x + box.width && y >= box.y && y <= box.y + box.height;
      });
      if (!hit) return;
      selectedLayer = hit.name;
      syncLayerControls();
      designDrag = {
        pointerId: event.pointerId,
        startX: event.clientX,
        startY: event.clientY,
        position: Object.assign({}, layerPositions[selectedLayer])
      };
      canvas.setPointerCapture(event.pointerId);
      canvas.classList.add("is-dragging");
      drawDesign();
    });
    App.$("#creative-canvas").addEventListener("pointermove", function (event) {
      if (!designDrag || event.pointerId !== designDrag.pointerId) return;
      var canvas = event.currentTarget;
      var bounds = canvas.getBoundingClientRect();
      var dx = (event.clientX - designDrag.startX) / bounds.width;
      var dy = (event.clientY - designDrag.startY) / bounds.height;
      layerPositions[selectedLayer] = {
        x: Math.max(0.08, Math.min(0.92, designDrag.position.x + dx)),
        y: Math.max(0.10, Math.min(0.94, designDrag.position.y + dy))
      };
      drawDesign();
    });
    function finishDesignDrag(event) {
      if (!designDrag || event.pointerId !== designDrag.pointerId) return;
      designDrag = null;
      App.$("#creative-canvas").classList.remove("is-dragging");
    }
    App.$("#creative-canvas").addEventListener("pointerup", finishDesignDrag);
    App.$("#creative-canvas").addEventListener("pointercancel", finishDesignDrag);
    creativeForm.addEventListener("change", function (event) {
      if (event.target.name === "logo" && event.target.files && event.target.files[0]) {
        var file = event.target.files[0];
        if (!file.type.startsWith("image/") || file.size > 1024 * 1024) {
          App.showAlert(App.$("#tools-alert"), "error", "Choose an image no larger than 1 MB.");
          event.target.value = "";
          return;
        }
        var reader = new FileReader();
        reader.onload = function () {
          logoImage = new Image();
          logoImage.onload = drawDesign;
          logoImage.src = reader.result;
        };
        reader.onerror = function () {
          App.showAlert(App.$("#tools-alert"), "error", "Could not read the selected logo image.");
        };
        reader.readAsDataURL(file);
      }
      drawDesign();
    });
    App.$("#save-design-btn").addEventListener("click", saveDesign);
    App.$("#download-design-btn").addEventListener("click", downloadDesign);
    App.$("#print-design-btn").addEventListener("click", function () { window.print(); });
    window.addEventListener("beforeprint", function () {
      if (activeTool === "thank-you" || activeTool === "creative") drawDesign(true);
    });
    window.addEventListener("afterprint", function () {
      if (activeTool === "thank-you" || activeTool === "creative") drawDesign();
    });
    App.$("#open-send-design-btn").addEventListener("click", openSendDesignDialog);
    App.$("#send-design-btn").addEventListener("click", sendDesign);
    document.querySelectorAll("[data-close-tools-dialog]").forEach(function (button) {
      button.addEventListener("click", function () {
        var dialog = document.getElementById(button.dataset.closeToolsDialog);
        if (dialog && dialog.open) dialog.close();
      });
    });
    var sendDialog = App.$("#send-design-dialog");
    if (sendDialog) {
      sendDialog.addEventListener("click", function (event) {
        if (event.target === sendDialog) sendDialog.close();
      });
    }
    App.$("#invoice-form").addEventListener("input", drawInvoice);
    App.$("#invoice-form").addEventListener("change", drawInvoice);
    App.$("#invoice-preview").addEventListener("pointerdown", function (event) {
      var target = event.target.closest("[data-editor-layer]");
      if (!target) return;
      var preview = event.currentTarget;
      var bounds = preview.getBoundingClientRect();
      var layer = target.dataset.editorLayer;
      var current = invoiceLayout[layer] || { x: 0, y: 0 };
      invoiceDrag = {
        pointerId: event.pointerId,
        layer: layer,
        element: target,
        startX: event.clientX,
        startY: event.clientY,
        x: current.x,
        y: current.y,
        width: bounds.width,
        height: bounds.height
      };
      target.classList.add("invoice-layer-selected");
      target.setPointerCapture(event.pointerId);
    });
    App.$("#invoice-preview").addEventListener("pointermove", function (event) {
      if (!invoiceDrag || event.pointerId !== invoiceDrag.pointerId) return;
      var dx = (event.clientX - invoiceDrag.startX) / invoiceDrag.width;
      var dy = (event.clientY - invoiceDrag.startY) / invoiceDrag.height;
      invoiceLayout[invoiceDrag.layer] = {
        x: Math.max(-0.4, Math.min(0.4, invoiceDrag.x + dx)),
        y: Math.max(-0.4, Math.min(0.4, invoiceDrag.y + dy))
      };
      invoiceDrag.element.style.left = invoiceLayout[invoiceDrag.layer].x * App.$("#invoice-preview").clientWidth + "px";
      invoiceDrag.element.style.top = invoiceLayout[invoiceDrag.layer].y * App.$("#invoice-preview").clientHeight + "px";
    });
    function finishInvoiceDrag(event) {
      if (!invoiceDrag || event.pointerId !== invoiceDrag.pointerId) return;
      try {
        localStorage.setItem("seller-invoice-layout:" + order.id, JSON.stringify(invoiceLayout));
      } catch (errorValue) {
        App.showAlert(App.$("#tools-alert"), "error", "Could not save invoice layout: " + errorValue.message);
      }
      invoiceDrag.element.classList.remove("invoice-layer-selected");
      invoiceDrag = null;
    }
    App.$("#invoice-preview").addEventListener("pointerup", finishInvoiceDrag);
    App.$("#invoice-preview").addEventListener("pointercancel", finishInvoiceDrag);
    App.$("#save-invoice-btn").addEventListener("click", saveInvoiceStyle);
    App.$("#reset-invoice-layout-btn").addEventListener("click", resetInvoiceLayout);
    App.$("#print-invoice-btn").addEventListener("click", function () { window.print(); });
  }

  function syncBulkNav() {
    var nav = App.$("#tools-bulk-nav");
    var isBulk = orderIds.length > 1;
    nav.hidden = !isBulk;
    if (!isBulk) return;
    App.$("#tools-bulk-position").textContent = "Order " + (orderIndex + 1) + " of " + orderIds.length;
    App.$("#tools-prev-order").disabled = orderIndex <= 0;
    App.$("#tools-next-order").disabled = orderIndex >= orderIds.length - 1;
  }

  function updateOrderCaption() {
    App.$("#tools-order-caption").textContent =
      (orderIds.length > 1 ? "(" + (orderIndex + 1) + "/" + orderIds.length + ") " : "") +
      order.order_number + " · " + (order.customer.name || "Customer") + " · " +
      order.items.map(function (item) { return item.product_name + " × " + item.quantity; }).join(", ");
  }

  function applyEmailCapability() {
    var emailTool = capabilities.find(function (tool) { return tool.id === "email_design"; });
    App.$("#design-email").disabled = !emailTool || !emailTool.available;
    App.$("#design-email").checked = Boolean(emailTool && emailTool.available);
    App.$("#open-send-design-btn").disabled = false;
    App.$("#design-email-state").textContent = emailTool && emailTool.available
      ? "Central order email is configured."
      : "Central order email is not configured in backend settings.";
  }

  function writeToolsUrl() {
    var url = new URL(window.location.href);
    url.searchParams.set("tool", activeTool);
    if (orderIds.length > 1) {
      url.searchParams.set("order_ids", orderIds.join(","));
      url.searchParams.delete("order_id");
    } else {
      url.searchParams.set("order_id", orderId);
      url.searchParams.delete("order_ids");
    }
    window.history.replaceState({}, "", url.toString());
  }

  async function loadCurrentOrder(redrawTool) {
    var result = await App.request("/order/" + orderId, { auth: true });
    if (!result.ok) {
      error(App.$("#tools-alert"), result);
      return false;
    }
    order = result.data.order;
    inMemoryDesigns = {};
    layerPositions = {};
    layerStyles = {};
    logoImage = null;
    selectedLayer = "headline";
    sendRequestKey = null;
    sendRequestHash = null;
    updateOrderCaption();
    syncBulkNav();
    writeToolsUrl();
    if (redrawTool !== false) {
      showTool(["thank-you", "creative", "invoice", "shipping-label"].includes(activeTool) ? activeTool : "thank-you");
    }
    return true;
  }

  async function switchBulkOrder(nextIndex) {
    if (nextIndex < 0 || nextIndex >= orderIds.length || nextIndex === orderIndex) return;
    if (activeTool === "thank-you" || activeTool === "creative") {
      inMemoryDesigns[activeTool] = designFields();
    }
    orderIndex = nextIndex;
    orderId = orderIds[orderIndex];
    await loadCurrentOrder(true);
  }

  async function init() {
    if (!(await App.requireAuth())) return;
    root.hidden = false;
    if (!orderIds.length) {
      App.$("#tools-missing-order").hidden = false;
      App.$("#tools-order-caption").textContent = "Order-specific tools need an order to be selected.";
      return;
    }
    orderId = orderIds[orderIndex];
    var results = await Promise.all([
      App.request("/order/" + orderId, { auth: true }),
      App.request("/auth/me", { auth: true }),
      App.request("/tools/", { auth: true })
    ]);
    if (!results[0].ok) {
      error(App.$("#tools-alert"), results[0]);
      return;
    }
    if (!results[1].ok) {
      error(App.$("#tools-alert"), results[1]);
      return;
    }
    order = results[0].data.order;
    store = results[1].data.store || {};
    if (!results[2].ok) {
      error(App.$("#tools-alert"), results[2]);
      return;
    }
    capabilities = results[2].data.tools || [];
    applyEmailCapability();
    App.$("#tools-workspace").hidden = false;
    updateOrderCaption();
    syncBulkNav();
    bindEvents();
    App.$("#tools-prev-order").addEventListener("click", function () { switchBulkOrder(orderIndex - 1); });
    App.$("#tools-next-order").addEventListener("click", function () { switchBulkOrder(orderIndex + 1); });
    showTool(["thank-you", "creative", "invoice", "shipping-label"].includes(activeTool) ? activeTool : "thank-you");
  }

  init();
})();
