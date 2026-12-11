/* The live trace: server-sent events in, DOM out. No framework, no build step. */
const form = document.getElementById("form");
const mintInput = document.getElementById("mint");
const go = document.getElementById("go");
const runBox = document.getElementById("run");
const trace = document.getElementById("trace");
const title = document.getElementById("run-title");
const stepCount = document.getElementById("step-count");
const clock = document.getElementById("clock");
const memoSlot = document.getElementById("memo-slot");
const template = document.getElementById("step-template");

let source = null;
let started = 0;
let steps = 0;
let timer = null;
let attempts = 0;

document.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => { mintInput.value = chip.dataset.mint; form.requestSubmit(); });
});

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const mint = mintInput.value.trim();
  if (!mint) return;
  start(mint);
});

function start(mint, retry = false) {
  if (!retry) attempts = 0;
  if (source) source.close();
  memoSlot.innerHTML = "";
  trace.innerHTML = "";
  runBox.hidden = false;
  steps = 0;
  stepCount.textContent = "0";
  title.textContent = mint.slice(0, 6) + "…" + mint.slice(-4) + " — investigating";
  go.disabled = true;
  started = performance.now();
  timer = setInterval(() => { clock.textContent = ((performance.now() - started) / 1000).toFixed(1) + "s"; }, 120);

  // EventSource reconnects by itself after a dropped stream, which would start a second run and
  // append its steps under the first: clear the trace and re-run once instead, then say so.
  const es = new EventSource("stream?mint=" + encodeURIComponent(mint));
  source = es;
  es.onmessage = (message) => {
    if (source !== es) return;
    const event = JSON.parse(message.data);
    if (event.type === "step") addStep(event);
    if (event.type === "memo") finish(event.memo, event.run);
    if (event.type === "done") stop();
  };
  es.onerror = () => {
    if (source !== es) return;
    es.close();
    source = null;
    if (attempts === 0) {
      attempts += 1;
      start(mint, true);
      return;
    }
    stop();
    title.textContent = "the stream dropped — press Investigate to run it again";
  };
}

function addStep(event) {
  steps += 1;
  stepCount.textContent = String(steps);
  const node = template.content.cloneNode(true);
  const li = node.querySelector(".step");
  if (event.error) li.classList.add("error");
  if (event.status) {
    const tag = document.createElement("span");
    tag.className = "status " + event.status;
    tag.textContent = event.status;
    node.querySelector(".step-head").appendChild(tag);
  }
  node.querySelector(".tool").textContent = event.tool;
  node.querySelector(".why").textContent = event.reason || "";
  node.querySelector(".ms").textContent = event.ms + " ms";
  node.querySelector(".summary").textContent = event.summary;
  const evidence = event.evidence || [];
  const details = node.querySelector(".ev");
  if (evidence.length) {
    details.querySelector("summary").textContent = evidence.length + " reading" + (evidence.length === 1 ? "" : "s");
    const list = details.querySelector(".ev-list");
    evidence.forEach((item) => {
      const row = document.createElement("li");
      row.innerHTML = "<code>" + escapeHtml(item.key) + "</code> " + escapeHtml(item.label) + ": " +
        "<strong>" + escapeHtml(String(item.display)) + "</strong>";
      list.appendChild(row);
    });
  } else {
    details.remove();
  }
  trace.appendChild(node);
  trace.lastElementChild.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

function finish(memo, run) {
  title.textContent = memo.verdict.headline;
  clock.textContent = memo.meta.seconds + "s";
  renderMemo(memo, run);
}

function stop() {
  go.disabled = false;
  if (timer) clearInterval(timer);
  if (source) { source.close(); source = null; }
}

async function renderMemo(memo, run) {
  const response = await fetch("render/memo", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ memo: memo, run: run || { evidence: [], steps: [] } }),
  });
  memoSlot.innerHTML = await response.text();
  memoSlot.scrollIntoView({ behavior: "smooth", block: "start" });
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}
