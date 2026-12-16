"""Add operational_notices and operator_notification_preferences tables."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "req704_operational_notices"
down_revision: Union[str, None] = "req583_watchdog_default"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "operator_notification_preferences",
        sa.Column("operator_id", sa.String(length=128), nullable=False),
        sa.Column("external_delivery_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("human_required", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("terminal_outcomes", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("stage_transitions", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("operator_id"),
    )
    op.create_table(
        "operational_notices",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("dedupe_key", sa.String(length=255), nullable=False),
        sa.Column("notice_type", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.String(length=128), nullable=False),
        sa.Column("issue_number", sa.Integer(), nullable=True),
        sa.Column("run_id", sa.String(length=64), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=64), nullable=False),
        sa.Column("failure_url", sa.Text(), nullable=True),
        sa.Column("candidate_version", sa.String(length=128), nullable=True),
        sa.Column("published_version", sa.String(length=128), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("dedupe_key"),
    )
    op.create_index("ix_operational_notices_notice_type", "operational_notices", ["notice_type"])
    op.create_index("ix_operational_notices_project_id", "operational_notices", ["project_id"])
    op.create_index("ix_operational_notices_created_at", "operational_notices", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_operational_notices_created_at", table_name="operational_notices")
    op.drop_index("ix_operational_notices_project_id", table_name="operational_notices")
    op.drop_index("ix_operational_notices_notice_type", table_name="operational_notices")
    op.drop_table("operational_notices")
    op.drop_table("operator_notification_preferences")
