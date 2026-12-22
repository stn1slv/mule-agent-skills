# Tests that record what an application does today

Use this page before you change a flow that has no tests, or whose tests do not cover the change. The tests record the present behaviour, right or wrong, so that a later failure shows what your change did. Measured on Mule 4.9.22 with MUnit 3.7.5 on a sample application with an HTTP API, a scheduler and a Kafka listener (probe `existing-behaviour`).

## Before you write

1. **Limit the scope.** Take the flows that the change touches and the flows that call them. Do not test the whole application.
2. **Check that the application starts.** `project_check.py --project . --start <env>` of the `mule-project` skill starts it without tests. The tests also need the MUnit setup in `pom.xml` and a property file for the test environment, with plain test values for secrets. When these are missing, propose them to the user first. Do not change `src/main/mule` to make a flow testable before its behaviour is recorded.
3. **List the cases:** the main path, each branch, each error a called system can return, and the inputs at the edges (a missing field, an empty list, a value of the wrong type). Read the real shape of each reply from the contract or the code. Never copy production data into a test file.

## Record what leaves, not only the result

A scheduler or a Kafka flow often ends with a payload that says nothing. Its behaviour is what it sends and stores: requests, published records, commits, watermarks. Keep these in one list, in the order in which they leave, in an object store of the suite:

```xml
<os:object-store name="seen" persistent="false"/>

<sub-flow name="record">
  <os:retrieve key="calls" objectStore="seen" target="calls"><os:default-value>#[[]]</os:default-value></os:retrieve>
  <os:store key="calls" objectStore="seen"><os:value>#[output application/java --- vars.calls + vars.record]</os:value></os:store>
</sub-flow>

<sub-flow name="record-change">
  <set-variable variableName="record" value="#[output application/java --- {call: 'publish order-changes', payload: payload}]"/>
  <flow-ref name="record"/>
</sub-flow>
```

- **HTTP requests:** send them to a stub flow (see "One test without a mock" in [mocking.md](mocking.md)) that records the method, the path with its query, the body and the headers that matter, and then answers. A mock does not show the body or the headers.
- **Other operations,** such as `kafka:publish`, `kafka:commit` or `db:insert`: mock the operation without `then-return`, and add a `spy` with the same attributes whose `before-call` calls the recording sub-flow:

  ```xml
  <munit-tools:spy processor="kafka:publish">
    <munit-tools:with-attributes><munit-tools:with-attribute attributeName="doc:name" whereValue="Publish change"/></munit-tools:with-attributes>
    <munit-tools:before-call><flow-ref name="record-change"/></munit-tools:before-call>
  </munit-tools:spy>
  ```

- **Do not record with `then-call`.** Inside an error handler, a mock with `then-call` failed with `MULE:UNKNOWN`, also when its answer flow did nothing, so a dead-letter publish looked broken. The spy worked there and in the normal flow.
- **What a spy cannot see.** It gets the event, not the parameters. When the operation sends `#[payload]` or a variable, the record is complete. When `kafka:message`, a key or `os:value` has its own expression, the test does not see a change in it. `verify-call` does not match such values either ([mocking.md](mocking.md)). Name each of these expressions in your answer as not covered. When the change touches one, propose to the user to build the value in a step of its own before the operation.
- **Object stores of the application:** do not mock them. Clear them in `munit:behavior`, store a start value when the case needs one, and read the stored value after the flow.

## Read the values from a first run

Compare everything of one case in **one** assertion against a placeholder. The first failed assertion ends a test, so several of them need several runs.

```xml
<munit-tools:assert-equals actual="#[output application/json --- {status: attributes.statusCode, reply: payload, calls: vars.calls}]" expected="#['SHOW']"/>
```

Keep `output application/json` in the expression: a Java value is printed with the class of every field, and a binary one in Base64. Run the suite. Each finding of `munit_run.py` shows the actual value after `but:`. Read it critically, then copy it as the expected value, up to the last ` as Object {encoding`. When a value is long, the message says that it is cut; the whole value is in the file that `log` names.

Values that change on every run (`uuid()`, `now()`, a generated number) need a fixed text, also inside lists. Replace a value only when it has the right form, so that a value that turns into `null` still fails the test:

```
import mapLeafValues from dw::util::Tree
output application/json
---
payload mapLeafValues ((value, path) ->
  if (['createdAt', 'checkedAt'] contains (path[-1].selector as String))
    (if (value matches /\d{4}-\d\d-\d\dT.*/) '<time>' else value)
  else value)
```

## Entries

- **HTTP:** call the listener when status codes, headers or error replies matter, otherwise the implementation flow.
- **Scheduler:** call the flow with `flow-ref`. Record a first run, a later run with a stored watermark, and a run without data.
- **Kafka listener:** call the flow with `flow-ref`, a binary payload and the attributes the flow reads. Record a normal end, an error that a handler takes and an error that leaves the flow, with the commits of each. Redelivery does not happen in such a test ([mocking.md](mocking.md)).
- **Batch job:** test the flows that the steps call. Tell the user about logic that sits directly in a step.

## Before and after the change

1. **Check that the tests can fail.** In a copy of the project, change one mapping, one branch condition and one outbound value, and run the suite there. A change that no test notices needs another case. Coverage does not show this: the recorded suite of the sample application covered 100 percent. It failed for 12 of 14 planted changes and missed the two in a Kafka message expression and a Kafka key.
2. **Behaviour that looks wrong stays in the test.** Say so in the `description` of the test and tell the user. Do not repair it in the same change.
3. **After the change, only the cases that the task means to change may fail.** Read each failure, update those expected values on purpose, and list them in your answer. Any other failure is a break: fix the application, not the test.
