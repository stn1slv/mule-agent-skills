# Loops, parallel routes and duplicate messages

What `foreach`, `parallel-foreach`, `scatter-gather` and `idempotent-message-validator` do when one item fails, what they return, and which variables survive them. Measured on Mule 4.9.9 with MUnit 3.4.0 and Mule Maven plugin 4.3.0, unless a line says it comes from the MuleSoft documentation.

## `foreach`

`foreach` runs the items one after another and stops at the first error. Measured over `[1, 2, 3]` with a `raise-error` of `APP:BOOM` for item 2, inside a `try` with `on-error-continue`:

- Items 1 and 2 ran; item 3 did not. The error type stayed `APP:BOOM`.
- Variables that the loop set before the error kept their values.
- In the handler and after the `try`, `payload` was what the loop held at the error: the failed item (`2`), or the value a step in the loop had set before the error. It was not the collection and not the payload from before the loop.

A variable set inside one round keeps its value in the following rounds and after the loop. Measured on Mule 4.9.22 over `[1, 2, 3]`, with a flag set only for item 2: the flag was still `true` for item 3 and after the loop. Set such a flag at the start of each round (`set-variable` to `false` as the first step in the loop) when it belongs to one item; then the three rounds saw `false`, `true` and `false`.

To process every item and report the failed ones, put a `try` inside the loop and start the list before it:

```xml
<set-variable variableName="failed" value="#[output application/java --- []]"/>
<foreach>
  <try>
    <!-- process one item -->
    <error-handler>
      <on-error-continue>
        <set-variable variableName="failed"
            value="#[output application/java --- vars.failed ++ [{index: vars.counter, error: error.description}]]"/>
      </on-error-continue>
    </error-handler>
  </try>
</foreach>
```

Measured: all three items ran, the failed list held `{index: 2, error: "item 2 failed"}` (`vars.counter` is the position, counted from 1, not the item), and after the loop `payload` was the original collection `[1, 2, 3]`, whatever the items had set. Without the first `set-variable`, the handler failed with `MULE:EXPRESSION` (`null ++ [...]`) and the loop stopped at item 2. A sync with a watermark needs one more step for the failed items: see [object-store-and-batch.md](object-store-and-batch.md).

On Mule 4.9.9 to 4.9.11, a `foreach` can hang on the second item that fails, without an error: the flow never ends, and a scheduler with `disallowConcurrentExecution="true"` does not start it again. Measured when the loop calls a `sub-flow` whose `try` uses `<error-handler ref="..."/>`, and the error comes from an `ee:transform` in that `try` or from an `http:request` in another sub-flow that the `try` calls. On Mule 4.9.22 and 4.9.24 the same loops ended. The release notes of 4.9.12 list a similar hang as fixed, for batch jobs with `try` scopes and global error handlers (W-17738563), but the versions 4.9.12 to 4.9.21 were not measured. When the application can run on a version before 4.9.22, use one of the forms that worked on 4.9.9: write the `on-error-continue` in the `try` itself, put the `try` directly in the `foreach` (its handler can still use `ref`), or replace the sub-flow and its `try` with a `flow` that has `<error-handler ref="..."/>`.

**An error in a `map` of the collection skips the error handlers of its flow.** The loop evaluates the collection item by item, outside of the steps that a handler watches. Measured on Mule 4.9.22, Kernel and Enterprise Edition, with MUnit 3.7.5 (probe `foreach-collection-errors`): with `collection="#[payload.items map ($.q as Number)]"` and one `q` that is not a number, neither the `try` around the loop nor the handler of the flow ran, also with the loop in a sub-flow that the `try` calls. Nothing was logged, and the HTTP client got a 500. `output application/java` and `batchSize` changed nothing. An `until-successful` or a `scatter-gather` around the loop got the error, and so did a `try` around a `flow-ref` to a flow with the loop. An error in `filter`, `flatMap` or `orderBy`, and one inside the loop, reached the handler, as did the same script in a `parallel-foreach`. So put the script into a variable first:

```xml
<set-variable variableName="amounts" value="#[payload.items map ($.q as Number)]"/>
<foreach collection="#[vars.amounts]">
  <flow-ref name="process-amount"/>
</foreach>
```

**Give the collection an `output` directive when the payload is XML.** Without one, Mule writes each item as XML: `#[payload.batch.*invoice]` failed in the same silent way with "Trying to output second root" as soon as an item had two child elements, and with a single child it worked. With `#[output application/java --- payload.batch.*invoice default []]` all items ran. A child that an item repeats keeps only its last value in Java, so map it: `(payload.batch.*invoice default []) map {number: $.number, lines: $.lines.*line default []}`. `mule_lint.py` reports both forms (`foreach-collection`).

The collection decides whether the loop runs at all. Measured with `collection="#[vars.items]"`:

| The collection | What happened |
|---|---|
| `[]` | no round, no error |
| `null` | `MULE:EXPRESSION`: "Expecting Array or Object but got Null." |
| a string | `MULE:EXPRESSION`: "Expecting Array or Object but got String." |
| an object `{a: 1, b: 2}` | 2 rounds, one per key; the items were `{a: 1}` and `{b: 2}`. Without the `collection` attribute, the same Java object as the payload failed with `MULE:UNKNOWN` (Mule 4.9.22) |

When the input may be missing, a single object or an array, turn it into an array first. Measured with `dw_run.py`: this expression gave `[]` for a missing field and for `null`, `[{"id": 1}]` for one object, and the array itself for an array:

```
#[if (payload.items is Array) payload.items else if (payload.items == null) [] else [payload.items]]
```

For XML, do not use this expression. `payload.root.item` is always one element, the first, also when the element repeats: measured with two `<item>` elements, it was the first one, and the expression returned only that one. `.*item` gave an array of one for one element, of two for two, and `null` for none, which `foreach` refuses. Name the fields that the loop needs, in Java:

```
#[output application/java --- (payload.root.*item default []) map {id: $.id, lines: $.lines.*line default []}]
```

Without `output`, `payload.root.*item default []` worked for flat items only. With a nested element in each item it failed with "Trying to output second root", in the silent way described above. With `output application/java` but without the `map`, a repeated child kept only its last element (measured on Mule Kernel 4.9.22).

### A list of messages

Some operations return a list of messages, not of values: `email:list-imap`, `email:list-pop3`, `sftp:list`, `file:list` and `parallel-foreach`. `mule_schema.py describe` prints `list of messages` for a connector's operation. Where the fields of an item stand depends on the place that reads them. Measured with `file:list` on Mule 4.9.22:

| Where | Content | Attributes |
|---|---|---|
| inside `foreach` or `parallel-foreach`, also with a `filter` in `collection` | `payload` | `attributes.fileName`; `payload.attributes` does not exist |
| in DataWeave over the list | `item.payload` | `item.attributes.fileName` |
| inside `foreach` over `payload map {payload: $.payload, attributes: $.attributes}` | `payload.payload` | `payload.attributes.fileName`; `attributes.fileName` is null, because the items are plain objects now |

Inside a loop over plain values `attributes` is null, also the ones of the listener; they are back after a `foreach` (measured). Save what you need in a variable before the loop.

A mock that returns plain objects behaves like the last row, so a test with it passes while the flow fails on the real list. The mocking reference of the `mule-munit` skill shows a mock that returns messages.

## `parallel-foreach`

`parallel-foreach` runs the items at the same time and returns an array of messages, not of payloads. Measured over `[1, 2, 3]` with `set-payload` to `payload * 10`: `payload` was an array of 3 messages (keys `payload`, `attributes` and `exceptionPayload`); `payload map ((m) -> m.payload)` gave `[10, 20, 30]`.

Variables set inside do not leave the scope: a variable changed inside kept its value from before the scope, and a new one did not exist after it (measured; the documentation says the same). `vars.counter` does not exist inside.

Inside a transaction, `parallel-foreach` and `scatter-gather` run one after the other (measured, see [transactions-and-restarts.md](transactions-and-restarts.md)).

When an item fails, the other items still run, and the scope then raises `MULE:COMPOSITE_ROUTING`. Measured with item 2 of 3 failing:

- `error.errorMessage.payload` had the keys `failures`, `failuresWithExceptionInfo` and `results`.
- `failures` held the key `"1"` (the index, counted from 0, as a string); `failures["1"].errorType.identifier` was `BOOM`.
- `results` held `"0"` and `"2"`; `results["0"].payload` was `10`.
- In an `on-error-continue` with `type="MULE:COMPOSITE_ROUTING"`, `error.errorMessage.payload.failures pluck ((e, k) -> {index: k, error: e.description})` gave `[{"index": "1", "error": "item 2 failed"}]`.

To keep each failure inside its item instead, put a `try` inside the scope and let its handler set the payload, not a variable: a variable set there is lost when the scope ends. Measured: with `vars.failed` in the handler, the list after the scope was empty and the failed item kept its input value (`[10, 2, 30]`); with `<set-payload value="#[{ok: false, item: payload, error: error.description}]"/>` in the handler, the result held that object at index 1, between the results of items 1 and 3.

`maxConcurrency` limits how many items run at once. Measured with 3 items that each wait 400 ms: without `maxConcurrency` the scope took 415 ms, with `maxConcurrency="1"` it took 1226 ms. Write a number. `mule_lint.py` warns about a `parallel-foreach` without it that calls a connector or a flow (`parallel-unbounded`). Measured on `parallel-foreach`, `scatter-gather` and `flow`: with Mule Maven plugin 4.3.0, both `maxConcurrency="#[...]"` and a property placeholder such as `maxConcurrency="${pfe.max}"` failed the build ("String cannot be cast to class java.lang.Number"). A property placeholder built with plugins 4.5.3, 4.6.1 and 4.10.3, and with 4.10.3 the limit worked. An expression failed with plugins 4.6.1 and 4.10.3 too; 4.5.3 built it, on `parallel-foreach` and `scatter-gather` with a warning that `maxConcurrency` does not support expressions. `mule_validate.py` and `munit_run.py` point at the attribute when the build fails this way.

## `scatter-gather`

`scatter-gather` runs its routes at the same time and returns an object, not an array: one key per route (`"0"`, `"1"`, ...), each value a message. Measured: `payload["0"].payload` was the payload of the first route. The documentation gives this script for all payloads as an array: `flatten(valuesOf(payload) map ((item, index) -> item.*payload))`; measured, it gave `["a", "b"]`.

Unlike `parallel-foreach`, variables set in a route are visible after the scope, but not when the `scatter-gather` has a `target` (measured on Mule 4.9.22). Measured: a variable changed in one route had the new value after the scope; the same variable set in two routes became an array of both values.

A failed route raises `MULE:COMPOSITE_ROUTING` with the same `failures` and `results` as above (measured: `failures` had `"1"`, `results` had `"0"`).

## Duplicate messages: `idempotent-message-validator`

The validator lets a message through once per ID and raises `MULE:DUPLICATE_MESSAGE` for the same ID again. Measured with `idExpression="#[vars.id]"`: the first call was processed, the second call with the same ID got `MULE:DUPLICATE_MESSAGE`, and a call with another ID was processed.

Three uses go wrong without a clear error (measured on Mule Kernel 4.9.22):

- **In a loop without `idExpression`,** only the first item passed. The default ID is the correlation ID, which all items share.
- **Inside `until-successful`,** the second attempt was refused as a duplicate, so the work was not repeated, and a handler for the first error did not run. Put the validator before the scope.
- **An ID that is null** raised `MULE:UNKNOWN`, not `MULE:DUPLICATE_MESSAGE`. Check the ID first.

This holds inside one runtime. Object Store v2 has no lock between replicas (documentation), so two equal messages at the same moment can both pass there. When a duplicate does harm, let the target refuse it too, for example with a unique key in the database.

The validator stores the ID when the message passes it, not when the flow ends. Measured: when the flow failed after the validator, a retry with the same ID got `MULE:DUPLICATE_MESSAGE`, so the message is not processed while the ID is in the store. When a failed message must be retried, give the validator an object store, and remove the ID only when a step after the validator fails:

```xml
<os:object-store name="processedIds" persistent="true" entryTtl="1" entryTtlUnit="DAYS"/>

<flow name="process-order">
  <!-- steps that set vars.orderId -->
  <idempotent-message-validator idExpression="#[vars.orderId]" objectStore="processedIds"/>
  <try>
    <!-- processing that can fail -->
    <error-handler>
      <on-error-propagate>
        <os:remove key="#[vars.orderId]" objectStore="processedIds"/>
      </on-error-propagate>
    </error-handler>
  </try>
  <error-handler>
    <on-error-continue type="MULE:DUPLICATE_MESSAGE">
      <!-- answer a duplicate as the contract says -->
    </on-error-continue>
  </error-handler>
</flow>
```

The elements come from the Object Store connector (`org.mule.connectors:mule-objectstore-connector` with `<classifier>mule-plugin</classifier>`, namespace `http://www.mulesoft.org/schema/mule/os`); measured with 1.3.4. With this flow, every order ID was processed once, and every later call with it was a duplicate, in three cases: a step before the validator failed first, a step before the validator failed after the order was processed, and a step after the validator failed first and was retried.

Keep `os:remove` out of the flow's own error handler, measured:

- When a step before the validator failed, `os:remove` raised `OS:KEY_NOT_FOUND` for a new ID, which replaced the real error, and for an ID that was already processed it removed that ID, so the next call was processed a second time.
- When the duplicate error reached a handler with `os:remove`, the ID of the processed message was removed, so the call after it was processed a second time.

The ID is stored before the processing. When the application stops between the validator and the end of the `try`, or when `os:remove` fails, the ID stays in a persistent store, and the message that comes again is a duplicate although it was not processed (measured with an ID that was already in the store: `MULE:DUPLICATE_MESSAGE`, and the processing did not run). When no message may be lost, make the processing safe to repeat instead, for example an upsert or a unique key in the target.

Remove the ID only when the failed steps can be repeated safely: when a step after the validator already changed another system before a later step failed, a retry repeats that change.

Answer a duplicate in the flow's handler:

- HTTP: set the status the contract names, for example 409, or 200 with the earlier result. Measured: with an `on-error-propagate` for the duplicate, the listener answered 500. After `on-error-continue`, the listener answers with its normal `http:response` (see [error-handling.md](error-handling.md)), so that response must read the status variable, for example `<http:response statusCode="#[vars.httpStatus default 200]">`. The validator's store holds the ID and the correlation ID (measured), not the result; to return the earlier result, store it yourself with `os:store`.
- Kafka, following [kafka.md](kafka.md) (not measured with the validator): with `ackMode="AUTO"`, use `on-error-continue`, so that the record is committed; with an error that leaves the flow, the record is redelivered, is a duplicate again, and blocks its partition. With `ackMode="MANUAL"`, also run `kafka:commit` with `commitKey="#[attributes.consumerCommitKey]"` in this handler. Other errors leave the inner `try` too: handle them as kafka.md says, in a handler below the duplicate handler, for example an `on-error-continue` that publishes the record to a retry or dead-letter topic. The `try` has removed the ID by then, so a retried record is not a duplicate. When the listener has a `redelivery-policy`, that handler must not take the errors that the policy should retry (see kafka.md).

Without `objectStore`, the validator uses a store that, per the documentation, is not persistent and keeps an ID for 5 minutes. Measured once on Mule 4.9.22: the same ID was a duplicate after 230 seconds and was accepted after 420 seconds. So without a store of your own, the same message can be processed again after 5 minutes or after a restart.

Each validator also has a default store of its own, and a sub-flow gets a new copy of its validator for every `flow-ref`. Measured on Mule 4.9.22 with MUnit 3.7.5: two `flow-ref` elements to one sub-flow with a validator without `objectStore` both accepted the same ID. A `flow` in place of the `sub-flow`, or an `objectStore` with a name, rejected the second one. So name a store when the validator sits in a sub-flow.

When the requirements say how long a duplicate must be rejected, set a store whose time to live covers it. In the MUnit runtime, an entry stayed after `entryTtl` until the next run of the expiry task ([object-store-and-batch.md](object-store-and-batch.md)). Only one runtime was measured: whether several workers or replicas share the IDs depends on the object store of the deployment target (for example Object Store V2 on CloudHub, per the documentation). Sharing is not locking: per the documentation, Object Store V2 has no distributed locking, so two workers that get the same ID at the same moment can both process it. When that must not happen, use a unique key in the target system.

## Concurrency of a flow

`maxConcurrency` on a flow limits how many events it runs at once. What happens to the others depends on how they arrive. Measured on Mule 4.9.9 with MUnit 3.4.0 and on 4.9.22 with MUnit 3.7.5, with a flow that waits 400 or 800 ms and `maxConcurrency="1"`:

- Three calls through `flow-ref` from a `parallel-foreach` all ran, one after the other: about 1.2 seconds, against 0.4 seconds without the limit. A property placeholder (`maxConcurrency="${limit}"` with `limit: "1"`, plugin 4.10.3) worked the same way.
- Three HTTP requests at once to an HTTP listener flow with the limit: one got 200, the other two got 503 at once. So the limit on an HTTP listener flow rejects requests.
- Three HTTP requests at once to an HTTP listener flow without a limit, which calls a flow with `maxConcurrency="1"` that waits 800 ms: all three got 200, in about 2.6 seconds. So put the limit on a flow that the listener flow calls when requests must wait instead of failing. Other sources apply back-pressure in their own way (documentation); only the HTTP listener was measured.

An `async` scope has no `maxConcurrency` limit by default: five `async` scopes that each waited 400 ms ended together in about 0.45 seconds (measured on 4.9.22 with MUnit 3.7.5). From the documentation, not measured: a flow has no limit by default either, a batch job limits itself to twice the number of cores, and Mule applies back-pressure on its own in a way that depends on the source. Set `maxConcurrency` when the backend that a flow calls must not get more than a given number of requests at once (see above for the value with plugin 4.3.0). A scheduler that must not overlap with itself needs `disallowConcurrentExecution="true"` (see [flows-and-properties.md](flows-and-properties.md)).
