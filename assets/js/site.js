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
    appStore: "https://apps.apple.com/app/id6841356159"
  }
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
  /* phones: keep a button for their own store in reach below the hero */
  var bar = document.getElementById("get-bar");
  var heroStores = document.querySelector(".hero .stores");
  var ua = navigator.userAgent;
  var barUrl = storeUrl(/iPhone|iPod/.test(ua) ? "appStore" : /Android/.test(ua) ? "play" : "");
  var band = document.querySelector(".band");
  if (bar && heroStores && band && barUrl && "IntersectionObserver" in window) {
    bar.querySelector("a").href = barUrl;
    var onScreen = [heroStores];
    var watch = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        onScreen = onScreen.filter(function (el) { return el !== e.target; });
        if (e.isIntersecting) onScreen.push(e.target);
      });
      bar.hidden = onScreen.length > 0;
    });
    watch.observe(heroStores);
    watch.observe(band);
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
