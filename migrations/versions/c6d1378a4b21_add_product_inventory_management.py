
"""add product inventory management

Revision ID: c6d1378a4b21
Revises: aa6ed4dac49f
Create Date: 2026-11-12 03:15:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "c6d1378a4b21"
down_revision = "aa6ed4dac49f"
branch_labels = None
depends_on = None


def upgrade():

    # 1. Update existing products table
    with op.batch_alter_table("products") as batch_op:

        batch_op.add_column(
            sa.Column("barcode", sa.String(32), nullable=True)
        )

        batch_op.add_column(
            sa.Column("product_type", sa.String(50), nullable=True)
        )

        batch_op.add_column(
            sa.Column("keywords", sa.Text(), nullable=True)
        )

        batch_op.add_column(
            sa.Column("remarks", sa.Text(), nullable=True)
        )

        batch_op.add_column(
            sa.Column("supplier_name", sa.String(150), nullable=True)
        )

        batch_op.add_column(
            sa.Column("supplier_contact", sa.String(50), nullable=True)
        )

        batch_op.add_column(
            sa.Column(
                "additional_costs",
                sa.Numeric(12, 2),
                nullable=True
            )
        )

        batch_op.add_column(
            sa.Column(
                "reserved_quantity",
                sa.Integer(),
                server_default="0",
                nullable=False
            )
        )

        batch_op.add_column(
            sa.Column(
                "damaged_quantity",
                sa.Integer(),
                server_default="0",
                nullable=False
            )
        )

        batch_op.add_column(
            sa.Column(
                "missing_quantity",
                sa.Integer(),
                server_default="0",
                nullable=False
            )
        )

        batch_op.add_column(
            sa.Column(
                "pending_inspection_quantity",
                sa.Integer(),
                server_default="0",
                nullable=False
            )
        )

        batch_op.create_unique_constraint(
            "unique_store_product_barcode",
            ["store_id", "barcode"]
        )


def downgrade():

    # Remove only the changes introduced by this migration.
    # Existing inventory tables and their data are preserved.

    with op.batch_alter_table("products") as batch_op:

        batch_op.drop_constraint(
            "unique_store_product_barcode",
            type_="unique"
        )

        batch_op.drop_column("pending_inspection_quantity")
        batch_op.drop_column("missing_quantity")
        batch_op.drop_column("damaged_quantity")
        batch_op.drop_column("reserved_quantity")
        batch_op.drop_column("additional_costs")
        batch_op.drop_column("supplier_contact")
        batch_op.drop_column("supplier_name")
        batch_op.drop_column("remarks")
        batch_op.drop_column("keywords")
        batch_op.drop_column("product_type")
        batch_op.drop_column("barcode")
