(function () {
  "use strict";

  var alertEl = App.$("#products-alert");
  var form = App.$("#product-filters");
  var productForm = App.$("#product-form");
  var products = [];
  var productCache = {};
  var measurementTemplates = loadMeasurementTemplates();
  var selectedProductIds = {};
  var categories = [];
  var currentPage = 1;
  var totalPages = 1;
  var viewMode = "table";
  try {
    var savedView = localStorage.getItem("products_view_mode");
    if (savedView === "table" || savedView === "grid-4") {
      viewMode = savedView;
    } else if (savedView === "grid-2" || savedView === "grid-3") {
      viewMode = "grid-4";
    }
  } catch (e) { /* ignore */ }
  var editingProduct = null;
  var reportProducts = [];
  var reportProductsVisible = false;
  var setupComplete = false;
  var importFile = null;
  var importCanCommit = false;
  var debounce;
  var numberFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });

  function text(value) {
    return value === null || value === undefined || value === "" ? "—" : String(value);
  }

  function formatNumber(value) {
    return numberFormat.format(Number(value) || 0);
  }

  function showMessage(kind, message) {
    App.showAlert(alertEl, kind, message);
  }

  function errorMessage(result) {
    var data = result.data || {};
    if (result.status === 428 || data.setup_required) {
      showSetupNotice(data.missing_fields || []);
      return "Complete your store setup before adding products or importing inventory.";
    }
    return data.error || "The request could not be completed.";
  }

  function safeLink(url) {
    if (!url) return "";
    try {
      var parsed = new URL(url, window.location.href);
      return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : "";
    } catch (e) {
      return "";
    }
  }

  function element(tag, className, value) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (value !== undefined) node.textContent = value;
    return node;
  }

  function addCell(row, value, header) {
    var node = element(header ? "th" : "td", "", text(value));
    row.appendChild(node);
    return node;
  }

  function showSetupNotice(missing) {
    setupComplete = false;
    var notice = App.$("#store-setup-notice");
    notice.hidden = false;
    App.$("#store-setup-hint").textContent = missing.length
      ? "Add " + missing.join(", ") + " to enable product creation and imports."
      : "Finish your store details to enable product creation and imports.";
    App.$("#add-product-btn").disabled = true;
    App.$("#import-open-btn").disabled = true;
  }

  function clearSetupNotice() {
    setupComplete = true;
    App.$("#store-setup-notice").hidden = true;
    App.$("#add-product-btn").disabled = false;
    App.$("#import-open-btn").disabled = false;
  }

  function syncBodyScrollLock() {
    var anyOpen = Array.prototype.some.call(document.querySelectorAll("dialog"), function (dialog) {
      return dialog.open;
    });
    document.documentElement.classList.toggle("modal-open", anyOpen);
    document.body.classList.toggle("modal-open", anyOpen);
  }

  function openDialog(id) {
    var dialog = document.getElementById(id);
    if (dialog && typeof dialog.showModal === "function") {
      dialog.showModal();
      syncBodyScrollLock();
    }
  }

  function closeDialog(id) {
    var dialog = document.getElementById(id);
    if (dialog && dialog.open) dialog.close();
    syncBodyScrollLock();
  }

  function fillCategorySelect(select, includeAll) {
    select.innerHTML = "";
    var first = element("option", "", includeAll ? "All categories" : "Select a category");
    first.value = "";
    select.appendChild(first);
    categories.forEach(function (category) {
      var option = element("option", "", category.name);
      option.value = category.id;
      select.appendChild(option);
    });
  }

  function loadMeasurementTemplates() {
    try {
      var saved = JSON.parse(localStorage.getItem("product_measurement_templates") || "[]");
      return Array.isArray(saved) ? saved.filter(function (item) {
        return item && typeof item.name === "string" && item.measurements;
      }) : [];
    } catch (error) { return []; }
  }

  function renderMeasurementTemplates() {
    var select = App.$("#product-measurement-template");
    select.innerHTML = "";
    var custom = element("option", "", "Custom");
    custom.value = "custom";
    select.appendChild(custom);
    measurementTemplates.forEach(function (template, index) {
      var option = element("option", "", template.name);
      option.value = "template:" + index;
      select.appendChild(option);
    });
  }

  function selectMatchingMeasurementTemplate() {
    var values = ["weight", "length", "width", "height"].map(function (key) {
      return String(productForm.elements["shipping_" + key].value || "");
    });
    var match = measurementTemplates.findIndex(function (template) {
      return ["weight", "length", "width", "height"].every(function (key, index) {
        return String(template.measurements["shipping_" + key] || "") === values[index];
      });
    });
    var select = App.$("#product-measurement-template");
    select.value = match >= 0 ? "template:" + match : "custom";
    syncMeasurementTemplateVisibility();
  }

  function syncMeasurementTemplateVisibility() {
    var isCustom = App.$("#product-measurement-template").value === "custom";
    App.$("#product-measurement-inputs").hidden = !isCustom;
    App.$("#save-measurement-template-btn").hidden = !isCustom;
  }

  function saveMeasurementTemplate() {
    var name = window.prompt("Name this measurement template:");
    if (!name || !name.trim()) return;
    var measurements = {};
    var dimensions = ["weight", "length", "width", "height"];
    for (var i = 0; i < dimensions.length; i += 1) {
      var value = productForm.elements["shipping_" + dimensions[i]].value;
      if (!value || Number(value) <= 0) {
        App.showAlert(App.$("#product-form-alert"), "error", "Enter all four package measurements before saving a template.");
        return;
      }
      measurements["shipping_" + dimensions[i]] = value;
    }
    measurementTemplates = measurementTemplates.filter(function (template) {
      return template.name.toLowerCase() !== name.trim().toLowerCase();
    });
    measurementTemplates.push({ name: name.trim(), measurements: measurements });
    try { localStorage.setItem("product_measurement_templates", JSON.stringify(measurementTemplates)); }
    catch (error) {
      App.showAlert(App.$("#product-form-alert"), "error", "Could not save this template in browser storage.");
      return;
    }
    renderMeasurementTemplates();
    App.$("#product-measurement-template").value = "template:" + (measurementTemplates.length - 1);
    syncMeasurementTemplateVisibility();
  }

  async function loadCategories() {
    var result = await App.request("/product/categories", { auth: true });
    if (!result.ok) {
      showMessage("error", errorMessage(result));
      return false;
    }
    categories = result.data.categories || [];
    fillCategorySelect(App.$("#category-filter"), true);
    fillCategorySelect(App.$("#product-category"), false);
    fillCategorySelect(App.$("#bulk-edit-form").elements.category_id, false);
    var bulkCategory = App.$("#bulk-edit-form").elements.category_id;
    var keepCategory = bulkCategory.options[0];
    keepCategory.textContent = "Keep each current category";
    var uncategorized = element("option", "", "Uncategorized");
    uncategorized.value = "__none__";
    bulkCategory.insertBefore(uncategorized, keepCategory.nextSibling);
    return true;
  }

  function renderSelectionControls() {
    var ids = Object.keys(selectedProductIds);
    var count = ids.length;
    App.$("#bulk-selection-count").textContent = count + " selected" +
      (count > 100 ? " · select at most 100" : "");
    App.$("#bulk-edit-open-btn").disabled = count === 0 || count > 100;
    App.$("#bulk-delete-products-btn").disabled = count === 0 || count > 100;
    App.$("#clear-product-selection-btn").hidden = count === 0;
    var selectedOnPage = products.filter(function (product) { return selectedProductIds[product.id]; }).length;
    var selectPage = App.$("#select-visible-products");
    selectPage.checked = products.length > 0 && selectedOnPage === products.length;
    selectPage.indeterminate = selectedOnPage > 0 && selectedOnPage < products.length;
  }

  function filtersActive() {
    return Boolean(
      (form.elements.search && form.elements.search.value.trim()) ||
      form.elements.category_id.value ||
      form.elements.status.value ||
      (form.elements.sort.value && form.elements.sort.value !== "recently_added") ||
      form.dataset.hasVariations ||
      form.dataset.stockMetric
    );
  }

  function syncFilterControls() {
    var searchInput = App.$("#product-search-input");
    if (searchInput && form.elements.search) searchInput.value = form.elements.search.value;
    App.$("#clear-filter-btn").hidden = !filtersActive();
    App.$("#filter-open-btn").classList.toggle("filters-active", filtersActive());
  }

  function cardProductImage(product, compact) {
    var src = safeLink(product.image_url);
    if (!src) return null;
    var image = element("img", compact ? "product-thumb" : "product-image");
    image.src = src;
    image.alt = product.name + " product image";
    image.loading = "lazy";
    image.onerror = function () { image.remove(); };
    return image;
  }

  var code39 = {
    "0":"nnnwwnwnn","1":"wnnwnnnnw","2":"nnwwnnnnw","3":"wnwwnnnnn","4":"nnnwwnnnw","5":"wnnwwnnnn","6":"nnwwwnnnn","7":"nnnwnnwnw","8":"wnnwnnwnn","9":"nnwwnnwnn",
    A:"wnnnnwnnw",B:"nnwnnwnnw",C:"wnwnnwnnn",D:"nnnnwwnnw",E:"wnnnwwnnn",F:"nnwnwwnnn",G:"nnnnnwwnw",H:"wnnnnwwnn",I:"nnwnnwwnn",J:"nnnnwwwnn",
    K:"wnnnnnnww",L:"nnwnnnnww",M:"wnwnnnnwn",N:"nnnnwnnww",O:"wnnnwnnwn",P:"nnwnwnnwn",Q:"nnnnnnwww",R:"wnnnnnwwn",S:"nnwnnnwwn",T:"nnnnwnwwn",
    U:"wwnnnnnnw",V:"nwwnnnnnw",W:"wwwnnnnnn",X:"nwnnwnnnw",Y:"wwnnwnnnn",Z:"nwwnwnnnn","-":"nwnnnnwnw",".":"wwnnnnwnn"," ":"nwwnnnwnn","$":"nwnwnwnnn","/":"nwnwnnnwn","+":"nwnnnwnwn","%":"nnnwnwnwn","*":"nwnnwnwnn"
  };

  function barcodeSvg(value) {
    var encoded = String(value || "0").toUpperCase().replace(/[^0-9A-Z. $/+%-]/g, "-");
    var svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    var x = 8, module = 2, height = 48, bars = [];
    ("*" + encoded + "*").split("").forEach(function (character, characterIndex, chars) {
      code39[character].split("").forEach(function (width, elementIndex) {
        var barWidth = module * (width === "w" ? 3 : 1);
        if (elementIndex % 2 === 0) bars.push('<rect x="' + x + '" y="0" width="' + barWidth + '" height="' + height + '"/>');
        x += barWidth;
      });
      if (characterIndex < chars.length - 1) x += module;
    });
    svg.setAttribute("viewBox", "0 0 " + (x + 8) + " 52");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "Scannable Code 39 barcode " + encoded);
    svg.classList.add("product-barcode-svg");
    svg.innerHTML = '<rect width="100%" height="100%" fill="white"/><g fill="#111">' + bars.join("") + "</g>";
    return svg;
  }

  function appendProductBarcode(parent, value, small) {
    var wrap = element("div", small ? "product-barcode product-barcode-small" : "product-barcode");
    wrap.appendChild(barcodeSvg(value));
    wrap.appendChild(element("code", "", text(value)));
    parent.appendChild(wrap);
  }

  function printBarcode(name, barcode, sku) {
    var popup = window.open("", "_blank", "width=600,height=400");
    if (!popup) { showMessage("error", "Allow pop-ups to print this barcode."); return; }
    var svg = barcodeSvg(barcode);
    popup.document.open();
    popup.document.write("<!doctype html><html><head><title>Product barcode</title><style>body{font:16px Arial;text-align:center;padding:28px}.product-barcode-svg{display:block;width:100%;height:150px}button{padding:8px 18px}@media print{button{display:none}}</style></head><body><h2></h2><div class='barcode'></div><p></p><button onclick='window.print()'>Print barcode</button></body></html>");
    popup.document.close();
    popup.document.querySelector("h2").textContent = name;
    popup.document.querySelector(".barcode").appendChild(svg);
    popup.document.querySelector("p").textContent = "Barcode " + barcode + " · SKU " + (sku || "—");
  }

  function statusBadge(status) {
    var className = "status-badge";
    if (status === "In Stock") className += " status-good";
    else if (status === "Low Stock") className += " status-low";
    else if (status === "Needs Inspection") className += " status-inspection";
    else className += " status-out";
    return element("span", className, status);
  }

  function iconSvg(paths) {
    var svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("width", "14");
    svg.setAttribute("height", "14");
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

  function editIcon() {
    return iconSvg([
      "M12 20h9",
      "M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4 12.5-12.5z",
    ]);
  }

  function viewIcon() {
    return iconSvg([
      "M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12z",
      "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
    ]);
  }

  function deleteIcon() {
    return iconSvg([
      "M3 6h18",
      "M8 6V4h8v2",
      "M19 6l-1 14H6L5 6",
      "M10 11v5",
      "M14 11v5",
    ]);
  }

  function iconButton(label, iconNode, className, onClick) {
    var button = element("button", className || "table-icon-btn");
    button.type = "button";
    button.title = label;
    button.setAttribute("aria-label", label);
    button.appendChild(iconNode);
    button.addEventListener("click", onClick);
    return button;
  }

  function actionButton(label, action, product, className) {
    var icon = action === "details" ? viewIcon() : (action === "delete" ? deleteIcon() : editIcon());
    return iconButton(label, icon, className || "table-icon-btn", function () {
      if (action === "details") loadDetails(product.id);
      else if (action === "edit") openEdit(product);
      else if (action === "delete") deleteProduct(product);
    });
  }

  async function deleteProduct(product) {
    if (!window.confirm('Delete "' + product.name + '"? It will be removed from the active product list.')) return;
    var result = await App.request("/product/" + product.id, { auth: true, method: "DELETE" });
    if (!result.ok) {
      showMessage("error", errorMessage(result));
      return;
    }
    delete selectedProductIds[product.id];
    showMessage("ok", "Product deleted.");
    await loadProducts();
  }

  async function deleteSelectedProducts() {
    var ids = Object.keys(selectedProductIds).map(Number);
    if (!ids.length || ids.length > 100) {
      showMessage("error", ids.length ? "Select no more than 100 products." : "Select products to delete.");
      return;
    }
    var confirmation = "Delete " + ids.length + " selected product" + (ids.length === 1 ? "" : "s") +
      "? They will be removed from the active product list.";
    if (!window.confirm(confirmation)) return;
    var button = App.$("#bulk-delete-products-btn");
    button.disabled = true;
    var result = await App.request("/product/bulk-delete", {
      auth: true, method: "POST", body: { product_ids: ids },
    });
    if (!result.ok) {
      showMessage("error", errorMessage(result));
      renderSelectionControls();
      return;
    }
    selectedProductIds = {};
    showMessage("ok", result.data.message || "Selected products deleted.");
    await loadProducts();
  }

  function editableCell(valueText, editLabel, onEdit) {
    var cell = element("td", "col-editable");
    var wrap = element("div", "cell-edit-wrap");
    wrap.appendChild(element("span", "cell-edit-value", valueText));
    wrap.appendChild(iconButton(editLabel, editIcon(), "cell-edit-btn", onEdit));
    cell.appendChild(wrap);
    return cell;
  }

  function productSelectCheckbox(product) {
    var checkbox = element("input");
    checkbox.type = "checkbox";
    checkbox.className = "product-select-input";
    checkbox.checked = Boolean(selectedProductIds[product.id]);
    checkbox.setAttribute("aria-label", "Select " + product.name + " for bulk actions");
    checkbox.addEventListener("change", function () {
      if (checkbox.checked) selectedProductIds[product.id] = true;
      else delete selectedProductIds[product.id];
      renderSelectionControls();
    });
    return checkbox;
  }

  function productRow(product) {
    var row = element("tr", "product-row");
    var checkCell = element("td", "col-check");
    checkCell.appendChild(productSelectCheckbox(product));
    row.appendChild(checkCell);

    var productCell = element("td", "col-product");
    var productWrap = element("div", "product-cell");
    var image = cardProductImage(product, true);
    if (image) productWrap.appendChild(image);
    else {
      var placeholder = element("span", "product-thumb product-thumb-fallback");
      placeholder.textContent = (product.name || "?").charAt(0).toUpperCase();
      productWrap.appendChild(placeholder);
    }
    var title = element("div", "product-cell-copy");
    appendProductBarcode(title, product.barcode, true);
    title.appendChild(element("strong", "product-cell-name", product.name));
    title.appendChild(element("span", "hint", "SKU " + text(product.sku)));
    productWrap.appendChild(title);
    productCell.appendChild(productWrap);
    row.appendChild(productCell);

    var categoryCell = editableCell(
      product.category ? product.category.name : "Uncategorized",
      "Edit " + product.name,
      function () { openEdit(product); }
    );
    categoryCell.classList.add("col-category");
    var categoryValue = categoryCell.querySelector(".cell-edit-value");
    if (categoryValue) categoryValue.className = "category-pill";
    row.appendChild(categoryCell);

    row.appendChild(editableCell(
      formatNumber(product.stock.available),
      "Update stock for " + product.name,
      function () { openStockEditor(product); }
    ));
    row.appendChild(editableCell(
      (product.currency || "") + " " + formatNumber(product.selling_price),
      "Edit price for " + product.name,
      function () { openPriceEditor(product); }
    ));

    var statusCell = element("td", "col-status");
    statusCell.appendChild(statusBadge(product.stock_status));
    row.appendChild(statusCell);

    var actionsCell = element("td", "col-actions");
    var actions = element("div", "product-row-actions");
    actions.appendChild(actionButton("Edit", "edit", product, "table-icon-btn"));
    actions.appendChild(actionButton("View", "details", product, "table-icon-btn"));
    actions.appendChild(actionButton("Delete " + product.name, "delete", product, "table-icon-btn product-delete-btn"));
    actionsCell.appendChild(actions);
    row.appendChild(actionsCell);
    return row;
  }

  function productCard(product) {
    var card = element("article", "product-card");
    var top = element("div", "product-card-top");
    var selection = element("label", "product-select");
    selection.appendChild(productSelectCheckbox(product));
    selection.appendChild(element("span", "", "Select"));
    top.appendChild(selection);
    top.appendChild(statusBadge(product.stock_status));
    card.appendChild(top);

    var media = element("div", "product-card-media");
    var image = cardProductImage(product, false);
    if (image) {
      image.className = "product-card-image";
      media.appendChild(image);
    } else {
      var fallback = element("div", "product-card-image product-card-image-fallback");
      fallback.textContent = (product.name || "?").charAt(0).toUpperCase();
      media.appendChild(fallback);
    }
    card.appendChild(media);

    appendProductBarcode(card, product.barcode, true);
    card.appendChild(element("h3", "product-card-name", product.name));
    card.appendChild(element("p", "hint", "SKU " + text(product.sku)));
    card.appendChild(element("span", "category-pill", product.category ? product.category.name : "Uncategorized"));

    var metrics = element("div", "product-card-metrics");
    var stockMetric = metric("Stock", formatNumber(product.stock.available));
    stockMetric.classList.add("product-metric-editable");
    stockMetric.title = "Update stock for " + product.name;
    stockMetric.tabIndex = 0;
    stockMetric.setAttribute("role", "button");
    stockMetric.addEventListener("click", function () { openStockEditor(product); });
    stockMetric.addEventListener("keydown", function (event) {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        openStockEditor(product);
      }
    });
    var priceMetric = metric("Price", (product.currency || "") + " " + formatNumber(product.selling_price));
    priceMetric.classList.add("product-metric-editable");
    priceMetric.title = "Edit price for " + product.name;
    priceMetric.tabIndex = 0;
    priceMetric.setAttribute("role", "button");
    priceMetric.addEventListener("click", function () { openPriceEditor(product); });
    priceMetric.addEventListener("keydown", function (event) {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        openPriceEditor(product);
      }
    });
    metrics.appendChild(stockMetric);
    metrics.appendChild(priceMetric);
    card.appendChild(metrics);

    var actions = element("div", "product-card-actions");
    actions.appendChild(actionButton("Edit", "edit", product, "table-icon-btn"));
    actions.appendChild(actionButton("View", "details", product, "table-icon-btn"));
    actions.appendChild(actionButton("Delete " + product.name, "delete", product, "table-icon-btn product-delete-btn"));
    card.appendChild(actions);
    return card;
  }

  function applyViewMode() {
    var isTable = viewMode === "table";
    var tableShell = App.$("#products-table-shell");
    var grid = App.$("#product-grid");
    if (tableShell) tableShell.hidden = !isTable;
    if (grid) {
      grid.hidden = isTable;
      grid.className = "product-grid" + (isTable ? "" : " " + viewMode);
    }
    document.querySelectorAll(".view-btn").forEach(function (button) {
      var active = button.getAttribute("data-view") === viewMode;
      button.classList.toggle("view-selected", active);
      button.setAttribute("aria-pressed", String(active));
    });
  }

  function setView(mode) {
    if (mode !== "table" && mode !== "grid-4") return;
    viewMode = mode;
    try { localStorage.setItem("products_view_mode", mode); } catch (e) { /* ignore */ }
    applyViewMode();
    renderCurrentProducts();
  }

  function renderCurrentProducts() {
    var tableBody = App.$("#product-list");
    var grid = App.$("#product-grid");
    tableBody.innerHTML = "";
    grid.innerHTML = "";
    applyViewMode();
    if (!products.length) {
      if (viewMode === "table") {
        var emptyRow = element("tr", "products-empty-row");
        var emptyCell = element("td", "empty-state");
        emptyCell.colSpan = 7;
        emptyCell.textContent = "No products match these filters. Add a product or clear your filters.";
        emptyRow.appendChild(emptyCell);
        tableBody.appendChild(emptyRow);
      } else {
        grid.appendChild(element("div", "empty-state", "No products match these filters. Add a product or clear your filters."));
      }
      renderSelectionControls();
      return;
    }
    if (viewMode === "table") {
      products.forEach(function (product) { tableBody.appendChild(productRow(product)); });
    } else {
      products.forEach(function (product) { grid.appendChild(productCard(product)); });
    }
    renderSelectionControls();
  }

  function metric(label, value) {
    var wrap = element("div", "product-metric");
    wrap.appendChild(element("span", "hint", label));
    wrap.appendChild(element("strong", "", value));
    return wrap;
  }

  function renderProducts(result) {
    products = result.products || [];
    products.forEach(function (product) { productCache[product.id] = product; });
    var total = result.pagination.total || 0;
    var page = result.pagination.page || 1;
    var perPage = result.pagination.per_page || 25;
    var start = total ? ((page - 1) * perPage) + 1 : 0;
    var end = Math.min(page * perPage, total);
    App.$("#product-count").textContent = total
      ? ("Showing " + start + " to " + end + " of " + total + " entries")
      : "No products match these filters.";
    totalPages = Math.max(1, result.pagination.pages || 1);
    App.$("#pagination-info").textContent = "Page " + page + " of " + totalPages;
    App.$("#previous-page-btn").disabled = currentPage <= 1;
    App.$("#next-page-btn").disabled = currentPage >= totalPages;
    syncFilterControls();
    renderCurrentProducts();
  }

  async function loadProducts() {
    var params = new URLSearchParams();
    var values = new FormData(form);
    values.forEach(function (value, key) {
      if (value) params.set(key, value);
    });
    if (form.dataset.hasVariations) params.set("has_variations", form.dataset.hasVariations);
    if (form.dataset.stockMetric) params.set("stock_metric", form.dataset.stockMetric);
    params.set("page", currentPage);
    params.set("per_page", "25");
    var result = await App.request("/product/?" + params.toString(), { auth: true });
    if (!result.ok) {
      showMessage("error", errorMessage(result));
      App.$("#product-count").textContent = "Could not load products.";
      return;
    }
    App.hideAlert(alertEl);
    renderProducts(result.data);
  }

  function selectedStockProduct() {
    return productCache[App.$("#stock-product").value];
  }

  function renderStockVariations(product) {
    var select = App.$("#stock-variation");
    var field = App.$("#stock-variation-field");
    select.innerHTML = "";
    var hasVariations = Boolean(product && product.variation_count);
    field.hidden = !hasVariations;
    var option = element("option", "", hasVariations ? "Select a variation" : "Product stock");
    option.value = "";
    select.appendChild(option);
    (product && product.variations || []).forEach(function (variation) {
      var item = element("option", "", variation.name + ": " + variation.value + " · " + variation.sku);
      item.value = variation.id;
      select.appendChild(item);
    });
    select.required = hasVariations;
  }

  function openStockEditor(product) {
    productCache[product.id] = product;
    var formEl = App.$("#stock-form");
    formEl.reset();
    App.$("#stock-product").value = String(product.id);
    App.$("#stock-dialog-title").textContent = "Update stock";
    App.$("#stock-product-label").textContent = product.name + " · SKU " + text(product.sku) +
      " · Available " + formatNumber(product.stock.available);
    renderStockVariations(product);
    App.hideAlert(App.$("#stock-form-alert"));
    openDialog("stock-dialog");
    setTimeout(function () {
      formEl.elements.quantity.focus();
    }, 0);
  }

  function openPriceEditor(product) {
    productCache[product.id] = product;
    var formEl = App.$("#price-form");
    formEl.reset();
    App.$("#price-product").value = String(product.id);
    App.$("#price-dialog-title").textContent = "Edit price";
    App.$("#price-product-label").textContent = product.name + " · SKU " + text(product.sku);
    formEl.elements.selling_price.value = product.selling_price;
    App.hideAlert(App.$("#price-form-alert"));
    openDialog("price-dialog");
    setTimeout(function () {
      formEl.elements.selling_price.focus();
      formEl.elements.selling_price.select();
    }, 0);
  }

  function renderVariationEditor() {
    var container = App.$("#variation-rows");
    var row = element("div", "variation-editor-row");
    [
      ["name", "Option", "e.g. Color"],
      ["value", "Value", "e.g. Black"],
      ["initial_quantity", "Initial stock", "0"],
      ["selling_price", "Price override", ""],
      ["cost_price", "Cost override", ""],
      ["sku", "SKU (optional)", ""],
    ].forEach(function (field) {
      var label = element("label", "field");
      label.appendChild(element("span", "", field[1]));
      var input = element("input");
      input.name = field[0];
      input.placeholder = field[2];
      if (field[0] === "initial_quantity") {
        input.type = "number"; input.min = "0"; input.step = "1"; input.value = "0"; input.required = true;
      }
      if (field[0] === "selling_price" || field[0] === "cost_price") {
        input.type = "number"; input.min = "0"; input.step = "0.01";
      }
      label.appendChild(input);
      row.appendChild(label);
    });
    var remove = element("button", "text-button variation-remove", "Remove");
    remove.type = "button";
    remove.addEventListener("click", function () {
      row.remove();
      updateVariationMode();
    });
    row.appendChild(remove);
    container.appendChild(row);
    updateVariationMode();
  }

  function updateVariationMode() {
    var hasVariations = App.$("#variation-rows").children.length > 0;
    var quantity = productForm.elements.initial_quantity;
    quantity.disabled = hasVariations || !!editingProduct;
    quantity.required = !hasVariations && !editingProduct;
    App.$("#initial-quantity-field").hidden = !!editingProduct;
  }

  function setProductImageStatus(message) {
    App.$("#product-image-status").textContent = message || "";
  }

  function absoluteImageUrl(url) {
    var safe = safeLink(url);
    if (!safe) return "";
    try {
      return new URL(safe, window.location.href).href;
    } catch (e) {
      return safe;
    }
  }

  function syncProductLibrarySelection(url) {
    var selected = absoluteImageUrl(url);
    document.querySelectorAll("#product-image-library .product-library-option").forEach(function (button) {
      var optionUrl = absoluteImageUrl(button.getAttribute("data-image-url") || "");
      var active = Boolean(selected && optionUrl && selected === optionUrl);
      button.classList.toggle("is-selected", active);
      button.setAttribute("aria-selected", String(active));
    });
  }

  function syncProductImagePreview(url) {
    var preview = App.$("#product-image-preview");
    var clearBtn = App.$("#product-image-clear-btn");
    var safe = safeLink(url);
    syncProductLibrarySelection(url);
    if (!safe) {
      preview.hidden = true;
      preview.removeAttribute("src");
      clearBtn.hidden = !(url && String(url).trim());
      return;
    }
    preview.hidden = false;
    preview.src = safe;
    preview.onerror = function () {
      preview.hidden = true;
      setProductImageStatus("Could not preview this image. Check the URL or try another file.");
    };
    preview.onload = function () {
      setProductImageStatus("");
    };
    clearBtn.hidden = false;
  }

  function selectLibraryImage(url) {
    var absolute = absoluteImageUrl(url);
    if (!absolute) return;
    productForm.elements.image_url.value = absolute;
    setProductImageStatus("Selected from image library.");
    syncProductImagePreview(absolute);
    setProductLibraryOpen(false);
  }

  function setProductLibraryOpen(open) {
    var panel = App.$("#product-image-library-panel");
    var toggle = App.$("#product-library-open-btn");
    if (!panel || !toggle) return;
    panel.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    toggle.textContent = open ? "Hide library" : "Add from library";
    if (open) {
      var searchInput = App.$("#product-library-search-input");
      if (searchInput) {
        searchInput.focus();
        filterProductLibrary(searchInput.value);
      }
    }
  }

  function filterProductLibrary(query) {
    var term = String(query || "").trim().toLowerCase();
    var visible = 0;
    document.querySelectorAll("#product-image-library .product-library-option").forEach(function (button) {
      var haystack = (
        (button.getAttribute("data-search") || "") + " " +
        (button.getAttribute("title") || "") + " " +
        (button.textContent || "")
      ).toLowerCase();
      var match = !term || haystack.indexOf(term) !== -1;
      button.hidden = !match;
      if (match) visible += 1;
    });
    App.$("#product-library-empty").hidden = visible > 0;
  }

  function setProductImageGuideVisible(visible) {
    var guide = App.$("#product-image-guide");
    if (guide) guide.hidden = !visible;
  }

  function resetProductImageField() {
    var fileInput = App.$("#product-image-file");
    if (fileInput) fileInput.value = "";
    var searchInput = App.$("#product-library-search-input");
    if (searchInput) searchInput.value = "";
    setProductLibraryOpen(false);
    filterProductLibrary("");
    setProductImageGuideVisible(false);
    setProductImageStatus("");
    syncProductImagePreview(productForm.elements.image_url.value);
  }

  async function uploadProductImage(file) {
    if (!file) return;
    if (!/^image\/(jpeg|png|webp|gif)$/i.test(file.type) &&
        !/\.(jpe?g|png|webp|gif)$/i.test(file.name || "")) {
      setProductImageStatus("Use a JPG, PNG, WEBP, or GIF image.");
      return;
    }
    if (file.size > 2 * 1024 * 1024) {
      setProductImageStatus("Image must be 2 MB or smaller.");
      return;
    }
    var uploadBtn = App.$("#product-image-upload-btn");
    uploadBtn.disabled = true;
    setProductImageStatus("Uploading image…");
    var data = new FormData();
    data.append("image", file);
    var result = await App.requestUpload("/product/image", data, { auth: true });
    uploadBtn.disabled = false;
    App.$("#product-image-file").value = "";
    if (!result.ok) {
      setProductImageStatus(errorMessage(result));
      return;
    }
    productForm.elements.image_url.value = result.data.image_url || "";
    setProductImageStatus("Image uploaded.");
    syncProductImagePreview(productForm.elements.image_url.value);
  }

  function openNewProduct() {
    if (!setupComplete) {
      showMessage("error", "Complete your store setup before adding a product.");
      return;
    }
    editingProduct = null;
    productForm.reset();
    renderMeasurementTemplates();
    App.$("#product-measurement-template").value = "custom";
    syncMeasurementTemplateVisibility();
    productForm.elements.low_stock_alert.value = "5";
    App.$("#variation-rows").innerHTML = "";
    App.$("#variation-editor").open = false;
    App.$("#variation-editor").hidden = false;
    App.$("#initial-quantity-field").hidden = false;
    App.$("#product-advanced").open = false;
    App.$("#product-dialog-title").textContent = "Add product";
    App.$("#save-product-btn").textContent = "Save product";
    App.hideAlert(App.$("#product-form-alert"));
    fillCategorySelect(App.$("#product-category"), false);
    resetProductImageField();
    updateVariationMode();
    openDialog("product-dialog");
  }

  async function addCategory(event) {
    event.preventDefault();
    var categoryForm = App.$("#category-form");
    var result = await App.request("/product/categories", {
      auth: true,
      body: App.formObject(categoryForm),
    });
    if (!result.ok) {
      App.showAlert(App.$("#category-alert"), "error", errorMessage(result));
      return;
    }
    var selectedId = result.data.category.id;
    categoryForm.reset();
    closeDialog("category-dialog");
    await loadCategories();
    App.$("#product-category").value = String(selectedId);
    showMessage("ok", "Category added.");
  }

  function openEdit(product) {
    editingProduct = product;
    productForm.reset();
    renderMeasurementTemplates();
    App.$("#variation-rows").innerHTML = "";
    App.$("#variation-editor").hidden = true;
    App.$("#initial-quantity-field").hidden = true;
    App.$("#product-advanced").open = false;
    App.$("#product-dialog-title").textContent = "Edit product";
    App.$("#save-product-btn").textContent = "Save changes";
    fillCategorySelect(App.$("#product-category"), false);
    [
      "name", "selling_price", "cost_price", "additional_costs", "product_type",
      "shipping_weight", "shipping_length", "shipping_width", "shipping_height",
      "sku", "low_stock_alert", "supplier_name", "supplier_contact",
      "image_url", "description", "keywords", "remarks",
    ].forEach(function (key) {
      productForm.elements[key].value = product[key] === null ? "" : (product[key] || "");
    });
    productForm.elements.category_id.value = product.category ? String(product.category.id) : "";
    selectMatchingMeasurementTemplate();
    resetProductImageField();
    App.hideAlert(App.$("#product-form-alert"));
    openDialog("product-dialog");
  }

  function variationPayload() {
    var rows = Array.prototype.slice.call(App.$("#variation-rows").children);
    return rows.map(function (row) {
      var entry = {};
      Array.prototype.forEach.call(row.querySelectorAll("input"), function (input) {
        if (!input.value.trim()) return;
        entry[input.name] = ["initial_quantity", "selling_price", "cost_price"].includes(input.name)
          ? Number(input.value) : input.value.trim();
      });
      return { name: entry.name, value: entry.value, initial_quantity: entry.initial_quantity,
        selling_price: entry.selling_price, cost_price: entry.cost_price, sku: entry.sku };
    });
  }

  productForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    var formAlert = App.$("#product-form-alert");
    App.hideAlert(formAlert);
    var data = App.formObject(productForm);
    data.category_id = data.category_id ? Number(data.category_id) : null;
    data.selling_price = Number(data.selling_price);
    if (data.cost_price !== undefined) data.cost_price = Number(data.cost_price);
    if (data.additional_costs !== undefined) data.additional_costs = Number(data.additional_costs);
    if (data.low_stock_alert !== undefined) data.low_stock_alert = Number(data.low_stock_alert);
    ["shipping_weight", "shipping_length", "shipping_width", "shipping_height"].forEach(function (key) {
      data[key] = data[key] === "" || data[key] === undefined ? null : Number(data[key]);
    });
    if (!editingProduct) {
      data.initial_quantity = Number(productForm.elements.initial_quantity.value);
      var variations = variationPayload();
      if (variations.length) {
        data.initial_quantity = 0;
        data.variations = variations;
      }
    }
    var result = await App.request(editingProduct ? "/product/" + editingProduct.id : "/product/", {
      auth: true, method: editingProduct ? "PATCH" : "POST", body: data,
    });
    if (!result.ok) {
      App.showAlert(formAlert, "error", errorMessage(result));
      return;
    }
    closeDialog("product-dialog");
    showMessage("ok", editingProduct ? "Product updated." : "Product added.");
    currentPage = 1;
    await loadCategories();
    await loadProducts();
  });

  function createDetailGroup(title, entries) {
    var section = element("section", "detail-group");
    section.appendChild(element("h3", "", title));
    var dl = element("dl", "kv");
    entries.forEach(function (entry) {
      dl.appendChild(element("dt", "", entry[0]));
      dl.appendChild(element("dd", "", text(entry[1])));
    });
    section.appendChild(dl);
    return section;
  }

  async function loadDetails(productId) {
    var result = await App.request("/product/" + productId, { auth: true });
    if (!result.ok) {
      showMessage("error", errorMessage(result));
      return;
    }
    var product = result.data.product;
    App.$("#detail-title").textContent = product.name;
    App.$("#detail-subtitle").textContent = "SKU " + product.sku + " · " + product.stock_status;
    var content = App.$("#detail-content");
    content.innerHTML = "";
    var imageSrc = safeLink(product.image_url);
    if (imageSrc) {
      var image = element("img", "detail-image");
      image.src = imageSrc; image.alt = product.name;
      content.appendChild(image);
    }
    var barcodeSection = element("section", "detail-group product-detail-barcode");
    barcodeSection.appendChild(element("h3", "", "Printable barcode"));
    appendProductBarcode(barcodeSection, product.barcode, false);
    var printButton = element("button", "btn btn-ghost", "Print barcode");
    printButton.type = "button";
    printButton.addEventListener("click", function () { printBarcode(product.name, product.barcode, product.sku); });
    barcodeSection.appendChild(printButton);
    content.appendChild(barcodeSection);
    content.appendChild(createDetailGroup("Product information", [
      ["Category", product.category && product.category.name],
      ["Product type", product.product_type],
      ["Barcode", product.barcode],
      ["Description", product.description],
      ["Supplier", product.supplier_name],
      ["Keywords", product.keywords],
      ["Added", product.created_at && new Date(product.created_at).toLocaleString()],
    ]));
    content.appendChild(createDetailGroup("Package measurements", [
      ["Weight", product.shipping_weight ? product.shipping_weight + " kg" : "Not set"],
      ["Length", product.shipping_length ? product.shipping_length + " cm" : "Not set"],
      ["Width", product.shipping_width ? product.shipping_width + " cm" : "Not set"],
      ["Height", product.shipping_height ? product.shipping_height + " cm" : "Not set"],
    ]));
    content.appendChild(createDetailGroup("Pricing", [
      ["Selling price", product.currency + " " + product.selling_price],
      ["Product cost", product.cost_price === null ? "Not recorded" : product.currency + " " + product.cost_price],
      ["Estimated profit per unit", product.cost_price === null ? "Cost information needed" :
        product.currency + " " + (Number(product.selling_price) - Number(product.cost_price)).toFixed(2)],
    ]));
    content.appendChild(createDetailGroup("Stock", [
      ["Physical", product.stock.physical],
      ["Available", product.stock.available],
      ["Reserved", product.stock.reserved],
      ["Damaged", product.stock.damaged],
      ["Missing", product.stock.missing],
      ["Awaiting inspection", product.stock.pending_inspection],
    ]));
    if (product.variations.length) {
      var variationSection = element("section", "detail-group");
      variationSection.appendChild(element("h3", "", "Variations"));
      product.variations.forEach(function (variation) {
        variationSection.appendChild(element("p", "variation-line",
          variation.name + ": " + variation.value + " · SKU " + variation.sku +
          " · Available " + variation.stock.available + " · Physical " + variation.stock.physical));
      });
      content.appendChild(variationSection);
    }
    var sales = product.sales || {};
    content.appendChild(createDetailGroup("Sales", [
      ["Units sold", sales.units_sold],
      ["Sales value", product.currency + " " + text(sales.sales_value)],
      ["Orders containing this product", sales.orders],
    ]));
    var historySection = element("section", "detail-group");
    historySection.appendChild(element("h3", "", "Recent stock history"));
    if (!product.stock_history.length) historySection.appendChild(element("p", "hint", "No stock movements recorded."));
    product.stock_history.forEach(function (movement) {
      historySection.appendChild(element("p", "history-line",
        new Date(movement.date).toLocaleString() + " · " + movement.action +
        " · " + movement.quantity + " units" + (movement.reason ? " · " + movement.reason : "")));
    });
    content.appendChild(historySection);
    openDialog("detail-dialog");
  }

  async function submitStock(event) {
    event.preventDefault();
    var stockAlert = App.$("#stock-form-alert");
    var product = selectedStockProduct();
    if (!product) {
      App.showAlert(stockAlert, "error", "Product not found. Close and try again.");
      return;
    }
    var action = App.$("#stock-form").elements.action.value;
    var quantity = Number(App.$("#stock-form").elements.quantity.value);
    if (!Number.isInteger(quantity) || quantity <= 0) {
      App.showAlert(stockAlert, "error", "Enter a whole quantity greater than zero.");
      return;
    }
    var actionLabels = {
      add: "add", reduce: "reduce", damaged: "mark as damaged", missing: "mark as missing",
      return_good: "record as a good return", return_damaged: "record as a damaged return",
      return_inspection: "send to return inspection", inspect_good: "mark inspected stock as good",
      inspect_damaged: "mark inspected stock as damaged", reserve: "reserve", release: "release reservation",
      sale: "record a sale",
    };
    if (!window.confirm("Confirm: " + actionLabels[action] + " " + quantity + " unit(s) of " + product.name + "?")) return;
    var payload = {
      action: action,
      quantity: quantity,
      reason: App.$("#stock-form").elements.reason.value.trim(),
      idempotency_key: (window.crypto && window.crypto.randomUUID) ? window.crypto.randomUUID() :
        "stock-" + Date.now() + "-" + Math.random().toString(16).slice(2),
    };
    var variationId = App.$("#stock-variation").value;
    if (variationId) payload.variation_id = Number(variationId);
    if (product.variation_count && !variationId) {
      App.showAlert(stockAlert, "error", "Select a variation for this product.");
      return;
    }
    var result = await App.request("/product/" + product.id + "/stock", { auth: true, body: payload });
    if (!result.ok) {
      App.showAlert(stockAlert, "error", errorMessage(result));
      return;
    }
    App.$("#stock-form").elements.quantity.value = "";
    App.$("#stock-form").elements.reason.value = "";
    closeDialog("stock-dialog");
    showMessage("ok", "Stock updated. Available: " + result.data.stock.available +
      " · Physical: " + result.data.stock.physical + ".");
    await loadProducts();
  }

  async function submitPrice(event) {
    event.preventDefault();
    var priceAlert = App.$("#price-form-alert");
    var productId = App.$("#price-product").value;
    var product = productCache[productId];
    if (!product) {
      App.showAlert(priceAlert, "error", "Product not found. Close and try again.");
      return;
    }
    var sellingPrice = Number(App.$("#price-form").elements.selling_price.value);
    if (!Number.isFinite(sellingPrice) || sellingPrice < 0) {
      App.showAlert(priceAlert, "error", "Enter a valid selling price.");
      return;
    }
    var result = await App.request("/product/" + product.id, {
      auth: true,
      method: "PATCH",
      body: { selling_price: sellingPrice },
    });
    if (!result.ok) {
      App.showAlert(priceAlert, "error", errorMessage(result));
      return;
    }
    closeDialog("price-dialog");
    showMessage("ok", "Price updated for " + product.name + ".");
    await loadProducts();
  }

  function reportPieSegments(summary) {
    return [
      { key: "available", label: "Available", value: Number(summary.available_stock) || 0, color: "#1b7f3b" },
      { key: "reserved", label: "Reserved", value: Number(summary.reserved_stock) || 0, color: "#7c5cfc" },
      { key: "damaged", label: "Damaged", value: Number(summary.damaged_stock) || 0, color: "#e39b2c" },
      { key: "missing", label: "Missing", value: Number(summary.missing_stock) || 0, color: "#c62828" },
    ];
  }

  function renderReportPie(summary, value) {
    var container = App.$("#report-summary");
    container.innerHTML = "";
    var segments = reportPieSegments(summary);
    var total = segments.reduce(function (sum, item) { return sum + item.value; }, 0);
    var chart = element("div", "report-pie-layout");
    var visual = element("div", "report-pie-visual");
    var pie = element("div", "report-pie");
    pie.setAttribute("role", "img");
    pie.setAttribute(
      "aria-label",
      total
        ? "Stock mix: " + segments.map(function (item) {
          return item.label + " " + formatNumber(item.value);
        }).join(", ")
        : "No stock recorded"
    );

    if (total > 0) {
      var stops = [];
      var cursor = 0;
      segments.forEach(function (item) {
        if (!item.value) return;
        var start = (cursor / total) * 100;
        cursor += item.value;
        var end = (cursor / total) * 100;
        stops.push(item.color + " " + start.toFixed(2) + "% " + end.toFixed(2) + "%");
      });
      pie.style.background = "conic-gradient(" + stops.join(", ") + ")";
    } else {
      pie.classList.add("is-empty");
    }

    var center = element("div", "report-pie-center");
    center.appendChild(element("strong", "", formatNumber(summary.physical_stock || 0)));
    center.appendChild(element("span", "", "Physical"));
    pie.appendChild(center);
    visual.appendChild(pie);
    chart.appendChild(visual);

    var side = element("div", "report-pie-side");
    var legend = element("ul", "report-pie-legend");
    segments.forEach(function (item) {
      var row = element("li", "report-pie-legend-item");
      var swatch = element("span", "report-pie-swatch");
      swatch.style.background = item.color;
      row.appendChild(swatch);
      var copy = element("div", "report-pie-legend-copy");
      copy.appendChild(element("span", "report-pie-legend-label", item.label));
      copy.appendChild(element("strong", "", formatNumber(item.value)));
      if (total > 0) {
        copy.appendChild(element("span", "hint", Math.round((item.value / total) * 100) + "%"));
      }
      row.appendChild(copy);
      legend.appendChild(row);
    });
    side.appendChild(legend);

    var facts = element("div", "report-pie-facts");
    [
      ["Total products", formatNumber(summary.total_products)],
      ["Estimated stock cost", text(value.total_stock_cost)],
      ["Available selling value", text(value.available_selling_value)],
      ["Items missing cost", formatNumber(value.excluded_stock_items_missing_cost)],
    ].forEach(function (item) {
      var fact = element("div", "report-pie-fact");
      fact.appendChild(element("span", "hint", item[0]));
      fact.appendChild(element("strong", "", item[1]));
      facts.appendChild(fact);
    });
    side.appendChild(facts);
    chart.appendChild(side);
    container.appendChild(chart);
  }

  function setReportDownloadMenuOpen(open) {
    var menu = App.$("#report-download-menu");
    var button = App.$("#report-download-btn");
    if (!menu || !button) return;
    menu.hidden = !open;
    button.setAttribute("aria-expanded", String(open));
  }

  function reportSeeAllLabel() {
    var count = reportProducts.length;
    return count
      ? ("See all products (" + formatNumber(count) + ")")
      : "See all products";
  }

  function setReportProductsVisible(visible) {
    reportProductsVisible = Boolean(visible);
    var wrap = App.$("#report-table-wrap");
    var button = App.$("#report-see-all-btn");
    if (wrap) wrap.hidden = !reportProductsVisible;
    if (button) {
      button.setAttribute("aria-expanded", String(reportProductsVisible));
      button.textContent = reportProductsVisible ? "Hide products" : reportSeeAllLabel();
    }
    if (reportProductsVisible) renderReportProducts();
  }

  function renderReportProducts() {
    var tbody = App.$("#report-table-body");
    if (!tbody) return;
    tbody.innerHTML = "";
    if (!reportProducts.length) {
      var emptyRow = document.createElement("tr");
      var emptyCell = document.createElement("td");
      emptyCell.colSpan = 8;
      emptyCell.className = "empty-state";
      emptyCell.textContent = "No products in this report.";
      emptyRow.appendChild(emptyCell);
      tbody.appendChild(emptyRow);
      return;
    }
    reportProducts.forEach(function (product) {
      var row = document.createElement("tr");
      addCell(row, product.name);
      addCell(row, product.sku);
      addCell(row, product.stock.physical);
      addCell(row, product.stock.available);
      addCell(row, product.stock.reserved);
      addCell(row, product.stock.damaged);
      addCell(row, product.stock.missing);
      var status = document.createElement("td");
      status.appendChild(statusBadge(product.stock_status));
      row.appendChild(status);
      row.tabIndex = 0;
      row.className = "report-product-row";
      row.addEventListener("click", function () {
        closeDialog("report-dialog");
        loadDetails(product.id);
      });
      row.addEventListener("keydown", function (event) {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          closeDialog("report-dialog");
          loadDetails(product.id);
        }
      });
      tbody.appendChild(row);
    });
  }

  async function loadReport() {
    var result = await App.request("/product/report", { auth: true });
    if (!result.ok) {
      showMessage("error", errorMessage(result));
      return false;
    }
    var report = result.data;
    reportProducts = report.products || [];
    setReportDownloadMenuOpen(false);
    setReportProductsVisible(false);
    App.$("#report-table-body").innerHTML = "";
    renderReportPie(report.summary || {}, report.estimated_stock_value || {});
    return true;
  }

  async function downloadFile(path) {
    var result = await App.download(path);
    if (!result.ok) {
      showMessage("error", errorMessage(result));
      return;
    }
    var url = URL.createObjectURL(result.blob);
    var link = element("a");
    link.href = url;
    link.download = result.filename || "inventory-report";
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  function importFormData() {
    var data = new FormData();
    data.append("file", importFile);
    return data;
  }

  function setImportFile(file) {
    if (!file) return;
    var extension = file.name.split(".").pop().toLowerCase();
    if (!["csv", "xlsx"].includes(extension)) {
      App.showAlert(App.$("#import-alert"), "error", "Choose a CSV or XLSX file.");
      return;
    }
    if (file.size > 10 * 1024 * 1024) {
      App.showAlert(App.$("#import-alert"), "error", "The selected file is larger than 10 MB.");
      return;
    }
    importFile = file;
    importCanCommit = false;
    App.hideAlert(App.$("#import-alert"));
    App.$("#import-file-name").textContent = file.name + " · " + formatNumber(file.size / 1024) + " KB";
    App.$("#preview-import-btn").disabled = false;
    App.$("#commit-import-btn").disabled = true;
    App.$("#import-preview").hidden = true;
  }

  function renderImportPreview(data) {
    var container = App.$("#import-preview");
    container.innerHTML = "";
    container.hidden = false;
    [
      ["Rows detected", data.rows_detected],
      ["Valid rows", data.valid_rows],
      ["Invalid rows", data.invalid_rows],
      ["Products ready", data.products_ready_to_import],
      ["Variations", data.variations_detected],
    ].forEach(function (item) {
      var box = element("div", "import-count");
      box.appendChild(element("span", "hint", item[0]));
      box.appendChild(element("strong", "", formatNumber(item[1])));
      container.appendChild(box);
    });
    if (data.errors && data.errors.length) {
      var errors = element("ul", "import-errors");
      data.errors.forEach(function (entry) {
        errors.appendChild(element("li", "", "Row " + text(entry.row) + ": " + entry.errors.join("; ")));
      });
      container.appendChild(errors);
      App.$("#commit-import-btn").disabled = true;
      importCanCommit = false;
    } else {
      container.appendChild(element("p", "hint", "No errors found. Existing products and stock will not be overwritten."));
      App.$("#commit-import-btn").disabled = !data.can_import;
      importCanCommit = !!data.can_import;
    }
  }

  async function previewImport() {
    if (!importFile) return;
    App.hideAlert(App.$("#import-alert"));
    App.$("#preview-import-btn").disabled = true;
    var result = await App.requestUpload("/product/import/preview", importFormData());
    App.$("#preview-import-btn").disabled = false;
    if (!result.ok) {
      App.showAlert(App.$("#import-alert"), "error", errorMessage(result));
      return;
    }
    renderImportPreview(result.data);
  }

  async function commitImport() {
    if (!importFile || !importCanCommit) return;
    if (!window.confirm("Import these products and their initial stock? This action cannot be undone.")) return;
    App.$("#commit-import-btn").disabled = true;
    var result = await App.requestUpload("/product/import/commit", importFormData());
    if (!result.ok) {
      App.showAlert(App.$("#import-alert"), "error", errorMessage(result));
      App.$("#commit-import-btn").disabled = false;
      return;
    }
    closeDialog("import-dialog");
    showMessage("ok", result.data.imported_products + " product(s) imported; " +
      result.data.variations_created + " variation(s) created.");
    currentPage = 1;
    await loadProducts();
  }

  function openImportDialog() {
    if (!setupComplete) {
      showMessage("error", "Complete your store setup before importing products.");
      return;
    }
    importFile = null;
    importCanCommit = false;
    App.$("#import-file").value = "";
    App.$("#import-file-name").textContent = "Maximum file size: 10 MB";
    App.$("#preview-import-btn").disabled = true;
    App.$("#commit-import-btn").disabled = true;
    App.$("#import-preview").hidden = true;
    App.$("#import-preview").innerHTML = "";
    App.hideAlert(App.$("#import-alert"));
    openDialog("import-dialog");
  }

  async function lookupBarcode(value) {
    var result = await App.request("/product/barcode/" + encodeURIComponent(value), { auth: true });
    if (!result.ok) {
      App.showAlert(App.$("#barcode-alert"), "error", errorMessage(result));
      return;
    }
    closeDialog("barcode-dialog");
    var product = result.data.product;
    if (result.data.variation) {
      showMessage("ok", "Found " + product.name + " · " +
        result.data.variation.name + ": " + result.data.variation.value + ".");
    } else {
      showMessage("ok", "Found " + product.name + ".");
    }
    await loadDetails(product.id);
  }

  function applyFilters() {
    currentPage = 1;
    delete form.dataset.hasVariations;
    delete form.dataset.stockMetric;
    syncFilterControls();
    loadProducts();
  }

  function resetFilters() {
    form.reset();
    delete form.dataset.hasVariations;
    delete form.dataset.stockMetric;
    var searchInput = App.$("#product-search-input");
    if (searchInput) searchInput.value = "";
    applyFilters();
  }

  async function submitBulkEdit(event) {
    event.preventDefault();
    var ids = Object.keys(selectedProductIds).map(Number);
    if (!ids.length || ids.length > 100) {
      App.showAlert(App.$("#bulk-edit-alert"), "error",
        ids.length ? "Select no more than 100 products." : "Select at least one product.");
      return;
    }
    var bulkForm = App.$("#bulk-edit-form");
    var payload = { product_ids: ids };
    var categoryId = bulkForm.elements.category_id.value;
    if (categoryId) payload.category_id = categoryId === "__none__" ? null : Number(categoryId);
    var productType = bulkForm.elements.product_type.value.trim();
    if (productType) payload.product_type = productType;
    var lowStockAlert = bulkForm.elements.low_stock_alert.value;
    if (lowStockAlert !== "") payload.low_stock_alert = Number(lowStockAlert);
    if (Object.keys(payload).length === 1) {
      App.showAlert(App.$("#bulk-edit-alert"), "error", "Choose at least one field to update.");
      return;
    }

    var button = bulkForm.querySelector('[type="submit"]');
    button.disabled = true;
    var result = await App.request("/product/bulk-update", {
      auth: true, method: "PATCH", body: payload,
    });
    button.disabled = false;
    if (!result.ok) {
      App.showAlert(App.$("#bulk-edit-alert"), "error", errorMessage(result));
      return;
    }
    selectedProductIds = {};
    bulkForm.reset();
    closeDialog("bulk-edit-dialog");
    showMessage("ok", result.data.message || "Selected products updated.");
    await loadProducts();
  }

  function bindEvents() {
    App.$("#add-product-btn").addEventListener("click", openNewProduct);
    App.$("#product-measurement-template").addEventListener("change", function (event) {
      if (event.target.value === "custom") {
        ["weight", "length", "width", "height"].forEach(function (key) {
          productForm.elements["shipping_" + key].value = "";
        });
        syncMeasurementTemplateVisibility();
        return;
      }
      var index = Number(event.target.value.split(":")[1]);
      var template = measurementTemplates[index];
      if (!template) return;
      ["weight", "length", "width", "height"].forEach(function (key) {
        productForm.elements["shipping_" + key].value = template.measurements["shipping_" + key] || "";
      });
      syncMeasurementTemplateVisibility();
    });
    App.$("#save-measurement-template-btn").addEventListener("click", saveMeasurementTemplate);
    App.$("#product-image-upload-btn").addEventListener("click", function () {
      App.$("#product-image-file").click();
    });
    App.$("#product-image-file").addEventListener("change", function (event) {
      uploadProductImage(event.target.files[0] || null);
    });
    App.$("#product-image-url").addEventListener("focus", function () {
      setProductImageGuideVisible(true);
    });
    App.$("#product-image-url").addEventListener("click", function () {
      setProductImageGuideVisible(true);
    });
    App.$("#product-image-url").addEventListener("blur", function () {
      setTimeout(function () {
        var active = document.activeElement;
        var box = App.$("#product-image-input");
        if (box && active && box.contains(active)) return;
        setProductImageGuideVisible(false);
      }, 0);
    });
    App.$("#product-image-url").addEventListener("input", function (event) {
      setProductImageStatus("");
      syncProductImagePreview(event.target.value);
    });
    App.$("#product-image-clear-btn").addEventListener("click", function () {
      productForm.elements.image_url.value = "";
      App.$("#product-image-file").value = "";
      setProductImageStatus("");
      syncProductImagePreview("");
    });
    App.$("#product-library-open-btn").addEventListener("click", function () {
      var panel = App.$("#product-image-library-panel");
      setProductLibraryOpen(panel.hidden);
    });
    App.$("#product-library-close-btn").addEventListener("click", function () {
      setProductLibraryOpen(false);
    });
    App.$("#product-library-search-btn").addEventListener("click", function () {
      filterProductLibrary(App.$("#product-library-search-input").value);
    });
    App.$("#product-library-search-input").addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        filterProductLibrary(event.target.value);
      }
    });
    App.$("#product-library-search-input").addEventListener("input", function (event) {
      filterProductLibrary(event.target.value);
    });
    App.$("#product-image-library").addEventListener("click", function (event) {
      var option = event.target.closest(".product-library-option");
      if (!option || !App.$("#product-image-library").contains(option) || option.hidden) return;
      selectLibraryImage(option.getAttribute("data-image-url") || "");
    });
    App.$("#import-open-btn").addEventListener("click", openImportDialog);
    App.$("#export-products-btn").addEventListener("click", function (event) {
      event.stopPropagation();
      var menu = App.$("#export-products-menu");
      menu.hidden = !menu.hidden;
      App.$("#export-products-btn").setAttribute("aria-expanded", String(!menu.hidden));
    });
    App.$("#export-products-csv").addEventListener("click", function () {
      downloadFile("/product/export?format=csv");
    });
    App.$("#export-products-xlsx").addEventListener("click", function () {
      downloadFile("/product/export?format=xlsx");
    });
    App.$("#download-product-barcodes").addEventListener("click", function () {
      downloadFile("/product/barcodes/download");
    });
    App.$("#export-products-menu").addEventListener("click", function () {
      App.$("#export-products-menu").hidden = true;
      App.$("#export-products-btn").setAttribute("aria-expanded", "false");
    });
    document.addEventListener("click", function (event) {
      var menu = App.$("#export-products-menu");
      if (menu && !menu.hidden && !menu.contains(event.target) && !App.$("#export-products-btn").contains(event.target)) {
        menu.hidden = true;
        App.$("#export-products-btn").setAttribute("aria-expanded", "false");
      }
    });
    App.$("#filter-open-btn").addEventListener("click", function () {
      openDialog("filter-dialog");
    });
    App.$("#reset-filters-btn").addEventListener("click", function () {
      resetFilters();
      closeDialog("filter-dialog");
    });
    function focusBarcodeInput() {
      var input = App.$("#barcode-input");
      if (!input) return;
      input.focus({ preventScroll: true });
      if (typeof input.select === "function") input.select();
    }

    App.$("#scan-open-btn").addEventListener("click", function () {
      App.hideAlert(App.$("#barcode-alert"));
      App.$("#barcode-form").reset();
      openDialog("barcode-dialog");
      requestAnimationFrame(function () {
        focusBarcodeInput();
        setTimeout(focusBarcodeInput, 40);
      });
    });
    App.$("#barcode-dialog").addEventListener("close", function () {
      App.$("#barcode-form").reset();
      App.hideAlert(App.$("#barcode-alert"));
    });
    App.$("#report-open-btn").addEventListener("click", async function () {
      var loaded = await loadReport();
      if (loaded) openDialog("report-dialog");
    });
    App.$("#report-see-all-btn").addEventListener("click", function () {
      setReportProductsVisible(!reportProductsVisible);
    });
    App.$("#report-download-btn").addEventListener("click", function (event) {
      event.stopPropagation();
      var open = App.$("#report-download-menu").hidden;
      setReportDownloadMenuOpen(open);
    });
    App.$("#report-download-menu").addEventListener("click", function () {
      setReportDownloadMenuOpen(false);
    });
    App.$("#report-dialog").addEventListener("close", function () {
      setReportDownloadMenuOpen(false);
      setReportProductsVisible(false);
    });
    document.addEventListener("click", function (event) {
      var menu = App.$("#report-download-menu");
      var button = App.$("#report-download-btn");
      if (!menu || menu.hidden || !button) return;
      if (button.contains(event.target) || menu.contains(event.target)) return;
      setReportDownloadMenuOpen(false);
    });
    App.$("#stock-form").addEventListener("submit", submitStock);
    App.$("#price-form").addEventListener("submit", submitPrice);
    App.$("#add-variation-row").addEventListener("click", renderVariationEditor);
    App.$("#new-category-btn").addEventListener("click", function () {
      App.$("#category-form").reset();
      App.hideAlert(App.$("#category-alert"));
      openDialog("category-dialog");
      App.$("#category-form").elements.name.focus();
    });
    App.$("#category-form").addEventListener("submit", addCategory);
    App.$("#product-search-input").addEventListener("input", function (event) {
      form.elements.search.value = event.target.value;
      clearTimeout(debounce);
      debounce = setTimeout(applyFilters, 250);
    });
    App.$("#product-filters").addEventListener("submit", function (event) {
      event.preventDefault();
      var searchInput = App.$("#product-search-input");
      if (searchInput) searchInput.value = form.elements.search.value;
      applyFilters();
      closeDialog("filter-dialog");
    });
    document.querySelectorAll(".view-btn").forEach(function (button) {
      button.addEventListener("click", function () {
        setView(button.getAttribute("data-view"));
      });
    });
    App.$("#select-visible-products").addEventListener("change", function (event) {
      products.forEach(function (product) {
        if (event.target.checked) selectedProductIds[product.id] = true;
        else delete selectedProductIds[product.id];
      });
      document.querySelectorAll(".product-select-input").forEach(function (checkbox) {
        checkbox.checked = event.target.checked;
      });
      renderSelectionControls();
    });
    App.$("#clear-product-selection-btn").addEventListener("click", function () {
      selectedProductIds = {};
      document.querySelectorAll(".product-select-input").forEach(function (checkbox) {
        checkbox.checked = false;
      });
      renderSelectionControls();
    });
    App.$("#bulk-edit-open-btn").addEventListener("click", function () {
      App.$("#bulk-edit-form").reset();
      App.$("#bulk-edit-count").textContent = Object.keys(selectedProductIds).length;
      App.hideAlert(App.$("#bulk-edit-alert"));
      openDialog("bulk-edit-dialog");
    });
    App.$("#bulk-edit-form").addEventListener("submit", submitBulkEdit);
    App.$("#bulk-delete-products-btn").addEventListener("click", deleteSelectedProducts);
    App.$("#clear-filter-btn").addEventListener("click", resetFilters);
    App.$("#previous-page-btn").addEventListener("click", function () {
      if (currentPage > 1) { currentPage -= 1; loadProducts(); }
    });
    App.$("#next-page-btn").addEventListener("click", function () {
      if (currentPage < totalPages) { currentPage += 1; loadProducts(); }
    });
    App.$("#import-file").addEventListener("change", function (event) {
      setImportFile(event.target.files[0] || null);
    });
    var uploadArea = App.$(".upload-area");
    ["dragenter", "dragover"].forEach(function (name) {
      uploadArea.addEventListener(name, function (event) {
        event.preventDefault();
        uploadArea.classList.add("upload-hover");
      });
    });
    ["dragleave", "drop"].forEach(function (name) {
      uploadArea.addEventListener(name, function (event) {
        event.preventDefault();
        uploadArea.classList.remove("upload-hover");
      });
    });
    uploadArea.addEventListener("drop", function (event) {
      setImportFile(event.dataTransfer.files[0]);
    });
    App.$("#preview-import-btn").addEventListener("click", previewImport);
    App.$("#commit-import-btn").addEventListener("click", commitImport);
    App.$("#template-csv-btn").addEventListener("click", function () {
      downloadFile("/product/import/template?format=csv");
    });
    App.$("#template-xlsx-btn").addEventListener("click", function () {
      downloadFile("/product/import/template?format=xlsx");
    });
    App.$("#export-report-csv").addEventListener("click", function () {
      downloadFile("/product/report?format=csv");
    });
    App.$("#export-report-xlsx").addEventListener("click", function () {
      downloadFile("/product/report?format=xlsx");
    });
    App.$("#export-movements-csv").addEventListener("click", function () {
      downloadFile("/product/report/movements?format=csv");
    });
    App.$("#export-movements-xlsx").addEventListener("click", function () {
      downloadFile("/product/report/movements?format=xlsx");
    });
    App.$("#print-report-btn").addEventListener("click", function () { window.print(); });
    App.$("#barcode-form").addEventListener("submit", function (event) {
      event.preventDefault();
      lookupBarcode(App.$("#barcode-form").elements.barcode.value.trim());
    });
    document.querySelectorAll("[data-close-dialog]").forEach(function (button) {
      button.addEventListener("click", function () { closeDialog(button.dataset.closeDialog); });
    });
    document.querySelectorAll("dialog").forEach(function (dialog) {
      dialog.addEventListener("click", function (event) {
        if (event.target === dialog) dialog.close();
      });
      dialog.addEventListener("close", syncBodyScrollLock);
      dialog.addEventListener("cancel", function () {
        setTimeout(syncBodyScrollLock, 0);
      });
    });
  }

  async function init() {
    if (!(await App.requireAuth())) return;
    bindEvents();
    applyViewMode();
    var account = await App.request("/auth/me", { auth: true });
    if (!account.ok) {
      App.clearToken();
      window.location.href = "/login?next=%2Fproducts";
      return;
    }
    document.querySelector("[data-protected-page]").hidden = false;
    var productSearch = new URLSearchParams(window.location.search).get("search");
    if (productSearch) {
      form.elements.search.value = productSearch;
      App.$("#product-search-input").value = productSearch;
    }
    var store = account.data.store;
    if (!store) {
      showSetupNotice(["store"]);
      showMessage("error", "No store is connected to this account.");
      return;
    }
    if (store.setup_missing && store.setup_missing.length) showSetupNotice(store.setup_missing);
    else clearSetupNotice();
    if (!(await loadCategories())) return;
    await loadProducts();
  }

  init();
})();
