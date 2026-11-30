"""Staff linking by phone and code (§6.5).

* New table ``staff_link_requests``: a staff link waiting for its code. The DA backend
  finds the person from the phone they share (R5); Auth sends the code to the registered
  mobile number; R2 stores the chat once the code is checked.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "staff_link_requests",
        sa.Column("link_request_id", sa.UUID(), nullable=False),
        sa.Column("contact_ref", sa.Text(), nullable=False),
        sa.Column("da_ref", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("register", sa.Text(), nullable=False),
        sa.Column("position", sa.Text(), nullable=False),
        sa.Column("registered_phone_fp", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.PrimaryKeyConstraint("link_request_id", name=op.f("pk_staff_link_requests")),
    )


def downgrade() -> None:
    op.drop_table("staff_link_requests")
