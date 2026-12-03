"""Share encrypted WhatsApp credentials and the send-attempt journal across hosts."""

from alembic import op

revision = "0026"
down_revision = "0025"


def upgrade():
    op.execute("""CREATE TABLE ofertabot_infra.bridge_store (
        id varchar(48) PRIMARY KEY, ciphertext bytea NOT NULL)""")


def downgrade():
    op.execute("DROP TABLE ofertabot_infra.bridge_store")
