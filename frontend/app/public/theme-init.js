// GENERATED from frontend/design-system — edit the source and run `npm run ds:sync`.
// KronFlow theme bootstrap. Runs before Angular to avoid a flash of the wrong theme.
// Contract: localStorage['theme'] is 'light' | 'dark'; without it the OS preference applies.
(function () {
  var theme = null;
  try {
    theme = localStorage.getItem('theme');
  } catch (e) {
    theme = null;
  }
  var dark = theme === 'dark' || (theme !== 'light' && window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
  document.documentElement.classList.toggle('dark', dark);
})();
