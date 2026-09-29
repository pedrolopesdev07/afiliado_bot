import enum
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class InstagramAccount(Base, TimestampMixin):
    __tablename__ = "instagram_accounts"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    ig_id: Mapped[str] = mapped_column(String(100), unique=True)
    oauth_user_id: Mapped[str] = mapped_column(String(100))
    username: Mapped[str] = mapped_column(String(150))
    token_encrypted: Mapped[str] = mapped_column(Text)
    token_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    token_refreshed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), default="connected")
    error: Mapped[str | None] = mapped_column(Text)
    last_webhook_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class InstagramOAuthState(Base):
    __tablename__ = "instagram_oauth_states"
    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class InstagramRule(Base, TimestampMixin):
    __tablename__ = "instagram_rules"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("instagram_accounts.id"))
    name: Mapped[str] = mapped_column(String(150))
    media_id: Mapped[str] = mapped_column(String(100))
    media_label: Mapped[str] = mapped_column(Text)
    keywords: Mapped[list] = mapped_column(JSONB)
    match_mode: Mapped[str] = mapped_column(String(20), default="word")
    message_template: Mapped[str] = mapped_column(Text)
    offer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("offers.id"))
    link_url: Mapped[str | None] = mapped_column(Text)
    marketplace: Mapped[str] = mapped_column(String(50), default="manual")
    affiliate_generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    deleted: Mapped[bool] = mapped_column(Boolean, default=False)


class InstagramReply(Base, TimestampMixin):
    __tablename__ = "instagram_replies"
    __table_args__ = (UniqueConstraint("account_id", "comment_id"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("instagram_accounts.id"))
    rule_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("instagram_rules.id"))
    comment_id: Mapped[str] = mapped_column(String(100))
    media_id: Mapped[str] = mapped_column(String(100))
    comment_text: Mapped[str] = mapped_column(Text)
    commenter_id: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    message_text: Mapped[str | None] = mapped_column(Text)
    message_id: Mapped[str | None] = mapped_column(String(500))
    error: Mapped[str | None] = mapped_column(Text)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OfferStatus(str, enum.Enum):
    draft = "draft"
    ready = "ready"
    scheduled = "scheduled"
    published = "published"
    expired = "expired"
    rejected = "rejected"


class PublicationStatus(str, enum.Enum):
    pending = "pending"
    scheduled = "scheduled"
    sending = "sending"
    sent = "sent"
    failed = "failed"
    cancelled = "cancelled"


class DestinationType(str, enum.Enum):
    channel = "channel"
    group = "group"
    supergroup = "supergroup"


class TemplateType(str, enum.Enum):
    headline = "headline"
    funny = "funny"
    urgency = "urgency"
    cta = "cta"
    body = "body"


class CopyStyle(str, enum.Enum):
    serious = "serious"
    casual = "casual"
    funny = "funny"
    aggressive = "aggressive"
    minimalist = "minimalist"


class OperationMode(str, enum.Enum):
    manual = "manual"
    automatic = "automatic"


class CandidateStatus(str, enum.Enum):
    discovered = "discovered"
    pending_review = "pending_review"
    approved = "approved"
    rejected = "rejected"
    queued = "queued"
    published = "published"
    failed = "failed"


class QueueStatus(str, enum.Enum):
    pending = "pending"
    processing = "processing"
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"


class ScanStatus(str, enum.Enum):
    running = "running"
    completed = "completed"
    failed = "failed"


def pk():
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


class WhatsAppAccount(Base, TimestampMixin):
    __tablename__ = "whatsapp_accounts"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    nickname: Mapped[str] = mapped_column(String(100))
    phone_number: Mapped[str | None] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(30), default="disconnected")
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    daily_limit: Mapped[int] = mapped_column(Integer, default=50)
    hourly_limit: Mapped[int] = mapped_column(Integer, default=10)
    min_interval_seconds: Mapped[int] = mapped_column(Integer, default=300)
    start_hour: Mapped[int] = mapped_column(Integer, default=9)
    end_hour: Mapped[int] = mapped_column(Integer, default=22)
    restricted_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WhatsAppEvent(Base, TimestampMixin):
    __tablename__ = "whatsapp_events"
    id: Mapped[uuid.UUID] = pk()
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("whatsapp_accounts.id"), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    detail: Mapped[str] = mapped_column(String(500))


class WhatsAppDestination(Base, TimestampMixin):
    __tablename__ = "whatsapp_destinations"
    __table_args__ = (UniqueConstraint("account_id", "group_id"),)
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("whatsapp_accounts.id"))
    group_id: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    selected: Mapped[bool] = mapped_column(Boolean, default=False)


class WhatsAppPublication(Base, TimestampMixin):
    __tablename__ = "whatsapp_publications"
    __table_args__ = (UniqueConstraint("user_id", "request_key", "group_id"),)
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("whatsapp_accounts.id"), index=True)
    destination_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("whatsapp_destinations.id"))
    offer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("offers.id"))
    group_id: Mapped[str] = mapped_column(String(100))
    request_key: Mapped[str] = mapped_column(String(36))
    text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    message_id: Mapped[str | None] = mapped_column(String(150))
    error: Mapped[str | None] = mapped_column(String(500))
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("product_candidates.id"))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    priority: Mapped[int] = mapped_column(Integer, default=0)


class User(Base, TimestampMixin):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = pk()
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class TelegramBot(Base, TimestampMixin):
    __tablename__ = "telegram_bots"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(100))
    telegram_id: Mapped[str] = mapped_column(String(40), unique=True)
    username: Mapped[str | None] = mapped_column(String(100))
    token_encrypted: Mapped[str] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class TelegramDestination(Base, TimestampMixin):
    __tablename__ = "telegram_destinations"
    __table_args__ = (UniqueConstraint("bot_id", "chat_id"),)
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    bot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("telegram_bots.id"))
    name: Mapped[str] = mapped_column(String(150))
    chat_id: Mapped[str] = mapped_column(String(100))
    username: Mapped[str | None] = mapped_column(String(100))
    destination_type: Mapped[DestinationType] = mapped_column(Enum(DestinationType))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    bot_can_post: Mapped[bool] = mapped_column(Boolean, default=False)


class Product(Base, TimestampMixin):
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("marketplace", "external_id"),)
    id: Mapped[uuid.UUID] = pk()
    marketplace: Mapped[str] = mapped_column(String(50))
    external_id: Mapped[str] = mapped_column(String(150))
    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(100))
    image_url: Mapped[str] = mapped_column(Text)
    product_url: Mapped[str] = mapped_column(Text)
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    original_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    discount_percentage: Mapped[int | None] = mapped_column(Integer)
    installments: Mapped[int | None] = mapped_column(Integer)
    installment_value: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    available: Mapped[bool] = mapped_column(Boolean, default=True)
    product_metadata: Mapped[dict] = mapped_column("metadata", JSONB, default=dict)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Offer(Base, TimestampMixin):
    __tablename__ = "offers"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), index=True)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"))
    affiliate_url: Mapped[str | None] = mapped_column(Text)
    affiliate_generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    affiliate_registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    price_snapshot: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    original_price_snapshot: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    discount_snapshot: Mapped[int | None] = mapped_column(Integer)
    coupon: Mapped[str | None] = mapped_column(String(100))
    generated_text: Mapped[str] = mapped_column(Text, default="")
    edited_text: Mapped[str | None] = mapped_column(Text)
    status: Mapped[OfferStatus] = mapped_column(Enum(OfferStatus), default=OfferStatus.draft)
    commission_category: Mapped[str | None] = mapped_column(String(150))
    estimated_direct_commission: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    estimated_indirect_commission: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    estimated_coupon_commission: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    product: Mapped[Product] = relationship()


class Publication(Base, TimestampMixin):
    __tablename__ = "publications"
    id: Mapped[uuid.UUID] = pk()
    offer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("offers.id"))
    bot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("telegram_bots.id"))
    destination_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("telegram_destinations.id"))
    text: Mapped[str] = mapped_column(Text)
    image_url: Mapped[str | None] = mapped_column(Text)
    telegram_message_id: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[PublicationStatus] = mapped_column(
        Enum(PublicationStatus), default=PublicationStatus.pending
    )
    error_message: Mapped[str | None] = mapped_column(Text)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MessageTemplate(Base, TimestampMixin):
    __tablename__ = "message_templates"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    name: Mapped[str] = mapped_column(String(150))
    template_type: Mapped[TemplateType] = mapped_column(Enum(TemplateType))
    category: Mapped[str | None] = mapped_column(String(100))
    content: Mapped[str] = mapped_column(Text)
    style: Mapped[CopyStyle] = mapped_column(Enum(CopyStyle), default=CopyStyle.funny)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    weight: Mapped[int] = mapped_column(Integer, default=1)
    use_count: Mapped[int] = mapped_column(Integer, default=0)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AutomationSettings(Base, TimestampMixin):
    __tablename__ = "automation_settings"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), unique=True)
    publication_policy: Mapped[dict] = mapped_column(JSONB, default=dict)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    operation_mode: Mapped[OperationMode] = mapped_column(
        Enum(OperationMode), default=OperationMode.manual
    )
    minimum_interval_minutes: Mapped[int] = mapped_column(Integer, default=15)
    maximum_interval_minutes: Mapped[int] = mapped_column(Integer, default=45)
    hourly_limit: Mapped[int] = mapped_column(Integer, default=4)
    run_all_day: Mapped[bool] = mapped_column(Boolean, default=True)
    allowed_start_minute: Mapped[int] = mapped_column(Integer, default=8 * 60)
    allowed_end_minute: Mapped[int] = mapped_column(Integer, default=22 * 60)
    minimum_offer_score: Mapped[int] = mapped_column(Integer, default=70)
    copy_style: Mapped[CopyStyle] = mapped_column(Enum(CopyStyle), default=CopyStyle.casual)
    scheduled_send_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    scheduled_send_hour: Mapped[int] = mapped_column(Integer, default=12)
    scheduled_send_minute: Mapped[int] = mapped_column(Integer, default=0)
    scheduled_send_quantity: Mapped[int] = mapped_column(Integer, default=10)
    scheduled_slots: Mapped[list] = mapped_column(JSONB, default=list)
    scheduled_send_last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    repeat_block_days: Mapped[int] = mapped_column(Integer, default=30)
    last_worker_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_scheduler_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MiningRule(Base, TimestampMixin):
    __tablename__ = "mining_rules"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(150))
    marketplace: Mapped[str] = mapped_column(String(50))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    categories: Mapped[list] = mapped_column(JSONB, default=list)
    required_keywords: Mapped[list] = mapped_column(JSONB, default=list)
    blocked_keywords: Mapped[list] = mapped_column(JSONB, default=list)
    filters: Mapped[dict] = mapped_column(JSONB, default=dict)
    minimum_discount: Mapped[int] = mapped_column(Integer, default=0)
    minimum_rating: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    minimum_sales: Mapped[int] = mapped_column(Integer, default=0)
    minimum_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    maximum_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    run_every_minutes: Mapped[int] = mapped_column(Integer, default=60)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    bot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("telegram_bots.id"))
    destination_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("telegram_destinations.id")
    )
    destination_ids: Mapped[list] = mapped_column(JSONB, default=list)


class MarketplaceCategory(Base, TimestampMixin):
    __tablename__ = "marketplace_categories"
    __table_args__ = (UniqueConstraint("marketplace", "slug"),)
    id: Mapped[uuid.UUID] = pk()
    marketplace: Mapped[str] = mapped_column(String(50), index=True)
    external_id: Mapped[str | None] = mapped_column(String(100))
    slug: Mapped[str] = mapped_column(String(120))
    name: Mapped[str] = mapped_column(String(150))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class ProductCandidate(Base, TimestampMixin):
    __tablename__ = "product_candidates"
    __table_args__ = (UniqueConstraint("user_id", "marketplace", "external_id"),)
    id: Mapped[uuid.UUID] = pk()
    discovery_metadata: Mapped[dict] = mapped_column(JSONB, default=dict)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    marketplace: Mapped[str] = mapped_column(String(50))
    external_id: Mapped[str] = mapped_column(String(150))
    title: Mapped[str] = mapped_column(String(500))
    product_url: Mapped[str] = mapped_column(Text)
    affiliate_url: Mapped[str | None] = mapped_column(Text)
    affiliate_generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    affiliate_registered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    image_url: Mapped[str] = mapped_column(Text)
    current_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    original_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    discount_percentage: Mapped[int | None] = mapped_column(Integer)
    sales_count: Mapped[int | None] = mapped_column(Integer)
    rating: Mapped[Decimal | None] = mapped_column(Numeric(3, 2))
    stock_quantity: Mapped[int | None] = mapped_column(Integer)
    trend_score: Mapped[int] = mapped_column(Integer, default=0)
    offer_score: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[CandidateStatus] = mapped_column(
        Enum(CandidateStatus), default=CandidateStatus.pending_review
    )
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_rule_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("mining_rules.id"))
    message_text: Mapped[str | None] = mapped_column(Text)
    score_details: Mapped[dict] = mapped_column(JSONB, default=dict)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    marketplace_category_id: Mapped[str | None] = mapped_column(String(100))
    category_name: Mapped[str | None] = mapped_column(String(150))
    direct_commission_rate: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    indirect_commission_rate: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    coupon_commission_rate: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    estimated_direct_commission: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    estimated_indirect_commission: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    estimated_coupon_commission: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))


class CommissionRate(Base, TimestampMixin):
    __tablename__ = "commission_rates"
    __table_args__ = (UniqueConstraint("marketplace", "affiliate_profile", "category_name", "effective_from"),)
    id: Mapped[uuid.UUID] = pk()
    marketplace: Mapped[str] = mapped_column(String(50), default="mercado_livre")
    affiliate_profile: Mapped[str] = mapped_column(String(50), default="generalist")
    category_name: Mapped[str] = mapped_column(String(150))
    direct_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    indirect_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    coupon_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    effective_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_url: Mapped[str | None] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class PriceHistory(Base):
    __tablename__ = "price_history"
    id: Mapped[uuid.UUID] = pk()
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"))
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    original_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    available: Mapped[bool] = mapped_column(Boolean, default=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class StockHistory(Base):
    __tablename__ = "stock_history"
    id: Mapped[uuid.UUID] = pk()
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("products.id"))
    quantity: Mapped[int | None] = mapped_column(Integer)
    available: Mapped[bool] = mapped_column(Boolean, default=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PublicationQueue(Base, TimestampMixin):
    __tablename__ = "publication_queue"
    id: Mapped[uuid.UUID] = pk()
    offer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("offers.id"))
    bot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("telegram_bots.id"))
    destination_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("telegram_destinations.id"))
    priority: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[QueueStatus] = mapped_column(Enum(QueueStatus), default=QueueStatus.pending)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    maximum_attempts: Mapped[int] = mapped_column(Integer, default=3)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("product_candidates.id"))
    idempotency_key: Mapped[str | None] = mapped_column(String(255), unique=True)
    link_batch_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("link_import_batches.id"))


class LinkImportBatch(Base, TimestampMixin):
    __tablename__ = "link_import_batches"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(150))
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    minimum_interval_minutes: Mapped[int] = mapped_column(Integer, default=15)
    maximum_interval_minutes: Mapped[int] = mapped_column(Integer, default=15)
    hourly_limit: Mapped[int] = mapped_column(Integer, default=4)
    run_all_day: Mapped[bool] = mapped_column(Boolean, default=True)
    allowed_start_minute: Mapped[int] = mapped_column(Integer, default=480)
    allowed_end_minute: Mapped[int] = mapped_column(Integer, default=1320)
    repeat_block_days: Mapped[int] = mapped_column(Integer, default=30)


class LinkImportItem(Base, TimestampMixin):
    __tablename__ = "link_import_items"
    __table_args__ = (UniqueConstraint("batch_id", "url"),)
    id: Mapped[uuid.UUID] = pk()
    batch_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("link_import_batches.id"), index=True)
    url: Mapped[str] = mapped_column(String(2048))
    sequence: Mapped[int] = mapped_column(Integer)
    offer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("offers.id"))
    error: Mapped[str | None] = mapped_column(Text)


class ScanRun(Base):
    __tablename__ = "scan_runs"
    id: Mapped[uuid.UUID] = pk()
    rule_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("mining_rules.id"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"))
    status: Mapped[ScanStatus] = mapped_column(Enum(ScanStatus), default=ScanStatus.running)
    items_found: Mapped[int] = mapped_column(Integer, default=0)
    items_accepted: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SystemEvent(Base):
    __tablename__ = "system_events"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    severity: Mapped[str] = mapped_column(String(20), default="info")
    code: Mapped[str] = mapped_column(String(100))
    message: Mapped[str] = mapped_column(Text)
    details: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AffiliateSelection(Base, TimestampMixin):
    __tablename__ = "affiliate_selections"
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str] = mapped_column(String(150), default="Seleção Mercado Livre")
    status: Mapped[str] = mapped_column(String(30), default="draft")
    version: Mapped[int] = mapped_column(Integer, default=1)


class MercadoLivreCapture(Base, TimestampMixin):
    __tablename__ = "mercado_livre_captures"
    __table_args__ = (UniqueConstraint("user_id", "capture_key"),)
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    capture_key: Mapped[uuid.UUID] = mapped_column()
    input_digest: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(150))
    source_url: Mapped[str] = mapped_column(Text)
    items: Mapped[list] = mapped_column(JSONB)
    version: Mapped[int] = mapped_column(Integer, default=1)
    selection_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("affiliate_selections.id"))


class AliExpressCapture(Base, TimestampMixin):
    __tablename__ = "aliexpress_captures"
    __table_args__ = (UniqueConstraint("user_id", "capture_key"),)
    id: Mapped[uuid.UUID] = pk()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id"), index=True)
    capture_key: Mapped[uuid.UUID] = mapped_column()
    input_digest: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(150))
    source_url: Mapped[str] = mapped_column(Text)
    items: Mapped[list] = mapped_column(JSONB)
    version: Mapped[int] = mapped_column(Integer, default=1)
    selection_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("affiliate_selections.id"))


class AffiliateBatch(Base, TimestampMixin):
    __tablename__ = "affiliate_batches"
    __table_args__ = (UniqueConstraint("selection_id", "number"), CheckConstraint("number > 0"))
    id: Mapped[uuid.UUID] = pk()
    selection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("affiliate_selections.id"))
    number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30), default="ready_to_copy")
    input_digest: Mapped[str | None] = mapped_column(String(64))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AffiliateSelectionItem(Base):
    __tablename__ = "affiliate_selection_items"
    __table_args__ = (
        UniqueConstraint("selection_id", "candidate_id"),
        UniqueConstraint("selection_id", "sequence"),
        UniqueConstraint("batch_id", "batch_position"),
        CheckConstraint("sequence > 0"),
        CheckConstraint("(batch_id IS NULL AND batch_position IS NULL) OR (batch_id IS NOT NULL AND batch_position > 0)"),
    )
    id: Mapped[uuid.UUID] = pk()
    selection_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("affiliate_selections.id"))
    candidate_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("product_candidates.id"))
    sequence: Mapped[int] = mapped_column(Integer)
    batch_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("affiliate_batches.id"))
    batch_position: Mapped[int | None] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(JSONB, default=dict)
    affiliate_url: Mapped[str | None] = mapped_column(Text)
    offer_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("offers.id"), unique=True)
