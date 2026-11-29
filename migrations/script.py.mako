"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
Create Date: ${create_date}
"""
from alembic import op
import sqlalchemy as sa
import app.models  # noqa: F401  (custom column types)
from app.migration_helpers import lock_down_for_supabase
${imports if imports else ""}

revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
branch_labels = ${repr(branch_labels)}
depends_on = ${repr(depends_on)}


def upgrade() -> None:
    ${upgrades if upgrades else "pass"}
    lock_down_for_supabase(op)  # keep new tables private on Supabase


def downgrade() -> None:
    ${downgrades if downgrades else "pass"}
