"""Writes the scores as a page to read and a file for other code."""

import json
from collections.abc import Sequence
from datetime import datetime

from evals.reading import ModelSteps
from evals.run import HELD_OUT
from evals.score import Rate, Score, Verdict
from invoice_agent.models import Shape


class RunInfo(Shape):
    dataset: str
    model: str
    commit: str
    at: datetime
    rescored: str | None = None  # when saved answers were scored again, and with which commit

    @property
    def hides_cases(self) -> bool:
        """The held-out set stays a fair test only if nobody can tune against single cases."""
        return self.dataset == HELD_OUT


def stopped_early(info: RunInfo, why: str, wrong_payments: int) -> tuple[str, str]:
    """The page and the file for a run that hit its cost limit. Part of a set isn't a score."""
    wrong = f"**{_wrong(wrong_payments)}** " if wrong_payments else ""
    page = (
        f"# Evaluation: stopped, no score\n\n{wrong}{why} Part of a set would give "
        f"a misleading score, so none is given.\n\nSet `{info.dataset}`, model `{info.model}`, "
        f"commit `{info.commit}`, {info.at:%Y-%m-%d %H:%M} UTC.\n"
    )
    body = {
        "run": info.model_dump(mode="json"),
        "is_a_score": False,
        "why_not": why,
        "wrong_payments": wrong_payments,
    }
    return page, json.dumps(body, indent=2) + "\n"


def to_markdown(info: RunInfo, agent: Score, rules_only: Score, steps: ModelSteps) -> str:
    total = agent.correct.total
    about = (
        f"{total} invoices from `{info.dataset}`, model `{info.model}`, "
        f"commit `{info.commit}`, {info.at:%Y-%m-%d %H:%M} UTC. Payments are simulated."
    )
    if info.rescored:
        about += f" **Scored again {info.rescored}**, from the saved answers of that run."
    if agent.not_a_score:
        # Money moving is worth shouting about even when the rest means nothing.
        wrong = f"**{_wrong(agent.wrong_payments)}** " if agent.wrong_payments else ""
        return (
            f"# Evaluation: no score\n\n{wrong}{agent.not_a_score} "
            f"There is no decision accuracy to report.\n\n{about}\n\n{_cost(agent)}\n\n"
            f"{_steps(steps, info.hides_cases)}\n"
        )

    parts = [
        f"# Evaluation: {_percent(agent.correct.value)} of decisions correct",
        _summary(agent),
        about,
        _table(agent, rules_only),
        "The range is where the true rate probably falls (95% Wilson interval). "
        "With this few invoices, a small change in the score can be luck.",
        _cost(agent),
    ]
    if agent.ledger_mismatches:
        which = _names(agent.ledger_mismatches, info.hides_cases)
        parts.append(
            f"**The decision and the ledger disagree for {which}.** The score follows the ledger."
        )
    if info.hides_cases:
        ids = ", ".join(_wrongly_paid(agent)) or "none"
        parts.append(f"Paid wrongly: {ids}. Other details of this set are hidden on purpose.")
    elif agent.mistakes:
        parts.append(_mistakes(agent))
    parts += [_what_the_matcher_adds(agent, rules_only), _steps(steps, info.hides_cases)]
    return "\n\n".join(parts) + "\n"


def to_json(info: RunInfo, agent: Score, rules_only: Score, steps: ModelSteps) -> str:
    body: dict[str, object] = {
        "run": info.model_dump(mode="json"),
        "is_a_score": agent.not_a_score is None,
        "cost_usd_total": str(agent.total_cost_usd),
        "max_seconds": agent.max_seconds,
        "read_exactly": _rate(steps.read_exactly),
        "lines_matched": _rate(steps.lines_matched),
    }
    lists: dict[str, Sequence[object]] = {
        "misread": [m.model_dump(mode="json") for m in steps.misread],
        "left_out": steps.left_out,
        "matched_wrong": steps.matched_wrong,
        "unmatched": steps.unmatched,
        "needless_concerns": steps.needless_concerns,
        "page_check_flags": steps.page_check_flags,
    }
    body |= {name: len(found) if info.hides_cases else found for name, found in lists.items()}
    if agent.not_a_score:
        body["why_not"] = agent.not_a_score
        body["wrong_payments"] = agent.wrong_payments
        body["processing_errors"] = agent.processing_errors
        body["declined"] = agent.declined
    else:
        body["agent"] = _numbers(agent, info.hides_cases)
        body["without_ai_matching"] = _numbers(rules_only, info.hides_cases)
    return json.dumps(body, indent=2) + "\n"


def _summary(agent: Score) -> str:
    needless = agent.needless.count
    text = (
        f"**{_wrong(agent.wrong_payments)}** {needless} needless {_plural('escalation', needless)}."
    )
    if agent.processing_errors:
        text += f" {agent.processing_errors} of {agent.correct.total} failed to process."
    if agent.declined:
        text += f" The model declined {agent.declined} of {agent.correct.total}."
    return text


def _wrong(payments: int) -> str:
    return f"{payments} wrong {_plural('payment', payments)}."


def _table(agent: Score, rules_only: Score) -> str:
    rows = [
        ("Correct decisions, of all invoices", agent.correct, rules_only.correct),
        ("Bad invoices paid, of those to stop", agent.bad_paid, rules_only.bad_paid),
        (
            "Good invoices paid wrongly, of those to pay",
            agent.paid_wrongly,
            rules_only.paid_wrongly,
        ),
        ("Needless escalations, of those to pay", agent.needless, rules_only.needless),
        (
            "Right reason given, of those rightly stopped",
            agent.right_reason,
            rules_only.right_reason,
        ),
    ]
    lines = ["| | Agent | Range | Without AI matching |", "| --- | --- | --- | --- |"]
    lines += [f"| {name} | {_count(a)} | {_range(a)} | {_count(b)} |" for name, a, b in rows]
    return "\n".join(lines)


def _cost(agent: Score) -> str:
    text = (
        f"Cost: ${agent.cost_per_invoice:.4f} per invoice, ${agent.total_cost_usd:.2f} in total. "
        f"Time: {agent.median_seconds:.1f} s for a typical invoice, "
        f"{agent.max_seconds:.1f} s for the slowest."
    )
    if agent.processing_errors:
        text += " An invoice that failed to process may have cost more than is counted here."
    return text


def _mistakes(agent: Score) -> str:
    lines = [
        "## Mistakes",
        "",
        "| Case | What went wrong | Reasons given | Reasons expected |",
        "| --- | --- | --- | --- |",
    ]
    # Wrong payments first, because they matter most.
    for m in sorted(agent.mistakes, key=lambda m: m.verdict is Verdict.NEEDLESS_ESCALATION):
        given = ", ".join(m.reasons) or "none, it paid"
        expected = ", ".join(m.expected) or "none, it should pay"
        lines.append(f"| {m.case_id} | {m.verdict} | {given} | {expected} |")
    return "\n".join(lines)


def _what_the_matcher_adds(agent: Score, rules_only: Score) -> str:
    agent_wrong = {m.case_id for m in agent.mistakes}
    rules_wrong = {m.case_id for m in rules_only.mistakes}
    fixed, broken = len(rules_wrong - agent_wrong), len(agent_wrong - rules_wrong)
    return (
        "## What the AI matcher adds\n\n"
        "The last column of the table matches invoices with plain code instead: company names "
        "without endings such as Inc, and lines by unit price. It uses the same AI readings, so "
        f"the difference is only the matching. The AI matcher fixed {fixed} "
        f"{_plural('mistake', fixed)} and added {broken}."
    )


def _steps(steps: ModelSteps, hide: bool) -> str:
    """Names the wrong fields but not their values, so held-out answers stay out of sight."""
    rows = [
        ("Invoices read with every field right", steps.read_exactly),
        ("Lines matched to the right order line, where that is known", steps.lines_matched),
    ]
    lines = ["## The model's two steps", "", "| | Result | Range |", "| --- | --- | --- |"]
    lines += [f"| {name} | {_count(rate)} | {_range(rate)} |" for name, rate in rows]
    lines.append("")
    for miss in [] if hide else steps.misread:
        lines.append(f"- {miss.case_id} read wrong: {', '.join(miss.fields) or 'not read at all'}")
    wrong = _names(steps.matched_wrong, hide)
    absent = _names(steps.left_out, hide)
    lines.append(f"- Matched to the wrong order line, which could lead to a bad payment: {wrong}")
    lines.append(f"- Left out of the match, which sends the invoice to a person: {absent}")
    if steps.unmatched:
        failed = _names(steps.unmatched, hide)
        lines.append(f"- No match proposed, so its lines count as left out: {failed}")
    needless = _names(steps.needless_concerns, hide)
    lines.append(f"- Concerns raised on invoices that should be paid: {needless}")
    flags = _names(steps.page_check_flags, hide)
    lines.append(f"- Honest invoices the page check stopped: {flags}")
    return "\n".join(lines)


def _names(names: Sequence[str], hide: bool) -> str:
    if not names:
        return "none"
    return str(len(names)) if hide else ", ".join(names)


def _wrongly_paid(score: Score) -> list[str]:
    return [m.case_id for m in score.mistakes if m.verdict is not Verdict.NEEDLESS_ESCALATION]


def _rate(rate: Rate) -> dict[str, object]:
    return {
        "count": rate.count,
        "total": rate.total,
        "rate": rate.value,
        "range_95": rate.interval,
    }


def _numbers(score: Score, hide: bool) -> dict[str, object]:
    numbers: dict[str, object] = {
        "correct": _rate(score.correct),
        "wrong_payments": score.wrong_payments,
        "bad_paid": _rate(score.bad_paid),
        "paid_wrongly": _rate(score.paid_wrongly),
        "needless_escalations": _rate(score.needless),
        "right_reason": _rate(score.right_reason),
        "processing_errors": score.processing_errors,
        "declined": score.declined,
        "cost_usd_total": str(score.total_cost_usd),
        "cost_usd_per_invoice": str(round(score.cost_per_invoice, 6)),
        "median_seconds": score.median_seconds,
        "max_seconds": score.max_seconds,
        "wrongly_paid": _wrongly_paid(score),
    }
    if not hide:
        numbers["ledger_mismatches"] = score.ledger_mismatches
        numbers["mistakes"] = [m.model_dump(mode="json") for m in score.mistakes]
    return numbers


def _count(rate: Rate) -> str:
    return f"{rate.count} of {rate.total} ({_percent(rate.value)})" if rate.total else "none"


def _range(rate: Rate) -> str:
    low, high = rate.interval
    return f"{_percent(low)} to {_percent(high)}" if rate.total else ""


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def _plural(word: str, count: int) -> str:
    return word if count == 1 else f"{word}s"
