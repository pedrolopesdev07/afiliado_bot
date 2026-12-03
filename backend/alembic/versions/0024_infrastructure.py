"""Independent control plane. Keep orchestration data outside the public API schema."""

from alembic import op

revision = "0024"
down_revision = "0023"


def upgrade():
    op.execute("CREATE SCHEMA ofertabot_infra")
    op.execute("""CREATE TABLE ofertabot_infra.nodes (
        name varchar(64) PRIMARY KEY, provider varchar(24) NOT NULL,
        priority integer NOT NULL DEFAULT 100 CHECK(priority BETWEEN 1 AND 1000),
        enabled boolean NOT NULL DEFAULT false, heartbeat timestamptz,
        ready boolean NOT NULL DEFAULT false, architecture text,
        disk_free_bytes bigint, deadline timestamptz,
        state text NOT NULL DEFAULT 'OFFLINE')""")
    op.execute("""CREATE TABLE ofertabot_infra.control (
        id integer PRIMARY KEY CHECK(id=1), maintenance boolean NOT NULL DEFAULT true,
        active text REFERENCES ofertabot_infra.nodes(name), heartbeat timestamptz,
        reason text NOT NULL DEFAULT 'Aguardando controlador')""")
    op.execute("INSERT INTO ofertabot_infra.control(id) VALUES (1)")
    op.execute("""CREATE TABLE ofertabot_infra.events (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        at timestamptz NOT NULL DEFAULT now(), detail text NOT NULL)""")
    op.execute("""CREATE TABLE ofertabot_infra.ticks (
        task text PRIMARY KEY, slot bigint NOT NULL)""")


def downgrade():
    for name in ("ticks", "events", "control", "nodes"):
        op.execute(f"DROP TABLE ofertabot_infra.{name}")
    op.execute("DROP SCHEMA ofertabot_infra")
