"""Create genuine LangSmith traces using your configured credentials."""
import os
from unittest.mock import patch
from uuid import uuid4
from backend.config import EXTRACTION_MODE
from backend.db import isolated_schema
from backend.seed import seed
from backend.workflow import workflow
from langsmith import Client, traceable, tracing_context


@traceable(name="RepairFlow successful confirmation")
def successful():
    with isolated_schema():
        seed()
        return workflow.invoke({"event_id": str(uuid4()), "visit_id": "v1",
                                "text": "Please confirm. Problem: fridge not cooling, landmark: City Mall, 10 AM"})["result"]


@traceable(name="RepairFlow failed extraction diagnostic")
def failed():
    # A controlled fault exercises the real graph's human handoff.
    with isolated_schema():
        seed()
        with patch("backend.workflow.extract", side_effect=TimeoutError("Injected extraction timeout")):
            result = workflow.invoke({"event_id": str(uuid4()), "visit_id": "v1",
                                      "text": "Please move my visit"})["result"]
        if result["next_step"] != "human_review":
            raise AssertionError("Expected human handoff")
        raise RuntimeError("Intentional diagnostic failure after verified human handoff")


def main():
    if not os.getenv("LANGSMITH_API_KEY"):
        raise SystemExit("Set LANGSMITH_API_KEY in .env first. No trace was created.")
    client = Client()
    project = os.getenv("LANGSMITH_PROJECT", "repairflow-ai")
    for fn in (successful, failed):
        run_id = uuid4()
        try:
            with tracing_context(enabled=True, project_name=project, client=client):
                fn(langsmith_extra={"run_id": run_id})
        except RuntimeError as exc:
            if fn is successful:
                raise
            print(exc)
        client.flush()
        run = client.read_run(run_id)
        print(fn.__name__, client.get_run_url(run=run, project_name=project))


if __name__ == "__main__":
    main()
