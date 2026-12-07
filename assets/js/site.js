/* Wordbound Games site script. No trackers, no cookies, no third parties. */

/* ======================================================================
   LAUNCH SWITCH: the only thing to edit when The Last Lexicon goes live.
   - live: false  -> both store buttons say "Coming soon".
   - live: true   -> each store whose URL is filled in becomes a real link;
                     a store with an empty URL keeps saying "Coming soon".
   ====================================================================== */
window.WORDBOUND_SITE = {
  live: true,
  stores: {
    play: "https://play.google.com/store/apps/details?id=com.wordboundgames.lastlexicon",
    appStore: "" /* TODO: App Store URL once Apple assigns the app ID, e.g. https://apps.apple.com/app/id0000000000 */
  },
  notify: "mailto:support@wordboundgames.com?subject=Notify%20me%20when%20The%20Last%20Lexicon%20comes%20to%20iPhone",
  /* "Get notified" form posts here (notify-worker/, saved in Cloudflare D1) */
  notifyEndpoint: "https://api.wordboundgames.com/notify"
};

(function () {
  "use strict";
  var cfg = window.WORDBOUND_SITE;
  document.documentElement.classList.remove("no-js");

  /* store buttons */
  var LABELS = {
    play: { live: "Get it on", name: "Google Play" },
    appStore: { live: "Download on the", name: "the App Store" }
  };
  function storeUrl(key) {
    var url = cfg.stores[key];
    return cfg.live && typeof url === "string" && /^https:\/\//.test(url) ? url : "";
  }
  var liveKeys = [];
  Array.prototype.forEach.call(document.querySelectorAll("[data-store]"), function (el) {
    var key = el.getAttribute("data-store");
    var url = storeUrl(key);
    if (!url || !LABELS[key]) return;
    if (liveKeys.indexOf(key) < 0) liveKeys.push(key);
    var a = document.createElement("a");
    a.className = el.className.replace("is-soon", "is-live");
    a.href = url;
    a.rel = "noopener";
    a.innerHTML = el.innerHTML;
    var small = a.querySelector("small");
    if (small) small.textContent = LABELS[key].live;
    a.setAttribute("aria-label", LABELS[key].live + " " + LABELS[key].name.replace(/^the /, ""));
    el.parentNode.replaceChild(a, el);
  });
  /* "Coming soon" band: say exactly which stores are live */
  var soonTitle = document.getElementById("soon-title");
  var soonLede = document.getElementById("soon-lede");
  if (liveKeys.length && soonTitle) {
    var name = function (k) { return LABELS[k].name; };
    var pending = ["appStore", "play"].filter(function (k) { return liveKeys.indexOf(k) < 0; });
    soonTitle.textContent = "Out now";
    if (soonLede) {
      soonLede.textContent = "on " + liveKeys.map(name).join(" and ") +
        (pending.length ? ". Coming soon to " + pending.map(name).join(" and ") + "." : "");
    }
  }
  Array.prototype.forEach.call(document.querySelectorAll("[data-notify]"), function (el) {
    el.setAttribute("href", cfg.notify);
  });

  /* "Get notified": name + email modal; the mailto link stays as the fallback */
  var dialog = document.getElementById("notify-dialog");
  if (dialog && typeof dialog.showModal === "function" && window.fetch) {
    var form = document.getElementById("notify-form");
    var errorEl = document.getElementById("notify-error");
    var nameInput = document.getElementById("notify-name");
    var emailInput = document.getElementById("notify-email");
    var trapInput = document.getElementById("notify-website");
    var submitBtn = form.querySelector("button[type=submit]");
    var formView = dialog.querySelector(".notify-form-view");
    var doneView = dialog.querySelector(".notify-done-view");
    var opener = null;

    var showError = function (msg) {
      errorEl.textContent = msg;
    };
    var openDialog = function (e) {
      e.preventDefault();
      opener = e.currentTarget;
      formView.hidden = false;
      doneView.hidden = true;
      showError("");
      dialog.showModal();
      nameInput.focus();
    };
    Array.prototype.forEach.call(document.querySelectorAll("[data-notify]"), function (el) {
      el.addEventListener("click", openDialog);
    });
    Array.prototype.forEach.call(dialog.querySelectorAll("[data-close-dialog]"), function (btn) {
      btn.addEventListener("click", function () { dialog.close(); });
    });
    /* click on the dimmed backdrop closes it */
    dialog.addEventListener("click", function (e) {
      if (e.target === dialog) dialog.close();
    });
    dialog.addEventListener("close", function () {
      if (opener) opener.focus();
    });

    form.addEventListener("submit", function (e) {
      e.preventDefault();
      var name = nameInput.value.trim();
      var email = emailInput.value.trim();
      if (!name) { showError("Please enter your name."); nameInput.focus(); return; }
      if (!email || !emailInput.checkValidity()) { showError("Please enter a valid email address."); emailInput.focus(); return; }
      showError("");
      submitBtn.disabled = true;
      submitBtn.textContent = "Sending…";
      fetch(cfg.notifyEndpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name, email: email, website: trapInput.value })
      })
        .then(function (res) {
          return res.json().catch(function () { return {}; }).then(function (body) {
            if (res.ok && body.ok) return;
            var msg = {
              invalid_email: "Please enter a valid email address.",
              invalid_name: "Please enter your name.",
              rate_limited: "Too many tries. Please wait a minute and try again."
            }[body.error];
            var err = new Error(body.error || "http_" + res.status);
            err.userMessage = msg;
            throw err;
          });
        })
        .then(function () {
          document.getElementById("notify-done-text").textContent =
            "Thanks, " + name + ". We'll email " + email + " the day The Last Lexicon launches.";
          formView.hidden = true;
          doneView.hidden = false;
          form.reset();
          document.getElementById("notify-done-title").focus();
        })
        .catch(function (err) {
          showError(err.userMessage || "Something went wrong. Please try again, or email support@wordboundgames.com.");
        })
        .then(function () {
          submitBtn.disabled = false;
          submitBtn.textContent = "Notify me";
        });
    });
  }

  /* mobile nav */
  var toggle = document.querySelector(".nav-toggle");
  var nav = document.getElementById("site-nav");
  if (toggle && nav) {
    toggle.addEventListener("click", function () {
      var open = toggle.getAttribute("aria-expanded") === "true";
      toggle.setAttribute("aria-expanded", String(!open));
      nav.classList.toggle("is-open", !open);
    });
    nav.addEventListener("click", function (e) {
      if (e.target.closest("a")) {
        toggle.setAttribute("aria-expanded", "false");
        nav.classList.remove("is-open");
      }
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && nav.classList.contains("is-open")) {
        toggle.setAttribute("aria-expanded", "false");
        nav.classList.remove("is-open");
        toggle.focus();
      }
    });
  }

  /* "Watch the trailer": scroll to the player and start it */
  var video = document.getElementById("trailer-video");
  Array.prototype.forEach.call(document.querySelectorAll("[data-play-trailer]"), function (btn) {
    btn.addEventListener("click", function (e) {
      if (!video) return;
      e.preventDefault();
      var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      video.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "center" });
      var p = video.play();
      if (p && p.catch) p.catch(function () { /* autoplay refused: the controls are there */ });
      video.focus({ preventScroll: true });
    });
  });
})();
