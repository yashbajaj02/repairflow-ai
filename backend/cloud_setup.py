"""Run once locally against a dedicated cloud demo database after configuring URLs."""
from ipaddress import ip_address
from urllib.parse import urlsplit, parse_qs
from .config import DATABASE_URL, MONGO_URL, MONGO_DB, CLOUD_MODE
from .db import connection, migrate, named_schema, mongo
from .seed import seed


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
    migrate()
    seed(migrate_schema=False)
    with connection() as conn:
        conn.execute("CREATE SCHEMA IF NOT EXISTS rf_scenarios")
    with named_schema("rf_scenarios"):
        migrate()
    print("Cloud demo schema and scenario sandbox are ready.")


if __name__ == "__main__":
    main()
