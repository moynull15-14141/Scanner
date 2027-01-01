import uuid
from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def uid() -> str:
    return str(uuid.uuid4())


def now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Workspace(Base):
    __tablename__ = "workspaces"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(30), default="professional")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    username: Mapped[str] = mapped_column(String(80), unique=True)
    display_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="active")
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    #: When the password last changed. Credentials minted before this moment
    #: are not honoured, so a reset invalidates them even if it did not see
    #: them individually (REC-04 carryover).
    password_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class WorkspaceMember(Base):
    __tablename__ = "workspace_members"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    role: Mapped[str] = mapped_column(String(20))  # admin | operator | viewer
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Session(Base):
    __tablename__ = "sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    # A session that has not satisfied the second factor is authenticated but
    # not yet authorised for anything beyond completing MFA (F-SEC-003).
    mfa_satisfied: Mapped[bool] = mapped_column(Boolean, default=True)
    last_activity_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    type: Mapped[str] = mapped_column(String(60))
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    result_json: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String(20), default="queued")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(120), unique=True, nullable=True)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class JobEvent(Base):
    __tablename__ = "job_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"))
    event: Mapped[str] = mapped_column(String(40))
    detail_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class AuditRecord(Base):
    __tablename__ = "audit_records"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str | None] = mapped_column(ForeignKey("workspaces.id"), nullable=True)
    actor_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(80))
    object_type: Mapped[str] = mapped_column(String(60), default="")
    object_id: Mapped[str] = mapped_column(String(60), default="")
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


# --- Profile candidate/resolved separation (PH-02.04A invariant) ---
# resolved_fields is the single authoritative current value per field key.
# field_candidates are evidence only and are never authoritative.
class Profile(Base):
    __tablename__ = "profiles"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    display_name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="active")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class FieldCandidate(Base):
    __tablename__ = "field_candidates"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id"))
    field_key: Mapped[str] = mapped_column(String(120))
    source: Mapped[str] = mapped_column(String(40))
    raw_text_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    normalized_value_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    alternatives_json_encrypted: Mapped[str] = mapped_column(Text, default="[]")
    confidence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    validation_json: Mapped[str] = mapped_column(Text, default="[]")
    review_status: Mapped[str] = mapped_column(String(30), default="needs_review")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ResolvedField(Base):
    __tablename__ = "resolved_fields"
    __table_args__ = (UniqueConstraint("profile_id", "field_key"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id"))
    field_key: Mapped[str] = mapped_column(String(120))
    normalized_value_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    review_status: Mapped[str] = mapped_column(String(30), default="needs_review")
    machine_validation_json: Mapped[str] = mapped_column(Text, default="{}")
    human_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    autofill_eligible: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class Verification(Base):
    __tablename__ = "verifications"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    resolved_field_id: Mapped[str] = mapped_column(ForeignKey("resolved_fields.id"))
    verified_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    method: Mapped[str] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    title: Mapped[str] = mapped_column(String(300))
    document_type: Mapped[str] = mapped_column(String(60), default="generic")
    storage_area: Mapped[str] = mapped_column(String(20), default="persistent")
    status: Mapped[str] = mapped_column(String(20), default="active")
    retention_class: Mapped[str] = mapped_column(String(40), default="standard")
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    retain_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    legal_hold: Mapped[bool] = mapped_column(Boolean, default=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    current_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class DocumentVersion(Base):
    """Immutable version; originals are never overwritten, derivatives are
    new versions with provenance (operation + derived_from)."""
    __tablename__ = "document_versions"
    __table_args__ = (UniqueConstraint("document_id", "version_no"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"))
    version_no: Mapped[int] = mapped_column(Integer)
    operation: Mapped[str] = mapped_column(String(40), default="original")
    derived_from_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    storage_key: Mapped[str] = mapped_column(String(300))
    sha256_plaintext: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    mime_type: Mapped[str] = mapped_column(String(80))
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    original_filename: Mapped[str] = mapped_column(String(300), default="")
    encryption_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class RetentionEvent(Base):
    __tablename__ = "retention_events"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"))
    action: Mapped[str] = mapped_column(String(40))
    actor_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ScanPreset(Base):
    __tablename__ = "scan_presets"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    name: Mapped[str] = mapped_column(String(120))
    settings_json: Mapped[str] = mapped_column(Text, default="{}")
    created_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class OcrResult(Base):
    """Encrypted OCR evidence. Raw text/words live only in ciphertext files;
    this row carries provenance and non-sensitive metadata only."""
    __tablename__ = "ocr_results"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"))
    version_id: Mapped[str] = mapped_column(String(36))
    job_id: Mapped[str] = mapped_column(String(36), default="")
    language: Mapped[str] = mapped_column(String(20), default="ben+eng")
    engine: Mapped[str] = mapped_column(String(40), default="tesseract")
    engine_version: Mapped[str] = mapped_column(String(80), default="")
    mean_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    raw_storage_key: Mapped[str] = mapped_column(String(300), default="")
    raw_encryption_json: Mapped[str] = mapped_column(Text, default="{}")
    corrected_storage_key: Mapped[str] = mapped_column(String(300), default="")
    corrected_encryption_json: Mapped[str] = mapped_column(Text, default="{}")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class DocumentSchema(Base):
    """Workspace custom schema; built-in schemas are versioned in code."""
    __tablename__ = "document_schemas"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    name: Mapped[str] = mapped_column(String(160))
    version: Mapped[int] = mapped_column(Integer, default=1)
    fields_json: Mapped[str] = mapped_column(Text, default="[]")
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ExtractionResult(Base):
    """Encrypted candidates; row carries provenance/metadata only."""
    __tablename__ = "extraction_results"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    ocr_result_id: Mapped[str] = mapped_column(String(36))
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"))
    version_id: Mapped[str] = mapped_column(String(36))
    job_id: Mapped[str] = mapped_column(String(36), default="")
    schema_id: Mapped[str] = mapped_column(String(80))
    schema_version: Mapped[int] = mapped_column(Integer, default=1)
    document_type: Mapped[str] = mapped_column(String(40), default="unknown")
    classification_confidence: Mapped[float] = mapped_column(Float, default=0.0)
    candidate_count: Mapped[int] = mapped_column(Integer, default=0)
    storage_key: Mapped[str] = mapped_column(String(300), default="")
    encryption_json: Mapped[str] = mapped_column(Text, default="{}")
    decisions_storage_key: Mapped[str] = mapped_column(String(300), default="")
    decisions_encryption_json: Mapped[str] = mapped_column(Text, default="{}")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class IdentityResult(Base):
    """Encrypted identity candidates/resolution; metadata only in row."""
    __tablename__ = "identity_results"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"))
    version_id: Mapped[str] = mapped_column(String(36))
    job_id: Mapped[str] = mapped_column(String(36), default="")
    document_type: Mapped[str] = mapped_column(String(40))
    checksum_valid: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    storage_key: Mapped[str] = mapped_column(String(300), default="")
    encryption_json: Mapped[str] = mapped_column(Text, default="{}")
    verification_storage_key: Mapped[str] = mapped_column(String(300), default="")
    verification_encryption_json: Mapped[str] = mapped_column(Text, default="{}")
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ProfileDocumentLink(Base):
    """Exact document/version linked to a profile; multiple passports allowed."""
    __tablename__ = "profile_document_links"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id"))
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"))
    version_id: Mapped[str] = mapped_column(String(36))
    document_type: Mapped[str] = mapped_column(String(40), default="generic")
    role: Mapped[str] = mapped_column(String(40), default="")
    identity_result_id: Mapped[str] = mapped_column(String(36), default="")
    status: Mapped[str] = mapped_column(String(20), default="active")
    is_current: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ProfileField(Base):
    """Person-level or document-instance field; value encrypted at rest."""
    __tablename__ = "profile_fields"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id"))
    link_id: Mapped[str | None] = mapped_column(
        ForeignKey("profile_document_links.id"), nullable=True)
    scope: Mapped[str] = mapped_column(String(20), default="person")
    field_key: Mapped[str] = mapped_column(String(120))
    value_encrypted: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String(30), default="unverified")
    human_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    autofill_eligible: Mapped[bool] = mapped_column(Boolean, default=False)
    provenance_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now,
                                                 onupdate=now)


class ProfileFieldHistory(Base):
    __tablename__ = "profile_field_history"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    profile_id: Mapped[str] = mapped_column(ForeignKey("profiles.id"))
    field_id: Mapped[str] = mapped_column(String(36), default="")
    field_key: Mapped[str] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(40))
    detail_encrypted: Mapped[str] = mapped_column(Text, default="{}")
    actor_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class FormTemplate(Base):
    """Versioned form template + field mappings (semantic keys only,
    never identity values)."""
    __tablename__ = "form_templates"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    name: Mapped[str] = mapped_column(String(200))
    target_kind: Mapped[str] = mapped_column(String(30), default="pdf_acroform")
    version: Mapped[int] = mapped_column(Integer, default=1)
    mappings_json: Mapped[str] = mapped_column(Text, default="[]")
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class CaseGroup(Base):
    """Minimal core-MVP case grouping with checklist (PH-09.03)."""
    __tablename__ = "case_groups"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    title: Mapped[str] = mapped_column(String(200))
    profile_id: Mapped[str] = mapped_column(String(36), default="")
    document_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    checklist_json: Mapped[str] = mapped_column(Text, default="[]")
    status: Mapped[str] = mapped_column(String(30), default="open")
    assignee: Mapped[str] = mapped_column(String(120), default="")
    priority: Mapped[str] = mapped_column(String(20), default="normal")
    due_date: Mapped[str] = mapped_column(String(20), default="")
    subjects_json: Mapped[str] = mapped_column(Text, default="[]")
    notes_json: Mapped[str] = mapped_column(Text, default="[]")
    activity_json: Mapped[str] = mapped_column(Text, default="[]")
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ChecklistTemplate(Base):
    __tablename__ = "checklist_templates"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    name: Mapped[str] = mapped_column(String(200))
    purpose: Mapped[str] = mapped_column(String(120), default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    items_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class DocTemplate(Base):
    __tablename__ = "doc_templates"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    name: Mapped[str] = mapped_column(String(200))
    version: Mapped[int] = mapped_column(Integer, default=1)
    body_en: Mapped[str] = mapped_column(Text, default="")
    body_bn: Mapped[str] = mapped_column(Text, default="")
    placeholders_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Recipe(Base):
    __tablename__ = "recipes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    name: Mapped[str] = mapped_column(String(200))
    version: Mapped[int] = mapped_column(Integer, default=1)
    steps_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class WorkspaceSettings(Base):
    __tablename__ = "workspace_settings"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id"), unique=True)
    settings_json: Mapped[str] = mapped_column(Text, default="{}")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ShareGrant(Base):
    __tablename__ = "share_grants"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    document_id: Mapped[str] = mapped_column(String(36))
    version_id: Mapped[str] = mapped_column(String(36), default="")
    scope: Mapped[str] = mapped_column(String(40), default="view")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class CollectionRequest(Base):
    __tablename__ = "collection_requests"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    title: Mapped[str] = mapped_column(String(200))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(30), default="open")
    received_document_id: Mapped[str] = mapped_column(String(36), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class MobilePairing(Base):
    """One pairing session between this workspace and one mobile device.

    Two secrets, deliberately (REC-07 section 6.3). ``token_hash`` is the
    pairing request secret, the thing carried in the QR code: presenting it
    lets a device *ask* to be paired and does nothing else. ``capture_hash``
    is the capture credential, minted only when an operator approves, and it
    is the only secret that can transfer a page. A QR code is not permission
    to access the document vault, so the code cannot be the credential.

    The previous model had one secret, and confirm_pairing set
    ``status = "confirmed"`` without looking at the current status -- so a
    revoked pairing could be confirmed back into service.
    """

    __tablename__ = "mobile_pairings"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    #: "awaiting_device" -> "pending_approval" -> "approved", or
    #: "rejected" / "revoked" / "expired". Terminal states are terminal.
    status: Mapped[str] = mapped_column(String(30), default="awaiting_device")
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    received_document_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)

    # -- the device that asked (section 6.3 step 4) ------------------------
    #: A short label the operator can recognise the request by. Derived from
    #: the user agent, never the full string: a user agent is a fingerprint.
    device_label: Mapped[str] = mapped_column(String(80), default="")
    requested_at: Mapped[datetime | None] = mapped_column(DateTime,
                                                          nullable=True)
    #: Hash only. Used to notice a different device presenting the same
    #: pairing secret; the value itself is never stored or logged.
    device_fingerprint: Mapped[str] = mapped_column(String(64), default="")

    # -- approval (section 6.3 step 5) -------------------------------------
    approved_at: Mapped[datetime | None] = mapped_column(DateTime,
                                                         nullable=True)
    approved_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"),
                                                    nullable=True)
    #: The capture credential's hash, and its own, shorter expiry.
    capture_hash: Mapped[str | None] = mapped_column(String(64),
                                                     nullable=True)
    capture_expires_at: Mapped[datetime | None] = mapped_column(DateTime,
                                                                nullable=True)
    capture_issued_count: Mapped[int] = mapped_column(Integer, default=0)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime,
                                                          nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime,
                                                        nullable=True)


class MobileCaptureBatch(Base):
    """A set of pages captured together, in the order the operator chose.

    Section 6.4 requires page order to survive transfer, retries and desktop
    review, which means the order has to live somewhere other than the
    arrival sequence of HTTP requests -- those interleave under concurrency
    and reorder under retry.
    """

    __tablename__ = "mobile_capture_batches"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    pairing_id: Mapped[str] = mapped_column(ForeignKey("mobile_pairings.id"))
    #: "open" while pages arrive, "complete" when the device says it is done,
    #: then "accepted" or "rejected" by the reviewing operator.
    status: Mapped[str] = mapped_column(String(20), default="open")
    #: What the device said it would send, so a short transfer is visible.
    declared_pages: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime,
                                                          nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime,
                                                         nullable=True)
    reviewed_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"),
                                                    nullable=True)
    review_note: Mapped[str] = mapped_column(String(300), default="")


class MobileCapturePage(Base):
    """One page of a batch, at one position.

    ``(batch_id, page_no)`` is unique: a retake replaces the page at that
    position rather than appending a second copy of it, which is what makes
    "retake page 3" mean page 3 and not page 5.
    """

    __tablename__ = "mobile_capture_pages"
    __table_args__ = (UniqueConstraint("batch_id", "page_no",
                                       name="uq_capture_page_position"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    batch_id: Mapped[str] = mapped_column(ForeignKey(
        "mobile_capture_batches.id"))
    page_no: Mapped[int] = mapped_column(Integer)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id"))
    sha256: Mapped[str] = mapped_column(String(64), default="")
    received_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    #: How many times this position was replaced. Evidence that a retake
    #: happened, without keeping the superseded bytes around.
    replaced_count: Mapped[int] = mapped_column(Integer, default=0)


# --- Shared integration boundary (REC-03) ---------------------------------
# Resolves F-SEC-004: extension tokens and pending previews lived in
# module-level dicts, so a restart silently invalidated every token and
# preview, revocation could not be audited, and nothing survived a crash.
class IntegrationToken(Base):
    """A scoped, expiring, revocable credential for a non-browser client.

    Only the hash is stored; the raw token is returned once at issuance and
    never persisted, logged or audited.
    """
    __tablename__ = "integration_tokens"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    client: Mapped[str] = mapped_column(String(40))
    #: The session that minted this credential. A token must not outlive the
    #: sign-in that authorised it, so logout (session deleted) and lock
    #: (session.locked) invalidate it, and unlock restores it (REC-04
    #: carryover). NULL marks a token issued before this binding existed;
    #: authenticate() refuses those rather than trusting them.
    session_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    scopes: Mapped[str] = mapped_column(String(400), default="")
    label: Mapped[str] = mapped_column(String(120), default="")
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class PendingFill(Base):
    """A short-lived, single-use preview binding awaiting confirmation.

    The proposed values are encrypted at rest: a preview payload holds
    verified identity data, which must not sit in the database in clear.
    ``consumed_at`` together with a conditional UPDATE makes confirmation
    atomic, so a replayed nonce cannot fill twice.
    """
    __tablename__ = "pending_fills"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    nonce_hash: Mapped[str] = mapped_column(String(64), unique=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    client: Mapped[str] = mapped_column(String(40), default="")
    target_kind: Mapped[str] = mapped_column(String(40), default="")
    profile_id: Mapped[str] = mapped_column(String(36), default="")
    binding_hash: Mapped[str] = mapped_column(String(64), default="")
    payload_encrypted: Mapped[str] = mapped_column(Text, default="{}")
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class UserMfa(Base):
    """Local second factor (TOTP) for a user.

    Resolves F-SEC-003. The shared secret is encrypted at rest with the
    document master key; recovery codes are stored only as hashes.
    """
    __tablename__ = "user_mfa"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), unique=True)
    method: Mapped[str] = mapped_column(String(20), default="totp")
    secret_encrypted: Mapped[str] = mapped_column(Text, default="{}")
    #: The TOTP counter (time step) last accepted. Replay is judged on this,
    #: not on a wall-clock timestamp: with +/-1 step of skew allowed, a code
    #: for the next step presented during this one is accepted and recorded
    #: against the WRONG step, so a timestamp comparison misses the replay
    #: entirely (F-SEC-009).
    last_counter: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    recovery_hashes_json: Mapped[str] = mapped_column(Text, default="[]")
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
