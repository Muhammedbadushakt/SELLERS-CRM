(function () {
  var form = App.$("#forgot-form");
  var alertEl = App.$("#alert");
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    App.clearFieldErrors(form);
    App.hideAlert(alertEl);
    App.withBusy(form, async function () {
      var email = form.email.value.trim();
      var res = await App.request("/auth/forgot-password", { body: { email: email } });
      if (res.ok) {
        // The API answers the same whether or not the email exists.
        window.location.href = "/reset-password?email=" + encodeURIComponent(email);
      } else {
        App.reportError(form, alertEl, res);
      }
    });
  });
})();
