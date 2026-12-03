"""Initial tables: devices, pairing codes, tags, captures, assets, events.

Revision ID: 0001
Revises:
Create Date: 2026-10-18
"""

from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)
BIG_ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "devices",
        sa.Column("id", sa.String(26), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("scopes", sa.String(200), nullable=False),
        sa.Column("client_info", sa.JSON(), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("last_used_at", TS, nullable=False),
        sa.Column("revoked_at", TS),
    )
    op.create_table(
        "pairing_codes",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("code_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("used_at", TS),
    )
    tags = op.create_table(
        "tags",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(40), nullable=False, unique=True),
        sa.Column("color", sa.String(16)),
        sa.Column("language", sa.String(8)),
        sa.Column("cloud_allowed", sa.Boolean(), nullable=False),
        sa.Column("engine", sa.String(80)),
        sa.Column("created_at", TS, nullable=False),
    )
    op.create_table(
        "captures",
        sa.Column("id", sa.String(26), primary_key=True),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("device_id", sa.String(26), sa.ForeignKey("devices.id", ondelete="SET NULL")),
        sa.Column("recorded_at", TS, nullable=False),
        sa.Column("recorded_tz", sa.String(64)),
        sa.Column("duration_ms", sa.Integer()),
        sa.Column("description", sa.Text()),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("deleted_at", TS),
        sa.Column("meta_updated_at", TS),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
    )
    op.create_index("ix_captures_recorded_at", "captures", ["recorded_at"])
    op.create_table(
        "capture_tags",
        sa.Column("capture_id", sa.String(26), sa.ForeignKey("captures.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("tag_id", sa.Integer(), sa.ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
    )
    op.create_table(
        "assets",
        sa.Column("id", sa.String(26), primary_key=True),
        sa.Column("capture_id", sa.String(26), sa.ForeignKey("captures.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("mime", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("storage_key", sa.String(200), nullable=False),
        sa.Column("key_id", sa.String(32), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.UniqueConstraint("capture_id", "role"),
    )
    op.create_table(
        "events",
        sa.Column("id", BIG_ID, primary_key=True, autoincrement=True),
        sa.Column("type", sa.String(40), nullable=False),
        sa.Column("capture_id", sa.String(26)),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("occurred_at", TS, nullable=False),
    )
    op.create_index("ix_events_type", "events", ["type"])
    op.create_index("ix_events_capture_id", "events", ["capture_id"])

    # Tags with policies (spec 6.3).
    now = datetime.now(timezone.utc)
    op.bulk_insert(
        tags,
        [
            {"name": "private", "cloud_allowed": False, "created_at": now},
            {"name": "tounsi", "language": "ar", "cloud_allowed": True, "created_at": now},
        ],
    )


def downgrade() -> None:
    for table in ("events", "assets", "capture_tags", "captures", "tags", "pairing_codes", "devices"):
        op.drop_table(table)
