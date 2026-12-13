(function () {
  var form = App.$("#payment-form");
  var alertEl = App.$("#alert");
  var result = App.$("#result");

  async function init() {
    if (!(await App.requireAuth())) return;

    var plansRes = await App.request("/subscription/plans");
    var sel = form.plan_id;
    sel.innerHTML = '<option value="">Select a plan…</option>';
    (plansRes.data.plans || []).forEach(function (p) {
      var o = document.createElement("option");
      o.value = p.id;
      o.textContent = p.name + " – ₹" + Number(p.price) + (p.trial_available ? " (trial available)" : "");
      sel.appendChild(o);
    });
    var wanted = new URLSearchParams(location.search).get("plan");
    if (wanted) sel.value = wanted;

    // prefill contact details from the account
    var me = await App.request("/auth/me", { auth: true });
    if (me.ok) {
      form.email.value = me.data.seller.email || "";
      form.phone.value = me.data.seller.number || "";
    }
  }
  init();

  form.addEventListener("submit", function (e) {
    e.preventDefault();
    App.clearFieldErrors(form);
    App.hideAlert(alertEl);
    App.withBusy(form, async function () {
      var res = await App.request("/subscription/payment-setup", {
        auth: true,
        body: {
          plan_id: form.plan_id.value ? Number(form.plan_id.value) : null,
          email: form.email.value.trim(),
          phone: form.phone.value.trim(),
        },
      });
      if (!res.ok) { App.reportError(form, alertEl, res); return; }

      form.hidden = true;
      var dl = App.$("#result-list");
      dl.innerHTML = "";
      [["Plan", res.data.plan],
       ["Trial", res.data.is_trial ? "Yes" : "No"],
       ["Amount due now", "₹" + res.data.amount_due],
       ["Subscription #", res.data.subscription_id]].forEach(function (row) {
        var dt = document.createElement("dt"); dt.textContent = row[0];
        var dd = document.createElement("dd"); dd.textContent = row[1];
        dl.appendChild(dt); dl.appendChild(dd);
      });
      result.hidden = false;
    });
  });
})();
