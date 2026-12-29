"""Small local retrieval index with explicit evidence identifiers."""
import re

DOCUMENTS = [
    {"id": "faq-hours", "tags": ["working hours", "service hours", "किस समय", "समय पर काम"],
     "answer": "Service visits run from 9 AM to 3 PM."},
    {"id": "faq-cancel", "tags": ["cancel policy", "cancellation policy", "रद्द करने की नीति"],
     "answer": "You can cancel before the visit through this simulator."},
    {"id": "price-inspection", "tags": ["inspection fee", "inspection charge", "जांच शुल्क"],
     "answer": "The inspection fee is ₹299. Repair charges require a technician quote."},
    {"id": "price-filter", "tags": ["water filter replacement price", "water filter replacement cost", "फिल्टर बदलने की कीमत"],
     "answer": "The listed water filter replacement price is ₹799."},
]


def retrieve(text: str):
    normalized = re.sub(r"\s+", " ", text.lower()).strip()
    matches = [d for d in DOCUMENTS if any(tag in normalized for tag in d["tags"])]
    return matches[0] if matches else None


def is_question(text):
    return any(x in text.lower() for x in ("?", "price", "cost", "how much", "fee", "charge", "कीमत", "कितना", "शुल्क", "policy", "hours"))
