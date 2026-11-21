/* Sanatan Drishti - the phone menu on server-rendered pages (rashifal). No other behaviour. */
(function () {
  "use strict";
  var toggle = document.querySelector(".lp-toggle"), menu = document.getElementById("lp-menu");
  if (!toggle || !menu) { return; }
  toggle.addEventListener("click", function () {
    var open = menu.classList.toggle("open");
    toggle.setAttribute("aria-expanded", String(open));
  });
})();
