"""Persist cumulative model-request reservations for primary stages."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op

revision: str = "issue718_stage_budget_reservations"
down_revision: Union[str, None] = "req704_operational_notices"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    additions = (
        ("max_requests", sa.Integer(), True),
        ("max_input_tokens", sa.Integer(), True),
        ("max_output_tokens", sa.Integer(), True),
        ("consumed_requests", sa.Integer(), False),
        ("consumed_input_tokens", sa.Integer(), False),
        ("consumed_output_tokens", sa.Integer(), False),
        ("consumed_amount_usd", sa.Numeric(10, 6), False),
    )
    if context.is_offline_mode():
        for name, column_type, nullable in additions:
            op.add_column(
                "budget_reservations",
                sa.Column(name, column_type, nullable=nullable, server_default="0" if not nullable else None),
            )
        return

    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("budget_reservations")}
    for name, column_type, nullable in additions:
        if name not in columns:
            op.add_column(
                "budget_reservations",
                sa.Column(name, column_type, nullable=nullable, server_default="0" if not nullable else None),
            )


def downgrade() -> None:
    bind = op.get_bind()
    columns = {column["name"] for column in sa.inspect(bind).get_columns("budget_reservations")}
    for name in (
        "consumed_amount_usd",
        "consumed_output_tokens",
        "consumed_input_tokens",
        "consumed_requests",
        "max_output_tokens",
        "max_input_tokens",
        "max_requests",
    ):
        if name in columns:
            op.drop_column("budget_reservations", name)
