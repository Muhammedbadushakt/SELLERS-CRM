(function () {
  "use strict";

  var alertEl = App.$("#notifications-alert");
  var page = App.$(".notifications-page");
  var listEl = App.$("#notifications-list");
  var countEl = App.$("#notifications-count");
  var category = "";
  var unreadOnly = false;
  var currentPage = 1;
  var totalPages = 1;

  function showError(message) {
    App.showAlert(alertEl, "error", message);
  }

  function severityClass(severity) {
    if (severity === "action_required") return "status-out";
    if (severity === "warning") return "status-low";
    return "status-inspection";
  }

  function categoryLabel(value) {
    return ({
      inventory: "Inventory",
      order: "Orders",
      whatsapp: "WhatsApp",
      communication: "Messages",
    })[value] || value;
  }

  function formatWhen(iso) {
    if (!iso) return "";
    try {
      return new Date(iso).toLocaleString();
    } catch (e) {
      return iso;
    }
  }

  function query() {
    var params = new URLSearchParams();
    params.set("page", String(currentPage));
    params.set("per_page", "25");
    if (category) params.set("category", category);
    if (unreadOnly) params.set("unread_only", "true");
    return params.toString();
  }

  function renderEmpty() {
    var empty = document.createElement("p");
    empty.className = "attention-clear";
    empty.textContent = unreadOnly
      ? "No unread notifications."
      : "You are all caught up. New inventory, order, WhatsApp, and message alerts will appear here.";
    listEl.appendChild(empty);
  }

  function renderList(notifications) {
    listEl.replaceChildren();
    if (!notifications.length) {
      renderEmpty();
      return;
    }
    notifications.forEach(function (item) {
      var row = document.createElement("article");
      row.className = "notification-item" + (item.read ? " is-read" : "");
      row.dataset.id = item.id;

      var main = document.createElement("div");
      main.className = "notification-main";

      var title = document.createElement("strong");
      title.textContent = item.title;
      main.appendChild(title);

      var body = document.createElement("p");
      body.className = "hint";
      body.textContent = item.body || "";
      main.appendChild(body);

      var meta = document.createElement("p");
      meta.className = "notification-meta";
      meta.textContent = categoryLabel(item.category) + " · " + formatWhen(item.occurred_at);
      main.appendChild(meta);

      var actions = document.createElement("div");
      actions.className = "notification-actions";

      var badge = document.createElement("span");
      badge.className = "status-badge " + severityClass(item.severity);
      badge.textContent = item.read ? "Read" : "Unread";
      actions.appendChild(badge);

      if (item.href) {
        var open = document.createElement("a");
        open.className = "btn btn-small btn-ghost";
        open.href = item.href;
        open.textContent = "Open";
        actions.appendChild(open);
      }

      if (!item.read) {
        var mark = document.createElement("button");
        mark.type = "button";
        mark.className = "btn btn-small";
        mark.textContent = "Mark read";
        mark.addEventListener("click", function () {
          markOne(item.id);
        });
        actions.appendChild(mark);
      }

      row.appendChild(main);
      row.appendChild(actions);
      listEl.appendChild(row);
    });
  }

  function updatePagination(pagination, summary) {
    var pager = App.$("#notifications-pagination");
    currentPage = pagination.page || 1;
    totalPages = pagination.pages || 1;
    var total = pagination.total || 0;
    countEl.textContent = total
      ? (total + " shown · " + (summary.unread_count || 0) + " unread overall")
      : "No notifications match these filters.";
    pager.hidden = totalPages <= 1;
    App.$("#notifications-page-label").textContent = "Page " + currentPage + " of " + totalPages;
    App.$("#notifications-prev").disabled = currentPage <= 1;
    App.$("#notifications-next").disabled = currentPage >= totalPages;
    if (typeof App.setNotificationBadge === "function") {
      App.setNotificationBadge(summary.unread_count || 0);
    }
  }

  async function loadNotifications() {
    var result = await App.request("/notifications/?" + query(), { auth: true });
    if (!result.ok) {
      showError(result.data.error || "Could not load notifications.");
      return;
    }
    App.hideAlert(alertEl);
    renderList(result.data.notifications || []);
    updatePagination(result.data.pagination || {}, result.data.summary || {});
  }

  async function markOne(id) {
    var result = await App.request("/notifications/mark-read", {
      auth: true,
      body: { id: id },
    });
    if (!result.ok) {
      showError(result.data.error || "Could not mark notification as read.");
      return;
    }
    await loadNotifications();
  }

  async function markAll() {
    var body = {};
    if (category) body.category = category;
    var result = await App.request("/notifications/mark-all-read", {
      auth: true,
      body: body,
    });
    if (!result.ok) {
      showError(result.data.error || "Could not mark notifications as read.");
      return;
    }
    await loadNotifications();
  }

  function bindFilters() {
    document.querySelectorAll(".notifications-filters .chip").forEach(function (btn) {
      btn.addEventListener("click", function () {
        category = btn.getAttribute("data-category") || "";
        document.querySelectorAll(".notifications-filters .chip").forEach(function (other) {
          var on = other === btn;
          other.classList.toggle("active", on);
          other.setAttribute("aria-selected", on ? "true" : "false");
        });
        currentPage = 1;
        loadNotifications();
      });
    });
    App.$("#notifications-unread-only").addEventListener("change", function (event) {
      unreadOnly = !!event.target.checked;
      currentPage = 1;
      loadNotifications();
    });
    App.$("#notifications-refresh-btn").addEventListener("click", loadNotifications);
    App.$("#notifications-mark-all-btn").addEventListener("click", markAll);
    App.$("#notifications-prev").addEventListener("click", function () {
      if (currentPage <= 1) return;
      currentPage -= 1;
      loadNotifications();
    });
    App.$("#notifications-next").addEventListener("click", function () {
      if (currentPage >= totalPages) return;
      currentPage += 1;
      loadNotifications();
    });
  }

  async function init() {
    if (!(await App.requireAuth())) return;
    var account = await App.request("/auth/me", { auth: true });
    if (!account.ok) {
      App.clearToken();
      window.location.href = "/login?next=%2Fnotifications";
      return;
    }
    page.hidden = false;
    if (!account.data.store) {
      App.$("#notifications-store-notice").hidden = false;
      App.$("#notifications-mark-all-btn").disabled = true;
      App.$("#notifications-refresh-btn").disabled = true;
      countEl.textContent = "";
      return;
    }
    bindFilters();
    await loadNotifications();
  }

  init();
})();
