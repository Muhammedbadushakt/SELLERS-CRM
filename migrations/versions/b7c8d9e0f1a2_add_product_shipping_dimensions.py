"""Add product and category shipping dimensions.

Revision ID: b7c8d9e0f1a2
Revises: a1b2c3d4e5f6
"""
from alembic import op
import sqlalchemy as sa


revision = "b7c8d9e0f1a2"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("products") as batch_op:
        batch_op.add_column(sa.Column("shipping_weight", sa.Numeric(10, 3), nullable=True))
        batch_op.add_column(sa.Column("shipping_length", sa.Numeric(10, 2), nullable=True))
        batch_op.add_column(sa.Column("shipping_width", sa.Numeric(10, 2), nullable=True))
        batch_op.add_column(sa.Column("shipping_height", sa.Numeric(10, 2), nullable=True))
    with op.batch_alter_table("categories") as batch_op:
        batch_op.add_column(sa.Column("default_shipping_weight", sa.Numeric(10, 3), nullable=True))
        batch_op.add_column(sa.Column("default_shipping_length", sa.Numeric(10, 2), nullable=True))
        batch_op.add_column(sa.Column("default_shipping_width", sa.Numeric(10, 2), nullable=True))
        batch_op.add_column(sa.Column("default_shipping_height", sa.Numeric(10, 2), nullable=True))


def downgrade():
    with op.batch_alter_table("categories") as batch_op:
        batch_op.drop_column("default_shipping_height")
        batch_op.drop_column("default_shipping_width")
        batch_op.drop_column("default_shipping_length")
        batch_op.drop_column("default_shipping_weight")
    with op.batch_alter_table("products") as batch_op:
        batch_op.drop_column("shipping_height")
        batch_op.drop_column("shipping_width")
        batch_op.drop_column("shipping_length")
        batch_op.drop_column("shipping_weight")
