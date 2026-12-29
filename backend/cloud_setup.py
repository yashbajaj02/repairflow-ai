"""Run once locally against a dedicated cloud demo database after configuring URLs."""
from .db import connection, migrate, named_schema
from .seed import seed


def main():
    migrate()
    seed(migrate_schema=False)
    with connection() as conn:
        conn.execute("CREATE SCHEMA IF NOT EXISTS rf_scenarios")
    with named_schema("rf_scenarios"):
        migrate()
    print("Cloud demo schema and scenario sandbox are ready.")


if __name__ == "__main__":
    main()
