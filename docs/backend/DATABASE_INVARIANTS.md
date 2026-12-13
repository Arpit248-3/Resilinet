# Database invariants

An acknowledgement requires a durable commit of original SOS plus job. Retry identity must bind actor, operation, event and content. Never overwrite an original or infer a new incident from a report. Retain association and assessment history. Missing coordinates stay unknown. Only the server establishes receipt order.

All operational references must preserve disaster scope. Deactivation must retain audit, stock, hazard, report and delivery histories. Mutable rows require versions. No negative quantities, over-reservation or execution of stale proposals. Preserve event evidence independently of inferred urgency and confidence.

Use local persistent SQLite with foreign keys, WAL, FULL synchronization, finite lock waits and short serialized writes. Use the [SQLite online backup API](https://www.sqlite.org/backup.html) and prove recovery separately from restart.
