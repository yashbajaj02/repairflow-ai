"""Seed a dedicated local database. Reset is explicit and affects only project tables."""
import argparse
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from .db import connection, migrate, mongo

NAMES = ["Aarav Mehta", "Priya Shah", "Kabir Jain", "Ananya Rao", "Vikram Das",
         "Meera Iyer", "Rohan Kapoor", "Isha Nair", "Dev Malhotra", "Tara Bose",
         "Nikhil Sen", "Sana Ali", "Mohan Rao", "Kavya Joshi"]
TECHS = ["Asha Verma", "Ravi Kumar", "Neha Singh"]


def seed(reset=False, clear_mongo=True, migrate_schema=True):
    if migrate_schema:
        migrate()
    with connection() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(721901)")
        if reset:
            conn.execute("TRUNCATE slot_offers, review_items, outbox, call_responses, schedule, waiting_list, visits, slots, technicians, customers")
        if conn.execute("SELECT count(*) AS n FROM customers").fetchone()["n"]:
            return False
        day = datetime.now(ZoneInfo("Asia/Kolkata")).date() + timedelta(days=1)
        midnight = datetime.combine(day, datetime.min.time(), ZoneInfo("Asia/Kolkata"))
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO customers(id,name,address) VALUES (%s,%s,%s)",
                            [(f"c{i}", n, f"Flat {i}, Mock Residency, Pune") for i,n in enumerate(NAMES, 1)])
            cur.executemany("INSERT INTO technicians VALUES (%s,%s)",
                            [(f"t{i}", n) for i,n in enumerate(TECHS, 1)])
            cur.executemany("INSERT INTO slots VALUES (%s,%s,%s,%s)", [
                (f"s{i}-{h}", f"t{i}", midnight + timedelta(hours=h), midnight + timedelta(hours=h+1))
                for i in range(1,4) for h in range(9,15)])
            cur.executemany("INSERT INTO visits VALUES (%s,%s,'booked')",
                            [(f"v{i}", f"c{i}") for i in range(1,11)])
            cur.executemany("INSERT INTO schedule VALUES (%s,%s,%s,%s)", [
                (f"s{(i-1)%3+1}-{9+(i-1)//3}", f"t{(i-1)%3+1}",
                 midnight + timedelta(hours=9+(i-1)//3), f"v{i}") for i in range(1,11)])
            cur.executemany("INSERT INTO waiting_list(id,customer_id,priority) VALUES (%s,%s,%s)",
                            [(f"w{i}", f"c{10+i}", i) for i in range(1,5)])
    if reset and clear_mongo:
        db = mongo()
        for name in ("conversations", "extracted_details", "decision_logs"):
            db[name].delete_many({})
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="Erase RepairFlow records in the configured databases")
    print("Seeded" if seed(parser.parse_args().reset) else "Already seeded")
