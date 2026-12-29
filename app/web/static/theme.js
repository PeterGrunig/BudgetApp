(() => {
  const button = document.querySelector(".theme-toggle");
  const apply = (theme) => {
    document.documentElement.dataset.theme = theme;
    if (button) {
      button.innerHTML = `<i data-lucide="${theme === "dark" ? "sun" : "moon"}"></i>`;
      if (window.lucide) window.lucide.createIcons();
    }
    try { localStorage.setItem("budget-theme", theme); } catch (_) {}
  };
  let theme = "light";
  try { theme = localStorage.getItem("budget-theme") || theme; } catch (_) {}
  apply(theme === "dark" ? "dark" : "light");
  button?.addEventListener("click", () => apply(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));
})();
