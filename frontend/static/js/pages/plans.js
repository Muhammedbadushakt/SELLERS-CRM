(function () {
  var box = App.$("#plans");
  var alertEl = App.$("#alert");

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  function durationLabel(days) {
    if (days % 365 === 0) return days / 365 === 1 ? "year" : (days / 365) + " years";
    if (days % 30 === 0) return days === 30 ? "month" : (days / 30) + " months";
    return days + " days";
  }

  App.request("/subscription/plans").then(function (res) {
    box.innerHTML = "";
    if (!res.ok) { App.showAlert(alertEl, "error", res.data.error || "Could not load plans."); return; }
    if (!res.data.plans.length) { box.appendChild(el("p", "hint", "No plans available yet. Run `python run.py` once to seed them.")); return; }

    res.data.plans.forEach(function (p) {
      var card = el("div", "card plan");
      card.appendChild(el("h2", "", p.name));
      var price = el("div", "price", "₹" + Number(p.price).toLocaleString("en-IN"));
      price.appendChild(el("small", "", " / " + durationLabel(p.duration_days)));
      card.appendChild(price);
      if (p.trial_available) card.appendChild(el("span", "badge", "Trial for ₹" + Number(p.trial_amount)));
      var go = el("a", "btn", "Select " + p.name);
      go.href = "/payment-setup?plan=" + encodeURIComponent(p.id);
      card.appendChild(go);
      box.appendChild(card);
    });
  });
})();
