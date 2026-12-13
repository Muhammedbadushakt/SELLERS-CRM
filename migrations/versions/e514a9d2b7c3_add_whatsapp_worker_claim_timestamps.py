"""Track WhatsApp worker claims for safe recovery.

Revision ID: e514a9d2b7c3
Revises: c81d2f7a4b90
Create Date: 2026-11-13 00:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = "e514a9d2b7c3"
down_revision = "c81d2f7a4b90"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table("whatsapp_messages"):
        columns = {column["name"] for column in inspector.get_columns("whatsapp_messages")}
        if "processing_started_at" not in columns:
            op.add_column(
                "whatsapp_messages",
                sa.Column("processing_started_at", sa.DateTime(timezone=True), nullable=True),
            )
        indexes = {index["name"] for index in inspector.get_indexes("whatsapp_messages")}
        if "ix_whatsapp_messages_processing_started_at" not in indexes:
            op.create_index(
                "ix_whatsapp_messages_processing_started_at",
                "whatsapp_messages",
                ["processing_started_at"],
            )


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("whatsapp_messages"):
        return
    indexes = {index["name"] for index in inspector.get_indexes("whatsapp_messages")}
    if "ix_whatsapp_messages_processing_started_at" in indexes:
        op.drop_index("ix_whatsapp_messages_processing_started_at", table_name="whatsapp_messages")
    columns = {column["name"] for column in inspector.get_columns("whatsapp_messages")}
    if "processing_started_at" in columns:
        op.drop_column("whatsapp_messages", "processing_started_at")
