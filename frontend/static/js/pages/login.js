(function () {
  var form = App.$("#login-form");
  var alertEl = App.$("#alert");

  // already signed in? skip the form
  if (App.getToken()) window.location.href = "/dashboard";

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    App.clearFieldErrors(form);
    App.hideAlert(alertEl);
    App.withBusy(form, async function () {
      var res = await App.request("/auth/login", {
        body: { identifier: form.identifier.value.trim(), password: form.password.value },
      });
      if (res.ok) {
        App.finishLogin(res.data, "/dashboard");
      } else if (res.status === 403 && res.data.needs_phone_verification) {
        App.store("pending_phone", res.data.number);
        window.location.href = "/verify-phone";
      } else {
        App.reportError(form, alertEl, res);
      }
    });
  });

  App.initGoogle(App.$("#google-btn"), function (cred) {
    App.handleGoogleCredential(cred, alertEl);
  });
})();
