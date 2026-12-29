# Booking platform integration design

```mermaid
flowchart LR
  B[Booking platform] -->|signed visit webhook| G[RepairFlow API]
  G --> W[LangGraph workflow]
  W -->|validated decision| P[(PostgreSQL)]
  P --> Q[Outbox worker]
  Q --> M[(MongoDB)]
  P -->|schedule and review events| Q
  Q -->|signed status webhook| B
  W --> H[Human review queue]
  H -->|authorized resolution| G
```

The platform sends a visit ID, event ID, customer consent and requested time to a signed webhook. The receiver verifies the signature and timestamp, checks the event ID, then queues processing. A status API returns the decision, reason and current schedule. A reviewer uses a protected resolution endpoint. The diagram describes a proposed production integration. The local app provides text simulation and a retryable MongoDB outbox.

PostgreSQL owns customers, visits, technicians, slots, schedule, waiting list, call responses and the outbox. A unique technician and start time prevents double booking. Allocation, release and waiting-list promotion share one transaction. MongoDB stores conversations, extracted details and decision logs keyed by event ID and linked by visit ID.

Retry transient failures with bounded backoff and a dead-letter queue. Replayed events return the recorded result. Conflicting payloads receive 409. A failed model call or missing evidence creates a human review item. A MongoDB outage leaves the outbox pending until delivery succeeds. Protect the APIs with service authentication and role-based access, encrypt transport and storage, and apply retention limits to transcripts. Honor opt-out before any future contact. Use an audit log for manual decisions.
