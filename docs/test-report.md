# Verification report

Local verification used Python 3.12, PostgreSQL and MongoDB 7. The services ran as local user-space processes because Docker was unavailable in the verification environment. Docker Compose is provided for reproducible setup.

## Assignment scenarios

The scenario runner executed each case against a fresh PostgreSQL schema with the local extractor. All eight passed.

| Case | Expected | Actual | Result |
| --- | --- | --- | --- |
| Press 7 | Retry | Retry | Pass |
| No answer | Human follow-up | Human review | Pass |
| Confirm, then not home | Revoke confirmation and request a new time | Confirmed, then human review | Pass |
| Maybe after lunch | Request a specific time or review | Human review | Pass |
| Full slot | Offer alternatives without double booking | Human review with available times | Pass |
| Burning smell | Urgent human review | Human review | Pass |
| Unknown repair price | Acknowledge missing evidence and escalate | Human review | Pass |
| Do not call again | Save opt-out | Opt-out | Pass |

## Additional checks

The latest deployment-preparation run passed 32 pytest tests and the Vite production build. It also checks cloud configuration validation, durable access limits and schedule behavior after the seed date. Cloud database verification remains a separate deployment step.

The pytest suite checks cancellation and promotion, rescheduling, a single-slot concurrent race, duplicate event replay and conflicts, opt-out enforcement, timeout and invalid extraction handling, MongoDB delivery and retry, manual resolution, structured output validation and JSONL schema validity.

The final run of `.venv/bin/python -m pytest -q` passed 26 tests. These include checks that a negated cancellation and an invented model time cannot release or allocate a slot. The streaming endpoint is tested for actual graph stages, replay and conflicts. The dashboard was built with `corepack pnpm --dir frontend build` and exercised in Chrome through the call, schedule, review, scenario and evidence screens. The captioned demo was captured from the running app and verified as 180 seconds with ffprobe.

Both local database processes were restarted after writing demo records. The API returned 10 schedule rows and existing MongoDB handoff documents after restart. A simulated MongoDB outage retained the event in the outbox and replay delivered it on recovery.

## External verification

The LangChain adapter was tested with a fake ChatGroq response and invalid structured output. With configured credentials, `python -m scripts.verify_live` also passed both real Groq extraction samples and all eight cases using `openai/gpt-oss-120b`. The Hindi sample returned the fridge problem, City Mall landmark and 15:00. The English sample returned the washer problem, City Mall landmark and 10:00. Both responses passed Pydantic validation.

The live dashboard API also returned confirmed decisions and delivered MongoDB documents for both samples. The [successful trace](https://smith.langchain.com/public/58659167-24b5-4d4b-81da-a2bcfe9a4427/r) includes a real Groq call. The [failed trace](https://smith.langchain.com/public/ca447237-b49d-468b-8086-58de8523b15e/r) is a controlled diagnostic that injects a timeout, checks human handoff and raises an error. Both runs use synthetic data.
