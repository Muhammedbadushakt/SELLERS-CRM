"""Use each product SKU as its printable barcode value.

Revision ID: f2a41b7c9d30
Revises: c4d7e8f9a012
Create Date: 2026-12-14
"""
from alembic import op
import sqlalchemy as sa


revision = "f2a41b7c9d30"
down_revision = "c4d7e8f9a012"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("products", "product_variations", "order_items"):
        column = "barcode_snapshot" if table == "order_items" else "barcode"
        with op.batch_alter_table(table) as batch:
            batch.alter_column(
                column,
                existing_type=sa.String(length=32),
                type_=sa.String(length=100),
                existing_nullable=True,
            )

    op.execute("UPDATE products SET barcode = sku WHERE sku IS NOT NULL")
    op.execute("UPDATE product_variations SET barcode = sku WHERE sku IS NOT NULL")
    op.execute("UPDATE order_items SET barcode_snapshot = sku WHERE sku IS NOT NULL")


def downgrade():
    # SKU values may exceed the legacy 32-character barcode columns, so data
    # cannot be safely converted back to the previous representation.
    pass
