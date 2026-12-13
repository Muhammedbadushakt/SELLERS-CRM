"""add order, payment, activity and shipping workflow records

Revision ID: fd2c4a8d19b0
Revises: e83a7bd519c2
Create Date: 2026-11-12 04:50:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "fd2c4a8d19b0"
down_revision = "e83a7bd519c2"
branch_labels = None
depends_on = None



def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    # 1. Product variations
    if not inspector.has_table("product_variations"):
        op.create_table(
            "product_variations",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("store_id", sa.Integer(), nullable=False),
            sa.Column("product_id", sa.Integer(), nullable=False),
            sa.Column("name", sa.String(100), nullable=False),
            sa.Column("value", sa.String(150), nullable=False),
            sa.Column("sku", sa.String(100), nullable=False),
            sa.Column("barcode", sa.String(32)),
            sa.Column("selling_price", sa.Numeric(12, 2)),
            sa.Column("cost_price", sa.Numeric(12, 2)),
            sa.Column("stock_quantity", sa.Integer(), server_default="0", nullable=False),
            sa.Column("reserved_quantity", sa.Integer(), server_default="0", nullable=False),
            sa.Column("damaged_quantity", sa.Integer(), server_default="0", nullable=False),
            sa.Column("missing_quantity", sa.Integer(), server_default="0", nullable=False),
            sa.Column("pending_inspection_quantity", sa.Integer(), server_default="0", nullable=False),
            sa.Column("low_stock_alert", sa.Integer(), server_default="5", nullable=False),
            sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["store_id"], ["stores.id"]),
            sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
            sa.UniqueConstraint("store_id", "sku", name="unique_store_variation_sku"),
            sa.UniqueConstraint("store_id", "barcode", name="unique_store_variation_barcode"),
        )

    inspector = sa.inspect(bind)
    if inspector.has_table("product_variations"):
        indexes = {i["name"] for i in inspector.get_indexes("product_variations")}
        if "ix_product_variations_store_id" not in indexes:
            op.create_index("ix_product_variations_store_id", "product_variations", ["store_id"])
        if "ix_product_variations_product_id" not in indexes:
            op.create_index("ix_product_variations_product_id", "product_variations", ["product_id"])

    # 2. Stock movements
    inspector = sa.inspect(bind)
    if not inspector.has_table("stock_movements"):
        op.create_table(
            "stock_movements",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("store_id", sa.Integer(), nullable=False),
            sa.Column("product_id", sa.Integer(), nullable=False),
            sa.Column("variation_id", sa.Integer()),
            sa.Column("movement_type", sa.String(40), nullable=False),
            sa.Column("quantity", sa.Integer(), nullable=False),
            sa.Column("previous_quantity", sa.Integer(), nullable=False),
            sa.Column("updated_quantity", sa.Integer(), nullable=False),
            sa.Column("reason", sa.String(255)),
            sa.Column("related_order_id", sa.Integer()),
            sa.Column("idempotency_key", sa.String(100)),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.CheckConstraint("quantity > 0", name="ck_stock_movement_quantity_positive"),
            sa.ForeignKeyConstraint(["store_id"], ["stores.id"]),
            sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["variation_id"], ["product_variations.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["related_order_id"], ["orders.id"], ondelete="SET NULL"),
            sa.UniqueConstraint("store_id", "idempotency_key", name="unique_store_stock_idempotency_key"),
        )

    inspector = sa.inspect(bind)
    if inspector.has_table("stock_movements"):
        indexes = {i["name"] for i in inspector.get_indexes("stock_movements")}
        stock_indexes = {
            "ix_stock_movements_store_id": ["store_id"],
            "ix_stock_movements_product_id": ["product_id"],
            "ix_stock_movements_variation_id": ["variation_id"],
            "ix_stock_movements_created_at": ["created_at"],
            "ix_stock_movement_store_created": ["store_id", "created_at"],
        }
        for name, columns in stock_indexes.items():
            if name not in indexes:
                op.create_index(name, "stock_movements", columns)

    # 3. Customers
    inspector = sa.inspect(bind)
    if "order_updates_opt_out" not in {
        c["name"] for c in inspector.get_columns("customers")
    }:
        with op.batch_alter_table("customers") as batch_op:
            batch_op.add_column(
                sa.Column(
                    "order_updates_opt_out",
                    sa.Boolean(),
                    server_default=sa.false(),
                    nullable=False,
                )
            )

    # 4. Orders
    inspector = sa.inspect(bind)
    order_columns = {c["name"] for c in inspector.get_columns("orders")}

    with op.batch_alter_table("orders") as batch_op:
        if "delivery_method" not in order_columns:
            batch_op.add_column(sa.Column("delivery_method", sa.String(30), server_default="delivery", nullable=False))
        if "stock_reserved" not in order_columns:
            batch_op.add_column(sa.Column("stock_reserved", sa.Boolean(), server_default=sa.false(), nullable=False))
        if "additional_charge" not in order_columns:
            batch_op.add_column(sa.Column("additional_charge", sa.Numeric(12, 2), server_default="0", nullable=False))

    # 5. Order items
    inspector = sa.inspect(bind)
    item_columns = {c["name"] for c in inspector.get_columns("order_items")}

    with op.batch_alter_table("order_items") as batch_op:
        if "variation_id" not in item_columns:
            batch_op.add_column(sa.Column("variation_id", sa.Integer(), nullable=True))
        if "barcode_snapshot" not in item_columns:
            batch_op.add_column(sa.Column("barcode_snapshot", sa.String(32), nullable=True))
        if "variation_snapshot" not in item_columns:
            batch_op.add_column(sa.Column("variation_snapshot", sa.String(255), nullable=True))
        if "returned_quantity" not in item_columns:
            batch_op.add_column(sa.Column("returned_quantity", sa.Integer(), server_default="0", nullable=False))

    inspector = sa.inspect(bind)
    item_fks = {fk["name"] for fk in inspector.get_foreign_keys("order_items")}
    item_indexes = {i["name"] for i in inspector.get_indexes("order_items")}

    with op.batch_alter_table("order_items") as batch_op:
        if "fk_order_items_variation_id_product_variations" not in item_fks:
            batch_op.create_foreign_key(
                "fk_order_items_variation_id_product_variations",
                "product_variations",
                ["variation_id"],
                ["id"],
                ondelete="SET NULL",
            )
        if "ix_order_items_variation_id" not in item_indexes:
            batch_op.create_index("ix_order_items_variation_id", ["variation_id"])

    # 6. Workflow tables — create when missing (fresh DBs); skip if already present.
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "order_payments" not in tables:
        op.create_table(
            "order_payments",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("order_id", sa.Integer(), nullable=False),
            sa.Column("kind", sa.String(20), nullable=False, server_default="payment"),
            sa.Column("amount", sa.Numeric(12, 2), nullable=False),
            sa.Column("payment_method", sa.String(30), nullable=False),
            sa.Column("status", sa.String(20), nullable=False, server_default="completed"),
            sa.Column("transaction_reference", sa.String(150)),
            sa.Column("notes", sa.Text()),
            sa.Column("recorded_by", sa.Integer(), nullable=False),
            sa.Column("payment_date", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.CheckConstraint("amount > 0", name="ck_order_payment_amount_positive"),
            sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["recorded_by"], ["sellers.id"]),
        )
        op.create_index("ix_order_payments_order_id", "order_payments", ["order_id"])
        op.create_index("ix_order_payment_order_status", "order_payments", ["order_id", "status"])

    if "order_returns" not in tables:
        op.create_table(
            "order_returns",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("store_id", sa.Integer(), nullable=False),
            sa.Column("order_id", sa.Integer(), nullable=False),
            sa.Column("idempotency_key", sa.String(100), nullable=False),
            sa.Column("request_hash", sa.String(64), nullable=False),
            sa.Column("items", sa.JSON(), nullable=False),
            sa.Column("notes", sa.Text()),
            sa.Column("recorded_by", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["recorded_by"], ["sellers.id"]),
            sa.UniqueConstraint("store_id", "idempotency_key", name="uq_order_return_idempotency"),
        )
        op.create_index("ix_order_returns_store_id", "order_returns", ["store_id"])
        op.create_index("ix_order_returns_order_id", "order_returns", ["order_id"])
        op.create_index("ix_order_return_order_date", "order_returns", ["order_id", "created_at"])

    if "order_status_history" not in tables:
        op.create_table(
            "order_status_history",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("order_id", sa.Integer(), nullable=False),
            sa.Column("previous_status", sa.String(30)),
            sa.Column("new_status", sa.String(30), nullable=False),
            sa.Column("changed_by", sa.Integer(), nullable=False),
            sa.Column("notes", sa.Text()),
            sa.Column("changed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["changed_by"], ["sellers.id"]),
        )
        op.create_index("ix_order_status_history_order_id", "order_status_history", ["order_id"])

    if "order_activities" not in tables:
        op.create_table(
            "order_activities",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("order_id", sa.Integer(), nullable=False),
            sa.Column("activity_type", sa.String(50), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("details", sa.JSON()),
            sa.Column("created_by", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["created_by"], ["sellers.id"]),
        )
        op.create_index("ix_order_activities_order_id", "order_activities", ["order_id"])

    if "order_packing_tasks" not in tables:
        op.create_table(
            "order_packing_tasks",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("order_id", sa.Integer(), nullable=False),
            sa.Column("task_key", sa.String(40), nullable=False),
            sa.Column("label", sa.String(120), nullable=False),
            sa.Column("completed", sa.Boolean(), server_default=sa.false(), nullable=False),
            sa.Column("completed_by", sa.Integer()),
            sa.Column("completed_at", sa.DateTime(timezone=True)),
            sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["completed_by"], ["sellers.id"]),
            sa.UniqueConstraint("order_id", "task_key", name="uq_order_packing_task_key"),
        )
        op.create_index("ix_order_packing_tasks_order_id", "order_packing_tasks", ["order_id"])

    if "customer_communications" not in tables:
        op.create_table(
            "customer_communications",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("store_id", sa.Integer(), nullable=False),
            sa.Column("order_id", sa.Integer(), nullable=False),
            sa.Column("customer_id", sa.Integer()),
            sa.Column("channel", sa.String(20), nullable=False),
            sa.Column("recipient", sa.String(255), nullable=False),
            sa.Column("message_content", sa.Text(), nullable=False),
            sa.Column("order_stage", sa.String(30), nullable=False),
            sa.Column("sending_status", sa.String(20), nullable=False, server_default="pending"),
            sa.Column("delivery_status", sa.String(20), nullable=False, server_default="unknown"),
            sa.Column("provider_message_id", sa.String(255)),
            sa.Column("failure_reason", sa.Text()),
            sa.Column("idempotency_key", sa.String(100), nullable=False),
            sa.Column("retry_of_id", sa.Integer()),
            sa.Column("initiated_by", sa.Integer(), nullable=False),
            sa.Column("initiated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.ForeignKeyConstraint(["store_id"], ["stores.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["retry_of_id"], ["customer_communications.id"]),
            sa.ForeignKeyConstraint(["initiated_by"], ["sellers.id"]),
            sa.UniqueConstraint("store_id", "idempotency_key", name="uq_customer_communication_idempotency"),
        )
        op.create_index("ix_customer_communications_store_id", "customer_communications", ["store_id"])
        op.create_index("ix_customer_communications_order_id", "customer_communications", ["order_id"])
        op.create_index("ix_customer_communications_customer_id", "customer_communications", ["customer_id"])
        op.create_index("ix_customer_communication_order_date", "customer_communications", ["order_id", "initiated_at"])

    if "shipment_tracking_events" not in tables:
        op.create_table(
            "shipment_tracking_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("shipment_id", sa.Integer(), nullable=False),
            sa.Column("status", sa.String(50), nullable=False),
            sa.Column("description", sa.Text()),
            sa.Column("location", sa.String(255)),
            sa.Column("source", sa.String(30), nullable=False, server_default="manual"),
            sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("created_by", sa.Integer()),
            sa.ForeignKeyConstraint(["shipment_id"], ["shipments.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["created_by"], ["sellers.id"]),
        )
        op.create_index("ix_shipment_tracking_events_shipment_id", "shipment_tracking_events", ["shipment_id"])

    # 7. Shipments
    inspector = sa.inspect(bind)
    shipment_columns = {c["name"] for c in inspector.get_columns("shipments")}

    with op.batch_alter_table("shipments") as batch_op:
        if "booking_status" not in shipment_columns:
            batch_op.add_column(sa.Column("booking_status", sa.String(30), server_default="not_booked", nullable=False))
        if "shipping_charge" not in shipment_columns:
            batch_op.add_column(sa.Column("shipping_charge", sa.Numeric(12, 2), nullable=True))
        if "booked_at" not in shipment_columns:
            batch_op.add_column(sa.Column("booked_at", sa.DateTime(timezone=True), nullable=True))
        if "last_tracking_update" not in shipment_columns:
            batch_op.add_column(sa.Column("last_tracking_update", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_index("ix_shipment_tracking_events_shipment_id", table_name="shipment_tracking_events")
    op.drop_table("shipment_tracking_events")

    op.drop_index("ix_order_return_order_date", table_name="order_returns")
    op.drop_index("ix_order_returns_order_id", table_name="order_returns")
    op.drop_index("ix_order_returns_store_id", table_name="order_returns")
    op.drop_table("order_returns")

    op.drop_index("ix_customer_communication_order_date", table_name="customer_communications")
    op.drop_index("ix_customer_communications_customer_id", table_name="customer_communications")
    op.drop_index("ix_customer_communications_order_id", table_name="customer_communications")
    op.drop_index("ix_customer_communications_store_id", table_name="customer_communications")
    op.drop_table("customer_communications")

    op.drop_index("ix_order_activities_order_id", table_name="order_activities")
    op.drop_table("order_activities")

    op.drop_index("ix_order_packing_tasks_order_id", table_name="order_packing_tasks")
    op.drop_table("order_packing_tasks")

    op.drop_index("ix_order_status_history_order_id", table_name="order_status_history")
    op.drop_table("order_status_history")

    op.drop_index("ix_order_payment_order_status", table_name="order_payments")
    op.drop_index("ix_order_payments_order_id", table_name="order_payments")
    op.drop_table("order_payments")

    with op.batch_alter_table("shipments") as batch_op:
        batch_op.drop_column("last_tracking_update")
        batch_op.drop_column("booked_at")
        batch_op.drop_column("shipping_charge")
        batch_op.drop_column("booking_status")

    with op.batch_alter_table("order_items") as batch_op:
        batch_op.drop_index("ix_order_items_variation_id")
        batch_op.drop_constraint("fk_order_items_variation_id_product_variations", type_="foreignkey")
        batch_op.drop_column("variation_snapshot")
        batch_op.drop_column("barcode_snapshot")
        batch_op.drop_column("returned_quantity")
        batch_op.drop_column("variation_id")

    with op.batch_alter_table("orders") as batch_op:
        batch_op.drop_column("additional_charge")
        batch_op.drop_column("stock_reserved")
        batch_op.drop_column("delivery_method")

    with op.batch_alter_table("customers") as batch_op:
        batch_op.drop_column("order_updates_opt_out")
