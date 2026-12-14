"""Store seller payment instructions and QR image."""
from alembic import op
import sqlalchemy as sa


revision = "d7e8f9a01234"
down_revision = "f2a41b7c9d30"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("stores") as batch:
        batch.add_column(sa.Column("payment_account_details", sa.Text(), nullable=True))
        batch.add_column(sa.Column("payment_qr_image", sa.Text(), nullable=True))
        batch.add_column(sa.Column("payment_request_message", sa.String(length=2000), nullable=True))


def downgrade():
    with op.batch_alter_table("stores") as batch:
        batch.drop_column("payment_request_message")
        batch.drop_column("payment_qr_image")
        batch.drop_column("payment_account_details")
