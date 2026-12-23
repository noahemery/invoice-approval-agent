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
const $ = (id) => document.getElementById(id);

function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

function show(result) {
  const paid = result.outcome === "pay";
  $("result").className = result.outcome;
  $("outcome").textContent = paid ? "Paid (simulated)" : "Sent to a person";
  $("reasons").replaceChildren(...result.reasons.map((reason) => element("li", reason)));

  $("match").hidden = !result.explanation && !result.concerns.length;
  $("explanation").textContent = result.explanation ?? "";
  $("concerns").replaceChildren(...result.concerns.map((concern) => element("li", concern)));

  $("read").hidden = !result.fields;
  if (result.fields) {
    $("fields").replaceChildren(
      ...Object.entries(FIELDS).flatMap(([key, label]) => [
        element("dt", label),
        element("dd", result.fields[key] ?? "Not on the invoice"),
      ]),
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
  $("result").hidden = false;
  $("result").focus();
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

$("form").addEventListener("submit", async (event) => {
  event.preventDefault();
  $("result").hidden = true;
  $("send").disabled = true;
  $("status").textContent = "Reading and matching. This can take a minute or two.";
  try {
    const result = await send($("file").files[0]);
    $("status").textContent = "";
    show(result);
  } catch (error) {
    $("status").textContent = error.message;
  } finally {
    $("send").disabled = false;
  }
});
