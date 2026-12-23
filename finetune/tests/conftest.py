"""A few made-up invoices, and a tiny untrained model shaped like the real one."""

from decimal import Decimal
from importlib.resources import files
from pathlib import Path

import pytest
from prompt import INSTRUCTIONS, answer, pdf_text
from reportlab.lib.pagesizes import LETTER
from reportlab.pdfgen.canvas import Canvas
from tokenizers import Tokenizer, decoders, models, pre_tokenizers, trainers
from transformers import PreTrainedTokenizerFast, Qwen3_5Config, Qwen3_5ForConditionalGeneration

from invoice_agent.cases import Case, Records
from invoice_agent.models import Decision, InvoiceFields, InvoiceLine

VENDORS = ("Birch & Co", "Cobalt Tools", "Dune Paper")


def make_case(number: int, vendor: str) -> Case:
    amount = Decimal(number) * Decimal("2.50")
    return Case(
        id=f"t-{number}",
        pdf=f"pdfs/t-{number}.pdf",
        records=Records(vendors=[], purchase_orders=[], receipts=[], past_payments=[]),
        truth=InvoiceFields(
            vendor_name=vendor,
            invoice_number=f"INV-{number}",
            invoice_date=None,
            po_number=f"PO-{number}",
            bank_account=None,
            currency="USD",
            lines=[
                InvoiceLine(
                    description="Hex bolts",
                    quantity=Decimal(f"{number}.000"),
                    unit_price=Decimal("2.5000"),
                    amount=amount,
                )
            ],
            subtotal=amount,
            tax=Decimal("0"),
            shipping=Decimal("0"),
            total=amount,
        ),
        expected=Decision.from_reasons([]),
        tags=["clean"],
    )


def write_set(folder: Path, cases: list[Case]) -> Path:
    (folder / "pdfs").mkdir(parents=True)
    for case in cases:
        truth, line = case.truth, case.truth.lines[0]
        page = Canvas(str(folder / case.pdf), pagesize=LETTER)
        page.drawString(72, 720, truth.vendor_name)
        page.drawString(72, 700, f"Invoice {truth.invoice_number}   Order {truth.po_number}")
        page.drawString(72, 660, line.description)
        page.drawString(250, 660, str(line.quantity.normalize()))
        page.drawString(320, 660, "$2.50")
        page.drawString(400, 660, f"${line.amount}")
        page.drawString(72, 620, f"Total ${truth.total}")
        page.save()
    (folder / "cases.jsonl").write_text("".join(case.model_dump_json() + "\n" for case in cases))
    return folder


@pytest.fixture(scope="session")
def training_set(tmp_path_factory: pytest.TempPathFactory) -> Path:
    cases = [make_case(number, VENDORS[number % 3]) for number in range(1, 10)]
    return write_set(tmp_path_factory.mktemp("data") / "train", cases)


@pytest.fixture(scope="session")
def tiny_model(tmp_path_factory: pytest.TempPathFactory, training_set: Path) -> Path:
    """Random weights in the same architecture as Qwen3.5, small enough for a laptop."""
    folder = tmp_path_factory.mktemp("tiny-model")
    texts = [INSTRUCTIONS]
    for line in (training_set / "cases.jsonl").read_text().splitlines():
        case = Case.model_validate_json(line)
        texts += [answer(case.truth), pdf_text((training_set / case.pdf).read_bytes())]
    raw = Tokenizer(models.BPE())
    raw.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False)
    raw.decoder = decoders.ByteLevel()
    raw.train_from_iterator(
        texts,
        trainers.BpeTrainer(
            vocab_size=600,
            special_tokens=["<|endoftext|>", "<|im_start|>", "<|im_end|>"],
            initial_alphabet=pre_tokenizers.ByteLevel.alphabet(),
        ),
    )
    tokenizer = PreTrainedTokenizerFast(
        tokenizer_object=raw, eos_token="<|im_end|>", pad_token="<|endoftext|>"
    )
    tokenizer.chat_template = (files("trl") / "chat_templates" / "qwen3_5_think.jinja").read_text()
    tokenizer.save_pretrained(folder)

    config = Qwen3_5Config(
        text_config={
            "vocab_size": len(tokenizer),
            "hidden_size": 128,
            "intermediate_size": 256,
            "num_hidden_layers": 2,
            "num_attention_heads": 4,
            "num_key_value_heads": 2,
            "head_dim": 32,
            "linear_key_head_dim": 16,
            "linear_value_head_dim": 16,
            "linear_num_key_heads": 4,
            "linear_num_value_heads": 8,
            "initializer_range": 0.2,
            "layer_types": ["linear_attention", "full_attention"],
        },
        vision_config={
            "depth": 1,
            "hidden_size": 32,
            "intermediate_size": 32,
            "num_heads": 2,
            "out_hidden_size": 128,
        },
    )
    Qwen3_5ForConditionalGeneration(config).save_pretrained(folder)
    return folder
