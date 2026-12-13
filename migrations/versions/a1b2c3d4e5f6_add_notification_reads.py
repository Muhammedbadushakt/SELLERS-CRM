"""Add notification_reads for hybrid unread tracking.

Revision ID: a1b2c3d4e5f6
Revises: e514a9d2b7c3
Create Date: 2026-11-13 19:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = "a1b2c3d4e5f6"
down_revision = "e514a9d2b7c3"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("notification_reads"):
        return
    op.create_table(
        "notification_reads",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("store_id", sa.Integer(), sa.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seller_id", sa.Integer(), sa.ForeignKey("sellers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("notification_key", sa.String(length=120), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "store_id", "seller_id", "notification_key",
            name="uq_notification_read_store_seller_key",
        ),
    )
    op.create_index("ix_notification_reads_store_id", "notification_reads", ["store_id"])
    op.create_index("ix_notification_reads_seller_id", "notification_reads", ["seller_id"])
    op.create_index(
        "ix_notification_read_store_seller",
        "notification_reads",
        ["store_id", "seller_id"],
    )


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("notification_reads"):
        return
    op.drop_index("ix_notification_read_store_seller", table_name="notification_reads")
    op.drop_index("ix_notification_reads_seller_id", table_name="notification_reads")
    op.drop_index("ix_notification_reads_store_id", table_name="notification_reads")
    op.drop_table("notification_reads")
