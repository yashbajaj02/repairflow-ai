# Interview guide

## Explain the flow

1. The calling node accepts 1, 2, 3, invalid keys or no answer. Free text can override an earlier confirmation.
2. The detail node uses the local extractor or a Groq model through LangChain. Pydantic checks the JSON fields and time format. Safety and ambiguity rules remain in Python.
3. The decision node retrieves a matching FAQ entry for questions. Unknown answers and failed extraction go to review.
4. PostgreSQL locks the scheduling transaction, checks availability and records the event. A unique constraint prevents duplicate technician slots. Only a successful cancellation or reschedule promotes a waiting customer.
5. The outbox copies the committed event to MongoDB. Repeated delivery replaces documents with the same event ID.

## Questions to practice

**Why two databases?** PostgreSQL enforces relationships and transactions for scheduling. MongoDB stores variable-length conversation and decision documents.

**What happens on a retry?** The same event ID and payload returns the prior result. A different payload with the same ID is rejected.

**What happens when the model fails?** The workflow records a reason and creates a review item. It keeps the existing slot.

**How do you prevent double booking?** A transaction-level advisory lock serializes scheduling decisions. Unique constraints also protect the technician and start time. The concurrency test leaves only one available slot.

**What is RAG here?** A small local index matches known FAQ and price phrases. The answer includes its document ID. An unmatched question is escalated.

**What would you improve for production?** Add authenticated webhooks, role-based review access, a durable queue, per-slot locking, richer retrieval, monitoring, retention policies and real consent checks.
