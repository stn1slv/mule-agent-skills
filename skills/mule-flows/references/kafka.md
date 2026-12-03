# Kafka

This page lists what was read from the Kafka connector 4.12.2 (its schema and classes) and what was measured without a broker. How acknowledgment and seek behave against a real broker was not measured: verify those in your environment before you rely on them.

## Publish

`key` is an attribute, not a child element. The child elements come in this order: `kafka:message`, then `kafka:headers`. Writing `<kafka:key>` as a child element, or putting `kafka:headers` before `kafka:message`, fails schema validation (`cvc-complex-type.2.4.a`).

```xml
<kafka:publish config-ref="kafka-producer-config" topic="${kafka.topic.orders}" key="#[vars.orderId]">
  <kafka:message><![CDATA[#[payload]]]></kafka:message>
  <kafka:headers><![CDATA[#[output application/java --- {"x-correlation-id": correlationId}]]]></kafka:headers>
</kafka:publish>
```

## Connection defaults that can lose records

Read from the connector schema:

- `producerAck` defaults to `NONE` (acks=0): `kafka:publish` returns before the broker stores the record. When a publish must not be lost, for example a copy to a retry or dead-letter topic, set `producerAck="ALL"`, and `idempotence="true"` so a resent record is not stored twice.
- A SASL connection (`consumer-sasl-plain-connection`, `producer-sasl-plain-connection`) has an optional `tls:context`. A managed cluster such as Confluent Cloud needs TLS, so configure one; verify against your cluster that the connection really uses TLS. A `tls:context` needs a child element; `<tls:trust-store insecure="false"/>` without a path is accepted by the schema. Never use `insecure="true"` toward a real host.
- `autoOffsetReset` defaults to `LATEST`: a new consumer group starts after the records already in the topic. A consumer that must read records written before it first runs, such as a retry consumer, needs `EARLIEST`.
- `recordLimit` defaults to 500 records per poll.

## Records and headers

Read from the connector classes (`KafkaRecordAttributes`):

- `attributes.key` is binary (an `InputStream`), and `attributes.headers` is a map of byte arrays. Read them with `as String {encoding: "UTF-8"}` (for example `attributes.headers.'x-retry-count' as String {encoding: "UTF-8"}`), and use the same header name when you write and read: header names are case-sensitive.
- The attributes also hold `topic`, `partition`, `offset` and `creationTimestamp` (a date-time). `consumerCommitKey` comes from `ConsumerContext`, which these attributes extend.
- A manual commit is `kafka:commit` with the key in its `commitKey` attribute (Kafka connector 4.12.2 schema); `consumerCommitKey` is the name of the listener attribute, not of the operation. The `commitKey` description in the schema says the operation is valid only in a flow that a message listener starts. Not measured: see the list below before you plan a manual commit after `kafka:consume`.
- The record value is binary too. Guard against a record with no value (a tombstone) before you read it: check `isEmpty(payload)`, which is true for both a null and an empty payload.

## Batch message listener

`kafka:batch-message-listener` starts a flow with several records at once. Its attributes are `config-ref`, `ackMode`, `pollTimeout` and `pollTimeoutTimeUnit`, `parallelConsumersAmount` and `primaryNodeOnly` (Kafka connector 4.12.2 schema). The size of a batch is `recordLimit` on the consumer connection (default 500). The connector reference (4.12) gives its output as an array of records, each with a binary `payload` and the record `attributes`, and the event's attributes as the consumer context. Not measured: check the shape on a broker before you rely on it, and build the test data of a mocked batch in the same shape.

## Measured without a broker (Mule 4.9.9)

- `kafka:publish` with no reachable broker raised `KAFKA:CONNECTIVITY` only after 60 seconds, with a null `error.description`. Mock every publish in MUnit.
- A `kafka:message-listener` with no reachable broker did not stop the application from starting, also with `--check-all-flows`.

## Verify in your environment

These were read from documentation or classes, not measured. The connector's own description and its classes disagree on some of them:

- what `ackMode` AUTO, MANUAL and IMMEDIATE commit for `kafka:message-listener` and for `kafka:consume`, and when (the operation description says `consume` works only in IMMEDIATE mode and returns no commit key);
- which error an empty `kafka:consume` poll raises (`KAFKA:NOT_FOUND` and `KAFKA:TIMEOUT` both exist);
- whether `kafka:consume` in a loop, or `kafka:seek` after it, waits for the pooled consumer (`consumerAmount` defaults to 1);
- whether a record skipped by a scheduled consumer is committed;
- whether a tombstone arrives as a null payload or an empty stream.

A design for retry and dead-letter topics depends on the first four. Test it against a broker before production.

## MUnit

- Mock the Kafka operations by `doc:name`. A mocked record must look like a real one: a binary payload (`write(...) as Binary {encoding: "UTF-8"}` with `mediaType="application/octet-stream"`) and binary key and headers. See the mule-munit skill's mocking reference.
- A mock that returns an attribute the real operation never returns (for example a commit key) makes a broken design pass its tests.
