"""Provision the bounded, private schema pool using a database owner connection."""
from pathlib import Path
from psycopg import sql
from .db import CONTROL_SCHEMA, PUBLIC_PREFIX, PUBLIC_SLOTS


def provisioning_sql(control=CONTROL_SCHEMA, prefix=PUBLIC_PREFIX, runtime_role=None):
    ident = lambda name: sql.Identifier(name).as_string()
    control_name = ident(control)
    statements = [f"""CREATE TABLE IF NOT EXISTS {control_name}.public_demo_sessions (
        slot integer PRIMARY KEY, session_hash text UNIQUE, expires_at timestamptz,
        CHECK ((session_hash IS NULL) = (expires_at IS NULL)))""",
        f"INSERT INTO {control_name}.public_demo_sessions(slot) SELECT generate_series(0,{PUBLIC_SLOTS-1}) ON CONFLICT DO NOTHING"]
    schema = Path(__file__).with_name("schema.sql").read_text()
    for slot in range(PUBLIC_SLOTS):
        for name in (f"{prefix}_{slot}", f"{prefix}_case_{slot}"):
            quoted = ident(name)
            statements += [f"CREATE SCHEMA IF NOT EXISTS {quoted}", f"REVOKE ALL ON SCHEMA {quoted} FROM PUBLIC",
                f"""DO $grant$ BEGIN
                  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN
                    EXECUTE 'REVOKE ALL ON SCHEMA {quoted} FROM anon'; END IF;
                  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='authenticated') THEN
                    EXECUTE 'REVOKE ALL ON SCHEMA {quoted} FROM authenticated'; END IF;
                END $grant$""", f"SET search_path TO {quoted}", schema,
                "CREATE INDEX IF NOT EXISTS outbox_pending ON outbox(created_at) WHERE NOT delivered"]
            if runtime_role:
                role = ident(runtime_role)
                statements += [f"GRANT USAGE ON SCHEMA {quoted} TO {role}",
                    f"GRANT SELECT,INSERT,UPDATE,DELETE,TRUNCATE ON ALL TABLES IN SCHEMA {quoted} TO {role}"]
    statements.append("RESET search_path")
    if runtime_role:
        statements.append(f"GRANT SELECT,INSERT,UPDATE,DELETE ON {control_name}.public_demo_sessions TO {ident(runtime_role)}")
    return ";\n".join(statements) + ";\n"
