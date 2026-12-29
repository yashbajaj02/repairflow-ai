"""Verify configured Groq extraction and all assignment cases on isolated schemas."""
import json
from uuid import uuid4
from langsmith import tracing_context
from backend.config import EXTRACTION_MODE
from backend.agents import extract
from backend.db import isolated_schema
from backend.seed import seed
from backend.scenarios import CASES
from backend.workflow import workflow


def main():
    if EXTRACTION_MODE != "groq":
        raise SystemExit("Set EXTRACTION_MODE=groq in .env before live verification.")
    samples = [
        ("हाँ, कल आ जाइए। समस्या: फ्रिज ठंडा नहीं कर रहा, पास: सिटी मॉल, दोपहर 3 बजे", "hi", "15:00"),
        ("Please confirm. Problem: washer leaks, landmark: City Mall, 10 AM", "en", "10:00"),
    ]
    results = []
    with tracing_context(enabled=False):
        for text, language, time in samples:
            details = extract(text)
            passed = (details.language == language and details.preferred_time == time
                      and bool(details.appliance_problem) and bool(details.landmark))
            results.append({"sample": language, "details": details.model_dump(), "passed": passed})
        for title, inputs, expected in CASES:
            with isolated_schema():
                seed()
                runs = [workflow.invoke({"event_id": str(uuid4()), "visit_id": "v1", "text": text})["result"]
                        for text in inputs]
            actual = runs[-1]["next_step"]
            passed = actual == expected
            if title == "Slot already full":
                passed = passed and bool(runs[-1]["alternatives"])
            results.append({"case": title, "expected": expected, "actual": actual,
                            "reason": runs[-1]["reason"], "passed": passed})
    print(json.dumps(results, ensure_ascii=False, indent=2))
    if not all(row["passed"] for row in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
