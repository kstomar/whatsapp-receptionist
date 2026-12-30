from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import BusinessSettings, Conversation, Customer, Message, Service
from app.services.i18n import t


@dataclass
class Reply:
    """Provider-neutral outbound message. whatsapp.py turns it into the Meta format."""
    body: str
    type: str = "text"  # text | buttons | list | location
    options: list[dict] = field(default_factory=list)  # {"id", "title", "description"}
    location: dict | None = None
    sources: list[dict] = field(default_factory=list)


@dataclass
class Turn:
    """Everything one customer message needs. Nodes read and modify it; nothing is committed until the end."""
    session: AsyncSession
    business: BusinessSettings
    conversation: Conversation
    customer: Customer
    message: Message
    text: str
    language: str
    history: list[dict]
    services: list[Service]
    draft: dict  # persisted conversation state
    choice: str = ""  # ID of a tapped button or list row
    attachment: str = ""  # text extracted from an image or document
    understanding: dict = field(default_factory=dict)
    passages: list = field(default_factory=list)
    replies: list[Reply] = field(default_factory=list)
    handoff_reason: str = ""
    appointment_changed: bool = False

    def say(self, key: str, **values) -> None:
        self.replies.append(Reply(t(key, self.language, **values)))

    def service(self, service_id: int | None) -> Service | None:
        return next((s for s in self.services if s.id == service_id), None)

    @property
    def medical(self) -> bool:
        return self.business.business_type == "medical"


def turn_of(config: dict) -> Turn:
    return config["configurable"]["turn"]
