"""Persist printable shipping-label snapshots on orders.

Revision ID: c4d7e8f9a012
Revises: b7c8d9e0f1a2
"""
from alembic import op
import sqlalchemy as sa


revision = "c4d7e8f9a012"
down_revision = "b7c8d9e0f1a2"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("orders") and "shipping_label_data" not in {
        column["name"] for column in inspector.get_columns("orders")
    }:
        with op.batch_alter_table("orders") as batch_op:
            batch_op.add_column(sa.Column("shipping_label_data", sa.JSON(), nullable=True))


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("orders") and "shipping_label_data" in {
        column["name"] for column in inspector.get_columns("orders")
    }:
        with op.batch_alter_table("orders") as batch_op:
            batch_op.drop_column("shipping_label_data")
