"""Answering an approval out loud, for a request that was itself spoken."""

from llm.approval_reply import classify_reply
from permissions import ApprovalBroker, Decision

MAX_SPOKEN_SUMMARY = 120  # a default summary is a whole tool description, too long to sit through
COUNTDOWN_SECONDS = 3
CANCEL_WORDS = {"stop", "wait", "cancel", "no", "don't", "dont"}


def _wants_to_stop(heard: str) -> bool:
    return bool(CANCEL_WORDS & set(heard.lower().replace(",", " ").replace(".", " ").split()))


async def answer_by_voice(pipeline, broker: ApprovalBroker, approval_id: str, client, model: str) -> None:
    """Ask aloud and resolve the approval. Not hearing an answer is a no, like every other unclear reply."""
    request = broker.get(approval_id)
    action = request.summary if len(request.summary) <= MAX_SPOKEN_SUMMARY else request.title
    heard = await pipeline.ask(f"Can I go ahead? {action}.")
    if not heard:
        broker.resolve(approval_id, Decision("deny", "reply", heard))
        return

    verdict = await classify_reply(client, model, request, heard)
    if request.irreversible and verdict in ("allow", "always"):
        # This can't be taken back, and a mishearing would otherwise be enough to do it.
        last_chance = await pipeline.ask("Doing that now. Say stop to cancel.", max_seconds=COUNTDOWN_SECONDS)
        if last_chance is None or _wants_to_stop(last_chance):
            verdict = "deny"
    broker.resolve(approval_id, Decision(verdict, "reply", heard))
