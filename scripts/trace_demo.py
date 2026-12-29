"""Create genuine LangSmith traces using your configured credentials."""
import os
import time
import argparse
from unittest.mock import patch
from uuid import uuid4
from backend.config import EXTRACTION_MODE
from backend.db import isolated_schema
from backend.seed import seed
from backend.workflow import workflow
from langsmith import Client, traceable, tracing_context
from langsmith.utils import LangSmithNotFoundError


class DiagnosticFailure(RuntimeError):
    pass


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
        raise DiagnosticFailure("Intentional diagnostic failure after verified human handoff")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--share", action="store_true", help="Publish links to these synthetic diagnostic runs")
    args = parser.parse_args()
    if not os.getenv("LANGSMITH_API_KEY"):
        raise SystemExit("Set LANGSMITH_API_KEY in .env first. No trace was created.")
    client = Client()
    project = os.getenv("LANGSMITH_PROJECT", "repairflow-ai")
    for fn in (successful, failed):
        run_id = uuid4()
        try:
            with tracing_context(enabled=True, project_name=project, client=client):
                fn(langsmith_extra={"run_id": run_id})
        except DiagnosticFailure as exc:
            print(exc)
        client.flush()
        # Trace ingestion can lag behind the client flush.
        for attempt in range(8):
            try:
                run = client.read_run(run_id)
                break
            except LangSmithNotFoundError:
                if attempt == 7:
                    raise
                time.sleep(min(2 ** attempt, 8))
        if fn is successful and run.error:
            raise RuntimeError("Successful trace contains an error: " + run.error)
        if fn is failed and not run.error:
            raise RuntimeError("Failed diagnostic trace was not marked as failed")
        url = client.share_run(run_id) if args.share else client.get_run_url(run=run, project_name=project)
        print(fn.__name__, url)


if __name__ == "__main__":
    main()
