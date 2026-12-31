"""Preserve provider-reported cache hit/miss breakdown for review usage."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "req880_review_cache_usage"
down_revision: Union[str, None] = "issue718_stage_budget_reservations"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    existing = _column_names(op.get_bind())
    for name in (
        "cache_read_input_tokens",
        "cache_miss_input_tokens",
        "cache_creation_input_tokens",
    ):
        if name not in existing:
            op.add_column("budget_ledger", sa.Column(name, sa.Integer(), nullable=True))


def downgrade() -> None:
    existing = _column_names(op.get_bind())
    for name in (
        "cache_creation_input_tokens",
        "cache_miss_input_tokens",
        "cache_read_input_tokens",
    ):
        if name in existing:
            op.drop_column("budget_ledger", name)


def _column_names(bind) -> set[str]:
    try:
        return {column["name"] for column in sa.inspect(bind).get_columns("budget_ledger")}
    except Exception:
        return set()
