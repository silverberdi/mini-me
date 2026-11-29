"""Version the Watchdog passive threshold default to three minutes."""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "req583_watchdog_default"
down_revision: Union[str, None] = "req568_watchdog_event_identity"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Do not rewrite the singleton row: an existing value of 15 may be an
    # explicit operator choice and is indistinguishable from the legacy seed.
    op.alter_column(
        "watchdog_settings",
        "inactivity_threshold_minutes",
        existing_type=sa.Integer(),
        server_default="3",
    )


def downgrade() -> None:
    op.alter_column(
        "watchdog_settings",
        "inactivity_threshold_minutes",
        existing_type=sa.Integer(),
        server_default="15",
    )
