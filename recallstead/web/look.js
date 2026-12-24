// Dark is the default. This runs before the page is drawn, so nothing flashes.
"use strict";
try {
  if (localStorage.getItem("look") === "light") document.documentElement.dataset.look = "light";
} catch { /* the browser keeps nothing; dark it is */ }
