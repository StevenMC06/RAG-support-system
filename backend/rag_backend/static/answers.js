const INTERRUPTED = "The answer was interrupted. Please try again.";

function isCitation(value) {
  return Boolean(value) && Number.isInteger(value.documentId) &&
    Number.isInteger(value.chunkIndex) && Number.isFinite(value.distance);
}

function parseChatEvent(data, eventName) {
  const event = JSON.parse(data);
  const valid = event && (!eventName || event.type === eventName) && (
    (event.type === "sources" && Array.isArray(event.citations) && event.citations.every(isCitation)) ||
    (event.type === "delta" && typeof event.text === "string") ||
    event.type === "done"
  );
  if (!valid) throw new Error(INTERRUPTED);
  return event;
}

async function consumeChatStream(body, onEvent) {
  const reader = body.getReader();
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let buffer = "";
  let eventName = "";
  let data = [];
  let finished = false;
  let eof = false;

  function readLine(line) {
    if (line === "") {
      if (data.length) {
        const event = parseChatEvent(data.join("\n"), eventName);
        onEvent(event);
        finished = event.type === "done";
      }
      data = [];
      eventName = "";
      return;
    }
    if (line.startsWith(":")) return;
    const colon = line.indexOf(":");
    const field = colon < 0 ? line : line.slice(0, colon);
    const content = colon < 0 ? "" : line.slice(colon + 1).replace(/^ /, "");
    if (field === "event") eventName = content;
    if (field === "data") data.push(content);
  }

  try {
    while (!finished && !eof) {
      const chunk = await reader.read();
      eof = chunk.done;
      buffer += decoder.decode(chunk.value, { stream: !eof });
      let start = 0;
      for (let i = 0; i < buffer.length && !finished; i++) {
        if (buffer[i] !== "\r" && buffer[i] !== "\n") continue;
        // A trailing CR may be the first half of a CRLF split across chunks.
        if (buffer[i] === "\r" && i === buffer.length - 1 && !eof) break;
        readLine(buffer.slice(start, i));
        if (buffer[i] === "\r" && buffer[i + 1] === "\n") i++;
        start = i + 1;
      }
      buffer = buffer.slice(start);
    }
    if (!finished) throw new Error(INTERRUPTED);
  } finally {
    if (!eof) await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

const answerForm = document.getElementById("answer-form");
const answerQuestion = document.getElementById("answer-question");
const answerSubmit = document.getElementById("answer-submit");
const answerStop = document.getElementById("answer-stop");
const answerMessage = document.getElementById("answer-message");
const answerSection = document.getElementById("answer");
const answerHeading = document.getElementById("answer-heading");
const answerText = document.getElementById("answer-text");
const answerSources = document.getElementById("answer-sources");
const answerSourceList = document.getElementById("answer-source-list");
let activeAnswer = null;

function updateAnswerSubmit() {
  answerSubmit.disabled = activeAnswer !== null || !answerQuestion.value.trim();
}

function showSources(citations) {
  answerSources.hidden = citations.length === 0;
  answerSourceList.replaceChildren(...citations.map((citation) => {
    const item = document.createElement("li");
    item.textContent = `Document ${citation.documentId}, Chunk ${citation.chunkIndex} — Distance: ${citation.distance.toFixed(3)}`;
    return item;
  }));
}

function showChatEvent(event) {
  if (event.type === "sources") {
    showSources(event.citations);
    answerSubmit.textContent = "Answering...";
  } else if (event.type === "delta" && event.text) {
    answerText.append(event.text);
    answerSection.hidden = false;
  }
}

async function askQuestion() {
  const question = answerQuestion.value.trim();
  if (!question || activeAnswer) return;
  const controller = new AbortController();
  activeAnswer = controller;
  updateAnswerSubmit();
  answerSubmit.textContent = "Searching...";
  answerStop.hidden = false;
  answerMessage.replaceChildren();
  answerSection.hidden = true;
  answerHeading.textContent = "Answer";
  answerText.replaceChildren();
  showSources([]);

  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
      body: JSON.stringify({ question }),
      signal: controller.signal,
    });
    const type = response.headers.get("Content-Type") ?? "";
    if (!response.ok || !type.includes("text/event-stream")) throw new Error(INTERRUPTED);
    await consumeChatStream(response.body, showChatEvent);
  } catch {
    answerHeading.textContent = "Answer (incomplete)";
    if (controller.signal.aborted) showMessage(answerMessage, "Stopped. The answer is incomplete.");
    else showMessage(answerMessage, INTERRUPTED, true);
  } finally {
    activeAnswer = null;
    answerSubmit.textContent = "Ask Question";
    const stopFocused = document.activeElement === answerStop;
    answerStop.hidden = true;
    updateAnswerSubmit();
    if (stopFocused || document.activeElement === document.body) {
      answerSubmit.focus({ preventScroll: true });
    }
  }
}

answerQuestion.addEventListener("input", updateAnswerSubmit);
answerStop.addEventListener("click", () => activeAnswer?.abort());
answerForm.addEventListener("submit", (event) => {
  event.preventDefault();
  askQuestion();
});
updateAnswerSubmit();
