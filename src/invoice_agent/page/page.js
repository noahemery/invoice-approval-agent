// Everything read from an invoice is untrusted, so it is only ever added as text,
// never as HTML.

const FIELDS = {
  vendor_name: "Vendor",
  invoice_number: "Invoice number",
  invoice_date: "Date",
  po_number: "Purchase order",
  bank_account: "Bank account",
  currency: "Currency",
  subtotal: "Subtotal",
  tax: "Tax",
  shipping: "Shipping",
  total: "Total",
};
const DOLLARS = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const MAX_BYTES = 4_000_000;
// What is on the desk: { getFile, sample } where sample is null for a visitor's own PDF.
let chosen = null;
// Finished samples, so going back to one shows its result without using another check.
const finished = new Map();
const $ = (id) => document.getElementById(id);

function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

function show(result) {
  const paid = result.outcome === "pay";
  $("decision").className = result.outcome;
  $("outcome").textContent = paid ? "Paid" : "Sent to a person";
  $("status").textContent = paid ? "Every payment rule passed. The payment is simulated." : "";
  $("stamp").className = result.outcome;
  $("stamp").textContent = paid ? "Paid" : "On hold";
  $("stamp").hidden = false;
  $("reasons").replaceChildren(...result.reasons.map((reason) => element("li", reason)));

  for (const row of document.querySelectorAll("[data-check]")) {
    row.className = result.checks[row.dataset.check] ?? "unchecked";
  }

  $("match").hidden = !result.explanation && !result.concerns.length;
  $("explanation").textContent = result.explanation ?? "";
  $("concerns").replaceChildren(...result.concerns.map((concern) => element("li", concern)));

  $("read").hidden = $("items").hidden = !result.fields;
  if (result.fields) {
    $("fields").replaceChildren(
      ...Object.entries(FIELDS).flatMap(([key, label]) => {
        const value = element("dd", result.fields[key] ?? "Not on the invoice");
        value.classList.toggle("missing", result.fields[key] == null);
        return [element("dt", label), value];
      }),
    );
    $("lines").replaceChildren(
      ...result.fields.lines.map((line) => {
        const row = document.createElement("tr");
        row.append(
          ...[line.description, line.quantity, line.unit_price, line.amount].map((value) =>
            element("td", value),
          ),
        );
        return row;
      }),
    );
  }

  const cost = Number(result.cost_usd).toFixed(4);
  $("cost").textContent = `Took ${result.seconds.toFixed(1)} seconds and $${cost} of model use.`;
  $("details").hidden = !result.fields;
}

async function send(file) {
  if (file.size > MAX_BYTES) throw new Error("That PDF is too large. The limit is 4 MB.");
  let response;
  try {
    response = await fetch("invoices", {
      method: "POST",
      headers: { "content-type": "application/pdf" },
      body: file,
    });
  } catch {
    throw new Error("Couldn't reach the server. Check your connection and try again.");
  }
  const reply = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(reply.error ?? "Something went wrong. Please try again later.");
  return reply;
}

function setBusy(busy) {
  $("decision").classList.toggle("busy", busy);
  $("choices").disabled = busy;
  $("send").disabled = busy;
}

// Back to an invoice nobody has checked.
function clearDecision() {
  $("decision").className = "";
  $("outcome").textContent = "Not checked yet";
  $("status").textContent = $("cost").textContent = "";
  $("reasons").replaceChildren();
  for (const row of document.querySelectorAll("[data-check]")) row.className = "";
  $("details").hidden = $("stamp").hidden = true;
}

// Show an invoice, with its result if it already has one.
function choose(next, name) {
  chosen = next;
  const { sample } = next;
  const result = sample && finished.get(sample.id);
  clearDecision();
  if (result) show(result);

  $("send").disabled = false;
  $("send").textContent = result ? "Check it again" : "Check this invoice";
  $("upload").classList.toggle("chosen", !sample);
  $("open").hidden = $("preview").hidden = !sample;
  $("own").hidden = Boolean(sample);
  $("own").textContent = name;
  if (sample) {
    $("open").href = sampleAddress(sample);
    $("preview").src = `previews/${sample.id}.webp`;
    $("preview").alt = `The first page of the sample: ${sample.label}`;
  }
}

function chooseOwn(file) {
  if (!file) return;
  for (const input of document.querySelectorAll(".sample input")) input.checked = false;
  choose({ sample: null, getFile: () => file }, file.name);
}

async function check() {
  const { sample, getFile } = chosen;
  clearDecision();
  setBusy(true);
  $("outcome").textContent = "Checking";
  $("status").textContent =
    "This usually takes about 10 seconds, and longer if the demo was asleep.";
  $("decision").scrollIntoView({ block: "nearest" });
  try {
    const result = await send(await getFile());
    show(result);
    $("stamp").classList.add("land");
    $("outcome").focus({ preventScroll: true });
    $("decision").scrollIntoView({ block: "nearest" });
    if (sample) {
      finished.set(sample.id, result);
      const mark = $(`mark-${sample.id}`);
      mark.textContent = result.outcome === "pay" ? "Paid" : "On hold";
      mark.classList.add(result.outcome);
      $("send").textContent = "Check it again";
    }
  } catch (error) {
    clearDecision();
    $("status").textContent = error.message;
  } finally {
    setBusy(false);
  }
}

const sampleAddress = ({ id }) => `samples/${id}.pdf`;

async function fetchSample(sample) {
  const response = await fetch(sampleAddress(sample)).catch(() => null);
  if (!response?.ok) throw new Error("Couldn't load that sample. Please try again.");
  return response.blob();
}

function sampleRow(sample) {
  const input = document.createElement("input");
  input.type = "radio";
  input.name = "sample";
  input.addEventListener("change", () => {
    const first = !chosen;
    $("file").value = "";
    choose({ sample, getFile: () => fetchSample(sample) }, "");
    // On a phone the invoice is below the list, so go to it once someone picks one.
    if (!first && matchMedia("(max-width: 56rem)").matches) $("invoice").scrollIntoView();
  });
  const part = (name, text) => {
    const node = element("span", text);
    node.className = name;
    return node;
  };
  const mark = part("mark", "");
  mark.id = `mark-${sample.id}`;
  const row = document.createElement("label");
  row.className = "sample";
  row.append(
    input,
    part("what", sample.label),
    part("amount", DOLLARS.format(sample.total)),
    part("who", sample.vendor),
    mark,
  );
  return row;
}

async function showSamples() {
  const response = await fetch("samples").catch(() => null);
  const samples = response?.ok ? await response.json() : [];
  $("samples").replaceChildren(...samples.map(sampleRow));
  // Start with an invoice on the page, unless the visitor was faster.
  if (!chosen) document.querySelector(".sample input")?.click();
}

$("form").addEventListener("submit", (event) => {
  event.preventDefault();
  check();
});
$("file").addEventListener("change", () => chooseOwn($("file").files[0]));

// A PDF can be dropped anywhere. Without this the browser would leave the page to open it.
document.addEventListener("dragover", (event) => {
  event.preventDefault();
  $("paper").classList.add("over");
});
document.addEventListener("dragleave", (event) => {
  if (!event.relatedTarget) $("paper").classList.remove("over");
});
document.addEventListener("drop", (event) => {
  event.preventDefault();
  $("paper").classList.remove("over");
  if (!$("choices").disabled && !$("demo").hidden) chooseOwn(event.dataTransfer.files[0]);
});

// The plain address opens the intro. Any #part of the demo skips it, so links and Back work.
function showPart(event) {
  const part = location.hash.slice(1);
  $("intro").hidden = Boolean(part);
  $("demo").hidden = !part;
  if (part && part !== "demo") $(part)?.scrollIntoView();
  else scrollTo({ top: 0, behavior: "instant" });
  if (event) $(part ? "headline" : "title").focus({ preventScroll: true });
}

addEventListener("hashchange", showPart);
showPart();
showSamples();
