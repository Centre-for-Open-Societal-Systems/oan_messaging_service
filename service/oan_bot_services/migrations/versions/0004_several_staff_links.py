"""Keep several staff records per chat and store the verified match areas."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("pk_staff_links", "staff_links", type_="primary")
    op.create_primary_key("pk_staff_links", "staff_links", ["contact_ref", "da_ref"])
    op.add_column("staff_links", sa.Column("chat_id", sa.BigInteger(), nullable=True))
    op.add_column("staff_links", sa.Column("area", postgresql.JSONB(), nullable=False,
                                        server_default=sa.text("'{}'::jsonb")))
    op.add_column("staff_links", sa.Column("active", sa.Boolean(), nullable=False,
                                        server_default=sa.text("true")))
    op.add_column("staff_link_requests", sa.Column("matches", postgresql.JSONB(), nullable=False,
                                                 server_default=sa.text("'[]'::jsonb")))
    op.add_column("staff_link_requests", sa.Column("other_mobiles", sa.Boolean(), nullable=False,
                                                 server_default=sa.text("false")))


def downgrade() -> None:
    # The old schema can hold only one record per chat. Keep the newest one.
    op.execute("DELETE FROM staff_links a USING staff_links b "
               "WHERE a.contact_ref = b.contact_ref "
               "AND (a.linked_at, a.da_ref) < (b.linked_at, b.da_ref)")
    op.drop_column("staff_link_requests", "other_mobiles")
    op.drop_column("staff_link_requests", "matches")
    op.drop_column("staff_links", "active")
    op.drop_column("staff_links", "area")
    op.drop_column("staff_links", "chat_id")
    op.drop_constraint("pk_staff_links", "staff_links", type_="primary")
    op.create_primary_key("pk_staff_links", "staff_links", ["contact_ref"])
