import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Column, String, Float, Boolean, DateTime, ForeignKey, Enum, Text, Integer,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.database import Base


def gen_id() -> str:
    return uuid.uuid4().hex


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class UserRole(str, enum.Enum):
    consumer = "consumer"
    merchant = "merchant"
    landlord = "landlord"
    admin = "admin"


class TransactionType(str, enum.Enum):
    deposit = "deposit"                  # money added to wallet (mock funding)
    p2p_send = "p2p_send"
    p2p_receive = "p2p_receive"
    token_purchase = "token_purchase"    # electricity token bought
    merchant_payment = "merchant_payment"


class TransactionStatus(str, enum.Enum):
    pending = "pending"
    completed = "completed"
    failed = "failed"


class OutageCause(str, enum.Enum):
    unknown = "unknown"
    disco_load_shedding = "disco_load_shedding"
    transformer_fault = "transformer_fault"
    breaker_trip = "breaker_trip"
    other = "other"


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=gen_id)
    full_name = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    phone_number = Column(String, unique=True, index=True, nullable=True)
    hashed_password = Column(String, nullable=False)
    role = Column(Enum(UserRole), default=UserRole.consumer, nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    wallet = relationship("Wallet", back_populates="owner", uselist=False,
                           cascade="all, delete-orphan")
    meters = relationship("Meter", back_populates="owner", cascade="all, delete-orphan")
    outage_reports = relationship("OutageReport", back_populates="reporter")
    merchant_profile = relationship("Merchant", back_populates="owner", uselist=False,
                                     cascade="all, delete-orphan")


class Wallet(Base):
    __tablename__ = "wallets"

    id = Column(String, primary_key=True, default=gen_id)
    user_id = Column(String, ForeignKey("users.id"), unique=True, nullable=False)
    balance = Column(Float, default=0.0, nullable=False)  # store in smallest currency unit's major form (Naira)
    currency = Column(String, default="NGN")
    created_at = Column(DateTime, default=datetime.utcnow)

    owner = relationship("User", back_populates="wallet")
    transactions = relationship(
        "Transaction", back_populates="wallet",
        foreign_keys="Transaction.wallet_id",
        cascade="all, delete-orphan",
    )


class Transaction(Base):
    """
    A single ledger entry on a wallet. P2P transfers create two rows
    (one send, one receive) linked via `counterparty_wallet_id`, so each
    wallet's history is self-contained and balances always reconcile.
    """
    __tablename__ = "transactions"

    id = Column(String, primary_key=True, default=gen_id)
    wallet_id = Column(String, ForeignKey("wallets.id"), nullable=False)
    type = Column(Enum(TransactionType), nullable=False)
    status = Column(Enum(TransactionStatus), default=TransactionStatus.completed)
    amount = Column(Float, nullable=False)  # positive = credit, negative = debit
    balance_after = Column(Float, nullable=False)

    counterparty_wallet_id = Column(String, ForeignKey("wallets.id"), nullable=True)
    meter_id = Column(String, ForeignKey("meters.id"), nullable=True)
    merchant_id = Column(String, ForeignKey("merchants.id"), nullable=True)

    reference = Column(String, default=gen_id)
    note = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    wallet = relationship("Wallet", back_populates="transactions", foreign_keys=[wallet_id])


class Meter(Base):
    __tablename__ = "meters"

    id = Column(String, primary_key=True, default=gen_id)
    owner_id = Column(String, ForeignKey("users.id"), nullable=False)
    meter_number = Column(String, unique=True, nullable=False)
    label = Column(String, nullable=True)          # e.g. "Home", "Shop"
    provider = Column(String, default="MOCK_DISCO")  # stand-in for real DisCo
    low_balance_threshold_kwh = Column(Float, default=10.0)
    auto_topup_enabled = Column(Boolean, default=False)
    auto_topup_amount_naira = Column(Float, default=1000.0)
    current_units_kwh = Column(Float, default=0.0)
    created_at = Column(DateTime, default=datetime.utcnow)

    owner = relationship("User", back_populates="meters")
    readings = relationship("MeterReading", back_populates="meter", cascade="all, delete-orphan")
    token_loads = relationship("TokenLoad", back_populates="meter", cascade="all, delete-orphan")


class MeterReading(Base):
    """
    Simulated telemetry snapshot. In production this would be pushed by
    the real smart-meter/DisCo integration; here it's written by the
    mock service (or a manual endpoint) so the burn-rate logic has data.
    """
    __tablename__ = "meter_readings"

    id = Column(String, primary_key=True, default=gen_id)
    meter_id = Column(String, ForeignKey("meters.id"), nullable=False)
    units_kwh_remaining = Column(Float, nullable=False)
    recorded_at = Column(DateTime, default=datetime.utcnow)

    meter = relationship("Meter", back_populates="readings")


class TokenLoad(Base):
    """Record of a prepaid electricity token purchase/load onto a meter."""
    __tablename__ = "token_loads"

    id = Column(String, primary_key=True, default=gen_id)
    meter_id = Column(String, ForeignKey("meters.id"), nullable=False)
    transaction_id = Column(String, ForeignKey("transactions.id"), nullable=False)
    amount_naira = Column(Float, nullable=False)
    units_kwh = Column(Float, nullable=False)
    token_code = Column(String, nullable=False)  # mock 20-digit token, for realism/testing
    status = Column(Enum(TransactionStatus), default=TransactionStatus.completed)
    created_at = Column(DateTime, default=datetime.utcnow)

    meter = relationship("Meter", back_populates="token_loads")


class OutageReport(Base):
    """Crowdsourced outage/fault ping — basis for the 'grid radar' feature."""
    __tablename__ = "outage_reports"

    id = Column(String, primary_key=True, default=gen_id)
    reporter_id = Column(String, ForeignKey("users.id"), nullable=False)
    area_name = Column(String, nullable=False)  # simple text area/neighbourhood for MVP
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    suspected_cause = Column(Enum(OutageCause), default=OutageCause.unknown)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    reporter = relationship("User", back_populates="outage_reports")


class RefreshToken(Base):
    """
    Long-lived token used to obtain new access tokens without making the
    user log in again. We store a hash of the token (never the raw
    value) so a leaked database doesn't hand out usable tokens. Each
    refresh rotates: the old token is revoked and a new one issued, so a
    stolen-and-reused old token is detectable (it'll already be revoked).
    """
    __tablename__ = "refresh_tokens"

    id = Column(String, primary_key=True, default=gen_id)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    token_hash = Column(String, unique=True, index=True, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    revoked_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class IdempotencyKey(Base):
    """
    Records a client-supplied idempotency key against the transaction it
    produced, so a retried request (network blip, double-tap on a
    slow connection) replays the original result instead of moving
    money twice. Scoped per-user + per-endpoint so two different users
    (or two different actions) can't collide on the same key.
    """
    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("key", "user_id", "endpoint", name="uq_idempotency_scope"),)

    id = Column(String, primary_key=True, default=gen_id)
    key = Column(String, nullable=False)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    endpoint = Column(String, nullable=False)
    response_transaction_id = Column(String, ForeignKey("transactions.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class Merchant(Base):
    __tablename__ = "merchants"

    id = Column(String, primary_key=True, default=gen_id)
    user_id = Column(String, ForeignKey("users.id"), unique=True, nullable=False)
    business_name = Column(String, nullable=False)
    category = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    owner = relationship("User", back_populates="merchant_profile")
