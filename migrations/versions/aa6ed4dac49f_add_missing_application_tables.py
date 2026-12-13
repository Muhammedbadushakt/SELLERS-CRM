"""Compatibility revision for the already-complete initial schema.

Revision ID: aa6ed4dac49f
Revises: d4ae13974d4d
Create Date: 2026-11-10 09:49:53.293839

The initial revision already creates categories, products, orders, customers,
and shipping tables. Recreating them here made a clean database upgrade fail.
Keep this revision in the chain for databases that already recorded its ID.
"""

revision = "aa6ed4dac49f"
down_revision = "d4ae13974d4d"
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
