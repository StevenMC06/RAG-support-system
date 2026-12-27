function regionFor(element) {
  const section = element.closest("[data-region]");
  if (!section) return null;
  const name = section.dataset.region;
  return {
    body: document.getElementById(name),
    status: document.getElementById(`${name}-status`),
    refresh: document.getElementById(`${name}-section-refresh`),
    error: document.getElementById(`${name}-error`),
  };
}

let pressed = null;

function restoreFocus() {
  if (!pressed || document.activeElement !== document.body) return;
  const { region, wasRetry } = pressed;
  const retry = wasRetry && region.body.querySelector(".message .button");
  const target = retry || region.refresh;
  target.disabled = false;
  target.focus();
}

document.addEventListener("htmx:beforeRequest", (event) => {
  const region = regionFor(event.target);
  if (!region) return;
  region.status.textContent = region.status.dataset.loading;
  region.body.setAttribute("aria-busy", "true");
  pressed = event.target.matches(".button")
    ? { region, wasRetry: event.target !== region.refresh }
    : null;
});

function showError(event) {
  const region = regionFor(event.target);
  if (!region) return;
  region.status.innerHTML = '<span class="visually-hidden">Documents unavailable</span>';
  region.body.replaceChildren(region.error.content.cloneNode(true));
  htmx.process(region.body);
  restoreFocus();
}

document.addEventListener("htmx:responseError", showError);
document.addEventListener("htmx:sendError", showError);
document.addEventListener("htmx:timeout", showError);

document.addEventListener("htmx:afterRequest", (event) => {
  regionFor(event.target)?.body.removeAttribute("aria-busy");
  restoreFocus();
});
