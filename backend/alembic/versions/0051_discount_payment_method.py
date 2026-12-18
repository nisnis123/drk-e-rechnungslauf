"""Join the bank import and discount repair branches without replaying either."""

revision = '0051_discount_payment_method'
down_revision = ('0050_payment_returns', '0046a_discount_payment_method')
branch_labels = depends_on = None


def upgrade():
    pass


def downgrade():
    pass
