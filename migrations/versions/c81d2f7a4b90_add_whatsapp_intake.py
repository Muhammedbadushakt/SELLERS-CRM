"""Add verified-seller WhatsApp intake and draft workflows.

Revision ID: c81d2f7a4b90
Revises: 9b7e5d6a1c24
Create Date: 2026-11-12 20:10:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = "c81d2f7a4b90"
down_revision = "9b7e5d6a1c24"
branch_labels = None
depends_on = None


def _create_table_if_missing(name, *elements):
    if not sa.inspect(op.get_bind()).has_table(name):
        op.create_table(name, *elements)


def _create_index_if_missing(name, table, columns):
    inspector = sa.inspect(op.get_bind())
    if inspector.has_table(table) and name not in {
        index["name"] for index in inspector.get_indexes(table)
    }:
        op.create_index(name, table, columns)


def upgrade():
    _create_table_if_missing(
        "whatsapp_conversations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("seller_id", sa.Integer(), nullable=False),
        sa.Column("phone_number", sa.String(length=20), nullable=False, unique=True),
        sa.Column("active_draft_id", sa.Integer(), nullable=True),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["seller_id"], ["sellers.id"], ondelete="CASCADE"),
    )
    _create_index_if_missing("ix_whatsapp_conversations_store_id", "whatsapp_conversations", ["store_id"])
    _create_index_if_missing("ix_whatsapp_conversations_seller_id", "whatsapp_conversations", ["seller_id"])

    _create_table_if_missing(
        "whatsapp_drafts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("conversation_id", sa.Integer(), nullable=False),
        sa.Column("store_id", sa.Integer(), nullable=False),
        sa.Column("seller_id", sa.Integer(), nullable=False),
        sa.Column("draft_type", sa.String(length=20), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("product_id", sa.Integer(), nullable=True),
        sa.Column("customer_id", sa.Integer(), nullable=True),
        sa.Column("order_id", sa.Integer(), nullable=True),
        sa.Column("shipment_id", sa.Integer(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "draft_type IN ('product', 'customer', 'order', 'shipment')",
            name="ck_whatsapp_draft_type",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'created', 'cancelled', 'failed')",
            name="ck_whatsapp_draft_status",
        ),
        sa.ForeignKeyConstraint(["conversation_id"], ["whatsapp_conversations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["seller_id"], ["sellers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"]),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"]),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"]),
        sa.ForeignKeyConstraint(["shipment_id"], ["shipments.id"]),
    )
    _create_index_if_missing("ix_whatsapp_drafts_conversation_id", "whatsapp_drafts", ["conversation_id"])
    _create_index_if_missing("ix_whatsapp_drafts_store_id", "whatsapp_drafts", ["store_id"])
    _create_index_if_missing("ix_whatsapp_drafts_seller_id", "whatsapp_drafts", ["seller_id"])
    _create_index_if_missing("ix_whatsapp_draft_store_status", "whatsapp_drafts", ["store_id", "status"])

    _create_table_if_missing(
        "whatsapp_messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider_message_id", sa.String(length=255), nullable=True, unique=True),
        sa.Column("store_id", sa.Integer(), nullable=True),
        sa.Column("seller_id", sa.Integer(), nullable=True),
        sa.Column("phone_number", sa.String(length=20), nullable=False),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("message_type", sa.String(length=20), nullable=False),
        sa.Column("message_content", sa.Text(), nullable=True),
        sa.Column("media_id", sa.String(length=255), nullable=True),
        sa.Column("processing_status", sa.String(length=20), nullable=False, server_default="queued"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("direction IN ('inbound', 'outbound')", name="ck_whatsapp_message_direction"),
        sa.CheckConstraint(
            "processing_status IN ('queued', 'processing', 'processed', 'rejected', 'failed', 'sent')",
            name="ck_whatsapp_message_status",
        ),
        sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["seller_id"], ["sellers.id"], ondelete="SET NULL"),
    )
    _create_index_if_missing("ix_whatsapp_messages_store_id", "whatsapp_messages", ["store_id"])
    _create_index_if_missing("ix_whatsapp_messages_seller_id", "whatsapp_messages", ["seller_id"])
    _create_index_if_missing("ix_whatsapp_messages_phone_number", "whatsapp_messages", ["phone_number"])
    _create_index_if_missing("ix_whatsapp_messages_created_at", "whatsapp_messages", ["created_at"])
    _create_index_if_missing(
        "ix_whatsapp_message_queue",
        "whatsapp_messages",
        ["direction", "processing_status", "created_at"],
    )


def downgrade():
    op.drop_table("whatsapp_messages")
    op.drop_table("whatsapp_drafts")
    op.drop_table("whatsapp_conversations")
