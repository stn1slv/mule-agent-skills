# Object stores, watermarks and batch jobs

Measured on Mule 4.9.9 with MUnit 3.4.0 and on Mule 4.9.22 with MUnit 3.7.5, with the Object Store connector 1.3.4, unless a line says otherwise. Both gave the same results; one count changed from run to run, and its line says so. The connector coordinates are in [loops-parallel-and-duplicates.md](loops-parallel-and-duplicates.md).

## Object store operations

| Operation | Result, measured |
|---|---|
| `os:retrieve` of a key that is not there, without `os:default-value` | `OS:KEY_NOT_FOUND` |
| `os:retrieve` with `<os:default-value>` | the default value; it is not stored (`os:contains` was `false` after it) |
| `os:retrieve` with a default of `#[null]` (Mule 4.9.22 and 4.9.24) | `OS:KEY_NOT_FOUND`, as without a default |
| `os:store` of a Java `null` value | `OS:NULL_VALUE` |
| `os:store` of a Java `null` value with `failOnNullValue="false"` | nothing is stored; the old value stays |
| `os:store` of a JSON `null`, with or without `failOnNullValue="false"` | `null` is stored in place of the old value, without an error |
| `os:store` with `failIfPresent="true"` on a key that is there | `OS:KEY_ALREADY_EXISTS` |

Read a value that may be missing with `os:default-value`, not with `os:contains` first. The default must not be `null`: to see that a key is missing, give `#['']` or `#[output application/java --- {}]` and test it with `isEmpty`. `mule_lint.py` reports a null default (`store-default-null`). Use `target` on `os:retrieve` when the payload must stay.

### Expiry

`entryTtl` alone does not remove an entry on time. An expiry task removes old entries, and per the documentation it runs every minute by default (`expirationInterval`, `expirationIntervalUnit`). Measured in the MUnit runtime with `entryTtl="2" entryTtlUnit="SECONDS"`: 4 seconds after the store, the key was still there. With `expirationInterval="1" expirationIntervalUnit="SECONDS"` added, it was gone. This was the same with `persistent="true"` and `persistent="false"`. So an entry can stay after `entryTtl` until the next run of the expiry task. When an entry must be gone soon after its time to live, for example a cached token or a lock, set `expirationInterval` too. Whether an entry can go before `entryTtl` was not measured; per the documentation, entries beyond `maxEntries` are removed when the expiry task runs.

From the documentation, not measured: a store is persistent by default (`persistent="true"`), and `expirationInterval` has no effect without `entryTtl` or `maxEntries`. Whether entries survive a restart, and whether several workers or replicas see the same entries, depends on the deployment target (for example Object Store V2 on CloudHub). A test cannot show this. On CloudHub 2.0 the documentation is explicit: local disk storage is cleared when an app restarts or redeploys, so `persistent="true"` does not keep data across restarts, and Object Store V2, which is not enabled by default, is the only persistent option. Object Store V2 also has its own expiry rules per the documentation: a static time to live counted from the write, and a rolling one when `entryTtl` is left out. Check the expiry on the target.

## The cache scope

`ee:cache` keeps the result of its body in an object store, under a key from its caching strategy (`keyGenerationExpression` on `ee:object-store-caching-strategy`). Measured on Mule 4.9.22 EE:

- The key is stored as written. A key built from a client ID and secret, such as `client:s3cret`, was listed as it is by `os:retrieve-all-keys`. Keep secrets out of the key; use something that does not reveal them, such as the client ID alone or a hash.
- A second call with the same key took the stored value without running the body.
- `ee:invalidate-cache` clears only the strategy it names. Naming another strategy left the entry; naming the scope's own strategy removed it. `mule_lint.py` warns about an `ee:invalidate-cache` or `ee:invalidate-key` whose strategy no cache scope uses (`cache-invalidate-strategy`).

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
  <!-- read the records changed after vars.watermark into the payload, then process them in a foreach -->
  <os:store key="orders-watermark" objectStore="watermarkStore" failOnNullValue="false">
    <os:value>#[output application/java --- max(payload map $.updated)]</os:value>
  </os:store>
</flow>
```

Measured with records whose `updated` field is a text timestamp:

- With records, the watermark became the newest `updated` value.
- With no records, `max(...)` is `null`; with `failOnNullValue="false"` the watermark stayed as it was. Without it, the run fails with `OS:NULL_VALUE`. Both need `output application/java` in the expression: without it the value takes the format of the payload, and with an empty JSON list from an HTTP response, a JSON `null` replaced the watermark without an error (measured on Mule Kernel 4.9.22 with Object Store connector 1.3.4). The next run then got `null` and not the default value, because the key exists.
- When processing failed on the second of two records, the watermark stayed as it was, so the next run reads both records again and processes the first one twice. Make the processing of a record safe to repeat (for example an upsert, or a check for an ID the target already has), or process the records in the order of `updated` and store the watermark after each one, but only when no two records can have the same `updated`: a query with `>` never reads the second one again when it fails after the first one was stored. When timestamps can repeat, read with `>=` and make the processing safe to repeat.
- When the loop goes on after a failed record (`on-error-continue` in a `try`, see [loops-parallel-and-duplicates.md](loops-parallel-and-duplicates.md)), the run ends normally and the watermark passes that record, so no later run reads it: with a failure on the second of three records, the watermark became the value of the third (measured on Mule Kernel 4.9.22). Before `os:store`, write each failed record to a place that is processed again (a table, a dead-letter queue), or skip `os:store` when a record failed.

When the source gives its records in pages, take the start time of the run first and ask for records up to it. Otherwise a record that changes during the run moves to another page, and a record can be missed. Sort by the change time and the ID (reasoning, not measured).

Store the watermark after the processing, never before it: a watermark stored first would skip the records of a run that then fails. At `os:store` the payload must still be the records. In the measurement they were processed in a `foreach`, which gives the payload back afterwards. Processing that replaces the payload, such as a `flow-ref` or a transform, would make `max(...)` read the wrong list, and with `failOnNullValue="false"` a `null` keeps the old watermark without an error, so every run would read the same records. Keep the records or the new watermark in a variable when the processing changes the payload. `max(...)` compares text timestamps as text, so keep them in one format and time zone.

The scheduler itself, per the documentation (not measured): it uses the time zone of the machine, and UTC on CloudHub; in a cluster or with several CloudHub workers it runs only on the primary node. CloudHub 2.0 differs: with two or more replicas and clustering not enabled, "Application schedules are executed on all replicas independently" and "Object Stores are not shared between replicas" (CloudHub 2.0 clustering documentation), so each replica runs the sync with its own watermark, unless the store is Object Store v2. Runtime Fabric also runs the job on all replicas (its documentation). Make such a flow safe to run several times at once, or enable clustering; when back-pressure leaves no resources at the time of a trigger, that run is skipped. `disallowConcurrentExecution` is in [flows-and-properties.md](flows-and-properties.md). In MUnit the scheduler does not start: call the flow with `flow-ref` (see the mule-munit skill).

## Batch jobs

`batch:job` (namespace `http://www.mulesoft.org/schema/mule/batch`, schema `http://www.mulesoft.org/schema/mule/batch/current/mule-batch.xsd`) splits the payload into records and runs each record through its `batch:step` elements.

**Batch needs the Enterprise runtime.** Batch is only in the Enterprise Edition (documentation), so there is no dependency to add. MUnit runs the product that the build writes into the packaged `mule-artifact.json` (`requiredProduct`). Measured with mule-maven-plugin 4.10.3 and MUnit 3.4.0 and 3.7.5: for an application with an `ee:` element such as `ee:transform`, the build wrote `MULE_EE`, and `batch:job` ran without any setting. For an application without one, it wrote `MULE`, MUnit ran the Mule Kernel (`Product: MULE_CE` in the summary), and the application did not start: "Can't resolve http://www.mulesoft.org/schema/mule/batch/current/mule-batch.xsd, A dependency or plugin might be missing". Then set `"requiredProduct": "MULE_EE"` in `mule-artifact.json`, or `<runtimeProduct>MULE_EE</runtimeProduct>` in the `munit-maven-plugin` configuration; both ran (see the mule-project skill, pom-and-artifact.md).

**The flow does not wait for the job.** Measured: right after `batch:job`, the flow went on at once. Its payload was the job instance (`ImmutableBatchJobInstance`), not the records or a result, and its variables were unchanged. A record that failed did not reach the flow's error handler. The result is available only in `batch:on-complete`, whose payload has `totalRecords`, `loadedRecords`, `processedRecords`, `successfulRecords` and `failedRecords`. Report or store the result there.

**Variables.** A variable set before the job is visible in every step and in `on-complete`. A variable that a step sets for one record stays with that record in the next steps, and the other records keep the value from before the job. `on-complete` saw the value from before the job, not the one a record set.

**A failed record stops the job by default.** `maxFailedRecords` is 0 by default (documentation). Measured with 5 records, two steps and a failure on record 2 in the first step: records 1, 3, 4 and 5 ran the first step, none ran the second step, and `on-complete` reported `processedRecords` 0, `successfulRecords` 0 and `failedRecords` 1. So work of the first step was done for 4 records although the result counts none as successful. With 1000 records, one step and a failure on record 2, `processedRecords` was 200 and `successfulRecords` 199 in some runs, and 100 and 99 in others, on both runtimes: records already in progress finished, the others did not run. That number changes from run to run; it depends on the block size (100 by default) and the concurrency.

When the job must go on after failed records, set `maxFailedRecords="-1"` (no limit) or a limit, and choose per step what it accepts. Measured with `maxFailedRecords="-1"` and a failure on record 2 in the first step:

| Later step | Records it got |
|---|---|
| no `acceptPolicy` (`NO_FAILURES` by default) | 1, 3, 4, 5 |
| `acceptPolicy="ONLY_FAILURES"` | 2 |
| `acceptPolicy="ALL"` | 1 to 5 |
| `acceptExpression="#[payload.id &gt; 3]"`, default policy | 4, 5 |

`on-complete` then reported `processedRecords` 5, `successfulRecords` 4 and `failedRecords` 1. Use an `ONLY_FAILURES` step to report or park the failed records.

**Aggregator.** `<batch:aggregator size="2">` inside a step got arrays of 2, 2 and 1 records for 5 records. Use it to send records in groups, for example a bulk insert. For records that come from JSON, XML or another text format, set `preserveMimeTypes="true"`: without it they arrive in the aggregator as binary without their format (MuleSoft documentation, not measured).

### Testing a batch job

A test that calls the flow with `flow-ref` does not wait for the job, so assertions right after it see nothing of the processing. Measured way to wait: `on-complete` stores its result in an object store, and the test retries an `os:retrieve` of that key until it is there. Entries stay between the tests of a suite (measured), so clear the store before the call; otherwise a second test of the same job reads the result of the first one at once. `os:clear` emptied the store, also an empty one without an error:

```xml
<munit:execution>
  <os:clear objectStore="results"/>
  <flow-ref name="import-orders"/>
  <until-successful maxRetries="300" millisBetweenRetries="200">
    <os:retrieve key="orders-job-result" objectStore="results"/>
  </until-successful>
</munit:execution>
```

Where the application has no such store, test the logic of a step in a sub-flow that the step calls, and call that sub-flow directly.
