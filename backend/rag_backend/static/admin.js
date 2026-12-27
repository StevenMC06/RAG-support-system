function regionFor(element) {
  const section = element.closest("[data-region]");
  if (!section || element.closest("#upload-form")) return null;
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
  const region = regionFor(event.target);
  if (!region) return;
  region.body.removeAttribute("aria-busy");
  restoreFocus();
});

const uploadForm = document.getElementById("upload-form");
const uploadFile = document.getElementById("upload-file");
const uploadSubmit = document.getElementById("upload-submit");
const uploadResult = document.getElementById("upload-result");

function showUploadMessage(text, failed = false) {
  const message = document.createElement("span");
  message.textContent = text;
  if (failed) message.className = "message-error";
  uploadResult.replaceChildren(message);
}

function uploadProblem(file) {
  if (!file) return "Choose a PDF to upload.";
  if (file.type !== "application/pdf") return "Only PDF files are allowed.";
  const limit = Number(uploadForm.dataset.maxBytes);
  if (file.size > limit) return `The PDF is larger than ${limit / 1048576} MB.`;
  return null;
}

uploadFile.addEventListener("change", () => uploadResult.replaceChildren());

uploadForm.addEventListener("htmx:beforeRequest", (event) => {
  const file = uploadFile.files[0];
  const problem = uploadProblem(file);
  if (problem) {
    event.preventDefault();
    showUploadMessage(problem, true);
    uploadFile.focus();
    return;
  }
  showUploadMessage(`Uploading ${file.name}`);
});

uploadForm.addEventListener("htmx:beforeSwap", (event) => {
  const known = event.detail.xhr.getResponseHeader("X-Admin-Fragment") !== null;
  event.detail.shouldSwap = known;
  event.detail.isError = !known;
});

function showUploadFailure() {
  showUploadMessage(
    "The upload did not finish, but the PDF may have been saved. Refresh the list before trying again.",
    true,
  );
}

uploadForm.addEventListener("htmx:responseError", showUploadFailure);
uploadForm.addEventListener("htmx:sendError", showUploadFailure);
uploadForm.addEventListener("htmx:timeout", showUploadFailure);

uploadForm.addEventListener("htmx:afterRequest", (event) => {
  if (event.detail.successful && event.detail.xhr.status === 200) uploadForm.reset();
  if (document.activeElement === document.body) {
    uploadSubmit.disabled = false;
    uploadSubmit.focus();
  }
});
