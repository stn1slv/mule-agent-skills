# Kafka

This page lists what was read from the Kafka connector 4.12.2 (its schema, which gives the defaults below, and its classes) and what was measured. "Measured" means Mule 4.9.9 with connector 4.12.2 against a single Kafka 4.1.1 broker, one partition per topic, unless it says "without a broker". The parts marked "Mule 4.9.22" were measured on that version with the same connector and broker, and the probes `kafka-seek-consume`, `kafka-listener-modes` and `kafka-binary-values` repeat many of them.

## Publish

`key` is an attribute, not a child element. The child elements come in this order: `kafka:message`, then `kafka:headers`. Writing `<kafka:key>` as a child element, or putting `kafka:headers` before `kafka:message`, fails schema validation (`cvc-complex-type.2.4.a`).

```xml
<kafka:publish config-ref="kafka-producer-config" topic="${kafka.topic.orders}" key="#[vars.orderId]">
  <kafka:message><![CDATA[#[payload]]]></kafka:message>
  <kafka:headers><![CDATA[#[output application/java --- {"x-correlation-id": correlationId}]]]></kafka:headers>
</kafka:publish>
```

### When a publish is repeated

A retry in `until-successful`, or a second `kafka:publish`, sends the same variables again. Some values can be read only once: the second record is written with an empty value, and no error comes. Measured on Mule 4.9.22 with two publishes in a row, and for header maps also with an `until-successful` whose first attempt failed (there a message and a key made with `as Binary` were complete too):

| Value in the variable | Second record |
|---|---|
| a header map with values made with `as Binary`, such as `{"x-error": vars.code as Binary}` | the header is there, but empty |
| a header map with text values, such as `{"x-error": vars.code as String}` | complete, in UTF-8 |
| `attributes.headers` of a listener, also with text values added by `++` | complete |
| `attributes.key` of a listener | the key is empty |
| `attributes.key as Binary` | complete |

So write header values as text, and keep the key with `value="#[if (attributes.key == null) null else attributes.key as Binary]"`. Or build the map and read the key in the `kafka:publish` itself: `{"x-error": vars.code as Binary}` in `kafka:headers` and `key="#[attributes.key]"` were complete twice. `mule_lint.py` reports the two cases inside an `until-successful` (`kafka-value-once`).

## Connection configuration

Give the bootstrap servers and the topics of a consumer as child elements. Measured on Mule 4.9.9 with connector 4.12.2, without a broker: this form passed `mule_validate.py`, and the application started in MUnit, also with `--check-all-flows`.

```xml
<kafka:consumer-config name="kafka-consumer-config">
  <kafka:consumer-sasl-plain-connection groupId="${kafka.groupId}" isolationLevel="READ_COMMITTED" username="${kafka.username}" password="${kafka.password}">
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

- For a broker without authentication, use `kafka:consumer-plaintext-connection` and `kafka:producer-plaintext-connection` with the same child elements. There is no `kafka:consumer-connection`, `kafka:consumer-plain-connection` or `kafka:producer-plain-connection` (measured on Mule 4.9.22: `cvc-complex-type.2.4.a`).
- The schema also accepts a `bootstrapServers` attribute, but Mule reads its value as the name of another element. Measured: `bootstrapServers="localhost:1"` passed `mule_validate.py` and the default (lazy) MUnit run, and the application did not start with `--check-all-flows` ("Element 'localhost:1' is not defined in the Mule Registry"). A `topicPatterns` attribute fails in the same way ("Element 'probe.in' is not defined in the Mule Registry"). An expression such as `bootstrapServers="#[['localhost:1']]"` or `topicPatterns="#[['probe.in']]"` fails even in the default MUnit run ("An expression value was given for parameter ... but it doesn't support expressions"). Use the child elements for both. `mule_lint.py` reports both attributes (`kafka-attribute`).
- Do not set `key.deserializer`, `key.serializer` or `value.serializer` in `kafka:additional-properties` to a class of the Kafka client, such as `ByteArrayDeserializer`. The connector sets its own classes and passes streams. Measured on Mule 4.9.22: with `key.deserializer` a listener received no record, and `kafka:consume` failed with `MULE:UNKNOWN` ("class [B cannot be cast to class java.io.InputStream"); with either serializer `kafka:publish` failed with `MULE:UNKNOWN` ("Can't convert key of class ...", or "value"). A mocked test does not show it. `mule_lint.py` reports it (`kafka-serializer`). To get a text, convert the binary payload: `payload as String {encoding: "UTF-8"}`.
- Each `kafka:topic-pattern` is a regular expression. Measured on Mule 4.9.22: the pattern `x.a` also received the records of the topic `x-a`. Write `orders\.v1` to name one topic exactly, in a YAML property file in single quotes.
- `topic` and `topics` attributes on the connection or on a listener fail schema validation (`cvc-complex-type.3.2.2`).

## Connection defaults that can lose records

- `producerAck` is `NONE`, `LEADER_ONLY` or `ALL`, and defaults to `NONE` (acks=0): `kafka:publish` returns before the broker stores the record, and a record the broker rejects is lost without an error. Measured: a publish of 600 bytes to a topic that accepts at most 200 bytes returned normally with `NONE`, and the topic stayed empty; with `producerAck="ALL"` the same publish raised `KAFKA:INPUT_TOO_LARGE`. When a publish must not be lost, for example a copy to a retry or dead-letter topic, set `producerAck="ALL"`, and `idempotence="true"` so a resent record is not stored twice.
- Read from the schema: a SASL connection (`consumer-sasl-plain-connection`, `producer-sasl-plain-connection`) has an optional `tls:context`. A managed cluster such as Confluent Cloud needs TLS, so configure one. Measured on Mule 4.9.22: without a `tls:context` the connector sent plain Kafka requests, so the user name and the password travel unencrypted (`SASL_PLAINTEXT` in its classes); with one it started with a TLS handshake. A `tls:context` needs a child element; `<tls:trust-store insecure="false"/>` without a path is accepted by the schema. Never use `insecure="true"` toward a real host.
- With a `tls:context` the connector does not check that the certificate belongs to the broker: the endpoint identification algorithm is empty by default. Set it to `https` on the consumer and the producer connection (connector reference 4.12, not measured).
- `kafka:publish` without `key` sends an empty key in connector 4.x, not a missing key. Connector 5.0.0 sends a null key by default, and 4.16.0 does so with the system property `mule.kafka.publish.key.useNull=true` (release notes, not measured). Records with one key go to one partition, so give each record a real key, such as the order ID.
- Read from the schema: `autoOffsetReset` defaults to `LATEST`: a new consumer group starts after the records already in the topic. A consumer that must read records written before it first runs, such as a retry consumer, needs `EARLIEST`.
- `isolationLevel` defaults to `READ_UNCOMMITTED`. Measured on Mule 4.9.22 with a transactional producer: a listener with the default also received the record of an aborted transaction, and with `READ_COMMITTED` only the committed one. Set `READ_COMMITTED` (rule MSG-03 of the conventions).
- `ackMode` on the consumer configuration defaults to `AUTO`; a listener can override it with its own `ackMode`. `kafka:consume` ignores it: measured with `ackMode="MANUAL"` on the configuration, `kafka:consume` still committed.

## Acknowledgment of `kafka:message-listener`

Measured with two records per topic, for each mode, a flow that ends normally, one whose error an `on-error-continue` handles, and one whose error propagates:

| `ackMode` | Flow ends normally | Error handled by `on-error-continue` | Error propagates |
|---|---|---|---|
| `AUTO` | committed | committed | not committed; the same record came again about every 0.5 seconds (154 times in 77 seconds), and the next record never came |
| `MANUAL`, with `kafka:commit` | committed | committed (the commit was in the handler) | committed, when the commit is in the `on-error-propagate` (Mule 4.9.22): the record did not come again |
| `MANUAL`, without `kafka:commit` | not committed; the same record came again at once, without a pause (276,420 times in 20 seconds, with `maximumPollingInterval` at 20 seconds), until that interval ran out; then nothing more came for the rest of the run (50 seconds), and nothing was committed. Sometimes the record comes again for another interval (see below) | as normally | as `AUTO` |
| `IMMEDIATE` | committed | committed | committed: the record did not come again, so it is lost |
| `DUPS_OK` | committed | committed | committed, as `IMMEDIATE` |

- A propagated error under `AUTO` blocks the partition: the listener retried the same record for the whole 77 seconds of the measurement. To move on, handle the error (`on-error-continue`), for example by publishing the record to a dead-letter topic first.
- To try a failing record a few times before you give it up, put a `redelivery-policy` in the listener and handle `REDELIVERY_EXHAUSTED` in the flow:

  ```xml
  <kafka:message-listener config-ref="kafka-consumer-config">
    <redelivery-policy maxRedeliveryCount="2" idExpression="#[attributes.topic ++ '-' ++ attributes.partition ++ '-' ++ attributes.offset]"/>
  </kafka:message-listener>
  ```

  Measured on Mule 4.9.22 with `AUTO` and with `MANUAL`, one failing record in each of two partitions: each record was processed 3 times, then an `on-error-continue type="REDELIVERY_EXHAUSTED"` took it with its payload, its offset was committed (with `MANUAL` by the `kafka:commit` in that handler), and the next record came. Publish the record to a dead-letter topic in that handler. With `idExpression="#[attributes.offset as String]"`, records with the same offset in two partitions shared one counter and were given up after 2 attempts and 1.

  The policy works only under these conditions, each measured on Mule 4.9.22:

  - **The error must leave the flow.** With a catch-all `on-error-continue` below the `REDELIVERY_EXHAUSTED` handler, the failing record was committed after 1 attempt. Handle only `REDELIVERY_EXHAUSTED` with `on-error-continue`, and let the errors worth a retry propagate.
  - **The handler must exist.** Without one, the record was tried 3 times, was never committed, and the next record did not come.
  - **With `MANUAL`, that handler must run `kafka:commit`.** Without it, the handler ran 43,821 times for one record before `maximumPollingInterval` (5 seconds) ended, so a dead-letter topic would get that many copies.
  - **Use `AUTO` or `MANUAL`.** With `IMMEDIATE` the failing record was committed after 1 attempt, and the handler never ran; `DUPS_OK` commits before the flow in the same way.
  - **After the last attempt the counter stays.** When `kafka:seek` moved the listener back to the record a few seconds later, the flow did not run for it again: the record went straight to the `REDELIVERY_EXHAUSTED` handler. The counter is in memory by default (see [transactions-and-restarts.md](transactions-and-restarts.md)), so after a restart the attempts start again: an application with `maxRedeliveryCount="3"` that was killed after 2 attempts made 4 more after the restart (measured). The same must hold on another replica (concluded).

  The attempts follow each other within about a second, so the policy gets past a bad record, not past a called system that is down. For that, see "Hold a record while the called system is down" below.
- In `MANUAL` mode, every path of the flow must run `kafka:commit` with `commitKey="#[attributes.consumerCommitKey]"`, the error handlers included. A path without it does not wait: it repeats the record at full speed until `maximumPollingInterval` runs out. What follows can differ from run to run, because the connector and the Kafka client measure the same interval (measured on Mule 4.9.22):
  - When the connector is first, it stops delivering the buffered records, still uncommitted. **Those records can then be lost without an error:** after the record `a0` stopped without a commit, a new record `a1` arrived and was committed; that moved the offset past `a0`, and `a0` did not come again.
  - When the client is first, the consumer leaves the group ("consumer poll timeout has expired" in the broker's log) and joins it again. The record then comes at full speed for another interval, and after that the same two outcomes are possible. So the repetition does not save the record.
- A commit in an error handler gives the record up, so store it or publish it to a dead-letter topic first.
- `IMMEDIATE` and `DUPS_OK` commit even when the flow fails. Use them only when losing a record on an error is acceptable.
- `IMMEDIATE` and `DUPS_OK` also give up the order: 5 records of one partition ran at the same time (`IMMEDIATE`: they started within 10 milliseconds; `DUPS_OK`: Mule 4.9.22). With `AUTO` they ran one after the other, in offset order.
- The connector reference says that `DUPS_OK` works like `MANUAL`. It does not: in a listener, the record of a failed flow was committed and did not come again, and `kafka:consume` with `DUPS_OK` had committed its record while the flow was still running (measured). Its name says that it can deliver a record twice; when that happens was not measured.

## Several partitions and consumers

Measured on Mule 4.9.22 with a topic of 3 partitions and `AUTO`:

- A record whose error propagates blocks only its own partition. It came again about every 0.5 seconds, while the records of the other partitions, also new ones, were processed and committed. This was the same with one consumer and with three.
- `parallelConsumersAmount` on the listener has no effect without more consumers in `consumerAmount` on the connection, which defaults to 1. Set both to the same number. With `parallelConsumersAmount="3"` and the default, the 12 records ran one after the other, as with `parallelConsumersAmount="1"`. With `consumerAmount="3"` too, three records ran at the same time, one per partition, and each partition kept its order.

## Hold a record while the called system is down

When the called system is down, the record is not the problem: it must wait, the later records of its partition too, and nothing may be lost. Wait in the error handler, and let the error leave the flow. `AUTO` then commits nothing, and the listener gives the same record again:

```xml
<flow name="send-orders">
  <kafka:message-listener config-ref="kafka-consumer-config"/>
  <http:request method="POST" config-ref="orders-api" path="/orders" responseTimeout="${orders.timeoutMillis}"/>
  <error-handler>
    <on-error-propagate type="HTTP:CONNECTIVITY, HTTP:TIMEOUT, HTTP:SERVICE_UNAVAILABLE">
      <set-variable variableName="waitMillis" value="#[p('orders.waitMillis') as Number]"/>
      <flow-ref name="wait"/>
    </on-error-propagate>
    <on-error-continue type="HTTP:BAD_REQUEST">
      <flow-ref name="publish-dead-letter"/>
    </on-error-continue>
  </error-handler>
</flow>

<sub-flow name="wait">
  <try>
    <until-successful maxRetries="1" millisBetweenRetries="#[vars.waitMillis]">
      <raise-error type="APP:WAIT"/>
    </until-successful>
    <error-handler>
      <on-error-continue type="MULE:RETRY_EXHAUSTED" logException="false"/>
    </error-handler>
  </try>
</sub-flow>
```

This holds a record for as long as the system is down, without a limit. Set `maximumPollingInterval` (in seconds) on the consumer connection longer than one attempt and one wait, times the partitions that one consumer can get. Measured on Mule 4.9.22 and 4.9.24 (connector 4.12.2) with `AUTO`:

- A record was held for longer than `maximumPollingInterval`, because each new delivery is a new poll. Each attempt ran once, the record before it in the same poll stayed committed, and the next record came after it.
- Two failing partitions of one consumer waited one after the other, so their waits add up. With two waits of 6 seconds and an interval of 10 seconds, the consumer left the group after each round, and also with one wait of 15 seconds. With one replica no record was lost, and the pauses became longer. With several replicas, another one can get the partition and process the record while the first still waits (concluded). So limit a wait that comes from a `Retry-After` header.
- When MUnit stopped the application in the middle of a wait of 20 seconds, the stop ended by itself, but only after the wait, and the offset was not committed (Mule 4.9.22). After a kill and a new start the record came again. Keep a single wait short, such as one minute.
- With one consumer, the records of a healthy partition wait until the current wait ends. With `consumerAmount="2"` and `parallelConsumersAmount="2"` they did not wait.
- A `redelivery-policy` on this listener counts the waits: with `maxRedeliveryCount="2"` a good record was given up after 3 attempts. To limit the attempts of a refused record only, count the refusals in an Object Store with the key topic, partition and offset. Remove the key after the last attempt, and after a success only when `os:contains` finds it: `os:remove` of a missing key raises `OS:KEY_NOT_FOUND`, and the flow would fail for each record that had no refusal.

Give every error type of the flow a decision: a type that propagates without a wait comes again about every 0.5 seconds.

**Do not hold the record inside the flow** with an `until-successful` of many attempts and a `maximumPollingInterval` of hours. It works while nothing else happens. Measured:

- Another member joined the group, as a new replica does (4 partitions, two consumers, one record held): the group waited 23 seconds, until the hold ended. No partition delivered a record in that time, not even those of the other consumer. With the flow above, the same join took 3 seconds.
- MUnit stopped the application during the hold (Mule 4.9.22): the stop did not end. With `millisBetweenRetries="20000"` the scope scheduled a new attempt every 20 seconds for 56 minutes, 171 in all, until the process was killed. The called system was set to accept the 100th call, so the attempts after the stop no longer reached it, and its recovery does not end the scope (concluded). With `millisBetweenRetries="0"` and a wait inside the scope, that wait was gone, and the scope made 3.3 million attempts in two minutes, each with a line in the log.
- With an interval shorter than the hold, the consumer left the group, and the record was delivered again after its success.

An `until-successful` reads `millisBetweenRetries` once, before the first attempt, and variables that are set inside it are gone at the next attempt. So its pause cannot grow or follow an answer.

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

- `attributes.key` is binary (an `InputStream`), and `attributes.headers` is a map of byte arrays. Read them with `as String {encoding: "UTF-8"}` (for example `attributes.headers.'x-retry-count' as String {encoding: "UTF-8"} default "0"`; without the `default`, a record without that header fails the expression, and under `AUTO` it then blocks its partition), and use the same header name when you write and read: header names are case-sensitive.
- The attributes also hold `topic`, `partition`, `offset`, `creationTimestamp` (a date-time), `logAppendTimestamp`, `leaderEpoch`, `serializedKeySize`, `serializedValueSize` and `consumerCommitKey`.
- `kafka:commit` works only with `ackMode="MANUAL"`: in an `AUTO` listener it raised `KAFKA:INVALID_ACK_MODE` (Mule 4.9.22). The error left the flow, so nothing was committed; when a `try` handled it, `AUTO` committed the record at the end of the flow. The key goes into its `commitKey` attribute; `consumerCommitKey` is the name of the listener attribute, not of the operation.
- The record value is binary. A record with no value (a tombstone) arrives with a null payload, and a record with an empty value as an empty binary: `isEmpty(payload)` is true for both, so check it before you read the payload.

## Batch message listener

`kafka:batch-message-listener` starts a flow with several records at once. Its attributes are `config-ref`, `ackMode`, `pollTimeout` and `pollTimeoutTimeUnit`, `parallelConsumersAmount` and `primaryNodeOnly`. The size of a batch is at most `recordLimit` on the consumer connection (default 500), and the fetch sizes above can make it smaller. Measured shape:

- `payload` is an array; each item has `payload` (binary), `attributes` (the record attributes listed above) and an internal `serByteArray`;
- the event's `attributes` hold only `consumerCommitKey`;
- with `AUTO` and a propagated error, nothing was committed and the whole batch came again about every 0.5 seconds.

So one record that cannot be read blocks the whole batch. Read each record inside `dw::Runtime::try`, and send a record that fails to the dead-letter topic with its raw value, then process the others. `read(...) default null` does not help: `default` does not catch a read error. Measured without a broker: a record value that is not JSON stopped the reading script (`ReadExecutionException`), a record without a key failed on `as String` ("Cannot coerce Null to String"), and in MUnit the `MULE:EXPRESSION` error left the batch flow. A tombstone (null payload, see above) needs the same check.

Read each record through its `payload` and `attributes`, not through `serByteArray`: the type of that field (`SerByteArray`) is in an `internal` package of the connector, and the connector reference does not list the field, so it can change between connector versions. Build the test data of a mocked batch in the same shape: an array of objects with a binary `payload` and record `attributes`.

## `kafka:consume`

- Its `ackMode` defaults to `IMMEDIATE`; it ignores `ackMode` on the consumer configuration. Measured: it returned the record with the same attributes as the listener and committed the offset at once.
- In the default `IMMEDIATE` mode, the returned `consumerCommitKey` cannot be used: `kafka:commit` with it raised `KAFKA:SESSION_NOT_FOUND` ("Session matching ID ... on AckMode 'MANUAL' not found"), because the record was already committed.
- **`ackMode="AUTO"`** commits a record later (Mule 4.9.22): when the next `foreach` round, or the next flow called with `flow-ref`, runs `kafka:consume`, or when the flow that started the event ends (measured with a scheduler flow), whichever comes first. Two `kafka:consume` directly in a row wait for each other (see below). The end of a flow called with `flow-ref` did not commit. Set `AUTO` when a record must survive a later failure, because the default `IMMEDIATE` commits at once. In a scheduler flow with one `kafka:consume` in a `foreach`:
  - An error that a `try` with `on-error-continue` handled counted as done: the record was committed and did not come again. Store or publish it in the handler if it must not be lost.
  - An error that left the flow kept only the last record uncommitted. The next run read that record again, and the records before it stayed committed. A record that always fails therefore blocks every later run.
  - The next `kafka:consume` commits the record before it, so finish the work for one record before you read the next.
  - When no record is left, `kafka:consume` raises `KAFKA:NOT_FOUND`, which fails the run if nothing handles it. Handle only that type as the normal end of the loop.
- **Read several records with a `foreach`, not with two `kafka:consume` in a row.** With `AUTO`, a second `kafka:consume` directly in the same flow did not return within 90 seconds: it waits for the consumer that the first one still holds, without a limit (thread dump). `operationTimeout="3"` ended the wait with `KAFKA:TIMEOUT`. The same `KAFKA:TIMEOUT` came for two `kafka:consume` in one `foreach` round, and for a sub-flow called twice outside a `foreach`. One `kafka:consume` per `foreach` round, or in a `flow` (not a `sub-flow`) called with `flow-ref`, returned the next record at once. In `until-successful`, each new attempt got the same record again (all on Mule 4.9.22, `consumerAmount` 1).
- **`ackMode="MANUAL"`: at most one `kafka:consume` per flow run.** Here a `foreach` or a called flow does not help, and a retry by `until-successful` waits in the same way. The second `kafka:consume` did not return, in one run not within 14 minutes, also after `kafka:commit` of the first record and with `operationTimeout="3"`, and no error came. The stop of the application then waited for the same consumer (thread dump). With `consumerAmount="2"` and one partition, the second call got `KAFKA:NOT_FOUND` instead. To read several records in one run, use `AUTO` in a `foreach`, or a listener.
- A poll that finds no record raises `KAFKA:NOT_FOUND` ("No message was found when executing the poll on KafkaConsumer") after `pollTimeout`: 3.0 seconds with `pollTimeout="3" pollTimeoutTimeUnit="SECONDS"`. So `KAFKA:NOT_FOUND` means that nothing arrived within `pollTimeout`, not that the topic is empty: a short timeout can end a reading loop early. The first poll must also join the group, which took 3.0 to 3.3 seconds on this broker (Mule 4.9.22): with `pollTimeout="1"` the first three calls raised `KAFKA:NOT_FOUND` although the topic held records, and with `pollTimeout="5"` the first call returned a record. The join time depends on the broker (its setting `group.initial.rebalance.delay.ms` is 3 seconds by default, Kafka documentation), so set `pollTimeout` above the join time of your cluster.

## Two replicas

Measured on Mule 4.9.22 with two processes in one group, a topic with two partitions and `AUTO`: each replica got one partition. One replica was killed while it handled a record (one run each):

- The other replica was idle: 12 seconds later it had the partition and handled that record again from the start.
- The other replica was busy with records of 20 seconds each: after 100 seconds it had not taken that record yet, and it handled one of its own records twice.

So a record can be handled twice, also without an error in the flow: make the work safe to repeat (see [loops-parallel-and-duplicates.md](loops-parallel-and-duplicates.md)).

## `kafka:seek`

`kafka:seek` moves the consumer of its own `config-ref`, for example to process records again. Measured on Mule 4.9.22 with one consumer:

- With a running listener (`AUTO`) on the same configuration, the listener continued from the new offset: a seek back repeated the records from there, and a seek forward skipped records.
- The seek itself does not change the committed offset. The offset changed when the next record was committed, also backwards. If the application stops before that, the seek is lost: killed while it handled the first record after a seek back, it went on from the old committed offset after the restart, and the records were not repeated (measured).
- An offset beyond the end of the partition raised no error: `autoOffsetReset` decided where the listener went on. With `EARLIEST` it processed the whole topic again, and with `LATEST` it waited for new records. So check an offset that comes from a caller before the seek.
- The seek waits for the listener. With `operationTimeout="1"` it raised `KAFKA:TIMEOUT` while a record was in work. Without it, the seek returned after that record when the topic held no other. With more records waiting, the listener also processed the next one before the seek took effect (3 of 3 runs), so a seek forward does not reliably skip the record after the one in work.
- It raised `KAFKA:NOT_FOUND` ("There is no consumer for the topic") when nothing had read through that configuration yet, when it used another configuration with the same `groupId`, and for a partition that does not exist. After a `kafka:consume` (`IMMEDIATE`) on the configuration it worked without a listener, and the next `kafka:consume` read from the new offset. A negative offset raised `KAFKA:INVALID_OFFSET`.

Use the listener's own configuration in `config-ref`. In an application with several replicas, each replica holds only some partitions, so the request can reach a replica that does not hold the partition and get `KAFKA:NOT_FOUND`. Measured with two replicas and two partitions: each replica could move only its own partition.

## Measured without a broker (Mule 4.9.9)

- `kafka:publish` with no reachable broker raised `KAFKA:CONNECTIVITY` only after 60 seconds, with a null `error.description`. Mock every publish in MUnit.
- A `kafka:message-listener` with no reachable broker did not stop the application from starting, also with `--check-all-flows`.
- A test that starts a Kafka listener with `munit:enable-flow-source` failed after 60 seconds with "Timeout expired while fetching topic metadata", for the single and the batch listener, with SASL and plain connections. Instead, call the listener flow itself with `flow-ref` and an event in the shape of the listener's output: the source does not start, the processors run, and the flow counts for coverage (measured with a batch listener flow and no broker).

## Verify in your environment

Not measured:

- more than two replicas of the application in one group, and a rebalance while both replicas are at work;
- `kafka:seek` with `consumerAmount` above 1, with `kafka:consume` in `AUTO` mode, or while a failing record comes again;
- when `DUPS_OK` delivers a record twice, under load.

## MUnit

- Mock the Kafka operations by `doc:name`. A mocked record must look like a real one: a binary payload (`write(...) as Binary {encoding: "UTF-8"}` with `mediaType="application/octet-stream"`) and binary key and headers. See the mule-munit skill's mocking reference.
- A mock that returns an attribute the real operation never returns makes a broken design pass its tests. A mocked error path does not show the redelivery loops above: a test with a mocked listener event runs the flow once.
