"""
ORM model.

A single `Project` row tracks one part number end-to-end: the uploaded
files, its current canonical symbol JSON (see app.models.domain), any
merge warnings, and the exported file path. Storing the canonical model
as a JSON text column (rather than normalizing pins into their own table)
is a deliberate MVP choice -- the editor always reads/writes the *whole*
symbol model at once, so a relational pin table would just mean
serializing/deserializing on every request anyway, for no query benefit
at this scale (one user, no cross-project pin search).
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Enum, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def _uuid() -> str:
    return uuid.uuid4().hex


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ProjectStatus(str, enum.Enum):
    UPLOADED = "uploaded"
    EXTRACTING = "extracting"
    EXTRACTED = "extracted"
    EDITED = "edited"
    EXPORTED = "exported"
    EXTRACTION_FAILED = "extraction_failed"


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    part_number: Mapped[str] = mapped_column(String(128), nullable=False)
    reference: Mapped[str] = mapped_column(String(8), default="U")
    status: Mapped[ProjectStatus] = mapped_column(
        Enum(ProjectStatus), default=ProjectStatus.UPLOADED, nullable=False
    )

    datasheet_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    image_paths: Mapped[list] = mapped_column(JSON, default=list)

    symbol_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    warnings_json: Mapped[list] = mapped_column(JSON, default=list)
    extraction_stats_json: Mapped[dict] = mapped_column(JSON, default=dict)
    # Which AI vision provider actually produced each image's read, e.g.
    # {"pinout_1.png": "openai", "pinout_2.png": "anthropic"} -- lets the
    # UI show "extracted with: OpenAI, Claude (fallback)" for transparency.
    provider_usage_json: Mapped[dict] = mapped_column(JSON, default=dict)

    # Library tags (lowercase, normalized by services/library.normalize_tags).
    tags_json: Mapped[list] = mapped_column(JSON, default=list)

    # Part package (Step 10): footprint spec, 3D placement and model metadata. The model file itself lives under outputs/models/<id>/.
    package_json: Mapped[dict] = mapped_column(JSON, default=dict)

    # What the AI originally produced ({"pins": [...], "hinted": bool}); the base for learning from later edits (Step 11).
    ai_original_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # Accounts & review (Step 13). All NULL/'draft' when auth is off (single-user mode).
    owner_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    team_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    review_state: Mapped[str] = mapped_column(String(16), default="draft", server_default="draft")
    approved_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)  # content hash a reviewer approved
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    submitted_by: Mapped[str | None] = mapped_column(String(32), nullable=True)

    exported_file_path: Mapped[str | None] = mapped_column(String(512), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    def touch(self) -> None:
        self.updated_at = _now()


class CorrectionRow(Base):
    """One thing a person fixed after the AI extraction (replaced as a set on every save of that project)."""

    __tablename__ = "corrections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(String(32), index=True)
    part_number: Mapped[str] = mapped_column(String(128), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    pin_number: Mapped[str] = mapped_column(String(32))
    pin_name: Mapped[str] = mapped_column(String(128), default="")
    pin_type: Mapped[str] = mapped_column(String(32), default="")
    field: Mapped[str] = mapped_column(String(16), default="")
    ai_value: Mapped[str] = mapped_column(String(128), default="")
    corrected_value: Mapped[str] = mapped_column(String(128), default="")
    ai_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    ai_source: Mapped[str] = mapped_column(String(16), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class LearningStat(Base):
    """How accurate the AI was on one reviewed project (one row per project, replaced on save)."""

    __tablename__ = "learning_stats"

    project_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    part_number: Mapped[str] = mapped_column(String(128))
    provider: Mapped[str] = mapped_column(String(64), default="")
    hinted: Mapped[bool] = mapped_column(default=False)
    pins_ai: Mapped[int] = mapped_column(Integer, default=0)
    pins_kept: Mapped[int] = mapped_column(Integer, default=0)
    name_fixed: Mapped[int] = mapped_column(Integer, default=0)
    type_fixed: Mapped[int] = mapped_column(Integer, default=0)
    missed: Mapped[int] = mapped_column(Integer, default=0)
    extra: Mapped[int] = mapped_column(Integer, default=0)
    renumbered: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(60), nullable=False)
    pw_hash: Mapped[str] = mapped_column(String(400), nullable=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuthSession(Base):
    """Only the SHA-256 of the token is stored (see services/auth.py)."""
    __tablename__ = "auth_sessions"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Team(Base):
    __tablename__ = "teams"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(60), nullable=False, unique=True)
    created_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Membership(Base):
    __tablename__ = "memberships"
    team_id: Mapped[str] = mapped_column(String(32), ForeignKey("teams.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # viewer < editor < reviewer < owner


class AuditEntry(Base):
    """Append-only, hash-chained: each row's hash covers the previous row's hash (see services/audit.py)."""
    __tablename__ = "audit_log"
    __table_args__ = (UniqueConstraint("prev_hash"),)  # two rows can never extend the same predecessor (no forks)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ts: Mapped[str] = mapped_column(String(40), nullable=False)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    subject: Mapped[str] = mapped_column(String(64), default="")
    detail_json: Mapped[dict] = mapped_column(JSON, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    hash: Mapped[str] = mapped_column(String(64), nullable=False)
