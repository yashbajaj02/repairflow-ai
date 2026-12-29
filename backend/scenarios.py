from uuid import uuid4
from .db import isolated_schema, scenario_schema
from .seed import seed
from .workflow import workflow
from .agents import offline_extraction

CASES = [
    ("Presses 7", ["7"], "retry"),
    ("No answer", ["no answer"], "human_review"),
    ("Confirm, then not home", ["1", "Actually, I will not be home"], "human_review"),
    ("Maybe after lunch", ["Come sometime after lunch, maybe"], "human_review"),
    ("Slot already full", ["Please reschedule to 9 AM"], "human_review"),
    ("Burning smell", ["There is a burning smell from the appliance"], "human_review"),
    ("Unknown repair price", ["How much will the repair cost?"], "human_review"),
    ("Do not call again", ["Do not call me again"], "opt_out"),
]


def run_case(case):
    title, inputs, expected = case
    with isolated_schema(), offline_extraction():
        seed()
        results = [workflow.invoke({"event_id": str(uuid4()), "visit_id": "v1", "text": text})["result"]
                   for text in inputs]
    actual = results[-1]["next_step"]
    return {"case": title, "expected": expected, "actual": actual, "passed": actual == expected,
            "reason": results[-1]["reason"], "results": results}


def run_all():
    return [run_case(case) for case in CASES]


def run_cloud_all():
    results = []
    with scenario_schema(), offline_extraction():
        for title, inputs, expected in CASES:
            seed(reset=True, clear_mongo=False, migrate_schema=False)
            runs = [workflow.invoke({"event_id": str(uuid4()), "visit_id": "v1", "text": text})["result"]
                    for text in inputs]
            actual = runs[-1]["next_step"]
            results.append({"case": title, "expected": expected, "actual": actual, "passed": actual == expected,
                            "reason": runs[-1]["reason"], "results": runs})
    return results
