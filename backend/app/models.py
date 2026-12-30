from datetime import date, datetime, time
from decimal import Decimal
from uuid import uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Column, Computed, Date, DateTime, Float, ForeignKey, Index, Integer,
    Numeric, String, Table, Text, Time, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, ExcludeConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

EMBEDDING_DIMENSIONS = 384


class Base(DeclarativeBase):
    __mapper_args__ = {"eager_defaults": True}  # read updated_at back with RETURNING; async sessions cannot lazy-load it
    type_annotation_map = {datetime: DateTime(timezone=True), dict: JSONB, list: JSONB, str: Text}


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class User(Timestamps, Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    role: Mapped[str] = mapped_column(String(20), default="staff")  # owner | staff
    password_hash: Mapped[str]
    is_active: Mapped[bool] = mapped_column(default=True)
    token_version: Mapped[int] = mapped_column(default=0)


class BusinessSettings(Timestamps, Base):
    """Exactly one row (id=1): this application serves one business."""
    __tablename__ = "business_settings"
    __table_args__ = (CheckConstraint("id = 1", name="single_row"),)
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(default="My Business")
    description: Mapped[str] = mapped_column(default="")
    logo_path: Mapped[str | None]
    business_type: Mapped[str] = mapped_column(String(20), default="general")  # general | medical
    address: Mapped[str] = mapped_column(default="")
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    maps_url: Mapped[str] = mapped_column(default="")
    phone: Mapped[str] = mapped_column(default="")
    email: Mapped[str] = mapped_column(default="")
    website: Mapped[str] = mapped_column(default="")
    timezone: Mapped[str] = mapped_column(default="Asia/Kolkata")
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    tone: Mapped[str] = mapped_column(default="Warm, polite and concise")
    greeting: Mapped[str] = mapped_column(default="")
    languages: Mapped[list] = mapped_column(default=lambda: ["en", "hi", "hinglish"])
    default_language: Mapped[str] = mapped_column(String(10), default="en")
    ai_enabled: Mapped[bool] = mapped_column(default=True)
    default_duration_minutes: Mapped[int] = mapped_column(default=30)
    slot_step_minutes: Mapped[int] = mapped_column(default=30)
    buffer_minutes: Mapped[int] = mapped_column(default=0)
    min_notice_minutes: Mapped[int] = mapped_column(default=60)
    max_advance_days: Mapped[int] = mapped_column(default=30)
    reminder_hours: Mapped[list] = mapped_column(default=lambda: [24, 2])
    reminder_template: Mapped[str] = mapped_column(default="appointment_reminder")
    escalation_keywords: Mapped[list] = mapped_column(default=list)
    escalate_on_complaint: Mapped[bool] = mapped_column(default=True)
    max_failed_answers: Mapped[int] = mapped_column(default=2)
    hourly_message_limit: Mapped[int] = mapped_column(default=60)
    emergency_number: Mapped[str] = mapped_column(default="112")


class WorkingHours(Base):
    __tablename__ = "working_hours"
    __table_args__ = (CheckConstraint("end_time > start_time", name="working_hours_order"),
                      CheckConstraint("weekday between 0 and 6", name="working_hours_weekday"))
    id: Mapped[int] = mapped_column(primary_key=True)
    weekday: Mapped[int]  # Monday = 0
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)


class Holiday(Base):
    __tablename__ = "holidays"
    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, unique=True)
    name: Mapped[str] = mapped_column(default="")


staff_services = Table(
    "staff_services", Base.metadata,
    Column("staff_id", ForeignKey("staff.id", ondelete="CASCADE"), primary_key=True),
    Column("service_id", ForeignKey("services.id", ondelete="CASCADE"), primary_key=True),
)


class Staff(Timestamps, Base):
    __tablename__ = "staff"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    title: Mapped[str] = mapped_column(default="")
    is_active: Mapped[bool] = mapped_column(default=True)
    google_calendar_id: Mapped[str] = mapped_column(default="")
    services: Mapped[list["Service"]] = relationship(secondary=staff_services, lazy="selectin")
    hours: Mapped[list["StaffHours"]] = relationship(cascade="all, delete-orphan", lazy="selectin")
    time_off: Mapped[list["StaffTimeOff"]] = relationship(cascade="all, delete-orphan", lazy="selectin")


class StaffHours(Base):
    """Optional per-staff hours. A staff member with none follows business hours."""
    __tablename__ = "staff_hours"
    __table_args__ = (CheckConstraint("end_time > start_time", name="staff_hours_order"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    staff_id: Mapped[int] = mapped_column(ForeignKey("staff.id", ondelete="CASCADE"), index=True)
    weekday: Mapped[int]
    start_time: Mapped[time] = mapped_column(Time)
    end_time: Mapped[time] = mapped_column(Time)


class StaffTimeOff(Base):
    __tablename__ = "staff_time_off"
    __table_args__ = (CheckConstraint("ends_at > starts_at", name="time_off_order"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    staff_id: Mapped[int] = mapped_column(ForeignKey("staff.id", ondelete="CASCADE"), index=True)
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    reason: Mapped[str] = mapped_column(default="")


class Service(Timestamps, Base):
    __tablename__ = "services"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)
    description: Mapped[str] = mapped_column(default="")
    aliases: Mapped[list] = mapped_column(default=list)
    price_type: Mapped[str] = mapped_column(String(20), default="on_request")  # fixed|from|range|free|on_request
    price_min: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    price_max: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    price_approved: Mapped[bool] = mapped_column(default=False)
    duration_minutes: Mapped[int | None]
    is_bookable: Mapped[bool] = mapped_column(default=True)
    is_active: Mapped[bool] = mapped_column(default=True)


class Faq(Timestamps, Base):
    __tablename__ = "faqs"
    id: Mapped[int] = mapped_column(primary_key=True)
    question: Mapped[str]
    answer: Mapped[str]
    is_active: Mapped[bool] = mapped_column(default=True)


class KnowledgeSource(Timestamps, Base):
    __tablename__ = "knowledge_sources"
    __table_args__ = (UniqueConstraint("kind", "reference", name="uq_knowledge_reference"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))  # file | url | text | faq
    title: Mapped[str]
    reference: Mapped[str]  # URL, storage path, or "faq:<id>"
    mime_type: Mapped[str] = mapped_column(default="")
    content: Mapped[str] = mapped_column(default="")
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|processing|ready|failed
    error: Mapped[str] = mapped_column(default="")
    chunk_count: Mapped[int] = mapped_column(default=0)


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        Index("ix_chunks_search", "search", postgresql_using="gin"),
        Index("ix_chunks_embedding", "embedding", postgresql_using="hnsw",
              postgresql_ops={"embedding": "vector_cosine_ops"}),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("knowledge_sources.id", ondelete="CASCADE"), index=True)
    position: Mapped[int]
    content: Mapped[str]
    embedding = mapped_column(Vector(EMBEDDING_DIMENSIONS), nullable=False)
    search = mapped_column(TSVECTOR, Computed("to_tsvector('english', content)", persisted=True))
    source: Mapped[KnowledgeSource] = relationship(lazy="joined")


class Customer(Timestamps, Base):
    __tablename__ = "customers"
    __table_args__ = (CheckConstraint("phone IS NOT NULL OR wa_user_id IS NOT NULL", name="customer_identifier"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    # Meta may omit the phone number for people who use a username, so either identifier can be missing.
    phone: Mapped[str | None] = mapped_column(String(32), unique=True)
    wa_user_id: Mapped[str | None] = mapped_column(String(200), unique=True)
    profile_name: Mapped[str] = mapped_column(default="")
    name: Mapped[str] = mapped_column(default="")
    email: Mapped[str] = mapped_column(default="")
    notes: Mapped[str] = mapped_column(default="")
    language: Mapped[str] = mapped_column(String(10), default="")
    opt_in_status: Mapped[str] = mapped_column(String(20), default="unknown")  # unknown|opted_in|opted_out
    opt_in_source: Mapped[str] = mapped_column(default="")
    opt_in_at: Mapped[datetime | None]
    opted_out_at: Mapped[datetime | None]

    @property
    def label(self) -> str:
        return self.name or self.profile_name or (f"+{self.phone}" if self.phone else "WhatsApp user")


class Conversation(Timestamps, Base):
    __tablename__ = "conversations"
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), unique=True)
    mode: Mapped[str] = mapped_column(String(10), default="bot", index=True)  # bot | human
    handoff_reason: Mapped[str] = mapped_column(default="")
    assigned_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    last_inbound_at: Mapped[datetime | None]
    last_message_at: Mapped[datetime | None] = mapped_column(index=True)
    unread_count: Mapped[int] = mapped_column(default=0)
    failed_answers: Mapped[int] = mapped_column(default=0)
    state: Mapped[dict] = mapped_column(default=dict)
    state_version: Mapped[int] = mapped_column(default=0)
    summary: Mapped[str] = mapped_column(default="")
    summarised_at: Mapped[datetime | None]
    customer: Mapped[Customer] = relationship(lazy="joined")


class Message(Base):
    """Conversation history. Outbound rows double as the transactional send queue."""
    __tablename__ = "messages"
    __table_args__ = (
        Index("ix_messages_conversation", "conversation_id", "id"),
        Index("ix_messages_unprocessed", "conversation_id",
              postgresql_where=text("direction = 'in' AND processed_at IS NULL")),
        Index("ix_messages_queued", "next_attempt_at", postgresql_where=text("status = 'queued'")),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    direction: Mapped[str] = mapped_column(String(3))  # in | out
    sender: Mapped[str] = mapped_column(String(10))  # customer | bot | staff | system
    wa_message_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    type: Mapped[str] = mapped_column(String(20), default="text")
    body: Mapped[str] = mapped_column(default="")
    payload: Mapped[dict] = mapped_column(default=dict)
    media_id: Mapped[str | None]
    media_mime: Mapped[str] = mapped_column(default="")
    media_path: Mapped[str | None]
    media_name: Mapped[str] = mapped_column(default="")
    media_text: Mapped[str] = mapped_column(default="")
    language: Mapped[str] = mapped_column(String(10), default="")
    intent: Mapped[str] = mapped_column(String(40), default="")
    sources: Mapped[list] = mapped_column(default=list)
    status: Mapped[str] = mapped_column(String(20), default="received")  # received|queued|sent|delivered|read|failed
    error: Mapped[str] = mapped_column(default="")
    attempts: Mapped[int] = mapped_column(default=0)
    next_attempt_at: Mapped[datetime | None]
    processed_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)


class HandoffEvent(Base):
    __tablename__ = "handoff_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    reason: Mapped[str]
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    ended_at: Mapped[datetime | None]


class Lead(Timestamps, Base):
    __tablename__ = "leads"
    __table_args__ = (Index("uq_open_lead", "customer_id", unique=True,
                            postgresql_where=text("status IN ('new','contacted','qualified')")),)
    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    service_id: Mapped[int | None] = mapped_column(ForeignKey("services.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(20), default="new")  # new|contacted|qualified|won|lost
    requirement: Mapped[str] = mapped_column(default="")
    preferred_time: Mapped[str] = mapped_column(default="")
    budget: Mapped[str] = mapped_column(default="")
    notes: Mapped[str] = mapped_column(default="")
    crm_pending: Mapped[bool] = mapped_column(default=True)
    crm_attempts: Mapped[int] = mapped_column(default=0)
    crm_error: Mapped[str] = mapped_column(default="")
    customer: Mapped[Customer] = relationship(lazy="joined")
    service: Mapped[Service | None] = relationship(lazy="joined")


class Appointment(Timestamps, Base):
    __tablename__ = "appointments"
    __table_args__ = (
        CheckConstraint("ends_at > starts_at AND blocked_until >= ends_at", name="appointment_order"),
        # The database, not application code, has the final say on double booking.
        ExcludeConstraint((Column("staff_id"), "="),
                          (func.tstzrange(Column("starts_at"), Column("blocked_until")), "&&"),
                          name="no_double_booking", using="gist", where=text("status = 'booked'")),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    uid: Mapped[str] = mapped_column(String(32), unique=True, default=lambda: uuid4().hex)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), index=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="RESTRICT"))
    staff_id: Mapped[int] = mapped_column(ForeignKey("staff.id", ondelete="RESTRICT"))
    starts_at: Mapped[datetime] = mapped_column(index=True)
    ends_at: Mapped[datetime]
    blocked_until: Mapped[datetime]
    status: Mapped[str] = mapped_column(String(20), default="booked")  # booked|cancelled|completed|no_show
    source: Mapped[str] = mapped_column(String(20), default="whatsapp")
    notes: Mapped[str] = mapped_column(default="")
    calendar_event_id: Mapped[str | None]
    calendar_pending: Mapped[bool] = mapped_column(default=True)
    calendar_attempts: Mapped[int] = mapped_column(default=0)
    calendar_error: Mapped[str] = mapped_column(default="")
    customer: Mapped[Customer] = relationship(lazy="joined")
    service: Mapped[Service] = relationship(lazy="joined")
    staff: Mapped[Staff] = relationship(lazy="joined")


class Reminder(Base):
    __tablename__ = "reminders"
    __table_args__ = (UniqueConstraint("appointment_id", "hours_before", name="uq_reminder"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    appointment_id: Mapped[int] = mapped_column(ForeignKey("appointments.id", ondelete="CASCADE"))
    hours_before: Mapped[int]
    due_at: Mapped[datetime] = mapped_column(index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")  # pending|sent|skipped|cancelled
    reason: Mapped[str] = mapped_column(default="")
    message_id: Mapped[int | None] = mapped_column(ForeignKey("messages.id", ondelete="SET NULL"))


class MessageTemplate(Timestamps, Base):
    __tablename__ = "message_templates"
    __table_args__ = (UniqueConstraint("name", "language", name="uq_template"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(512))
    language: Mapped[str] = mapped_column(String(15), default="en")
    category: Mapped[str] = mapped_column(String(20), default="UTILITY")
    body: Mapped[str]
    example: Mapped[list] = mapped_column(default=list)
    status: Mapped[str] = mapped_column(String(20), default="DRAFT")  # DRAFT|PENDING|APPROVED|REJECTED|...
    meta_id: Mapped[str] = mapped_column(default="")
    error: Mapped[str] = mapped_column(default="")


class Integration(Timestamps, Base):
    __tablename__ = "integrations"
    key: Mapped[str] = mapped_column(String(30), primary_key=True)
    config: Mapped[dict] = mapped_column(default=dict)
    secrets: Mapped[str] = mapped_column(default="")  # Fernet-encrypted JSON


class UsageRecord(Base):
    __tablename__ = "usage_records"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    provider: Mapped[str] = mapped_column(String(30))
    model: Mapped[str] = mapped_column(String(120))
    purpose: Mapped[str] = mapped_column(String(30))
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    seconds: Mapped[float] = mapped_column(Float, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    success: Mapped[bool] = mapped_column(Boolean, default=True)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    conversation_id: Mapped[int | None] = mapped_column(ForeignKey("conversations.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
