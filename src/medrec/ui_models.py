"""Tables used when medrec runs as a Tooldesk app. Every row carries the workspace it belongs to."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Case(Base):
    __tablename__ = "medrec_cases"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(16), default="ready")  # ready | needs_llm | error
    source: Mapped[str] = mapped_column(String(16), default="llm")  # llm | demo | none
    encrypted: Mapped[bool] = mapped_column(Boolean, default=True)
    pdf: Mapped[bytes] = mapped_column(LargeBinary)  # Fernet token when encrypted
    report: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)  # CaseReport JSON, encrypted like the PDF
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    created_by: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class Decision(Base):
    """One reviewer decision on one extracted medication. Append-only: the newest row per medication counts."""

    __tablename__ = "medrec_decisions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(64), index=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("medrec_cases.id"), index=True)
    med_index: Mapped[int] = mapped_column(Integer)
    decision: Mapped[str] = mapped_column(String(8))  # accept | edit | reject
    edited: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # changed fields for "edit"
    user_id: Mapped[str] = mapped_column(String(64))
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
