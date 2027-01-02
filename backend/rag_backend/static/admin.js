function regionFor(element) {
  const section = element.closest("[data-region]");
  if (!section || element.closest("form")) return null;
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

function showMessage(result, text, failed = false) {
  const message = document.createElement("span");
  message.textContent = text;
  if (failed) message.className = "message-error";
  result.replaceChildren(message);
}

function showOutcome(form, result, unknownOutcome) {
  form.addEventListener("htmx:beforeSwap", (event) => {
    const known = event.detail.xhr.getResponseHeader("X-Admin-Fragment") !== null;
    event.detail.shouldSwap = known;
    event.detail.isError = !known;
  });
  for (const name of ["htmx:responseError", "htmx:sendError", "htmx:timeout"]) {
    form.addEventListener(name, () => showMessage(result, unknownOutcome, true));
  }
}

const uploadForm = document.getElementById("upload-form");
const uploadFile = document.getElementById("upload-file");
const uploadSubmit = document.getElementById("upload-submit");
const uploadResult = document.getElementById("upload-result");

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
    showMessage(uploadResult, problem, true);
    uploadFile.focus();
    return;
  }
  showMessage(uploadResult, `Uploading ${file.name}`);
});

showOutcome(
  uploadForm,
  uploadResult,
  "The upload did not finish, but the PDF may have been saved. Refresh the list before trying again.",
);

uploadForm.addEventListener("htmx:afterRequest", (event) => {
  if (event.detail.successful && event.detail.xhr.status === 200) uploadForm.reset();
  if (document.activeElement === document.body) {
    uploadSubmit.disabled = false;
    uploadSubmit.focus();
  }
});

const extractForm = document.getElementById("extract-form");
const extractResult = document.getElementById("extract-result");
let extractingId = null;

function updateExtractButtons() {
  for (const button of document.querySelectorAll('#documents [form="extract-form"]')) {
    button.disabled = extractingId !== null;
    button.textContent = button.id === extractingId ? "Extracting" : button.dataset.label;
  }
}

document.getElementById("documents").addEventListener("htmx:afterSwap", updateExtractButtons);

extractForm.addEventListener("htmx:configRequest", (event) => {
  event.detail.path = event.detail.triggeringEvent.submitter.getAttribute("formaction");
});

extractForm.addEventListener("htmx:beforeRequest", (event) => {
  const button = event.detail.requestConfig.triggeringEvent.submitter;
  extractingId = button.id;
  document.getElementById("extract-panel").hidden = false;
  document.getElementById("extract-name").textContent = button.dataset.filename;
  showMessage(extractResult, "Extracting text. This can take several minutes.");
  updateExtractButtons();
});

showOutcome(
  extractForm,
  extractResult,
  "The result did not arrive. The extraction may still be running or may have finished. Refresh the list before trying again.",
);

extractForm.addEventListener("htmx:afterRequest", () => {
  const button = document.getElementById(extractingId);
  extractingId = null;
  updateExtractButtons();
  if (button && document.activeElement === document.body) button.focus({ preventScroll: true });
});

const searchForm = document.getElementById("search-form");
const searchQuestion = document.getElementById("search-question");
const searchMessage = document.getElementById("search-message");
const searchResults = document.getElementById("search-results");

function questionProblem(question) {
  if (!question.trim()) return "Enter a question.";
  const limit = Number(searchForm.dataset.maxLength);
  if (question.length > limit) return `The question is longer than ${limit} characters.`;
  return null;
}

searchForm.addEventListener("htmx:beforeRequest", (event) => {
  const problem = questionProblem(searchQuestion.value);
  if (problem) {
    event.preventDefault();
    showMessage(searchMessage, problem, true);
    searchQuestion.focus();
    return;
  }
  showMessage(searchMessage, "Searching");
  searchResults.setAttribute("aria-busy", "true");
});

showOutcome(searchForm, searchMessage, "The search did not finish. Try again.");

searchForm.addEventListener("htmx:afterRequest", (event) => {
  searchResults.removeAttribute("aria-busy");
  if (!event.detail.successful || event.detail.xhr.status !== 200) searchResults.replaceChildren();
});
