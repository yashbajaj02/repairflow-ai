# Agent workflow

```mermaid
flowchart TD
  A[Customer text or keypad] --> B[Calling agent]
  B -->|1 or 3, free text| C[Detail agent]
  B -->|cancel, invalid, no answer, safety| D[Decision agent]
  C -->|validated details or error| D
  D -->|question| R[FAQ and price retrieval]
  R --> D
  D -->|transaction| P[(PostgreSQL)]
  P --> O[Retryable outbox]
  O --> M[(MongoDB)]
  D -->|unclear, urgent, unknown or failed| H[Human review]
  D -->|confirmed decision| S[Schedule or response]
```

The graph state carries the event ID, visit ID, text, intent, details, stages and result. The calling node routes keypad errors directly to the decision node. The detail node validates structured extraction. The decision node looks up evidence for questions and calls the scheduling transaction. The graph enters the human handoff node when the decision requests review.

The diagram shows retrieval and persistence inside the decision step. MongoDB delivery runs after the PostgreSQL commit and retries through the outbox. LangSmith can trace the graph when configured.
