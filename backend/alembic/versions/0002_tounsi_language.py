"""Set language=ar on the seeded tounsi tag.

0001's bulk_insert took its columns from the first row, which had no language,
so the tounsi row was created without it.

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-19
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("UPDATE tags SET language = 'ar' WHERE name = 'tounsi' AND language IS NULL")


def downgrade() -> None:
    pass
