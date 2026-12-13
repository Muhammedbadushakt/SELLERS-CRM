"""Add sales expense tracking and store reporting timezone.

Revision ID: 9b7e5d6a1c24
Revises: fd2c4a8d19b0
Create Date: 2026-11-12 06:10:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = "9b7e5d6a1c24"
down_revision = "fd2c4a8d19b0"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "timezone" not in {column["name"] for column in inspector.get_columns("stores")}:
        op.add_column(
            "stores",
            sa.Column("timezone", sa.String(length=64), server_default="Asia/Kolkata", nullable=False),
        )

    if not inspector.has_table("expenses"):
        op.create_table(
            "expenses",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("store_id", sa.Integer(), nullable=False),
            sa.Column("category", sa.String(length=40), nullable=False),
            sa.Column("custom_category", sa.String(length=100), nullable=True),
            sa.Column("amount", sa.Numeric(12, 2), nullable=False),
            sa.Column("currency", sa.String(length=3), server_default="INR", nullable=False),
            sa.Column("expense_date", sa.Date(), nullable=False),
            sa.Column("note", sa.String(length=1000), nullable=True),
            sa.Column("created_by", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.CheckConstraint("amount > 0", name="ck_expense_amount_positive"),
            sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["created_by"], ["sellers.id"]),
        )
        op.create_index("ix_expenses_store_id", "expenses", ["store_id"])
        op.create_index("ix_expenses_expense_date", "expenses", ["expense_date"])
        op.create_index("ix_expense_store_date", "expenses", ["store_id", "expense_date"])


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("expenses"):
        op.drop_table("expenses")
    if "timezone" in {column["name"] for column in inspector.get_columns("stores")}:
        op.drop_column("stores", "timezone")
