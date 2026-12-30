"""Human Handoff Agent."""
from datetime import UTC, datetime

from sqlalchemy import update

from app.agents import facts
from app.agents.context import Turn
from app.models import Conversation, HandoffEvent


async def start(session, conversation: Conversation, reason: str) -> None:
    if conversation.mode == "human":
        return
    conversation.mode, conversation.handoff_reason, conversation.failed_answers = "human", reason, 0
    session.add(HandoffEvent(conversation_id=conversation.id, reason=reason))


async def finish(session, conversation: Conversation) -> None:
    conversation.mode, conversation.handoff_reason, conversation.assigned_user_id = "bot", "", None
    await session.execute(update(HandoffEvent).where(
        HandoffEvent.conversation_id == conversation.id, HandoffEvent.ended_at.is_(None)).values(ended_at=datetime.now(UTC)))


async def run(turn: Turn) -> None:
    reason = turn.handoff_reason
    if reason == "emergency":
        turn.say("emergency", number=turn.business.emergency_number)
    elif reason == "medical_advice":
        turn.say("medical_advice")
    if reason != "calendar_unavailable":  # that reply already says the team will follow up
        turn.say("handoff" if await facts.is_open(turn.session, turn.business) else "handoff_closed")
    turn.draft.clear()  # a pending "yes" must not be acted on after staff have taken over
    await start(turn.session, turn.conversation, reason)
