(function () {
  var form = App.$("#register-form");
  var alertEl = App.$("#alert");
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

    var captcha = form.querySelector('[name="cf-turnstile-response"]');
    var body = App.formObject(form);
    body.captcha_token = captcha ? captcha.value : "";
    if (body.store_type_id) body.store_type_id = Number(body.store_type_id);
    if (!body.captcha_token) {
      App.showAlert(alertEl, "error", "Please complete the captcha check first.");
      return;
    }

    App.withBusy(form, async function () {
      try { body.payment_qr_image = await readPaymentQr(); }
      catch (error) { App.showAlert(alertEl, "error", error.message); return; }
      var res = await App.request("/auth/register", { body: body });
      if (res.status === 201) {
        App.store("pending_phone", res.data.number);
        window.location.href = "/verify-phone";
        return;
      }
      App.reportError(form, alertEl, res);
      if (window.turnstile) turnstile.reset(); // captcha tokens are single-use
    });
  });

  App.initGoogle(App.$("#google-btn"), function (cred) {
    App.handleGoogleCredential(cred, alertEl);
  });
})();
