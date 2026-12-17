# Transactions and state after a restart

Measured on Mule 4.9.22 with MUnit 3.7.5, the Database connector 1.16.6 on an in-memory Derby database, the VM connector 2.0.4 and the HTTP connector 1.11.1 (probe `probes/transactions`), unless a line says "per the documentation".

## What a transaction covers

Per the documentation, Mule 4 has two transaction types: local (single resource, the default) and XA. A local transaction holds the operations of one connector and one configuration only. Only a transactional source (such as `vm:listener`, `jms:listener`, `db:listener`) or a `try` scope can begin one:

- source: `transactionalAction="ALWAYS_BEGIN"` or `NONE`;
- `try`: `ALWAYS_BEGIN`, `BEGIN_OR_JOIN`, or `INDIFFERENT` (the default: join an active transaction, never begin one);
- operation: `ALWAYS_JOIN`, `JOIN_IF_POSSIBLE` (the default) or `NOT_SUPPORTED`.

| Inside a `try transactionalAction="ALWAYS_BEGIN"` | Result, measured |
|---|---|
| An error, and the try's handler is `on-error-propagate` | rolled back |
| An error, and the try has no error handler | rolled back (the default handler propagates) |
| An error, and the try's handler is `on-error-continue` | **committed**: the work before the error stays |
| A real SQL error (duplicate key) caught by `on-error-continue` in the try | `DB:QUERY_EXECUTION` caught, the insert before it **committed** |
| A flow called with `flow-ref` whose own handler is `on-error-continue`, then a later error in the caller | rolled back: the called flow does not commit the caller's transaction |
| `parallel-foreach`, `scatter-gather` or `until-successful` with inserts, then an error | rolled back with the transaction (no rows) |
| A database insert and a `vm:publish` with the default action | `MULE:TRANSACTION`; the insert is rolled back |
| The same `vm:publish` with `transactionalAction="NOT_SUPPORTED"` | no error; both done |
| An operation with `transactionalAction="NOT_SUPPORTED"`, then an error | that operation's work stays after the rollback |
| An `http:request`, then an error | no transaction error; the call was made and is not undone |
| A `vm:publish`, then an error | not delivered (`vm:consume` then raises `VM:EMPTY_QUEUE`); delivered when the transaction commits |
| An insert inside the try's `on-error-propagate` | kept, while the work before the error is rolled back. Per the documentation, the transaction is rolled back before the processors of that `on-error-propagate` run |
| A `db:select` whose result is read after the try ends | readable |

So:

- To undo the work on an error, let the error propagate out of the component that began the transaction. An `on-error-continue` there commits, also after a database error.
- An error handler that must log or record the failure can write to the database inside that `on-error-propagate`: the write is not rolled back.
- A local transaction holds one resource. For a second one, mark its operations `NOT_SUPPORTED` (they are then neither committed nor rolled back with the transaction) or use XA.
- A call to a system without transactions, such as HTTP, is never undone. Make it after the commit, or make the other side idempotent.

Per the documentation, `on-error-propagate` in an element that did not begin the transaction does not roll it back, and when a source began the transaction, only the flow's error handler can roll it back.

## A transactional source and redelivery

| Case | Result, measured |
|---|---|
| `vm:listener transactionalAction="ALWAYS_BEGIN"` with `<redelivery-policy maxRedeliveryCount="2"/>`, a flow that always fails, and `on-error-continue type="REDELIVERY_EXHAUSTED"` | 3 attempts (the first and 2 redeliveries), then `REDELIVERY_EXHAUSTED`; no further attempt a second later |

Per the documentation, a rollback puts the message back on the VM or JMS queue, and it comes again. Without a redelivery policy a message that always fails comes again and again. The policy's counter store is not persistent by default (`entryTtl` 300 seconds), so the count starts again after a restart. JMS with ActiveMQ redelivers nothing by default (`maxRedelivery` 0). Handle `REDELIVERY_EXHAUSTED` with `on-error-continue` to end the loop, and send the message somewhere it can be seen (a dead-letter queue or a log), or it is lost.

## XA (per the documentation, not measured)

XA covers several resources of the JMS, IBM MQ, VM and Database connectors. It needs a transaction manager; the documented one is the Bitronix module (`<bti:transaction-manager/>`, an Enterprise Edition namespace), which also recovers interrupted transactions after a restart. For the Database connector, XA is a setting of the connection. Prefer one local transaction and `NOT_SUPPORTED` for the rest when the work allows it.

## State after a restart (per the documentation, not measured)

A test cannot restart the application, so this part comes from the documentation. Check it on the deployment target.

| State | After a restart |
|---|---|
| Object store, `persistent="true"` (the default), on premises or in Studio | kept on the local disk |
| Object store on CloudHub 1 without Object Store v2 | lost on a restart or redeploy, even with `persistent="true"`; Object Store v2 keeps keys up to 30 days |
| Object store on CloudHub 2.0 | Object Store v2 is available and rate limited; the documentation does not say what a replica restart keeps |
| Object store on Runtime Fabric or hybrid | no Object Store v2: keep such state in a database |
| VM queue, `TRANSIENT` (the default) | messages lost if the runtime stops |
| VM queue, `PERSISTENT` | kept on disk on one instance, shared in a Mule cluster; not available on CloudHub 2.0 and Runtime Fabric |
| Redelivery counter of a redelivery policy | not persistent by default |

Object store expiry and Object Store v2's own time-to-live rules are in [object-store-and-batch.md](object-store-and-batch.md); the default store of `idempotent-message-validator` is in [loops-parallel-and-duplicates.md](loops-parallel-and-duplicates.md).

For a scheduled sync, keep the watermark in a persistent object store (Object Store v2 on CloudHub), as in [object-store-and-batch.md](object-store-and-batch.md). Per the documentation, a scheduler runs only on the primary node of a cluster or a multi-worker CloudHub app. The Database, File, FTP and SFTP listeners have their own watermark settings; the documentation does not say where they keep it.
