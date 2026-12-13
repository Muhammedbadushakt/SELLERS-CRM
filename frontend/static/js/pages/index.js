(function () {
  var url = document.getElementById("api-url");
  var box = document.getElementById("health");
  url.textContent = window.APP_CONFIG.apiBase;
  App.request("/health").then(function (res) {
    if (res.ok) App.showAlert(box, "ok", "Backend is reachable.");
    else App.showAlert(box, "error", (res.data && res.data.error) || "Backend is not reachable.");
  });
})();
