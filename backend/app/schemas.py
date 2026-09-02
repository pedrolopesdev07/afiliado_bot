from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.db.base import (
    CandidateStatus,
    CopyStyle,
    DestinationType,
    OfferStatus,
    OperationMode,
    PublicationStatus,
)


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class UserOut(ORMModel):
    id: UUID
    email: str


class BotTestIn(BaseModel):
    token: str = Field(min_length=20)


class BotCreate(BotTestIn):
    name: str = Field(min_length=2, max_length=100)


class BotOut(ORMModel):
    id: UUID
    name: str
    telegram_id: str
    username: str | None
    active: bool


class OfferImportIn(BaseModel):
    url: str = Field(min_length=10, max_length=2048)
    affiliate_url: str | None = Field(default=None, max_length=2048)
    coupon: str | None = Field(default=None, max_length=100)


class DestinationCreate(BaseModel):
    bot_id: UUID
    chat_id: str
    name: str


class DestinationOut(ORMModel):
    id: UUID
    bot_id: UUID
    name: str
    chat_id: str
    username: str | None
    destination_type: DestinationType
    active: bool
    bot_can_post: bool


class ProductCreate(BaseModel):
    marketplace: str = "manual"
    external_id: str
    title: str
    image_url: str
    product_url: str
    price: Decimal = Field(gt=0)
    original_price: Decimal | None = None
    discount_percentage: int | None = Field(default=None, ge=0, le=100)
    installments: int | None = None
    installment_value: Decimal | None = None
    category: str | None = None


class ProductOut(ORMModel):
    id: UUID
    marketplace: str
    external_id: str
    title: str
    image_url: str
    product_url: str
    price: Decimal
    original_price: Decimal | None
    discount_percentage: int | None
    installments: int | None
    installment_value: Decimal | None
    category: str | None


class OfferCreate(BaseModel):
    product: ProductCreate
    affiliate_url: str | None = None
    coupon: str | None = None


class OfferUpdate(BaseModel):
    edited_text: str = Field(min_length=1, max_length=1024)


class OfferOut(ORMModel):
    id: UUID
    product_id: UUID
    affiliate_url: str | None
    price_snapshot: Decimal
    original_price_snapshot: Decimal | None
    discount_snapshot: int | None
    coupon: str | None
    generated_text: str
    edited_text: str | None
    status: OfferStatus
    commission_category: str | None
    estimated_direct_commission: Decimal | None
    estimated_indirect_commission: Decimal | None
    estimated_coupon_commission: Decimal | None
    product: ProductOut


class PublicationCreate(BaseModel):
    offer_id: UUID
    bot_id: UUID
    destination_id: UUID


class PublicationOut(ORMModel):
    id: UUID
    offer_id: UUID
    bot_id: UUID
    destination_id: UUID
    text: str
    image_url: str | None
    telegram_message_id: str | None
    status: PublicationStatus
    error_message: str | None
    sent_at: datetime | None
    created_at: datetime


class AutomationSettingsIn(BaseModel):
    enabled: bool = False
    operation_mode: OperationMode = OperationMode.manual
    minimum_interval_minutes: int = Field(default=15, ge=1, le=1440)
    maximum_interval_minutes: int = Field(default=45, ge=1, le=1440)
    hourly_limit: int = Field(default=4, ge=1, le=100)
    allowed_start_hour: int = Field(default=8, ge=0, le=23)
    allowed_end_hour: int = Field(default=22, ge=0, le=23)
    ai_enabled: bool = False
    minimum_offer_score: int = Field(default=70, ge=0, le=100)
    copy_style: CopyStyle = CopyStyle.casual
    bulk_enabled: bool = False
    bulk_quantity: int = Field(default=10, ge=1, le=50)
    bulk_hour: int = Field(default=12, ge=0, le=23)
    bulk_minute: int = Field(default=0, ge=0, le=59)


class AutomationSettingsOut(AutomationSettingsIn, ORMModel):
    id: UUID
    user_id: UUID
    bulk_last_run_at: datetime | None


class MiningRuleIn(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    marketplace: str = Field(pattern="^(mercado_livre|shopee)$")
    enabled: bool = True
    categories: list[str] = []
    required_keywords: list[str] = []
    blocked_keywords: list[str] = []
    minimum_discount: int = Field(default=0, ge=0, le=100)
    minimum_rating: Decimal | None = Field(default=None, ge=0, le=5)
    minimum_sales: int = Field(default=0, ge=0)
    minimum_price: Decimal | None = Field(default=None, ge=0)
    maximum_price: Decimal | None = Field(default=None, ge=0)
    run_every_minutes: int = Field(default=60, ge=5, le=10080)
    bot_id: UUID | None = None
    destination_id: UUID | None = None


class MiningRuleOut(MiningRuleIn, ORMModel):
    id: UUID
    user_id: UUID
    last_run_at: datetime | None
    next_run_at: datetime | None


class MiningRunIn(BaseModel):
    limit: int = Field(default=20, ge=1, le=50)
    force_review: bool = False


class CandidateCreate(BaseModel):
    marketplace: str = Field(pattern="^(mercado_livre|shopee|manual)$")
    external_id: str = Field(min_length=1, max_length=150)
    title: str = Field(min_length=2, max_length=500)
    product_url: str
    affiliate_url: str | None = None
    image_url: str
    current_price: Decimal = Field(gt=0)
    original_price: Decimal | None = Field(default=None, gt=0)
    discount_percentage: int | None = Field(default=None, ge=0, le=100)
    sales_count: int | None = None
    rating: Decimal | None = Field(default=None, ge=0, le=5)
    stock_quantity: int | None = None
    marketplace_category_id: str | None = Field(default=None, max_length=100)
    category_name: str | None = Field(default=None, max_length=150)


class CandidateOut(CandidateCreate, ORMModel):
    id: UUID
    user_id: UUID
    trend_score: int
    offer_score: int
    status: CandidateStatus
    rejection_reason: str | None
    reviewed_at: datetime | None
    created_at: datetime
    message_text: str | None
    score_details: dict
    last_seen_at: datetime | None
    marketplace_category_id: str | None
    category_name: str | None
    direct_commission_rate: Decimal | None
    indirect_commission_rate: Decimal | None
    coupon_commission_rate: Decimal | None
    estimated_direct_commission: Decimal | None
    estimated_indirect_commission: Decimal | None
    estimated_coupon_commission: Decimal | None


class CandidateApprove(BaseModel):
    affiliate_url: str | None = Field(default=None, max_length=2048)
    message_text: str | None = Field(default=None, min_length=1, max_length=1024)


class CandidateBulkApprove(BaseModel):
    candidate_ids: list[UUID] = Field(min_length=1, max_length=50)


class CandidateReject(BaseModel):
    reason: str = Field(min_length=2, max_length=500)
