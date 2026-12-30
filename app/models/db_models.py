import enum
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, Enum, Float, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class SignalType(str, enum.Enum):
    BUY  = "BUY"
    SELL = "SELL"
    HOLD = "HOLD"


class Signal(Base):
    __tablename__ = "signals"

    id:          Mapped[int]            = mapped_column(Integer, primary_key=True, index=True)
    symbol:      Mapped[str]            = mapped_column(String(20), index=True, nullable=False)
    signal:      Mapped[SignalType]     = mapped_column(Enum(SignalType), nullable=False)
    price:       Mapped[float]          = mapped_column(Float, nullable=False)
    bb_upper:    Mapped[float | None]   = mapped_column(Float, nullable=True)
    bb_lower:    Mapped[float | None]   = mapped_column(Float, nullable=True)
    interval:    Mapped[str]            = mapped_column(String(5), default="1m")
    created_at:  Mapped[datetime]       = mapped_column(DateTime, default=datetime.utcnow, index=True)


class SignalEvent(Base):
    """One row per newly detected scanner signal (see services/signal_history.py)."""

    __tablename__ = "signal_events"
    __table_args__ = (
        UniqueConstraint(
            "scanner", "market", "symbol", "timeframe", "signal_type", "candle_time",
            name="uq_signal_event",
        ),
        Index("ix_signal_events_detected_at", "detected_at"),
        Index("ix_signal_events_symbol_detected", "symbol", "detected_at"),
    )

    id:          Mapped[int]      = mapped_column(BigInteger, primary_key=True)
    scanner:     Mapped[str]      = mapped_column(String(20), nullable=False)   # waterfall | breakout
    market:      Mapped[str]      = mapped_column(String(20), nullable=False)   # crypto | stocks | commodities
    symbol:      Mapped[str]      = mapped_column(String(30), nullable=False)
    timeframe:   Mapped[str]      = mapped_column(String(5), nullable=False)
    signal_type: Mapped[str]      = mapped_column(String(20), nullable=False)
    label:       Mapped[str]      = mapped_column(String(40), nullable=False)
    direction:   Mapped[str]      = mapped_column(String(4), nullable=False)    # bull | bear
    entry_price: Mapped[float]    = mapped_column(Float, nullable=False)
    strength:    Mapped[float]    = mapped_column(Float, default=0.0)
    candle_time: Mapped[datetime] = mapped_column(DateTime, nullable=False)     # UTC
    detected_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=datetime.utcnow)  # UTC
