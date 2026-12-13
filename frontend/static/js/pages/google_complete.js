(function () {
  var form = App.$("#google-form");
  var alertEl = App.$("#alert");
  var pending = null;
  try { pending = JSON.parse(App.load("google_signup")); } catch (e) { /* none */ }

  if (!pending || !pending.token) {
    App.showAlert(alertEl, "error", "Your Google sign-up session is missing or expired. Please sign in with Google again.");
    form.hidden = true;
    return;
  }
  form.name.value = pending.name || "";
  form.email.value = pending.email || "";
  App.loadStoreTypes(form.store_type_id);

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    App.clearFieldErrors(form);
    App.hideAlert(alertEl);
    var body = App.formObject(form);
    delete body.email; // the server takes the email from the signed token
    body.signup_token = pending.token;
    if (body.store_type_id) body.store_type_id = Number(body.store_type_id);

    App.withBusy(form, async function () {
      var res = await App.request("/auth/google/complete", { body: body });
      if (res.status === 201) {
        App.store("google_signup", null);
        App.store("pending_phone", res.data.number);
        window.location.href = "/verify-phone";
      } else {
        App.reportError(form, alertEl, res);
      }
    });
  });
})();
