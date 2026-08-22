"""Add runtime observability columns.

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    existing = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("jobs")}
    additions = (
        sa.Column("last_heartbeat", sa.DateTime(), nullable=True),
        sa.Column("rss_mb", sa.Float(), nullable=True),
        sa.Column("peak_rss_mb", sa.Float(), nullable=True),
    )
    for column in additions:
        if column.name not in existing:
            op.add_column("jobs", column)


def downgrade() -> None:
    with op.batch_alter_table("jobs") as batch:
        batch.drop_column("peak_rss_mb")
        batch.drop_column("rss_mb")
        batch.drop_column("last_heartbeat")
