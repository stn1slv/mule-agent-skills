# Loops, parallel routes and duplicate messages

What `foreach`, `parallel-foreach`, `scatter-gather` and `idempotent-message-validator` do when one item fails, what they return, and which variables survive them. Measured on Mule 4.9.9 with MUnit 3.4.0, unless a line says it comes from the MuleSoft documentation.

## `foreach`

`foreach` runs the items one after another and stops at the first error. Measured over `[1, 2, 3]` with a `raise-error` of `APP:BOOM` for item 2, inside a `try` with `on-error-continue`:

- Items 1 and 2 ran; item 3 did not. The error type stayed `APP:BOOM`.
- Variables that the loop set before the error kept their values.
- In the handler and after the `try`, `payload` was the failed item (`2`), not the collection and not the payload from before the loop.

To process every item and report the failed ones, put a `try` inside the loop:

```xml
<foreach>
  <try>
    <!-- process one item -->
    <error-handler>
      <on-error-continue>
        <set-variable variableName="failed" value="#[vars.failed ++ [vars.counter]]"/>
      </on-error-continue>
    </error-handler>
  </try>
</foreach>
```

Measured: all three items ran, `vars.failed` was `[2]` (`vars.counter` counts from 1), and after the loop `payload` was the original collection `[1, 2, 3]`, whatever the items had set.

The collection decides whether the loop runs at all. Measured with `collection="#[vars.items]"`:

| The collection | What happened |
|---|---|
| `[]` | no round, no error |
| `null` | `MULE:EXPRESSION`: "Expecting Array or Object but got Null." |
| a string | `MULE:EXPRESSION`: "Expecting Array or Object but got String." |
| an object `{a: 1, b: 2}` | 2 rounds, one per key; each item is an object |

So when the input may be missing, write `collection="#[payload.items default []]"`, and when it may be an object instead of an array, check its type first.

## `parallel-foreach`

`parallel-foreach` runs the items at the same time and returns an array of messages, not of payloads. Measured over `[1, 2, 3]` with `set-payload` to `payload * 10`: `payload` was an array of 3 objects; `payload map ((m) -> m.payload)` gave `[10, 20, 30]`.

Variables set inside do not leave the scope: a variable changed inside kept its value from before the scope, and a new one did not exist after it (measured; the documentation says the same).

When an item fails, the other items still run, and the scope then raises `MULE:COMPOSITE_ROUTING`. Measured with item 2 of 3 failing:

- `error.errorMessage.payload` had the keys `failures`, `failuresWithExceptionInfo` and `results`.
- `failures` held the key `"1"` (the index, counted from 0, as a string); `failures["1"].errorType.identifier` was `BOOM`.
- `results` held `"0"` and `"2"`; `results["0"].payload` was `10`.

So an `on-error-continue` with `type="COMPOSITE_ROUTING"` can report the failed items and still use the results of the others. To keep each failure inside its item, put a `try` inside the scope, as for `foreach`.

`maxConcurrency` limits how many items run at once. Measured with 3 items that each wait 400 ms: without `maxConcurrency` the scope took 415 ms, with `maxConcurrency="1"` it took 1226 ms. Give it a number: `maxConcurrency="#[...]"` made the build fail ("A type incompatibility occurred ... String cannot be cast"). The documentation examples set the flow's `maxConcurrency` with a property placeholder such as `${flow.max.concurrency}`.

## `scatter-gather`

`scatter-gather` runs its routes at the same time and returns an object, not an array: one key per route (`"0"`, `"1"`, ...), each value a message. Measured: `payload["0"].payload` was the payload of the first route. The documentation gives this script for all payloads as an array: `flatten(valuesOf(payload) map ((item, index) -> item.*payload))`; measured, it gave `["a", "b"]`.

Unlike `parallel-foreach`, variables set in a route are visible after the scope. Measured: a variable changed in one route had the new value after the scope; the same variable set in two routes became an array of both values.

A failed route raises `MULE:COMPOSITE_ROUTING` after the other routes finish, with the same `failures` and `results` as above (measured: `failures` had `"1"`, `results` had `"0"`).

## Duplicate messages: `idempotent-message-validator`

The validator lets a message through once per ID and raises `MULE:DUPLICATE_MESSAGE` for the same ID again. Measured with `idExpression="#[vars.id]"`: the first call was processed, the second call with the same ID got `MULE:DUPLICATE_MESSAGE`, and a call with another ID was processed.

The validator stores the ID when the message passes it, not when the flow ends. Measured: when the flow failed after the validator, a retry with the same ID got `MULE:DUPLICATE_MESSAGE`, so the message was never processed. When a failed message must be retried, give the validator a global object store and remove the ID in the error handler:

```xml
<os:object-store name="processedIds" persistent="true" entryTtl="1" entryTtlUnit="DAYS"/>

<flow name="process-order">
  <idempotent-message-validator idExpression="#[vars.orderId]" objectStore="processedIds"/>
  <!-- processing that can fail -->
  <error-handler>
    <on-error-propagate type="MULE:DUPLICATE_MESSAGE"/>
    <on-error-propagate>
      <os:remove key="#[vars.orderId]" objectStore="processedIds"/>
    </on-error-propagate>
  </error-handler>
</flow>
```

Measured with Object Store connector 1.3.4 and this flow: the first call failed and removed its ID, the retry was processed, and the next two calls with the same ID were duplicates. The first handler matters: without it, the duplicate error also ran `os:remove`, so it deleted the ID of the processed message, and the call after it was processed again. Take the time to live from the requirements; the expiry itself was not measured.

Without `objectStore`, the validator uses a store that, per the documentation, is not persistent and keeps an ID for 5 minutes. So without a store of your own, the same message is processed again after 5 minutes or after a restart. When the requirements say how long a duplicate must be rejected, set a store whose time to live covers it.

Answer a duplicate as the contract says, for example with the earlier result or a 409: catch `MULE:DUPLICATE_MESSAGE` in the error handler of the flow that receives the message.

## Concurrency of a flow

From the documentation, not measured: a flow and an `async` scope have no `maxConcurrency` limit by default, and a batch job limits itself to twice the number of cores. Set `maxConcurrency` on the flow when the backend it calls must not get more than a given number of requests at once. A scheduler that must not overlap with itself needs `disallowConcurrentExecution="true"` (see [flows-and-properties.md](flows-and-properties.md)).
