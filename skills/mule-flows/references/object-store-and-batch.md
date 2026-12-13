# Object stores, watermarks and batch jobs

Measured on Mule 4.9.9 with MUnit 3.4.0 and on Mule 4.9.22 with MUnit 3.7.5, with the Object Store connector 1.3.4, unless a line says otherwise. Both gave the same results. The connector coordinates are in [loops-parallel-and-duplicates.md](loops-parallel-and-duplicates.md).

## Object store operations

| Operation | Result, measured |
|---|---|
| `os:retrieve` of a key that is not there, without `os:default-value` | `OS:KEY_NOT_FOUND` |
| `os:retrieve` with `<os:default-value>` | the default value; it is not stored (`os:contains` was `false` after it) |
| `os:store` of a `null` value | `OS:NULL_VALUE` |
| `os:store` of a `null` value with `failOnNullValue="false"` | nothing is stored; the old value stays |
| `os:store` with `failIfPresent="true"` on a key that is there | `OS:KEY_ALREADY_EXISTS` |

Read a value that may be missing with `os:default-value`, not with `os:contains` first. Use `target` on `os:retrieve` when the payload must stay.

### Expiry

`entryTtl` alone does not remove an entry on time. An expiry task removes old entries, and per the documentation it runs every minute by default (`expirationInterval`, `expirationIntervalUnit`). Measured with `entryTtl="2" entryTtlUnit="SECONDS"`: 4 seconds after the store, the key was still there. With `expirationInterval="1" expirationIntervalUnit="SECONDS"` added, it was gone. This was the same with `persistent="true"` and `persistent="false"`. So an entry can live up to `entryTtl` plus `expirationInterval`. When the time matters, for example how long a duplicate must be rejected, set both.

From the documentation, not measured: a store is persistent by default (`persistent="true"`), and `expirationInterval` has no effect without `entryTtl` or `maxEntries`. Whether entries survive a restart, and whether several workers or replicas see the same entries, depends on the deployment target (for example Object Store V2 on CloudHub). A test cannot show this.

## A watermark for a scheduled sync

A sync that reads only the records changed since the last run keeps that point (the watermark) in an object store. The documentation gives this pattern; it was measured with a list of records in place of the query:

```xml
<os:object-store name="watermarkStore" persistent="true"/>

<flow name="sync-orders">
  <scheduler disallowConcurrentExecution="true">
    <scheduling-strategy><fixed-frequency frequency="5" timeUnit="MINUTES"/></scheduling-strategy>
  </scheduler>
  <os:retrieve key="orders-watermark" objectStore="watermarkStore" target="watermark">
    <os:default-value>#['2026-01-01T00:00:00Z']</os:default-value>
  </os:retrieve>
  <!-- read the records changed after vars.watermark, then process them -->
  <os:store key="orders-watermark" objectStore="watermarkStore" failOnNullValue="false">
    <os:value>#[max(payload map $.updated)]</os:value>
  </os:store>
</flow>
```

Measured with records whose `updated` field is a text timestamp:

- With records, the watermark became the newest `updated` value.
- With no records, `max(...)` is `null`; with `failOnNullValue="false"` the watermark stayed as it was. Without it, the run fails with `OS:NULL_VALUE`.
- When processing failed on the second of two records, the watermark stayed as it was. The next run read both records again, so the first record was processed twice. Make the processing of a record safe to repeat (for example an upsert, or a check for an ID the target already has), or process the records in the order of `updated` and store the watermark after each one.

Store the watermark after the processing, never before it: a watermark stored first would skip the records of a run that then fails.

The scheduler itself, per the documentation (not measured): it uses the time zone of the machine, and UTC on CloudHub; in a cluster or with several CloudHub workers it runs only on the primary node; when back-pressure leaves no resources at the time of a trigger, that run is skipped. `disallowConcurrentExecution` is in [flows-and-properties.md](flows-and-properties.md). In MUnit the scheduler does not start: call the flow with `flow-ref` (see the mule-munit skill).

## Batch jobs

`batch:job` (namespace `http://www.mulesoft.org/schema/mule/batch`, schema `http://www.mulesoft.org/schema/mule/batch/current/mule-batch.xsd`) splits the payload into records and runs each record through its `batch:step` elements.

**Batch needs the Enterprise runtime in tests.** Without a runtime product, MUnit 3.4.0 and 3.7.5 ran the Mule Kernel (`Product: MULE_CE` in the summary), and an application with `batch:job` did not start: "Can't resolve http://www.mulesoft.org/schema/mule/batch/current/mule-batch.xsd, A dependency or plugin might be missing". Adding a dependency does not help. With `"requiredProduct": "MULE_EE"` in `mule-artifact.json`, or `<runtimeProduct>MULE_EE</runtimeProduct>` in the `munit-maven-plugin` configuration, it ran (see the mule-project skill, pom-and-artifact.md).

**The flow does not wait for the job.** Measured: right after `batch:job`, the flow went on at once. Its payload was the job instance (`ImmutableBatchJobInstance`), not the records or a result, and its variables were unchanged. A record that failed did not reach the flow's error handler. The result is available only in `batch:on-complete`, whose payload has `totalRecords`, `loadedRecords`, `processedRecords`, `successfulRecords` and `failedRecords`. Report or store the result there.

**Variables.** A variable set before the job is visible in every step and in `on-complete`. A variable that a step sets for one record stays with that record in the next steps, and the other records keep the value from before the job. `on-complete` saw the value from before the job, not the one a record set.

**A failed record stops the job by default.** `maxFailedRecords` is 0 by default (documentation). Measured with 5 records, two steps and a failure on record 2 in the first step: records 1, 3, 4 and 5 ran the first step, none ran the second step, and `on-complete` reported `processedRecords` 0, `successfulRecords` 0 and `failedRecords` 1. So work of the first step was done for 4 records although the result counts none as successful. With 1000 records, one step and a failure on record 2, `processedRecords` was 200 and `successfulRecords` 199: records already in progress finished, the others did not run. That number depends on the block size (100 by default) and the concurrency.

When the job must go on after failed records, set `maxFailedRecords="-1"` (no limit) or a limit, and choose per step what it accepts. Measured with `maxFailedRecords="-1"` and a failure on record 2 in the first step:

| Later step | Records it got |
|---|---|
| no `acceptPolicy` (`NO_FAILURES` by default) | 1, 3, 4, 5 |
| `acceptPolicy="ONLY_FAILURES"` | 2 |
| `acceptPolicy="ALL"` | 1 to 5 |
| `acceptExpression="#[payload.id &gt; 3]"`, default policy | 4, 5 |

`on-complete` then reported `processedRecords` 5, `successfulRecords` 4 and `failedRecords` 1. Use an `ONLY_FAILURES` step to report or park the failed records.

**Aggregator.** `<batch:aggregator size="2">` inside a step got arrays of 2, 2 and 1 records for 5 records. Use it to send records in groups, for example a bulk insert.

### Testing a batch job

A test that calls the flow with `flow-ref` ends before the job runs, so assertions right after it see nothing of the processing. Measured way to wait: `on-complete` stores its result in an object store, and the test retries an `os:retrieve` of that key until it is there:

```xml
<munit:execution>
  <flow-ref name="import-orders"/>
  <until-successful maxRetries="300" millisBetweenRetries="200">
    <os:retrieve key="orders-job-result" objectStore="results"/>
  </until-successful>
</munit:execution>
```

Where the application has no such store, test the logic of a step in a sub-flow that the step calls, and call that sub-flow directly.
