"""The payment gate: the only code that decides whether money moves.

No model runs here. The function takes facts and returns a decision, with no
database or network access, so every rule can be tested on its own.
"""

from invoice_agent.models import Decision, GateFacts, Reason
from invoice_agent.policy import Policy


def decide(facts: GateFacts, policy: Policy) -> Decision:
    """Pay only when every rule passes. Otherwise escalate with every reason that applies."""
    # Until the rules are written, nothing can be paid.
    return Decision.from_reasons([Reason.RULES_NOT_WRITTEN])
