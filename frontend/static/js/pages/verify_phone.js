(function () {
  var form = App.$("#verify-form");
  var alertEl = App.$("#alert");
  var resend = App.$("#resend-btn");
  var phone = new URLSearchParams(location.search).get("number") || App.load("pending_phone");

  if (!phone) {
    App.showAlert(alertEl, "error", "No phone number to verify. Please sign up or log in first.");
    form.hidden = true; resend.hidden = true;
    return;
  }
  App.$("#phone-label").textContent = phone;
  form.number.value = phone;
  App.$("#dev-note").hidden = false;

  var timer = null;
  function cooldown(seconds) {
    clearInterval(timer);
    resend.disabled = true;
    var left = seconds;
    resend.textContent = "Resend in " + left + "s";
    timer = setInterval(function () {
      left -= 1;
      if (left <= 0) { clearInterval(timer); resend.disabled = false; resend.textContent = "Resend code"; }
      else resend.textContent = "Resend in " + left + "s";
    }, 1000);
  }
  cooldown(60); // an OTP was just sent by register/login

  // digits only
  form.otp.addEventListener("input", function () { form.otp.value = form.otp.value.replace(/\D/g, ""); });

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    App.hideAlert(alertEl);
    if (!/^\d{6}$/.test(form.otp.value)) { App.showAlert(alertEl, "error", "Enter the 6-digit code."); return; }
    App.withBusy(form, async function () {
      var res = await App.request("/auth/verify-phone", { body: { number: phone, otp: form.otp.value } });
      if (res.ok) {
        App.store("pending_phone", null);
        App.setToken(res.data.access_token);
        window.location.href = "/plans";
      } else {
        App.showAlert(alertEl, "error", res.data.error || "Verification failed.");
        form.otp.select();
      }
    });
  });

  resend.addEventListener("click", async function () {
    App.hideAlert(alertEl);
    resend.disabled = true;
    var res = await App.request("/auth/resend-phone-otp", { body: { number: phone } });
    if (res.ok) { App.showAlert(alertEl, "ok", "A new code has been sent."); cooldown(60); }
    else { App.showAlert(alertEl, "error", res.data.error || "Could not resend."); resend.disabled = false; }
  });
})();
