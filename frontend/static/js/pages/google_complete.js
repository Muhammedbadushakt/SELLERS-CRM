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

  function readPaymentQr() {
    var file = App.$("#payment-qr-file").files[0];
    if (!file) return Promise.resolve(null);
    if (!["image/png", "image/jpeg", "image/webp"].includes(file.type) || file.size > 1024 * 1024) {
      return Promise.reject(new Error("Choose a PNG, JPEG, or WebP payment QR image under 1 MB."));
    }
    return new Promise(function (resolve, reject) {
      var reader = new FileReader();
      reader.onload = function () { resolve(reader.result); };
      reader.onerror = function () { reject(new Error("Could not read the selected payment QR image.")); };
      reader.readAsDataURL(file);
    });
  }

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    App.clearFieldErrors(form);
    App.hideAlert(alertEl);
    var body = App.formObject(form);
    delete body.email; // the server takes the email from the signed token
    body.signup_token = pending.token;
    if (body.store_type_id) body.store_type_id = Number(body.store_type_id);

    App.withBusy(form, async function () {
      try { body.payment_qr_image = await readPaymentQr(); }
      catch (error) { App.showAlert(alertEl, "error", error.message); return; }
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
