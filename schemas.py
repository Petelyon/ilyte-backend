from datetime import datetime
from typing import Optional

from pydantic import BaseModel, EmailStr, Field

from app.models import UserRole, TransactionType, TransactionStatus, OutageCause

# A single wallet-affecting request above this is almost certainly a typo
# (extra zero, wrong currency unit) rather than a real intended amount —
# reject it here instead of silently moving an implausible sum. Tune this
# per your actual expected transaction sizes.
MAX_SANE_AMOUNT_NAIRA = 10_000_000

# Nigerian mobile numbers: optional +234/234 country code or leading 0,
# then 10 digits. Deliberately permissive (doesn't validate carrier
# prefixes) — the goal is catching obvious garbage input, not being a
# full phone-validation library.
PHONE_NUMBER_PATTERN = r"^(?:\+?234|0)\d{10}$"

# Nigerian prepaid meter numbers are numeric, typically 11 or 13 digits.
METER_NUMBER_PATTERN = r"^\d{10,13}$"


# ---------------------------------------------------------------------------
# Auth / Users
# ---------------------------------------------------------------------------

class UserCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    phone_number: Optional[str] = Field(default=None, pattern=PHONE_NUMBER_PATTERN)
    password: str = Field(min_length=8, max_length=128)
    role: UserRole = UserRole.consumer


class UserOut(BaseModel):
    id: str
    full_name: str
    email: EmailStr
    phone_number: Optional[str]
    role: UserRole
    created_at: datetime

    class Config:
        from_attributes = True


class Token(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


# ---------------------------------------------------------------------------
# Wallet / Transactions
# ---------------------------------------------------------------------------

class WalletOut(BaseModel):
    id: str
    balance: float
    currency: str

    class Config:
        from_attributes = True


class DepositRequest(BaseModel):
    amount: float = Field(gt=0, le=MAX_SANE_AMOUNT_NAIRA)
    note: Optional[str] = Field(default=None, max_length=280)


class TransferRequest(BaseModel):
    recipient_email: EmailStr
    amount: float = Field(gt=0, le=MAX_SANE_AMOUNT_NAIRA)
    note: Optional[str] = Field(default=None, max_length=280)


class TransactionOut(BaseModel):
    id: str
    type: TransactionType
    status: TransactionStatus
    amount: float
    balance_after: float
    reference: str
    note: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True


# ---------------------------------------------------------------------------
# Meters / Tokens
# ---------------------------------------------------------------------------

class MeterCreate(BaseModel):
    meter_number: str = Field(pattern=METER_NUMBER_PATTERN)
    label: Optional[str] = Field(default=None, max_length=60)
    low_balance_threshold_kwh: float = Field(default=10.0, ge=0, le=1000)
    auto_topup_enabled: bool = False
    auto_topup_amount_naira: float = Field(default=1000.0, gt=0, le=MAX_SANE_AMOUNT_NAIRA)


class MeterOut(BaseModel):
    id: str
    meter_number: str
    label: Optional[str]
    provider: str
    current_units_kwh: float
    low_balance_threshold_kwh: float
    auto_topup_enabled: bool
    auto_topup_amount_naira: float

    class Config:
        from_attributes = True


class MeterReadingOut(BaseModel):
    id: str
    units_kwh_remaining: float
    recorded_at: datetime

    class Config:
        from_attributes = True


class TokenPurchaseRequest(BaseModel):
    amount_naira: float = Field(gt=0, le=MAX_SANE_AMOUNT_NAIRA)


class TokenLoadOut(BaseModel):
    id: str
    amount_naira: float
    units_kwh: float
    token_code: str
    status: TransactionStatus
    created_at: datetime

    class Config:
        from_attributes = True


class MeterStatusOut(BaseModel):
    meter: MeterOut
    predicted_days_remaining: Optional[float]
    average_daily_usage_kwh: Optional[float]
    last_reading: Optional[MeterReadingOut]


# ---------------------------------------------------------------------------
# Outage reports
# ---------------------------------------------------------------------------

class OutageReportCreate(BaseModel):
    area_name: str = Field(min_length=1, max_length=100)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    suspected_cause: OutageCause = OutageCause.unknown
    description: Optional[str] = Field(default=None, max_length=500)


class OutageReportOut(BaseModel):
    id: str
    area_name: str
    suspected_cause: OutageCause
    description: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True


class AreaOutageSummary(BaseModel):
    area_name: str
    report_count_last_24h: int
    likely_cause: OutageCause


# ---------------------------------------------------------------------------
# Merchants
# ---------------------------------------------------------------------------

class MerchantCreate(BaseModel):
    business_name: str = Field(min_length=1, max_length=120)
    category: Optional[str] = Field(default=None, max_length=60)


class MerchantOut(BaseModel):
    id: str
    business_name: str
    category: Optional[str]

    class Config:
        from_attributes = True


class MerchantPaymentRequest(BaseModel):
    merchant_id: str
    amount: float = Field(gt=0, le=MAX_SANE_AMOUNT_NAIRA)
    note: Optional[str] = Field(default=None, max_length=280)
