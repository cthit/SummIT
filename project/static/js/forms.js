document.addEventListener(
  "click",
  (event) => {
    if (!(event.target instanceof Element)) return;
    const target = event.target.closest("[data-confirm]");
    if (target && !window.confirm(target.dataset.confirm)) {
      event.preventDefault();
    }
  },
  true,
);

document.addEventListener("change", (event) => {
  const select = event.target;
  if (
    select instanceof HTMLSelectElement &&
    select.matches("[data-auto-submit]") &&
    select.value
  ) {
    select.form?.submit();
  }
});
