from .extensions import db
from datetime import datetime, timezone


# ==========================================
# 1. SELLER TABLE
# ==========================================

class Seller(db.Model):
    __tablename__ = "sellers"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    number = db.Column(db.String(15), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)

    # Set to True once the signup phone OTP is confirmed
    phone_verified = db.Column(db.Boolean, default=False, nullable=False)

    # Relationships
    user = db.relationship(
        "User",
        back_populates="seller",
        uselist=False,
        cascade="all, delete-orphan"
    )

    stores = db.relationship(
        "Store",
        back_populates="seller",
        cascade="all, delete-orphan"
    )

    subscriptions = db.relationship(
        "Subscription",
        back_populates="seller"
    )


# ==========================================
# 2. USER TABLE (AUTHENTICATION)
# ==========================================

class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)

    seller_id = db.Column(
        db.Integer,
        db.ForeignKey("sellers.id"),
        unique=True,
        nullable=False
    )

    password = db.Column(db.String(255), nullable=False)

    otp = db.Column(db.String(10), nullable=True)

    otp_expires_at = db.Column(
        db.DateTime(timezone=True),
        nullable=True
    )

    # Relationship
    seller = db.relationship("Seller", back_populates="user")


# ==========================================
# 3. STORE TYPE TABLE
# ==========================================

class StoreType(db.Model):
    __tablename__ = "store_types"

    id = db.Column(db.Integer, primary_key=True)

    name = db.Column(db.String(100), unique=True, nullable=False)

    description = db.Column(db.Text, nullable=True)

    # Relationship
    stores = db.relationship(
        "Store",
        back_populates="store_type"
    )


# ==========================================
# 4. STORE TABLE
# ==========================================

class Store(db.Model):
    __tablename__ = "stores"

    id = db.Column(db.Integer, primary_key=True)

    seller_id = db.Column(
        db.Integer,
        db.ForeignKey("sellers.id"),
        nullable=False
    )

    name = db.Column(db.String(150), nullable=False)

    type_id = db.Column(
        db.Integer,
        db.ForeignKey("store_types.id"),
        nullable=False
    )

    address = db.Column(db.Text, nullable=True)
    timezone = db.Column(db.String(64), nullable=False, default="Asia/Kolkata", server_default="Asia/Kolkata")
    payment_account_details = db.Column(db.Text, nullable=True)
    payment_qr_image = db.Column(db.Text, nullable=True)
    payment_request_message = db.Column(db.String(2000), nullable=True)

    # Optional at signup, required before adding products / orders
    owner_name = db.Column(db.String(100), nullable=True)
    contact_number = db.Column(db.String(15), nullable=True)

    # Relationships
    seller = db.relationship("Seller", back_populates="stores")

    store_type = db.relationship(
        "StoreType",
        back_populates="stores"
    )
    categories = db.relationship(
        "Category",
        back_populates="store",
        cascade="all, delete-orphan"
    )

    products = db.relationship(
        "Product",
        back_populates="store",
        cascade="all, delete-orphan"
    )
    customers = db.relationship(
        "Customer",
        back_populates="store",
        cascade="all, delete-orphan"
    )
    orders = db.relationship(
        "Order",
        back_populates="store",
        cascade="all, delete-orphan"
    )
    expenses = db.relationship(
        "Expense",
        back_populates="store",
        cascade="all, delete-orphan",
    )


# ==========================================
# 5. RESET OTP TABLE
# ==========================================

class ResetOtp(db.Model):
    __tablename__ = "reset_otps"

    id = db.Column(db.Integer, primary_key=True)

    seller_email = db.Column(
        db.String(120),
        db.ForeignKey("sellers.email"),
        nullable=False
    )

    otp = db.Column(db.String(10), nullable=False)

    is_used = db.Column(
        db.Boolean,
        default=False,
        nullable=False
    )

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    expires_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False
    )


# ==========================================
# 6. SUBSCRIPTION PLAN TABLE
# ==========================================

class SubscriptionPlan(db.Model):
    __tablename__ = "subscription_plan"

    id = db.Column(db.Integer, primary_key=True)

    name = db.Column(
        db.String(200),
        nullable=False
    )

    price = db.Column(
        db.Numeric(10, 2),
        nullable=False,
        default=0
    )

    # Duration in days (example: 30, 90, 365)
    duration_days = db.Column(
        db.Integer,
        nullable=False
    )

    trial_available = db.Column(
        db.Boolean,
        default=True,
        nullable=False
    )

    is_active = db.Column(
        db.Boolean,
        default=True,
        nullable=False
    )

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    # Relationships
    subscriptions = db.relationship(
        "Subscription",
        back_populates="plan"
    )

    plan_features = db.relationship(
        "PlanFeature",
        back_populates="plan",
        cascade="all, delete-orphan"
    )


# ==========================================
# 7. SUBSCRIPTION TABLE
# ==========================================

class Subscription(db.Model):
    __tablename__ = "subscription"

    id = db.Column(db.Integer, primary_key=True)

    seller_id = db.Column(
        db.Integer,
        db.ForeignKey("sellers.id"),
        nullable=False
    )

    plan_id = db.Column(
        db.Integer,
        db.ForeignKey("subscription_plan.id"),
        nullable=False
    )

    status = db.Column(
        db.String(30),
        default="active",
        nullable=False
    )

    start_date = db.Column(
        db.DateTime(timezone=True),
        nullable=False
    )

    end_date = db.Column(
        db.DateTime(timezone=True),
        nullable=True
    )

    is_trial = db.Column(
        db.Boolean,
        default=False,
        nullable=False
    )

    # Contact details collected at /subscription/payment-setup
    billing_email = db.Column(db.String(120), nullable=True)
    billing_phone = db.Column(db.String(15), nullable=True)

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    # Relationships
    seller = db.relationship(
        "Seller",
        back_populates="subscriptions"
    )

    plan = db.relationship(
        "SubscriptionPlan",
        back_populates="subscriptions"
    )

    payments = db.relationship(
        "Payment",
        back_populates="subscription"
    )


# ==========================================
# 8. FEATURE TABLE
# ==========================================

class Feature(db.Model):
    __tablename__ = "feature"

    id = db.Column(db.Integer, primary_key=True)

    name = db.Column(
        db.String(100),
        unique=True,
        nullable=False
    )

    description = db.Column(db.Text, nullable=True)

    # Relationship
    plan_features = db.relationship(
        "PlanFeature",
        back_populates="feature",
        cascade="all, delete-orphan"
    )


# ==========================================
# 9. PLAN FEATURE TABLE
# ==========================================

class PlanFeature(db.Model):
    __tablename__ = "plan_feature"

    id = db.Column(db.Integer, primary_key=True)

    plan_id = db.Column(
        db.Integer,
        db.ForeignKey("subscription_plan.id"),
        nullable=False
    )

    feature_id = db.Column(
        db.Integer,
        db.ForeignKey("feature.id"),
        nullable=False
    )

    # Relationships
    plan = db.relationship(
        "SubscriptionPlan",
        back_populates="plan_features"
    )

    feature = db.relationship(
        "Feature",
        back_populates="plan_features"
    )

    # Prevent duplicate features in the same plan
    __table_args__ = (
        db.UniqueConstraint(
            "plan_id",
            "feature_id",
            name="unique_plan_feature"
        ),
    )


# ==========================================
# 10. PAYMENT TABLE
# ==========================================

class Payment(db.Model):
    __tablename__ = "payment"

    id = db.Column(db.Integer, primary_key=True)

    subscription_id = db.Column(
        db.Integer,
        db.ForeignKey("subscription.id"),
        nullable=False
    )

    amount = db.Column(
        db.Numeric(10, 2),
        nullable=False
    )

    payment_method = db.Column(
        db.String(50),
        nullable=False
    )

    transaction_id = db.Column(
        db.String(150),
        unique=True,
        nullable=True
    )

    payment_status = db.Column(
        db.String(30),
        default="pending",
        nullable=False
    )

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    # Relationship
    subscription = db.relationship(
        "Subscription",
        back_populates="payments"
    )


class Product(db.Model):

    __tablename__ = "products"

    # PRIMARY KEY
    id = db.Column(db.Integer, primary_key=True)

    # STORE RELATIONSHIP
    store_id = db.Column(
        db.Integer,
        db.ForeignKey("stores.id"),
        nullable=False,
        index=True
    )

    # BASIC PRODUCT DETAILS
    name = db.Column(db.String(255), nullable=False)

    sku = db.Column(db.String(100), nullable=False)

    description = db.Column(db.Text, nullable=True)

    category_id = db.Column(
        db.Integer,
        db.ForeignKey("categories.id"),
        nullable=True
    )

    image_url = db.Column(db.String(500), nullable=True)
    barcode = db.Column(db.String(100), nullable=True)
    product_type = db.Column(db.String(50), nullable=True)
    shipping_weight = db.Column(db.Numeric(10, 3), nullable=True)
    shipping_length = db.Column(db.Numeric(10, 2), nullable=True)
    shipping_width = db.Column(db.Numeric(10, 2), nullable=True)
    shipping_height = db.Column(db.Numeric(10, 2), nullable=True)
    keywords = db.Column(db.Text, nullable=True)
    remarks = db.Column(db.Text, nullable=True)
    supplier_name = db.Column(db.String(150), nullable=True)
    supplier_contact = db.Column(db.String(50), nullable=True)
    additional_costs = db.Column(db.Numeric(12, 2), nullable=True)

    # PRICING
    cost_price = db.Column(
        db.Numeric(12, 2),
        nullable=True
    )

    selling_price = db.Column(
        db.Numeric(12, 2),
        nullable=False
    )

    currency = db.Column(
        db.String(3),
        default="INR",
        nullable=False
    )

    # INVENTORY
    stock_quantity = db.Column(
        db.Integer,
        default=0,
        nullable=False
    )
    reserved_quantity = db.Column(db.Integer, default=0, server_default="0", nullable=False)
    damaged_quantity = db.Column(db.Integer, default=0, server_default="0", nullable=False)
    missing_quantity = db.Column(db.Integer, default=0, server_default="0", nullable=False)
    pending_inspection_quantity = db.Column(db.Integer, default=0, server_default="0", nullable=False)

    low_stock_alert = db.Column(
        db.Integer,
        default=5
    )

    # STATUS
    is_active = db.Column(
        db.Boolean,
        default=True,
        nullable=False
    )

    # TIMESTAMPS
    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow
    )

    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow
    )

    # RELATIONSHIPS
    store = db.relationship(
        "Store",
        back_populates="products"
    )

    category = db.relationship(
        "Category",
        back_populates="products"
    )
    variations = db.relationship(
        "ProductVariation",
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="ProductVariation.id",
    )
    stock_movements = db.relationship(
        "StockMovement",
        back_populates="product",
    )
    order_items = db.relationship(
        "OrderItem",
        back_populates="product",
        lazy="select"
    )

    __table_args__ = (
        db.UniqueConstraint(
            "store_id",
            "sku",
            name="unique_store_product_sku"
        ),
        db.UniqueConstraint(
            "store_id",
            "barcode",
            name="unique_store_product_barcode"
        ),
        db.Index(
            "idx_product_store_active",
            "store_id",
            "is_active"
        )
    )


class ProductVariation(db.Model):
    __tablename__ = "product_variations"

    id = db.Column(db.Integer, primary_key=True)
    store_id = db.Column(
        db.Integer,
        db.ForeignKey("stores.id"),
        nullable=False,
        index=True,
    )
    product_id = db.Column(
        db.Integer,
        db.ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = db.Column(db.String(100), nullable=False)
    value = db.Column(db.String(150), nullable=False)
    sku = db.Column(db.String(100), nullable=False)
    barcode = db.Column(db.String(100), nullable=True)
    selling_price = db.Column(db.Numeric(12, 2), nullable=True)
    cost_price = db.Column(db.Numeric(12, 2), nullable=True)
    stock_quantity = db.Column(db.Integer, default=0, server_default="0", nullable=False)
    reserved_quantity = db.Column(db.Integer, default=0, server_default="0", nullable=False)
    damaged_quantity = db.Column(db.Integer, default=0, server_default="0", nullable=False)
    missing_quantity = db.Column(db.Integer, default=0, server_default="0", nullable=False)
    pending_inspection_quantity = db.Column(db.Integer, default=0, server_default="0", nullable=False)
    low_stock_alert = db.Column(db.Integer, default=5, server_default="5", nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    product = db.relationship("Product", back_populates="variations")
    stock_movements = db.relationship(
        "StockMovement",
        back_populates="variation",
    )

    __table_args__ = (
        db.UniqueConstraint("store_id", "sku", name="unique_store_variation_sku"),
        db.UniqueConstraint("store_id", "barcode", name="unique_store_variation_barcode"),
    )


class StockMovement(db.Model):
    __tablename__ = "stock_movements"

    id = db.Column(db.Integer, primary_key=True)
    store_id = db.Column(
        db.Integer,
        db.ForeignKey("stores.id"),
        nullable=False,
        index=True,
    )
    product_id = db.Column(
        db.Integer,
        db.ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    variation_id = db.Column(
        db.Integer,
        db.ForeignKey("product_variations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    movement_type = db.Column(db.String(40), nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    previous_quantity = db.Column(db.Integer, nullable=False)
    updated_quantity = db.Column(db.Integer, nullable=False)
    reason = db.Column(db.String(255), nullable=True)
    related_order_id = db.Column(
        db.Integer,
        db.ForeignKey("orders.id", ondelete="SET NULL"),
        nullable=True,
    )
    idempotency_key = db.Column(db.String(100), nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )

    product = db.relationship("Product", back_populates="stock_movements")
    variation = db.relationship("ProductVariation", back_populates="stock_movements")

    __table_args__ = (
        db.UniqueConstraint(
            "store_id",
            "idempotency_key",
            name="unique_store_stock_idempotency_key",
        ),
        db.CheckConstraint("quantity > 0", name="ck_stock_movement_quantity_positive"),
        db.Index("ix_stock_movement_store_created", "store_id", "created_at"),
    )


# ==========================================
# 11. PRODUCT CATEGORY TABLE
# ==========================================

class Category(db.Model):

    __tablename__ = "categories"

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    # Each category belongs to a particular store
    store_id = db.Column(
        db.Integer,
        db.ForeignKey("stores.id"),
        nullable=False,
        index=True
    )

    name = db.Column(
        db.String(100),
        nullable=False
    )

    description = db.Column(
        db.Text,
        nullable=True
    )

    default_shipping_weight = db.Column(db.Numeric(10, 3), nullable=True)
    default_shipping_length = db.Column(db.Numeric(10, 2), nullable=True)
    default_shipping_width = db.Column(db.Numeric(10, 2), nullable=True)
    default_shipping_height = db.Column(db.Numeric(10, 2), nullable=True)

    is_active = db.Column(
        db.Boolean,
        default=True,
        nullable=False
    )

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False
    )

    # Relationships
    store = db.relationship(
        "Store",
        back_populates="categories"
    )

    products = db.relationship(
        "Product",
        back_populates="category"
    )

    # Prevent duplicate category names in the same store
    __table_args__ = (
        db.UniqueConstraint(
            "store_id",
            "name",
            name="unique_store_category"
        ),
    )

class Customer(db.Model):
    __tablename__ = "customers"

    id = db.Column(db.Integer, primary_key=True)

    # Store relationship
    store_id = db.Column(
        db.Integer,
        db.ForeignKey("stores.id"),
        nullable=False,
        index=True
    )

    # Customer details
    name = db.Column(db.String(150), nullable=False)
    phone = db.Column(db.String(20), nullable=True)
    alternative_phone = db.Column(db.String(20), nullable=True)
    email = db.Column(db.String(120), nullable=True)

    # Default customer address
    address = db.Column(db.Text, nullable=True)
    city = db.Column(db.String(100), nullable=True)
    state = db.Column(db.String(100), nullable=True)
    pincode = db.Column(db.String(10), nullable=True)

    notes = db.Column(db.Text, nullable=True)
    order_updates_opt_out = db.Column(db.Boolean, nullable=False, default=False, server_default="false")

    is_active = db.Column(db.Boolean, default=True, nullable=False)

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc)
    )

    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    store = db.relationship(
        "Store",
        back_populates="customers"
    )

    orders = db.relationship(
        "Order",
        back_populates="customer",
        lazy="select"
    )
    addresses = db.relationship(
        "CustomerAddress",
        back_populates="customer",
        cascade="all, delete-orphan",
        order_by="CustomerAddress.is_default.desc(), CustomerAddress.id",
    )
    customer_notes = db.relationship(
        "CustomerNote",
        back_populates="customer",
        cascade="all, delete-orphan",
        order_by="CustomerNote.created_at.desc()",
    )

    __table_args__ = (
        db.UniqueConstraint(
            "store_id",
            "phone",
            name="uq_customer_store_phone"
        ),
        db.Index(
            "ix_customer_store_name",
            "store_id",
            "name"
        ),
    )


class CustomerAddress(db.Model):
    __tablename__ = "customer_addresses"

    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(
        db.Integer,
        db.ForeignKey("customers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    label = db.Column(db.String(50), nullable=False, default="Home")
    recipient_name = db.Column(db.String(150), nullable=False)
    phone = db.Column(db.String(20), nullable=False)
    address_line = db.Column(db.String(255), nullable=False)
    locality = db.Column(db.String(255), nullable=True)
    city = db.Column(db.String(100), nullable=False)
    district = db.Column(db.String(100), nullable=True)
    state = db.Column(db.String(100), nullable=False)
    pincode = db.Column(db.String(10), nullable=False)
    country = db.Column(db.String(100), nullable=False, default="India")
    is_default = db.Column(db.Boolean, nullable=False, default=False, server_default="0")
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    customer = db.relationship("Customer", back_populates="addresses")


class CustomerNote(db.Model):
    __tablename__ = "customer_notes"

    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(
        db.Integer,
        db.ForeignKey("customers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    note = db.Column(db.Text, nullable=False)
    created_by = db.Column(db.Integer, db.ForeignKey("sellers.id"), nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    customer = db.relationship("Customer", back_populates="customer_notes")
    seller = db.relationship("Seller")


class Order(db.Model):
    __tablename__ = "orders"

    id = db.Column(db.Integer, primary_key=True)

    # Store and customer
    store_id = db.Column(
        db.Integer,
        db.ForeignKey("stores.id"),
        nullable=False,
        index=True
    )

    customer_id = db.Column(
        db.Integer,
        db.ForeignKey("customers.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    # Order identification
    order_number = db.Column(db.String(50), nullable=False)
    order_source = db.Column(
        db.String(30),
        nullable=False,
        default="manual"
    )

    # Order and payment status
    status = db.Column(
        db.String(30),
        nullable=False,
        default="pending"
    )

    payment_status = db.Column(
        db.String(30),
        nullable=False,
        default="unpaid"
    )

    payment_method = db.Column(db.String(30), nullable=True)
    delivery_method = db.Column(db.String(30), nullable=False, default="delivery", server_default="delivery")
    stock_reserved = db.Column(db.Boolean, nullable=False, default=False, server_default="false")

    # Amount details
    subtotal = db.Column(db.Numeric(12, 2), nullable=True, default=0)
    discount_amount = db.Column(db.Numeric(12, 2), nullable=True, default=0)
    tax_amount = db.Column(db.Numeric(12, 2), nullable=True, default=0)
    shipping_charge = db.Column(db.Numeric(12, 2), nullable=True, default=0)
    additional_charge = db.Column(db.Numeric(12, 2), nullable=False, default=0, server_default="0")
    total_amount = db.Column(db.Numeric(12, 2), nullable=True, default=0)
    currency = db.Column(db.String(3), nullable=True, default="INR")

    # Delivery address snapshot
    shipping_name = db.Column(db.String(150), nullable=True)
    shipping_phone = db.Column(db.String(20), nullable=True)
    shipping_email = db.Column(db.String(120), nullable=True)

    shipping_address = db.Column(db.Text, nullable=True)
    shipping_city = db.Column(db.String(100), nullable=True)
    shipping_state = db.Column(db.String(100), nullable=True)
    shipping_pincode = db.Column(db.String(10), nullable=True)
    shipping_country = db.Column(db.String(100), default="India")

    # Printable package-label snapshot, including barcodes and carrier handoff data.
    shipping_label_data = db.Column(db.JSON, nullable=True)

    notes = db.Column(db.Text, nullable=True)

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc)
    )

    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    store = db.relationship("Store", back_populates="orders")
    customer = db.relationship("Customer", back_populates="orders")

    items = db.relationship(
        "OrderItem",
        back_populates="order",
        cascade="all, delete-orphan"
    )

    payments = db.relationship(
        "OrderPayment",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderPayment.created_at",
    )
    status_history = db.relationship(
        "OrderStatusHistory",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderStatusHistory.changed_at",
    )
    activities = db.relationship(
        "OrderActivity",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderActivity.created_at",
    )
    packing_tasks = db.relationship(
        "OrderPackingTask",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderPackingTask.id",
    )
    communications = db.relationship(
        "CustomerCommunication",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="CustomerCommunication.initiated_at",
    )
    shipments = db.relationship(
        "Shipment",
        back_populates="order",
        cascade="all, delete-orphan"
    )
    returns = db.relationship(
        "OrderReturn",
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderReturn.created_at",
    )

    __table_args__ = (
        db.UniqueConstraint(
            "store_id",
            "order_number",
            name="uq_order_store_number"
        ),
        db.Index(
            "ix_order_store_status",
            "store_id",
            "status"
        ),
        db.Index(
            "ix_order_store_created",
            "store_id",
            "created_at"
        ),
    )

class OrderItem(db.Model):
    __tablename__ = "order_items"

    id = db.Column(db.Integer, primary_key=True)

    order_id = db.Column(
        db.Integer,
        db.ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    product_id = db.Column(
        db.Integer,
        db.ForeignKey("products.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )
    variation_id = db.Column(
        db.Integer,
        db.ForeignKey("product_variations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Product snapshots
    product_name = db.Column(db.String(200), nullable=False)
    sku = db.Column(db.String(100), nullable=True)
    barcode_snapshot = db.Column(db.String(100), nullable=True)
    variation_snapshot = db.Column(db.String(255), nullable=True)

    quantity = db.Column(db.Integer, nullable=False)
    returned_quantity = db.Column(db.Integer, nullable=False, default=0, server_default="0")

    unit_price = db.Column(db.Numeric(12, 2), nullable=False)
    discount_amount = db.Column(db.Numeric(12, 2), default=0)
    line_total = db.Column(db.Numeric(12, 2), nullable=False)

    order = db.relationship("Order", back_populates="items")
    product = db.relationship("Product", back_populates="order_items")
    variation = db.relationship("ProductVariation")

    __table_args__ = (
        db.CheckConstraint(
            "quantity > 0",
            name="ck_order_item_quantity_positive"
        ),
        db.Index("ix_order_item_product", "product_id"),
    )

class Shipment(db.Model):
    __tablename__ = "shipments"

    id = db.Column(db.Integer, primary_key=True)

    order_id = db.Column(
        db.Integer,
        db.ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    # Courier/provider details
    provider = db.Column(db.String(50), nullable=False)
    courier_name = db.Column(db.String(100), nullable=True)
    service_name = db.Column(db.String(100), nullable=True)
    booking_status = db.Column(db.String(30), nullable=False, default="not_booked", server_default="not_booked")
    shipping_charge = db.Column(db.Numeric(12, 2), nullable=True)
    booked_at = db.Column(db.DateTime(timezone=True), nullable=True)
    last_tracking_update = db.Column(db.DateTime(timezone=True), nullable=True)

    # API identifiers
    external_shipment_id = db.Column(db.String(150), nullable=True)
    shipment_reference = db.Column(db.String(150), nullable=True)

    # Tracking details
    tracking_number = db.Column(db.String(150), nullable=True)
    tracking_url = db.Column(db.Text, nullable=True)
    tracking_status = db.Column(
        db.String(50),
        nullable=True,
        default="pending"
    )

    # Shipping label details
    label_id = db.Column(db.String(150), nullable=True)
    label_url = db.Column(db.Text, nullable=True)

    # API response data
    api_request = db.Column(db.JSON, nullable=True)
    api_response = db.Column(db.JSON, nullable=True)

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc)
    )

    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc)
    )

    order = db.relationship("Order", back_populates="shipments")

    parcels = db.relationship(
        "ShipmentParcel",
        back_populates="shipment",
        cascade="all, delete-orphan"
    )
    tracking_events = db.relationship(
        "ShipmentTrackingEvent",
        back_populates="shipment",
        cascade="all, delete-orphan",
        order_by="ShipmentTrackingEvent.occurred_at",
    )

    __table_args__ = (
        db.Index("ix_shipment_tracking_number", "tracking_number"),
        db.Index("ix_shipment_label_id", "label_id"),
    )
class ShipmentParcel(db.Model):
    __tablename__ = "shipment_parcels"

    id = db.Column(db.Integer, primary_key=True)

    shipment_id = db.Column(
        db.Integer,
        db.ForeignKey("shipments.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    parcel_number = db.Column(db.Integer, nullable=False, default=1)

    weight = db.Column(db.Numeric(10, 3), nullable=False)
    weight_unit = db.Column(db.String(10), default="kg")

    length = db.Column(db.Numeric(10, 2), nullable=True)
    width = db.Column(db.Numeric(10, 2), nullable=True)
    height = db.Column(db.Numeric(10, 2), nullable=True)
    dimension_unit = db.Column(db.String(10), default="cm")

    package_type = db.Column(db.String(50), nullable=True)

    shipment = db.relationship(
        "Shipment",
        back_populates="parcels"
    )


class OrderPayment(db.Model):
    __tablename__ = "order_payments"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = db.Column(db.String(20), nullable=False, default="payment")
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    payment_method = db.Column(db.String(30), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="completed")
    transaction_reference = db.Column(db.String(150), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    recorded_by = db.Column(db.Integer, db.ForeignKey("sellers.id"), nullable=False)
    payment_date = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    order = db.relationship("Order", back_populates="payments")
    seller = db.relationship("Seller")

    __table_args__ = (
        db.CheckConstraint("amount > 0", name="ck_order_payment_amount_positive"),
        db.Index("ix_order_payment_order_status", "order_id", "status"),
    )


class OrderReturn(db.Model):
    __tablename__ = "order_returns"

    id = db.Column(db.Integer, primary_key=True)
    store_id = db.Column(db.Integer, db.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    idempotency_key = db.Column(db.String(100), nullable=False)
    request_hash = db.Column(db.String(64), nullable=False)
    items = db.Column(db.JSON, nullable=False)
    notes = db.Column(db.Text, nullable=True)
    recorded_by = db.Column(db.Integer, db.ForeignKey("sellers.id"), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    order = db.relationship("Order", back_populates="returns")
    seller = db.relationship("Seller")

    __table_args__ = (
        db.UniqueConstraint("store_id", "idempotency_key", name="uq_order_return_idempotency"),
        db.Index("ix_order_return_order_date", "order_id", "created_at"),
    )


class OrderStatusHistory(db.Model):
    __tablename__ = "order_status_history"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    previous_status = db.Column(db.String(30), nullable=True)
    new_status = db.Column(db.String(30), nullable=False)
    changed_by = db.Column(db.Integer, db.ForeignKey("sellers.id"), nullable=False)
    notes = db.Column(db.Text, nullable=True)
    changed_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    order = db.relationship("Order", back_populates="status_history")
    seller = db.relationship("Seller")


class OrderActivity(db.Model):
    __tablename__ = "order_activities"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    activity_type = db.Column(db.String(50), nullable=False)
    description = db.Column(db.Text, nullable=False)
    details = db.Column(db.JSON, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey("sellers.id"), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    order = db.relationship("Order", back_populates="activities")
    seller = db.relationship("Seller")


class OrderPackingTask(db.Model):
    __tablename__ = "order_packing_tasks"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    task_key = db.Column(db.String(40), nullable=False)
    label = db.Column(db.String(120), nullable=False)
    completed = db.Column(db.Boolean, nullable=False, default=False, server_default="false")
    completed_by = db.Column(db.Integer, db.ForeignKey("sellers.id"), nullable=True)
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    order = db.relationship("Order", back_populates="packing_tasks")
    seller = db.relationship("Seller")

    __table_args__ = (
        db.UniqueConstraint("order_id", "task_key", name="uq_order_packing_task_key"),
    )


class CustomerCommunication(db.Model):
    __tablename__ = "customer_communications"

    id = db.Column(db.Integer, primary_key=True)
    store_id = db.Column(db.Integer, db.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id", ondelete="SET NULL"), nullable=True, index=True)
    channel = db.Column(db.String(20), nullable=False)
    recipient = db.Column(db.String(255), nullable=False)
    message_content = db.Column(db.Text, nullable=False)
    order_stage = db.Column(db.String(30), nullable=False)
    sending_status = db.Column(db.String(20), nullable=False, default="pending")
    delivery_status = db.Column(db.String(20), nullable=False, default="unknown")
    provider_message_id = db.Column(db.String(255), nullable=True)
    failure_reason = db.Column(db.Text, nullable=True)
    idempotency_key = db.Column(db.String(100), nullable=False)
    retry_of_id = db.Column(db.Integer, db.ForeignKey("customer_communications.id"), nullable=True)
    initiated_by = db.Column(db.Integer, db.ForeignKey("sellers.id"), nullable=False)
    initiated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    order = db.relationship("Order", back_populates="communications")
    customer = db.relationship("Customer")
    store = db.relationship("Store")
    seller = db.relationship("Seller")
    retry_of = db.relationship("CustomerCommunication", remote_side=[id], uselist=False)

    __table_args__ = (
        db.UniqueConstraint("store_id", "idempotency_key", name="uq_customer_communication_idempotency"),
        db.Index("ix_customer_communication_order_date", "order_id", "initiated_at"),
    )


class ShipmentTrackingEvent(db.Model):
    __tablename__ = "shipment_tracking_events"

    id = db.Column(db.Integer, primary_key=True)
    shipment_id = db.Column(db.Integer, db.ForeignKey("shipments.id", ondelete="CASCADE"), nullable=False, index=True)
    status = db.Column(db.String(50), nullable=False)
    description = db.Column(db.Text, nullable=True)
    location = db.Column(db.String(255), nullable=True)
    source = db.Column(db.String(30), nullable=False, default="manual")
    occurred_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    created_by = db.Column(db.Integer, db.ForeignKey("sellers.id"), nullable=True)

    shipment = db.relationship("Shipment", back_populates="tracking_events")
    seller = db.relationship("Seller")


class Expense(db.Model):
    __tablename__ = "expenses"

    id = db.Column(db.Integer, primary_key=True)
    store_id = db.Column(db.Integer, db.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True)
    category = db.Column(db.String(40), nullable=False)
    custom_category = db.Column(db.String(100), nullable=True)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    currency = db.Column(db.String(3), nullable=False, default="INR", server_default="INR")
    expense_date = db.Column(db.Date, nullable=False, index=True)
    note = db.Column(db.String(1000), nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey("sellers.id"), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    store = db.relationship("Store", back_populates="expenses")
    seller = db.relationship("Seller")

    __table_args__ = (
        db.CheckConstraint("amount > 0", name="ck_expense_amount_positive"),
        db.Index("ix_expense_store_date", "store_id", "expense_date"),
    )


class WhatsAppConversation(db.Model):
    __tablename__ = "whatsapp_conversations"

    id = db.Column(db.Integer, primary_key=True)
    store_id = db.Column(db.Integer, db.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True)
    seller_id = db.Column(db.Integer, db.ForeignKey("sellers.id", ondelete="CASCADE"), nullable=False, index=True)
    phone_number = db.Column(db.String(20), nullable=False, unique=True)
    active_draft_id = db.Column(db.Integer, nullable=True)
    last_message_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    store = db.relationship("Store")
    seller = db.relationship("Seller")
    drafts = db.relationship(
        "WhatsAppDraft",
        foreign_keys="WhatsAppDraft.conversation_id",
        back_populates="conversation",
        cascade="all, delete-orphan",
    )


class WhatsAppDraft(db.Model):
    __tablename__ = "whatsapp_drafts"

    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(db.Integer, db.ForeignKey("whatsapp_conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    store_id = db.Column(db.Integer, db.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True)
    seller_id = db.Column(db.Integer, db.ForeignKey("sellers.id", ondelete="CASCADE"), nullable=False, index=True)
    draft_type = db.Column(db.String(20), nullable=False)
    payload = db.Column(db.JSON, nullable=False, default=dict)
    status = db.Column(db.String(20), nullable=False, default="pending", server_default="pending")
    product_id = db.Column(db.Integer, db.ForeignKey("products.id"), nullable=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id"), nullable=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=True)
    shipment_id = db.Column(db.Integer, db.ForeignKey("shipments.id"), nullable=True)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    conversation = db.relationship(
        "WhatsAppConversation",
        foreign_keys=[conversation_id],
        back_populates="drafts",
    )
    store = db.relationship("Store")
    seller = db.relationship("Seller")

    __table_args__ = (
        db.CheckConstraint(
            "draft_type IN ('product', 'customer', 'order', 'shipment')",
            name="ck_whatsapp_draft_type",
        ),
        db.CheckConstraint(
            "status IN ('pending', 'created', 'cancelled', 'failed')",
            name="ck_whatsapp_draft_status",
        ),
        db.Index("ix_whatsapp_draft_store_status", "store_id", "status"),
    )


class WhatsAppMessage(db.Model):
    __tablename__ = "whatsapp_messages"

    id = db.Column(db.Integer, primary_key=True)
    provider_message_id = db.Column(db.String(255), nullable=True, unique=True)
    store_id = db.Column(db.Integer, db.ForeignKey("stores.id", ondelete="SET NULL"), nullable=True, index=True)
    seller_id = db.Column(db.Integer, db.ForeignKey("sellers.id", ondelete="SET NULL"), nullable=True, index=True)
    phone_number = db.Column(db.String(20), nullable=False, index=True)
    direction = db.Column(db.String(10), nullable=False)
    message_type = db.Column(db.String(20), nullable=False)
    message_content = db.Column(db.Text, nullable=True)
    media_id = db.Column(db.String(255), nullable=True)
    processing_status = db.Column(db.String(20), nullable=False, default="queued", server_default="queued")
    error_message = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), index=True)
    processing_started_at = db.Column(db.DateTime(timezone=True), nullable=True, index=True)
    processed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    store = db.relationship("Store")
    seller = db.relationship("Seller")

    __table_args__ = (
        db.CheckConstraint("direction IN ('inbound', 'outbound')", name="ck_whatsapp_message_direction"),
        db.CheckConstraint(
            "processing_status IN ('queued', 'processing', 'processed', 'rejected', 'failed', 'sent')",
            name="ck_whatsapp_message_status",
        ),
        db.Index("ix_whatsapp_message_queue", "direction", "processing_status", "created_at"),
    )


class NotificationRead(db.Model):
    """Seller-scoped read markers for aggregate notification keys."""

    __tablename__ = "notification_reads"

    id = db.Column(db.Integer, primary_key=True)
    store_id = db.Column(db.Integer, db.ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True)
    seller_id = db.Column(db.Integer, db.ForeignKey("sellers.id", ondelete="CASCADE"), nullable=False, index=True)
    notification_key = db.Column(db.String(120), nullable=False)
    read_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    store = db.relationship("Store")
    seller = db.relationship("Seller")

    __table_args__ = (
        db.UniqueConstraint(
            "store_id", "seller_id", "notification_key",
            name="uq_notification_read_store_seller_key",
        ),
        db.Index("ix_notification_read_store_seller", "store_id", "seller_id"),
    )
