# Kafka

This page lists what was read from the Kafka connector 4.12.2 (its schema, which gives the defaults below, and its classes) and what was measured. "Measured" means Mule 4.9.9 with connector 4.12.2 against a single Kafka 4.1.1 broker, one partition per topic, unless it says "without a broker". Seek, several partitions and several consumers were not measured: see the last list.

## Publish

`key` is an attribute, not a child element. The child elements come in this order: `kafka:message`, then `kafka:headers`. Writing `<kafka:key>` as a child element, or putting `kafka:headers` before `kafka:message`, fails schema validation (`cvc-complex-type.2.4.a`).

```xml
<kafka:publish config-ref="kafka-producer-config" topic="${kafka.topic.orders}" key="#[vars.orderId]">
  <kafka:message><![CDATA[#[payload]]]></kafka:message>
  <kafka:headers><![CDATA[#[output application/java --- {"x-correlation-id": correlationId}]]]></kafka:headers>
</kafka:publish>
```

## Connection configuration

Give the bootstrap servers and the topics of a consumer as child elements. Measured on Mule 4.9.9 with connector 4.12.2, without a broker: this form passed `mule_validate.py`, and the application started in MUnit, also with `--check-all-flows`.

```xml
<kafka:consumer-config name="kafka-consumer-config">
  <kafka:consumer-sasl-plain-connection groupId="${kafka.groupId}" username="${kafka.username}" password="${kafka.password}">
    <tls:context>
      <tls:trust-store insecure="false"/>
    </tls:context>
    <kafka:bootstrap-servers>
      <kafka:bootstrap-server value="${kafka.bootstrapServers}"/>
    </kafka:bootstrap-servers>
    <kafka:topic-patterns>
      <kafka:topic-pattern value="${kafka.topic.in}"/>
    </kafka:topic-patterns>
  </kafka:consumer-sasl-plain-connection>
</kafka:consumer-config>

<kafka:producer-config name="kafka-producer-config">
  <kafka:producer-sasl-plain-connection username="${kafka.username}" password="${kafka.password}" producerAck="ALL" idempotence="true">
    <tls:context>
      <tls:trust-store insecure="false"/>
    </tls:context>
    <kafka:bootstrap-servers>
      <kafka:bootstrap-server value="${kafka.bootstrapServers}"/>
    </kafka:bootstrap-servers>
  </kafka:producer-sasl-plain-connection>
</kafka:producer-config>
```

- The schema also accepts a `bootstrapServers` attribute, but Mule reads its value as the name of another element. Measured: `bootstrapServers="localhost:1"` passed `mule_validate.py` and the default (lazy) MUnit run, and the application did not start with `--check-all-flows` ("Element 'localhost:1' is not defined in the Mule Registry"). A `topicPatterns` attribute fails in the same way ("Element 'probe.in' is not defined in the Mule Registry"). An expression such as `bootstrapServers="#[['localhost:1']]"` or `topicPatterns="#[['probe.in']]"` fails even in the default MUnit run ("An expression value was given for parameter ... but it doesn't support expressions"). Use the child elements for both. `mule_lint.py` reports both attributes (`kafka-attribute`).
- `topic` and `topics` attributes on the connection or on a listener fail schema validation (`cvc-complex-type.3.2.2`).

## Connection defaults that can lose records

- `producerAck` defaults to `NONE` (acks=0): `kafka:publish` returns before the broker stores the record, and a record the broker rejects is lost without an error. Measured: a publish of 600 bytes to a topic that accepts at most 200 bytes returned normally with `NONE`, and the topic stayed empty; with `producerAck="ALL"` the same publish raised `KAFKA:INPUT_TOO_LARGE`. When a publish must not be lost, for example a copy to a retry or dead-letter topic, set `producerAck="ALL"`, and `idempotence="true"` so a resent record is not stored twice.
- Read from the schema: a SASL connection (`consumer-sasl-plain-connection`, `producer-sasl-plain-connection`) has an optional `tls:context`. A managed cluster such as Confluent Cloud needs TLS, so configure one; verify against your cluster that the connection really uses TLS. A `tls:context` needs a child element; `<tls:trust-store insecure="false"/>` without a path is accepted by the schema. Never use `insecure="true"` toward a real host.
- Read from the schema: `autoOffsetReset` defaults to `LATEST`: a new consumer group starts after the records already in the topic. A consumer that must read records written before it first runs, such as a retry consumer, needs `EARLIEST`.
- `ackMode` on the consumer configuration defaults to `AUTO`; a listener can override it with its own `ackMode`. `kafka:consume` ignores it: measured with `ackMode="MANUAL"` on the configuration, `kafka:consume` still committed.

## Acknowledgment of `kafka:message-listener`

Measured with two records per topic, for each mode, a flow that ends normally, one whose error an `on-error-continue` handles, and one whose error propagates:

| `ackMode` | Flow ends normally | Error handled by `on-error-continue` | Error propagates |
|---|---|---|---|
| `AUTO` | committed | committed | not committed; the same record came again about every 0.5 seconds (154 times in 77 seconds), and the next record never came |
| `MANUAL`, with `kafka:commit` | committed | committed (the commit was in the handler) | not measured |
| `MANUAL`, without `kafka:commit` | not committed; the same record came again at once, without a pause (276,420 times in 20 seconds, with `maximumPollingInterval` at 20 seconds), until that interval ran out; then nothing more came for the rest of the run (50 seconds), and nothing was committed | as normally | as `AUTO` |
| `IMMEDIATE` | committed | committed | committed: the record did not come again, so it is lost |
| `DUPS_OK` | committed | committed | committed, as `IMMEDIATE` |

- A propagated error under `AUTO` blocks the partition: the listener retried the same record for the whole 77 seconds of the measurement. To move on, handle the error (`on-error-continue`), for example by publishing the record to a dead-letter topic first.
- In `MANUAL` mode, every path of the flow must run `kafka:commit` with `commitKey="#[attributes.consumerCommitKey]"`, the error handlers included. A path without it does not wait: it repeats the record at full speed, and then stops delivering the buffered records, still uncommitted.
- `IMMEDIATE` and `DUPS_OK` commit even when the flow fails. Use them only when losing a record on an error is acceptable.
- `IMMEDIATE` also gives up the order: 5 records of one partition started within 10 milliseconds and ran at the same time. With `AUTO` they ran one after the other, in offset order.
- `DUPS_OK` acted as `IMMEDIATE` with two records per topic. Its name says that it can deliver a record twice; when that happens was not measured.

## Failed publish in an error handler

When the `kafka:publish` to a retry or dead-letter topic fails inside `on-error-continue`, its error leaves the handler and the flow fails. Measured with `AUTO` and `producerAck="ALL"`: `KAFKA:INPUT_TOO_LARGE` left the handler, the source record was not committed and came again about every 0.5 seconds (155 times in 77 seconds), and the dead-letter topic stayed empty. With the default `producerAck="NONE"` the publish raised nothing, the source record was committed, and the dead-letter topic stayed empty: the record was lost. Use `producerAck="ALL"`, and decide what happens when the dead-letter publish itself fails: retrying the source record blocks the partition, as above.

## Processing time and `maximumPollingInterval`

`maximumPollingInterval` (default 60 seconds) limits the time between two polls, so the flows for all records of one poll (up to `recordLimit`) must finish within it, not only one record. Measured with the default `AUTO` and an interval of 5 seconds:

- One record that took 12 seconds: the consumer was removed from the group ("consumer poll timeout has expired"), the commit failed (`CommitFailedException`; Mule then logged `MULE:SOURCE_RESPONSE_SEND`, "No connection has been bound"), and the same record came again about 5 seconds later, 5 times in 80 seconds, never committed.
- Four records of 2 seconds each from one poll: the consumer was removed after 5 seconds. The first two records stayed committed, the third was processed twice, and the third and fourth were committed after the consumer joined again.
- Two records of 2 seconds each: both committed once.

Keep the time for one poll's records well under the interval: lower `recordLimit`, or raise the interval. An `http:request` whose `responseTimeout` is longer than the interval can alone exceed it; `mule_lint.py` reports such a request in a listener's flow, or in a flow it calls, as `kafka-poll-timeout`. A record processed twice is a normal outcome here, so make the processing idempotent (see [loops-parallel-and-duplicates.md](loops-parallel-and-duplicates.md) for `idempotent-message-validator` with Kafka). Count the waits of an `until-successful` too: without `millisBetweenRetries` it waits 60 seconds between tries (MuleSoft documentation), so `maxRetries="10"` can hold one record for ten minutes. The lint does not add these waits up.

## Fetch sizes

`fetchMaximumSize` and `maximumPartitionFetchSize` default to 1 MB on the consumer connection. They limit how much data one poll fetches, so they can make batches smaller than `recordLimit`. Measured with 20 records of 1,000 bytes, each written as its own producer batch: with both sizes at 2 KB the batch listener got 20 batches of one record; with the defaults it got one batch of 20. A record of 5,000 bytes still arrived with the 2 KB limits: Kafka returns the first record batch even when it is larger than the limit.

## Records and headers

Read from the connector classes (`KafkaRecordAttributes`) and measured:

- `attributes.key` is binary (an `InputStream`), and `attributes.headers` is a map of byte arrays. Read them with `as String {encoding: "UTF-8"}` (for example `attributes.headers.'x-retry-count' as String {encoding: "UTF-8"}`), and use the same header name when you write and read: header names are case-sensitive.
- The attributes also hold `topic`, `partition`, `offset`, `creationTimestamp` (a date-time), `logAppendTimestamp`, `leaderEpoch`, `serializedKeySize`, `serializedValueSize` and `consumerCommitKey`.
- A manual commit is `kafka:commit` with the key in its `commitKey` attribute; `consumerCommitKey` is the name of the listener attribute, not of the operation.
- The record value is binary. A record with no value (a tombstone) arrives with a null payload, and a record with an empty value as an empty binary: `isEmpty(payload)` is true for both, so check it before you read the payload.

## Batch message listener

`kafka:batch-message-listener` starts a flow with several records at once. Its attributes are `config-ref`, `ackMode`, `pollTimeout` and `pollTimeoutTimeUnit`, `parallelConsumersAmount` and `primaryNodeOnly`. The size of a batch is at most `recordLimit` on the consumer connection (default 500), and the fetch sizes above can make it smaller. Measured shape:

- `payload` is an array; each item has `payload` (binary), `attributes` (the record attributes listed above) and an internal `serByteArray`;
- the event's `attributes` hold only `consumerCommitKey`;
- with `AUTO` and a propagated error, nothing was committed and the whole batch came again about every 0.5 seconds.

So one record that cannot be read blocks the whole batch. Read each record inside `dw::Runtime::try`, and send a record that fails to the dead-letter topic with its raw value, then process the others. `read(...) default null` does not help: `default` does not catch a read error. Measured without a broker: a record value that is not JSON stopped the reading script (`ReadExecutionException`), a record without a key failed on `as String` ("Cannot coerce Null to String"), and in MUnit the `MULE:EXPRESSION` error left the batch flow. A tombstone (null payload, see above) needs the same check.

Read each record through its `payload` and `attributes`, not through `serByteArray`: the type of that field (`SerByteArray`) is in an `internal` package of the connector, and the connector reference lists the field without a description, so it can change between connector versions. Build the test data of a mocked batch in the same shape: an array of objects with a binary `payload` and record `attributes`.

## `kafka:consume`

- Its `ackMode` defaults to `IMMEDIATE`; it ignores `ackMode` on the consumer configuration. Measured: it returned the record with the same attributes as the listener and committed the offset at once.
- In the default `IMMEDIATE` mode, the returned `consumerCommitKey` cannot be used: `kafka:commit` with it raised `KAFKA:SESSION_NOT_FOUND` ("Session matching ID ... on AckMode 'MANUAL' not found"), because the record was already committed.
- A poll that finds no record raises `KAFKA:NOT_FOUND` ("No message was found when executing the poll on KafkaConsumer") after `pollTimeout`: 3.0 seconds with `pollTimeout="3" pollTimeoutTimeUnit="SECONDS"`. So `KAFKA:NOT_FOUND` means that nothing arrived within `pollTimeout`, not that the topic is empty: a short timeout can end a reading loop early. Whether the first poll of a new consumer group, which must join the group first, needs a longer timeout was not measured.

## Measured without a broker (Mule 4.9.9)

- `kafka:publish` with no reachable broker raised `KAFKA:CONNECTIVITY` only after 60 seconds, with a null `error.description`. Mock every publish in MUnit.
- A `kafka:message-listener` with no reachable broker did not stop the application from starting, also with `--check-all-flows`.
- A test that starts a Kafka listener with `munit:enable-flow-source` failed after 60 seconds with "Timeout expired while fetching topic metadata", for the single and the batch listener, with SASL and plain connections. Instead, call the listener flow itself with `flow-ref` and an event in the shape of the listener's output: the source does not start, the processors run, and the flow counts for coverage (measured with a batch listener flow and no broker).

## Verify in your environment

Not measured:

- whether `kafka:consume` in a loop, or `kafka:seek` after it, waits for the pooled consumer (`consumerAmount` defaults to 1);
- whether a record skipped by a scheduled consumer is committed;
- the behaviour with several partitions or several consumers in one group (rebalancing, order across partitions);
- `kafka:consume` with `ackMode` `AUTO` or `MANUAL` (only the default `IMMEDIATE` was measured);
- when `DUPS_OK` commits, or delivers a record twice, under load.

## MUnit

- Mock the Kafka operations by `doc:name`. A mocked record must look like a real one: a binary payload (`write(...) as Binary {encoding: "UTF-8"}` with `mediaType="application/octet-stream"`) and binary key and headers. See the mule-munit skill's mocking reference.
- A mock that returns an attribute the real operation never returns makes a broken design pass its tests. A mocked error path does not show the redelivery loops above: a test with a mocked listener event runs the flow once.
