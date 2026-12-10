from datetime import date

from pydantic import BaseModel, Field


class QuoteItemIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(None, max_length=1000)
    quantity: float = Field(1, gt=0, le=1_000_000)
    unit: str | None = Field(None, max_length=20)
    unit_price: float = Field(0, ge=0, le=100_000_000)
    discount_pct: float = Field(0, ge=0, le=100)
    tax_pct: float = Field(0, ge=0, le=100)
    hsn: str | None = Field(None, max_length=10)


class BuyerIn(BaseModel):
    name: str | None = Field(None, max_length=200)
    company: str | None = Field(None, max_length=200)
    email: str | None = Field(None, max_length=320)
    phone: str | None = Field(None, max_length=40)
    gstin: str | None = Field(None, max_length=15)
    address: str | None = Field(None, max_length=500)


class QuoteIn(BaseModel):
    title: str | None = Field(None, max_length=200)
    items: list[QuoteItemIn] | None = Field(None, max_length=100)
    buyer: BuyerIn | None = None
    notes: str | None = Field(None, max_length=5000)
    terms: str | None = Field(None, max_length=5000)
    valid_until: date | None = None


class QuoteSettingsIn(BaseModel):
    auto_deal_rules: bool | None = None
    business_name: str | None = Field(None, max_length=200)
    address: str | None = Field(None, max_length=1000)
    gstin: str | None = Field(None, max_length=15)
    email: str | None = Field(None, max_length=320)
    phone: str | None = Field(None, max_length=40)
    prefix: str | None = Field(None, max_length=12, pattern=r"^[A-Za-z0-9/_-]*$")
    validity_days: int | None = Field(None, ge=1, le=365)
    default_tax_pct: float | None = Field(None, ge=0, le=100)
    terms: str | None = Field(None, max_length=5000)
    upi_id: str | None = Field(None, max_length=100)
    payee_name: str | None = Field(None, max_length=100)


class PaymentRequestIn(BaseModel):
    amount: float = Field(gt=0, le=10_000_000)
    note: str | None = Field(None, max_length=200)
