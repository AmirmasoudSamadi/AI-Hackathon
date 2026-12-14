// Dark mode toggle. Loaded in <head> so the saved theme applies before the
// page paints. Adds its own button to the header, so index.html needs no markup.
(function () {
  const KEY = "theme";
  const root = document.documentElement;
  const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;

  function current() {
    return root.dataset.theme === "dark" ? "dark" : "light";
  }

  function paintViewer() {
    // `viewer` is the 3Dmol viewer that app.js creates as a top-level const.
    try {
      if (typeof viewer !== "undefined" && viewer.setBackgroundColor) {
        viewer.setBackgroundColor(current() === "dark" ? "#161b22" : "white");
        viewer.render();
      }
    } catch (e) { /* viewer not ready yet */ }
  }

  function apply(theme) {
    root.dataset.theme = theme;
    const btn = document.getElementById("theme-toggle");
    if (btn) {
      btn.textContent = theme === "dark" ? "☀ Light" : "☾ Dark";
      btn.setAttribute("aria-pressed", String(theme === "dark"));
    }
    paintViewer();
  }

  apply(localStorage.getItem(KEY) || (prefersDark ? "dark" : "light"));

  document.addEventListener("DOMContentLoaded", () => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.id = "theme-toggle";
    btn.title = "Toggle dark mode";
    btn.addEventListener("click", () => {
      const next = current() === "dark" ? "light" : "dark";
      localStorage.setItem(KEY, next);
      apply(next);
    });
    document.querySelector("header").appendChild(btn);
    apply(current());
  });

  // app.js (end of <body>) creates the viewer; by `load` it exists.
  window.addEventListener("load", paintViewer);
})();
