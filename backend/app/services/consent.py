"""WhatsApp opt-in records and the 24-hour customer service window."""
from datetime import UTC, datetime, timedelta

from app.models import Conversation, Customer

WINDOW = timedelta(hours=24)


def opt_in(customer: Customer, source: str) -> None:
    customer.opt_in_status, customer.opt_in_source, customer.opt_in_at = "opted_in", source, datetime.now(UTC)


def opt_out(customer: Customer, source: str) -> None:
    customer.opt_in_status, customer.opt_in_source, customer.opted_out_at = "opted_out", source, datetime.now(UTC)


def window_open(conversation: Conversation) -> bool:
    last = conversation.last_inbound_at
    return bool(last and datetime.now(UTC) - last < WINDOW)
