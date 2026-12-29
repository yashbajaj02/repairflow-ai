"""Run once locally against a dedicated cloud demo database after configuring URLs."""
from ipaddress import ip_address
from urllib.parse import urlsplit, parse_qs
from psycopg import sql
from .config import DATABASE_URL, MONGO_URL, MONGO_DB, CLOUD_MODE
from .db import connection, migrate, named_schema, mongo
from .seed import seed
from .public_schema import provisioning_sql


def validate_cloud_config():
    if not CLOUD_MODE or MONGO_DB != "repairflow_demo":
        raise ValueError("Set REPAIRFLOW_CLOUD=true and MONGO_DB=repairflow_demo for cloud setup")
    pg, mg = urlsplit(DATABASE_URL), urlsplit(MONGO_URL)
    if pg.scheme not in ("postgres", "postgresql") or mg.scheme != "mongodb+srv":
        raise ValueError("Provide PostgreSQL and MongoDB Atlas SRV URLs for the demo")
    for host in (pg.hostname, mg.hostname):
        if not host or host == "localhost" or host.endswith(".localhost"):
            raise ValueError("Cloud setup requires remote database hosts")
        try:
            address = ip_address(host)
        except ValueError:
            continue
        if not address.is_global:
            raise ValueError("Cloud setup requires remote database hosts")
    if parse_qs(pg.query).get("sslmode", [""])[0] not in ("require", "verify-ca", "verify-full"):
        raise ValueError("The PostgreSQL URL must require TLS")


def main():
    validate_cloud_config()
    mongo().command("ping")
    # Keep operational tables outside the public schema exposed by Supabase APIs.
    with connection() as conn:
        for schema in ("repairflow", "rf_scenarios"):
            conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
            conn.execute(sql.SQL("REVOKE ALL ON SCHEMA {} FROM PUBLIC").format(sql.Identifier(schema)))
            for role in ("anon", "authenticated"):
                if conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone():
                    conn.execute(sql.SQL("REVOKE ALL ON SCHEMA {} FROM {}").format(
                        sql.Identifier(schema), sql.Identifier(role)))
    migrate()
    seed(migrate_schema=False)
    with named_schema("rf_scenarios"):
        migrate()
    with connection() as conn:
        conn.execute(provisioning_sql())
    print("Cloud demo schema and scenario sandbox are ready.")


if __name__ == "__main__":
    main()
