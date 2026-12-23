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
  $("result").className = result.outcome;
  $("outcome").textContent = paid ? "Paid" : "Sent to a person";
  $("paid").hidden = !paid;
  $("reasons").replaceChildren(...result.reasons.map((reason) => element("li", reason)));

  $("match").hidden = !result.explanation && !result.concerns.length;
  $("explanation").textContent = result.explanation ?? "";
  $("concerns").replaceChildren(...result.concerns.map((concern) => element("li", concern)));

  $("read").hidden = !result.fields;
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
  $("steps").hidden = true;
  $("result").hidden = false;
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

// Show an invoice, with its result if it already has one.
function choose(next, name) {
  chosen = next;
  const { sample } = next;
  const result = sample && finished.get(sample.id);
  $("status").textContent = "";
  $("result").hidden = true;
  $("steps").hidden = false;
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
  $("result").hidden = true;
  $("steps").hidden = false;
  setBusy(true);
  $("status").textContent =
    "Checking the invoice. It usually takes about 10 seconds, and longer if the demo was asleep.";
  $("decision").scrollIntoView({ block: "nearest" });
  try {
    const result = await send(await getFile());
    $("status").textContent = "";
    show(result);
    $("result").focus();
    if (sample) {
      finished.set(sample.id, result);
      $(`mark-${sample.id}`).textContent = result.outcome === "pay" ? "Paid" : "To a person";
      $("send").textContent = "Check it again";
    }
  } catch (error) {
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
    $("file").value = "";
    choose({ sample, getFile: () => fetchSample(sample) }, "");
  });
  const mark = element("small", "");
  mark.id = `mark-${sample.id}`;
  const row = document.createElement("label");
  row.className = "sample";
  row.append(input, element("span", sample.label), mark);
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
  if (!$("choices").disabled) chooseOwn(event.dataTransfer.files[0]);
});

showSamples();
