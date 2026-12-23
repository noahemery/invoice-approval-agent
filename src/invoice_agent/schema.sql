-- Safe to run more than once.

CREATE TABLE IF NOT EXISTS vendors (
    id            integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name          text NOT NULL,
    bank_account  text NOT NULL,
    approved      boolean NOT NULL DEFAULT false
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    po_number  text PRIMARY KEY,
    vendor_id  integer NOT NULL REFERENCES vendors,
    status     text NOT NULL CHECK (status IN ('open', 'closed')),
    UNIQUE (po_number, vendor_id)
);

CREATE TABLE IF NOT EXISTS po_lines (
    po_number    text NOT NULL REFERENCES purchase_orders,
    line_no      integer NOT NULL,
    description  text NOT NULL,
    quantity     numeric(14, 3) NOT NULL CHECK (quantity > 0),
    unit_price   numeric(14, 4) NOT NULL CHECK (unit_price >= 0),
    PRIMARY KEY (po_number, line_no)
);

-- One row per delivery of an order line. An order can arrive in several parts.
CREATE TABLE IF NOT EXISTS receipt_lines (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    po_number    text NOT NULL,
    po_line_no   integer NOT NULL,
    quantity     numeric(14, 3) NOT NULL CHECK (quantity > 0),
    received_on  date NOT NULL,
    FOREIGN KEY (po_number, po_line_no) REFERENCES po_lines
);

CREATE TABLE IF NOT EXISTS invoices (
    id           integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source_file  text NOT NULL,
    fields       jsonb,  -- InvoiceFields, or null when reading failed
    received_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS proposals (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_id  integer NOT NULL REFERENCES invoices,
    body        jsonb NOT NULL,  -- Proposal
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- The first proposal stands. Otherwise a fooled matcher could save a second one
-- without the concern it raised, or replace the proposal for another invoice.
CREATE UNIQUE INDEX IF NOT EXISTS one_proposal_per_invoice ON proposals (invoice_id);

-- INV-1, inv-1 and "INV-1 " are the same invoice. Compare numbers only through this.
CREATE OR REPLACE FUNCTION invoice_key(number text) RETURNS text
    LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE
    RETURN upper(regexp_replace(number, '\s', '', 'g'));

-- The simulated ledger. No real money moves.
CREATE TABLE IF NOT EXISTS payments (
    id              integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_id      integer NOT NULL UNIQUE REFERENCES invoices,
    vendor_id       integer NOT NULL REFERENCES vendors,
    invoice_number  text NOT NULL CHECK (invoice_key(invoice_number) <> ''),
    po_number       text NOT NULL,
    amount          numeric(14, 2) NOT NULL CHECK (amount > 0),
    paid_at         timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (po_number, vendor_id) REFERENCES purchase_orders (po_number, vendor_id)
);

-- A retry, or the same number typed differently, can't be paid twice.
CREATE UNIQUE INDEX IF NOT EXISTS one_payment_per_invoice
    ON payments (vendor_id, invoice_key(invoice_number));

-- How much of each order line has been paid for.
CREATE TABLE IF NOT EXISTS payment_lines (
    payment_id  integer NOT NULL REFERENCES payments,
    po_number   text NOT NULL,
    po_line_no  integer NOT NULL,
    quantity    numeric(14, 3) NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (payment_id, po_number, po_line_no),
    FOREIGN KEY (po_number, po_line_no) REFERENCES po_lines
);

CREATE TABLE IF NOT EXISTS escalations (
    id          integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_id  integer NOT NULL UNIQUE REFERENCES invoices,
    reasons     text[] NOT NULL CHECK (cardinality(reasons) > 0),
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS audit_log (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at          timestamptz NOT NULL DEFAULT now(),
    caller      text NOT NULL,
    tool        text NOT NULL,
    allowed     boolean NOT NULL,
    invoice_id  integer,  -- not a foreign key, so a call about a bad id is still logged
    arguments   jsonb NOT NULL,
    result      jsonb
);

-- How many invoices the public page has processed each day (UTC).
CREATE TABLE IF NOT EXISTS daily_uploads (
    day   date PRIMARY KEY,
    used  integer NOT NULL CHECK (used > 0)
);

-- First lock: this trigger stops edits by anyone, including the table owner.
CREATE OR REPLACE FUNCTION refuse_audit_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'the audit log can only be added to';
END $$;

CREATE OR REPLACE TRIGGER audit_log_append_only
    BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_audit_change();

-- Second lock: the app's account may only do what is listed here. Revoking first
-- means an old permission can't survive a change to this file.
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM invoice_app;
GRANT USAGE ON SCHEMA public TO invoice_app;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO invoice_app;
GRANT INSERT ON invoices, proposals, payments, payment_lines, escalations TO invoice_app;
-- Not "at" or "id", so an entry can't be backdated.
GRANT INSERT (caller, tool, allowed, invoice_id, arguments, result) ON audit_log TO invoice_app;
GRANT INSERT, UPDATE (used) ON daily_uploads TO invoice_app;
