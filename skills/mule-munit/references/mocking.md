# Mocks, spies and call checks

Measured on Mule 4.9.9 with MUnit 3.4.0, and again with MUnit 3.7.5 on Mule 4.9.9 and 4.9.22 with the same results, with the flows in [suites-and-events.md](suites-and-events.md). Mocks and spies go in `munit:behavior`; `verify-call` goes in `munit:validation`.

## mock-when

A mock replaces one processor: `processor` is the element name with its prefix, and `with-attribute` picks which one. Match on the attribute the conventions name in `processor-match` (`doc:name` by default). `doc:id` changes when a processor is copied, so do not match on it.

```xml
<munit-tools:mock-when processor="http:request">
  <munit-tools:with-attributes>
    <munit-tools:with-attribute attributeName="doc:name" whereValue="Get order from system"/>
  </munit-tools:with-attributes>
  <munit-tools:then-return>
    <munit-tools:payload value="#[MunitTools::getResourceAsString('testdata/get-order/order-open.json')]" mediaType="application/json"/>
  </munit-tools:then-return>
</munit-tools:mock-when>
```

- **A mock that does not match is ignored without a warning.** The real processor then runs. Measured: with `whereValue="Get order"` for a request named `Get order from system`, the test ended with `HTTP:CONNECTIVITY ... Connection refused`. When a test calls a real system or fails with a connectivity error, compare the mock's attributes with the processor in the flow character by character.
- When the processor has no `doc:name`, match on other attributes it has, such as `config-ref`, `method` or `path`. Do not add `doc:name` to the application only for a test, unless the task allows changes to the application.
- **Write every `value` as an expression.** Measured: `value='{"id": "A1"}'` without `#[...]` stops the suite at startup with `BeanCreationException`.
- Loggers and `ee:transform` cannot be mocked (MUnit documentation).
- **Take the names of mocked attributes from the connector, not from memory.** MUnit accepts any name, so a flow that reads a field that does not exist passes its test and gets null in production. `python3 <skill-dir>/scripts/mule_schema.py describe sftp:list --project .` prints what an operation returns. When every call of a connector is mocked, say in your answer that the tests did not run the real connector: applications with green tests have failed on a real server because of one wrong field or type.

### Which calls a mock takes

Measured on Mule Kernel 4.9.22 with MUnit 3.7.5 (probe `munit-green-by-mistake`); `mule_lint.py` and `munit_run.py` report these as `mock-scope` and `test-variable`:

- A mock of `flow-ref` without a `name` also takes the `flow-ref` in `munit:execution`. The flow under test did not run, and an error that it raises stayed hidden. Always give the `name` of the flow to replace, also in a `verify-call`, which counts the call of the test too.
- The last mock that matches wins, also when an earlier one names more attributes. Put the mock without attributes first and the exact ones after it.
- A mock in `munit:before-suite` was there only for the first test that ran, which was not the first one in the file. A variable set there reached no test. Use `munit:behavior` or `munit:before-test`.
- `munit:set-event` starts a new event: a variable that a `set-variable` before it set was gone. Set it after the event, or write `cloneOriginalEvent="true"`.

## What then-return can return

```xml
<munit-tools:then-return>
  <munit-tools:payload value="#[MunitTools::getResourceAsString('testdata/get-order/order-open.json')]" mediaType="application/json"/>
  <munit-tools:attributes value="#[{statusCode: 200}]"/>
  <munit-tools:variables>
    <munit-tools:variable key="etag" value="#['v1']"/>
  </munit-tools:variables>
</munit-tools:then-return>
```

For the payload of a mock, load the file with `getResourceAsString` and give its `mediaType`, as above. Do not use `readUrl` there: a mock payload without `mediaType` keeps the media type of the payload before the call. Measured on Mule 4.9.9 with MUnit 3.4.0, with a JSON array returned by a mocked `http:request` and read with `payload map $.status`: `readUrl(...)` without `mediaType` failed when the payload before the request was JSON or text (`'application/json' requires a Stream Compatible content but found ... ArrayList`), and passed only when it was a Java value. `readUrl` with `mediaType="application/json"` failed too. [suites-and-events.md](suites-and-events.md) has the other places to load files.

A mock must return what the real processor returns, in the same type. Measured with a mocked `http:request` and a flow that reads `payload.id` and `payload as String`:

| `munit-tools:payload` | What the flow received |
|---|---|
| `value="#[MunitTools::getResourceAsString('testdata/one.json')]"` with `mediaType="application/json"` | an Object: `payload.id` works, `payload as String` fails, as with a JSON body read by DataWeave |
| `value="#[write({id: 1}, 'application/json') as Binary {encoding: 'UTF-8'}]"` with `mediaType="application/octet-stream"` | Binary: `payload as String` gives the JSON text, `payload.id` fails, as with a binary source such as a Kafka record |
| `value="#[write({id: 1}, 'application/json')]"` with `mediaType="application/json"` | a String: `payload.id` fails |
| the same `write(...)` value without `mediaType` | Binary with media type `*/*`, holding a JSON string literal of the JSON text: encoded twice |
| `value="#[MunitTools::getResourceAsString('testdata/order.xml')]"` with `mediaType="application/xml"` | XML: repeated elements and attributes read as with a real XML response (Mule 4.9.22, MUnit 3.7.5) |
| the same XML value without `mediaType` | the media type of the payload before the call: XML after an XML payload; after a JSON payload or none, `payload.order` fails with `MULE:EXPRESSION` (Mule 4.9.22, MUnit 3.7.5) |

Use `getResourceAsString` with the reply's `mediaType` for a JSON or XML reply, and the binary form for a binary source. Do not mock with `write(...)` alone.

When a test fails only with the mock, fix the mock, not the application. A mock that returns something the real processor never returns, such as an attribute or an error type you assumed, makes a wrong flow pass: check error types and attributes in the connector documentation or schema.

Give the mock the attributes that the flow reads after the call. Measured on Mule 4.9.9 with MUnit 3.4.0, with a flow that reads `attributes` right after a mocked `http:request`:

| Mock | `attributes` after the call |
|---|---|
| none (a real request) | `HttpResponseAttributes`, with `statusCode` 200 |
| `then-return` with `payload` only | `null`, also when the flow had the attributes of an incoming HTTP request |
| `then-return` with `<munit-tools:attributes value="#[{statusCode: 201}]"/>` | a map with `statusCode` 201 |
| `then-call`, whose flow sets only the payload | the attributes from before the call, such as the listener's request attributes, with no `statusCode` |

So a flow that branches on `attributes.statusCode` or reads a response header gets `null` from a mock without attributes. After a `then-call` mock whose flow sets only the payload, it reads the attributes of the incoming request instead. When the flow under test reads response attributes after the call, use `then-return` with `attributes`, or a stub flow when each call needs a different answer and response attributes.

It works the other way too: `then-return` with `attributes` and no `payload` set the payload to `null`, so give both. With `variables` only, the payload stayed as it was (Mule 4.9.22, MUnit 3.7.5).

### A flow-ref or operation with target

When the processor you mock writes its result to a variable (`target="order"`), the mock must return that variable. A mocked payload never reaches it. Measured on `<flow-ref name="fetch-order" target="order"/>`:

```xml
<munit-tools:mock-when processor="flow-ref">
  <munit-tools:with-attributes>
    <munit-tools:with-attribute attributeName="name" whereValue="fetch-order"/>
  </munit-tools:with-attributes>
  <munit-tools:then-return>
    <munit-tools:variables>
      <munit-tools:variable key="order" value="#[readUrl('classpath://testdata/get-order/order-open.json', 'application/json')]"/>
    </munit-tools:variables>
  </munit-tools:then-return>
</munit-tools:mock-when>
```

With `munit-tools:payload` instead, `vars.order` stayed `null`; `mule_lint.py` and `munit_run.py` warn about such a mock (`mock-target`). The same holds for a connector operation: measured on Mule 4.9.9 with an `http:request` with `target="answer"`, the mocked payload replaced the flow's payload, and `vars.answer` stayed `null`. A mocked operation does not run its `targetValue` either: measured on Mule 4.9.22 with MUnit 3.7.5, the variable that the mock returned reached the flow unchanged. So a mock cannot show a mistake in `targetValue`, such as an XML response put into a Java map (see the mule-flows flows-and-properties reference). Test such a request against a stub flow that returns the response with its `Content-Type`, as in "One test without a mock" below. Mock a `flow-ref` only to isolate the calling flow: the sub-flow then counts as not run in the coverage. To test the sub-flow too, mock the connector call inside it instead.

### A different answer for each call

A `then-return` expression does not see the variables of the flow under test. Measured on Mule 4.9.9 with MUnit 3.4.0: in a `foreach` that set `vars.pageCounter` to 1, 2 and 3 before each mocked `http:request`, `then-return` with `#[vars.pageCounter default 'none']` gave `none` three times. `then-call` runs a flow of the test suite instead, and that flow sees the variables: the same three calls returned 1, 2 and 3 as their payload. For the attributes after `then-call`, see "What then-return can return".

```xml
<munit-tools:mock-when processor="http:request">
  <munit-tools:with-attributes>
    <munit-tools:with-attribute attributeName="doc:name" whereValue="Get orders page"/>
  </munit-tools:with-attributes>
  <munit-tools:then-call flow="orders-page-answer"/>
</munit-tools:mock-when>

<flow name="orders-page-answer">
  <set-payload value="#[output application/json --- {page: vars.pageCounter}]"/>
</flow>
```

The `mock-when` goes in `munit:behavior` as usual; the answer flow is a normal flow at the top level of the suite file, outside `munit:test`. Use it to return the next page of a paged API, so a test can follow the paging loop to its end.

Do not use `then-call` for a processor inside an error handler. Measured on Mule 4.9.22 with MUnit 3.7.5: the mocked processor failed with `MULE:UNKNOWN`, also when the answer flow did nothing, and the test ended with an error that the application had handled. A mock without `then-return`, with a spy when you need the event, worked.

An answer flow cannot end a sequence with a typed error. Measured on Mule 4.9.9 with MUnit 3.4.0, in a loop that must get a record and then an empty `kafka:consume` poll (`KAFKA:NOT_FOUND`):

- `raise-error type="KAFKA:NOT_FOUND"` in the answer flow stops the application start: "Cannot use error type 'KAFKA:NOT_FOUND': namespace already exists". `raise-error` refuses a connector namespace; an application namespace such as `APP` works, and so does a core `MULE` type such as `MULE:RETRY_EXHAUSTED` (measured).
- A typed error of the answer flow loses its type: `raise-error type="APP:TOPIC_EMPTY"` and a mocked `kafka:consume` with `typeId="KAFKA:NOT_FOUND"` both reached the flow under test as `MULE:UNKNOWN`. A DataWeave error in the answer flow arrived as `MULE:EXPRESSION` (Mule 4.9.22, MUnit 3.7.5), so check the answer flow before you look for that error in the application.

So test each answer in its own test: one test where the mock returns a record, and one where `then-return` gives the error (see "Errors" below). Do not change the application, for example with an `error-mapping`, only to make a sequence test possible.

### A list of messages

`email:list-imap`, `email:list-pop3`, `sftp:list` and `file:list` return a list of messages (`mule_schema.py describe` says so). Inside `foreach`, the fields of a message stand in `attributes`. A mock that returns `[{payload: ..., attributes: ...}]` gives plain objects: there the fields stand in `payload.attributes`, so the test passes with a flow that is wrong for the real operation. Let `then-call` run a flow that builds messages. Measured on Mule 4.9.22 with MUnit 3.7.5: the loops then gave the same result as with the real `file:list`.

```xml
<munit-tools:mock-when processor="file:list">
  <munit-tools:then-call flow="files-as-messages"/>
</munit-tools:mock-when>

<flow name="files-as-messages">
  <set-payload value="#[output application/java --- [{payload: 'aaa', attributes: {fileName: 'a.txt'}}]]"/>
  <parallel-foreach>
    <ee:transform>
      <ee:message>
        <ee:set-payload><![CDATA[%dw 2.0
output application/java
---
payload.payload]]></ee:set-payload>
        <ee:set-attributes><![CDATA[%dw 2.0
output application/java
---
payload.attributes]]></ee:set-attributes>
      </ee:message>
    </ee:transform>
  </parallel-foreach>
</flow>
```

### Errors

```xml
<munit-tools:then-return>
  <munit-tools:error typeId="HTTP:NOT_FOUND"/>
</munit-tools:then-return>
```

For an `http:request`, return the error the connector raises, not the application's own type. The `error-mapping` of an `http:request` still applies to a mocked error. Measured: with `<error-mapping sourceType="HTTP:NOT_FOUND" targetType="APP:ORDER_NOT_FOUND"/>` on the request, the test received `APP:ORDER_NOT_FOUND`. A test that expected `HTTP:NOT_FOUND` failed (`expected:<[HTTP:]NOT_FOUND> but was:<[APP:ORDER_]NOT_FOUND>`). So a mocked error also tests the mapping of an `http:request`, with one exception: when the last of several mappings is for `ANY`, the mocked error gets its specific type, and a real error gets the type of the last mapping (Mule 4.9.22; `mule_lint.py` reports it as `error-mapping-lost`).

This did not hold for `os:retrieve`. Measured on Mule 4.9.22 with MUnit 3.7.5: with `<error-mapping sourceType="OS:KEY_NOT_FOUND" targetType="APP:MAPPED"/>` on an `os:retrieve`, a mock with `typeId="OS:KEY_NOT_FOUND"` gave `OS:KEY_NOT_FOUND`, and the real operation gave `APP:MAPPED`. MUnit's code (3.7.5) names only `http:request` for this, so expect the same for every other connector (not measured). For another connector, let the mock return the mapped type, and do not change the application. Such a test does not check the mapping itself: compare its `sourceType` with the connector's error types.

Three limits, measured:

- **A type the connector does not declare is not a mock of it.** The HTTP connector has no `HTTP:CONFLICT` (see the mule-flows error-handling reference). A mock with `typeId="HTTP:CONFLICT"` raised `MULE:UNKNOWN` with a `java.util.NoSuchElementException` cause. Do not change the application to handle what such a mock raises.
- **`typeId` and `cause` cannot stand together** in one `munit-tools:error`. With an exception as the cause the test ends with "The attributes typeId and cause are mutually exclusive", with a text with "Unable to convert"; only `#[null]` is accepted. With `typeId` alone `error.description` is empty; with an exception as `cause` alone the text arrives and the error type is `MULE:UNKNOWN` (measured on Mule 4.9.22 with MUnit 3.7.5).
- **An error mocked with `typeId` has no `errorMessage`.** With `typeId="HTTP:NOT_FOUND"`, `error.errorMessage` was empty, also when the `then-return` had `<munit-tools:attributes value="#[{statusCode: 409}]"/>`. A handler that reads `error.errorMessage.attributes.statusCode` or the error body cannot be reached this way. Test it with a stub that answers with that status (see "One test without a mock" below), or make the flow branch on the status code, so that a normal mocked response with `statusCode` in its attributes reaches the branch.

Do not mock `apikit:router`. The test then skips the routing, the request validation of the specification and the status the router sets, such as 204, and the mocked answer can show a response shape that the API never sends.

### Calls whose response is not used

A mock without `then-return` leaves the event unchanged. A real `http:request` without `target` replaces the payload and the attributes with the response. Measured on Mule 4.9.22 with MUnit 3.7.5: after a notification call, the next step read `ack` from the real request and the old payload with the mock, so a flow that loses its data there passes the test. Use a mock without `then-return` only when the request has a `target`, or when nothing after it reads the payload or the attributes. Otherwise return a payload that differs from the one before the call.

## spy

A spy runs processors right before or after a processor, without changing it. Use it to see what a processor receives, for example the payload a transformation produced. Store the value in the spy and assert it in `munit:validation`:

```xml
<munit-tools:spy processor="set-payload">
  <munit-tools:with-attributes>
    <munit-tools:with-attribute attributeName="doc:name" whereValue="Done"/>
  </munit-tools:with-attributes>
  <munit-tools:before-call>
    <munit-tools:store key="done-input">
      <munit-tools:value>#[payload]</munit-tools:value>
    </munit-tools:store>
  </munit-tools:before-call>
</munit-tools:spy>
```

```xml
<munit:validation>
  <munit-tools:retrieve key="done-input" target="doneInput"/>
  <munit-tools:assert-that expression="#[vars.doneInput]" is="#[MunitTools::equalTo('original')]"/>
</munit:validation>
```

**Do not assert inside the spy.** The error handler of the flow also takes the assertion error. With `on-error-continue type="ANY"` in the flow, a test with a wrong assertion in `before-call` passed, also with a `verify-call`; without a handler, or with one for `HTTP:CONNECTIVITY`, it failed (measured on Mule Kernel 4.9.22 with MUnit 3.7.5, each case alone in a suite).

`munit-tools:after-call` checks the state after the processor ran without an error. When the processor failed, MUnit skipped the assertions in `after-call`, and the test passed (Mule 4.9.22, MUnit 3.7.5).

**Set the event after the spy.** `munit-tools:spy` sets the payload and the attributes of the test's event to `null`; only the variables stay. Measured on Mule 4.9.9 with MUnit 3.4.0 and on Mule 4.9.22 with MUnit 3.7.5: with `munit:set-event` before the spy, in `munit:behavior` or in `munit:execution`, the flow got `null` for `payload` and `attributes.uriParams.id`. A `mock-when` after `munit:set-event` changed nothing. So put `munit:set-event` in `munit:execution`, right before the `flow-ref`. `mule_lint.py` and `munit_run.py` warn about it (`event-before-spy`).

A spy sees the event, not the parameters of the processor. In the `before-call` of an `http:request`, it cannot see the headers or the body that the request builds in `http:headers` and `http:body`. Check those with a stub (see "One test without a mock").

Put a spy where the checked property could still break. A check that the payload holds no secret, placed before a logging step in an error handler, cannot fail when the handler first replaces the payload with an error body. Put it in the `before-call` of the outbound request instead, where the payload could still hold the secret.

## verify-call

`verify-call` checks how often a processor ran. It works whether or not the processor is mocked.

```xml
<munit-tools:verify-call processor="http:request" times="1">
  <munit-tools:with-attributes>
    <munit-tools:with-attribute attributeName="doc:name" whereValue="Send notification"/>
  </munit-tools:with-attributes>
</munit-tools:verify-call>
```

- `times="0"` checks that a call did not happen, for example that a cancelled order sends no notification. Right after a `vm:publish` it proves nothing, because the flow behind the queue runs on its own; MUnit waits for an `async` scope of the flow. An error inside `async` does not fail the test, so check its effect.
- `atLeast` and `atMost` give a range (measured with MUnit 3.4.0 and 3.7.5, although the documentation calls them mutually exclusive).
- A wrong count fails the test: `On http:request. Expected 2 but got 1 calls`.
- Every attribute of the matcher must equal the processor's attribute exactly. Measured with MUnit 3.7.5: a prefix, a suffix or a regular expression of `doc:name` matched nothing, and the right `doc:id` together with a wrong `doc:name` matched nothing. `#['Log one']` matched like `Log one`. A `doc:id` that two processors share counted both (`Expected 1 but got 2 calls`).
- MUnit compares a parameter with `whereValue` by `equals` (its code). Measured on Mule 4.9.22 with MUnit 3.7.5: `topic`, `path`, `method`, an object for `queryParams` and the `key` of `os:store` matched. The key and the message of `kafka:publish` and the value of `os:store` never matched, and a matcher such as `notNullValue()` matched nothing, also for `queryParams`. The `emailId` of `email:mark-as-read` matched only as a Long, `#[7 as Number {class: 'java.lang.Long'}]`, not as `#[7]` or `7` (Email connector 1.8.0). To check a published record, store it in the `before-call` of a spy on the `kafka:publish` and assert it in `munit:validation` (see "spy" above). Compare a binary payload as `#[output application/java --- payload as String {encoding: 'UTF-8'}]`: without `output application/java`, the value stayed binary and the right record failed the test (Mule 4.9.22, MUnit 3.7.5). The spy sees the payload and the variables, but not a message or a key that the operation builds with its own expression: say in your answer that no test checks such an expression.
- A matcher with only `doc:name` does not notice a request that goes to the wrong system. When the application has more than one `http:request-config`, add `<munit-tools:with-attribute attributeName="config-ref" whereValue="orders-sys"/>` to the `verify-call`. Measured on Mule 4.9.22 with MUnit 3.7.5: the right name matched, also in a `mock-when`, and another name failed `times="1"`.
- A matcher that matches nothing fails `times="1"` and `atLeast="1"`, but passes `times="0"` without checking anything. A `spy` that matches nothing never runs its processors. `munit_run.py` warns about such a `mock-when`, `spy` or `verify-call`.

## One test without a mock

A mocked `http:request` never sends anything, so a test with a mock does not prove the request itself: the path that the configuration's `basePath` and the operation's `path` make together, a URL built by an expression, a header read from a secure property, or the headers that must not be sent. For an outbound HTTP connection, you can add one test per operation that sends the real request to a stub flow in the suite. This needs no change in `pom.xml` when the application reads host, port and protocol from properties: parameters of the suite replace them. Keep the mocked tests: the stub test is an extra test, not a replacement.

```xml
<munit:config name="get-order-request-suite.xml">
  <munit:parameterizations><munit:parameterization name="stub"><munit:parameters>
    <munit:parameter propertyName="orders.sys.protocol" value="HTTP"/>
    <munit:parameter propertyName="orders.sys.host" value="localhost"/>
    <munit:parameter propertyName="orders.sys.port" value="18091"/>
  </munit:parameters></munit:parameterization></munit:parameterizations>
</munit:config>

<http:listener-config name="orders-sys-stub-listener">
  <http:listener-connection host="localhost" port="${orders.sys.port}"/>
</http:listener-config>

<flow name="orders-sys-stub">
  <http:listener config-ref="orders-sys-stub-listener" path="/api/v1/orders/{orderId}">
    <http:response statusCode="#[vars.stubStatus]"/>
  </http:listener>
  <set-variable variableName="stubStatus"
                value="#[output application/java --- if ((attributes.headers.'x-api-key' == 'test-key') and (attributes.uriParams.orderId == 'A1')) 200 else 401]"/>
  <set-payload value="#[output application/json --- {id: attributes.uriParams.orderId, total: 10}]"/>
</flow>
```

- The stub answers an error unless the request is right, so a passing test proves the path, the headers and the body that the stub checks.
- The parameters point the application's request configuration at the stub: host `localhost`, the stub's port, and protocol `HTTP`, because this stub listener has no TLS. When the application has no property for the protocol and names none, leave that parameter out. The other way is the test environment's property file with the stub's port in the dynamic ports of `pom.xml` (`<dynamicPort>orders.sys.port</dynamicPort>`), when the task allows that change.
- Write the port as a fixed number that no other suite of the project and no local program uses, not as `${...}`. In a run of all suites, the other suites see the same parameter values (measured with MUnit 3.7.5), so give two suites that use a stub for the same system the same values, and run all suites.
- Only when the request configuration has a `tlsContext`: the protocol must stay `HTTPS`, and the stub needs a certificate. Read "Which way fits" in [existing-behaviour.md](existing-behaviour.md) for that case.
- Enable the stub flow in the test with `munit:enable-flow-source`, next to the flows under test.
- One stub flow can serve several operations: route on the path or on the header that selects the operation. Header names arrive in lower case, such as `attributes.headers.soapaction` (measured; `attributes.headers.SOAPAction` matched too).
- To fail one operation while the others succeed, let the stub answer an error status for that operation only. Measured: two operations went through one shared `http:request` in a sub-flow, and the stub answered 500 only for the second one. The first operation succeeded. The second one, inside `until-successful` with `maxRetries="1"`, ended with `MULE:RETRY_EXHAUSTED` after 2 attempts (`verify-call` counted 3 calls). One `mock-when` on `doc:name` matches every call of the shared `http:request`. When the request takes its `path` from an expression, a mock can separate the calls: measured on Mule 4.9.22 with MUnit 3.7.5, two mocks that also matched `attributeName="path"` with `/a` and with `/b` gave the first call a payload and the second one an error. When the calls differ only in a header or the body, use the stub. The other way is to call the flow that holds that one call, or its retry scope, directly with `flow-ref`, with the shared request mocked to return the error. Calling only the shared sub-flow skips the retry scope of the caller.
- The status expression starts with `output application/java ---`, as above. Without it, an expression that reads `attributes` and a JSON body fails with "Unable to infer a output media type", so the stub does not answer as planned.
- Compute the stub's status in its own step, as above. Inside one `ee:transform`, a variable script reads the incoming payload, not the payload the transform builds.
- As for any test you are not sure about, you can check that it fails for a wrong request: in a copy of the project outside it, change one value the stub expects and run the test alone there with `--project` set to the copy. Never make that change in the project itself (see the skill's step on tests that can fail).
