# Three-minute demo script

| Time | Show | Say |
| --- | --- | --- |
| 0:00–0:30 | Overview | RepairFlow confirms tomorrow’s visits for a fictional repair company. The seed contains ten visits, three technicians and four waiting customers. |
| 0:30–1:00 | Simulator and workflow | Press 1. The calling agent records the response, the detail agent prepares the structured fields, and the decision agent validates the action. Show the JSON and reason. |
| 1:00–1:15 | Cancel and schedule | Press 2 for the same visit. The transaction frees the slot and promotes the first eligible waiting customer. Show the updated schedule. |
| 1:15–1:45 | Hindi response and reversal | Enter a Hindi response, then confirm another visit and say the customer will not be home. The latest intent requires a new time. |
| 1:45–2:15 | Urgent and unknown | Enter a burning smell and an unknown repair price. Both go to human review. Ask about the inspection fee to show retrieved evidence. |
| 2:15–2:35 | Database evidence | Show the SQL schedule query and MongoDB decision document and handoff query. Explain the outbox. |
| 2:35–2:50 | Tests | Run all eight scenarios and show expected and actual outcomes. |
| 2:50–3:00 | LangSmith | Open the successful and failed trace links after configuring credentials. Explain the injected failure and human handoff. |

The included captioned video uses captured dashboard screens. For a spoken recording, follow this script and add your actual LangSmith links once generated.
