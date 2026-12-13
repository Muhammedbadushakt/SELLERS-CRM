(function () {
  var form = App.$("#reset-form");
  var alertEl = App.$("#alert");
  var email = new URLSearchParams(location.search).get("email");
  if (email) form.email.value = email;
  App.showAlert(alertEl, "info", "If that email is registered, a code is on its way. It expires in 10 minutes.");
  if (!email) App.hideAlert(alertEl);

  form.otp.addEventListener("input", function () { form.otp.value = form.otp.value.replace(/\D/g, ""); });

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    App.clearFieldErrors(form);
    App.hideAlert(alertEl);
    App.withBusy(form, async function () {
      var res = await App.request("/auth/reset-password", {
        body: { email: form.email.value.trim(), otp: form.otp.value, new_password: form.new_password.value },
      });
      if (res.ok) {
        App.showAlert(alertEl, "ok", "Password updated. Redirecting to log in…");
        form.hidden = true;
        setTimeout(function () { window.location.href = "/login"; }, 1500);
      } else {
        App.reportError(form, alertEl, res);
      }
    });
  });
})();
