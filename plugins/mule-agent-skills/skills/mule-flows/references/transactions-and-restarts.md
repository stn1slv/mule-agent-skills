# Transactions and state after a restart

Measured on Mule 4.9.22 with MUnit 3.7.5, the Database connector 1.16.6 on an in-memory Derby database, the VM connector 2.0.4 and the HTTP connector 1.11.1 (probe `probes/transactions`), unless a line says "per the documentation".

## What a transaction covers

Per the documentation, Mule 4 has two transaction types: local (single resource, the default) and XA. A local transaction holds the operations of one connector and one configuration only. Only a transactional source (such as `vm:listener`, `jms:listener` or the Database listener) or a `try` scope can begin one, and a local transaction cannot hold a nested one. Per the documentation, XA can: `ALWAYS_BEGIN` inside an XA transaction creates a nested transaction.

- source: `transactionalAction="ALWAYS_BEGIN"` or `NONE`;
- `try`: `ALWAYS_BEGIN`, `BEGIN_OR_JOIN`, or `INDIFFERENT` (the default). An `INDIFFERENT` try neither begins nor manages a transaction: its error handlers do not commit or roll back the one around it, and the operations inside follow their own action;
- operation: `ALWAYS_JOIN`, `JOIN_IF_POSSIBLE` (the default) or `NOT_SUPPORTED`.

```xml
<try transactionalAction="ALWAYS_BEGIN" transactionType="LOCAL">
  <db:insert config-ref="db">...</db:insert>
  <db:insert config-ref="db">...</db:insert>
  <error-handler>
    <on-error-propagate/>  <!-- rolls back; on-error-continue here would commit -->
  </error-handler>
</try>
```

| Inside a `try transactionalAction="ALWAYS_BEGIN"` | Result, measured |
|---|---|
| An error, and the try's handler is `on-error-propagate` | rolled back |
| An error, and the try has no error handler | rolled back (the default handler propagates, and logs the error with its description: [logging.md](logging.md)) |
| An error, and the try's handler is `on-error-continue` | **committed**: the work before the error stays |
| A real SQL error (duplicate key) caught by `on-error-continue` in the try | `DB:QUERY_EXECUTION` caught, the insert before it **committed** |
| A nested `try transactionalAction="ALWAYS_BEGIN"` in a local transaction | `MULE:TRANSACTION`; everything rolled back |
| A nested `try transactionalAction="BEGIN_OR_JOIN"`, then an error | it joined: both inserts rolled back |
| A flow called with `flow-ref` whose own handler is `on-error-continue`, then a later error in the caller | rolled back: the called flow does not commit the caller's transaction |
| An insert in the `on-error-propagate` of the try that began the transaction | kept, while the work before the error is rolled back. Per the documentation, the transaction is rolled back before the processors of that `on-error-propagate` run |
| An insert in the `on-error-propagate` of an inner `try` (`INDIFFERENT`), the error then propagating out of the try that began the transaction | rolled back with it |
| `parallel-foreach` or `scatter-gather` with inserts, then an error | rolled back with the transaction; without the error, the inserts are committed |
| `until-successful` whose attempts each insert and then fail | `MULE:RETRY_EXHAUSTED`; rolled back when it propagates. When the error is caught and the transaction commits, the inserts of all 3 failed attempts stay: a failed attempt is not undone |
| A database insert and a `vm:publish` (default action) in one local transaction | `MULE:TRANSACTION`; the insert is rolled back |
| The same `vm:publish` with `transactionalAction="NOT_SUPPORTED"` | no error; both done |
| An operation with `transactionalAction="NOT_SUPPORTED"`, then an error | that operation's work stays after the rollback |
| An `http:request`, then an error | no transaction error; the call was made and is not undone |
| A `vm:publish` (default action), then an error | not delivered (`vm:consume` then raises `VM:EMPTY_QUEUE`); delivered when the transaction commits |
| A one-row `db:select` whose result is read after the try ends | readable (the default repeatable streaming keeps it). On H2, 9 rows were readable, and a result of 10 rows failed with `MULE:EXPRESSION` ("Internal execution exception while executing the script"): read what you need inside the try |

Also measured, with three items or routes that each wait 400 ms and insert a row: inside a transaction, `parallel-foreach` and `scatter-gather` ran one after the other (about 1.2 seconds), without one in parallel (about 0.4 seconds). An `async` scope inside a transaction ran outside it: its insert, made while the transaction was still open, stayed after the transaction rolled back, and an error in it neither rolled the transaction back nor reached the caller. Per the documentation, not measured: a batch job is not part of the transaction, and `until-successful` holds the thread while it waits between retries. The measurements were made on Derby only.

So:

- To undo the work on an error, let the error propagate out of the component that began the transaction. An `on-error-continue` there commits, also after a database error.
- Only the error handler of the component that began the transaction writes outside the rollback. A write in an inner try's or a called flow's handler is rolled back with the transaction unless its operation is `NOT_SUPPORTED`.
- In a flow or try that may run inside another transaction, use `BEGIN_OR_JOIN`, not `ALWAYS_BEGIN`.
- A local transaction holds one resource. For a second one, mark its operations `NOT_SUPPORTED` (they are then neither committed nor rolled back with the transaction) or use XA.
- A call to a system without transactions, such as HTTP, is never undone, and the transaction stays open while it waits. Make such calls before or after the transaction, or make the other side idempotent.
- `until-successful` inside a transaction keeps the work of failed attempts. Retry only work that is safe to repeat there, or put the `try` that begins the transaction inside the retry: measured, each failed attempt then rolls back on its own (3 attempts, no rows).

## A transactional source and redelivery

```xml
<flow name="orders-in">
  <vm:listener config-ref="vm" queueName="orders" transactionalAction="ALWAYS_BEGIN">
    <redelivery-policy maxRedeliveryCount="2"/>
  </vm:listener>
  ...
  <error-handler>
    <on-error-continue type="REDELIVERY_EXHAUSTED">
      <!-- record or forward the message: it is consumed after this -->
    </on-error-continue>
  </error-handler>
</flow>
```

| Case | Result, measured |
|---|---|
| `vm:listener transactionalAction="ALWAYS_BEGIN"` with `<redelivery-policy maxRedeliveryCount="2"/>`, a flow that always fails, and `on-error-continue type="REDELIVERY_EXHAUSTED"` | 3 attempts (the first and 2 redeliveries), then `REDELIVERY_EXHAUSTED`; no further attempt a second later |
| The same listener with `on-error-continue type="ANY"` | 1 attempt; the message is consumed and never redelivered |

So a catch-all `on-error-continue` in a transactional listener flow commits on every error and drops the failed message. Let the errors that should be retried propagate, and handle `REDELIVERY_EXHAUSTED` to end the loop, sending the message somewhere it can be seen (a dead-letter queue or a log), or it is lost.

A rollback puts the message back on the queue, and it comes again. Measured on the VM queue: without a redelivery policy, a message that always failed came again and again (the probe stopped it after 20 attempts); a `<redelivery-policy/>` without `maxRedeliveryCount` allowed 6 attempts (the default of 5 redeliveries), then `REDELIVERY_EXHAUSTED`. Per the documentation, the policy's counter store is not persistent by default (`entryTtl` 300 seconds). The JMS connector with ActiveMQ uses a maximum redelivery of 0 by default, so a rolled-back message is not redelivered there: it goes to the broker's dead-letter queue ([jms.md](jms.md) shows how to change that).

## XA (per the documentation, not measured)

XA covers several resources of the JMS, IBM MQ, VM and Database connectors (`transactionType="XA"` on the `try` or the source). It needs a transaction manager; the documented one is the Bitronix module (`<bti:transaction-manager/>`, an Enterprise Edition namespace), which also recovers interrupted transactions after a restart. For the Database connector, XA is a setting of the connection. Prefer one local transaction and `NOT_SUPPORTED` for the rest when the work allows it.

## State after a restart (per the documentation, not measured)

A test cannot restart the application, so this part comes from the documentation. Check it on the deployment target.

| State | After a restart |
|---|---|
| Object store, `persistent="true"` (the default), on premises or in Studio | kept on the local disk |
| Object store on CloudHub 1 without Object Store v2 | lost on a restart or redeploy, even with `persistent="true"`; Object Store v2 keeps a key for 30 days, and longer while the application keeps reading it (rolling time to live, the default from Mule 4.2.1) |
| Object store on CloudHub 2.0 | lost on a restart or redeploy, even with `persistent="true"`, unless Object Store v2 is enabled for the application (it is not by default); the base subscription of Object Store v2 allows 10 calls per second, also counting a miss and the calls of validators, cache scopes and policies, and answers 429 above that; the limit counts for the application, whose stores share it |
| Object store on Runtime Fabric | kept, and shared by the replicas, only when Persistence Gateway is configured and the deployment uses persistent object storage (up to 30 days) |
| Object store on a hybrid (customer-hosted) runtime | as on premises; Object Store v2 is reachable only through its REST API |
| VM queue, `TRANSIENT` (the default) | messages lost if the runtime stops |
| VM queue, `PERSISTENT`, on premises or in a Mule cluster | kept on disk on one instance, shared in a cluster |
| VM queue, `PERSISTENT`, on CloudHub 1 | shared between workers, kept up to 4 days, delivery not guaranteed once only |
| VM queue, `PERSISTENT`, on CloudHub 2.0 or Runtime Fabric | not available |
| Redelivery counter of a redelivery policy | not persistent by default |

Object store expiry and Object Store v2's own time-to-live rules are in [object-store-and-batch.md](object-store-and-batch.md); the default store of `idempotent-message-validator` is in [loops-parallel-and-duplicates.md](loops-parallel-and-duplicates.md).

A redeploy, an update or a stop gives running flows 5 seconds by default, then CloudHub 2.0 stops them. A restart by the platform itself, such as for maintenance, gives them up to 12 hours (documentation, not measured). For longer flows set `<configuration shutdownTimeout="60000"/>` (milliseconds) to the longest normal run, and make the work safe to repeat.

For a scheduled sync, keep the watermark in a persistent object store (Object Store v2 on CloudHub), as in [object-store-and-batch.md](object-store-and-batch.md). Per the documentation, a scheduler runs only on the primary node of a cluster or a multi-worker CloudHub app. On CloudHub 2.0 with two or more replicas and clustering not enabled, it runs on every replica, and the replicas do not share an object store unless it is Object Store v2. Runtime Fabric also runs it on every replica. The Database, File, FTP and SFTP listeners have their own watermark settings; the documentation does not say where they keep it. In the runtime's code (4.9.22) it is a persistent object store, so expect the rows above to apply to it (not measured).
