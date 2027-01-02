# Tests that record what an application does today

Use this page when the user asks to record what a flow does before it changes, or when they agree to it in the plan of a larger rework. The tests record the present behaviour, right or wrong, so that a later failure shows what your change did. Measured on Mule 4.9.22 with MUnit 3.7.5 on a sample application with an HTTP API, a scheduler and a Kafka listener (probe `existing-behaviour`).

## Before you write

1. **Limit the scope.** Take the flows that the change touches and the flows that call them. Do not test the whole application.
2. **Check that the application starts.** `project_check.py --project . --start <env>` of the `mule-project` skill starts it without tests. The tests also need the MUnit setup in `pom.xml` and a property file for the test environment, with plain test values for secrets. When these are missing, propose them to the user first. Do not change `src/main/mule` to make a flow testable before its behaviour is recorded.
3. **Write down the list of cases before the first test:** the main path; each branch; an error reply from each called system, once for each way in which the error handlers treat it; one case through each flow that calls the flow you will change (search `src/main/mule` for a `flow-ref` with its name, and call that flow with `flow-ref`); and the inputs at the edges (a missing field, an empty list, a value of the wrong type). Change the flow only when every case on the list has a test that passes. Read the real shape of each reply from the contract or the code. Never copy production data into a test file.
4. **Give a flow its input in the format in which it arrives.** For a sub-flow, look up what the calling flow gives it. When that is XML, the test data is an XML file and the event reads it with `<munit:payload value="#[MunitTools::getResourceAsString('testdata/order.xml')]" mediaType="application/xml"/>`. The same data as JSON, or XML read with `readUrl` alone, gave other values: `payload.order.*item` returned one item in place of two, and the attributes were `null` (measured on Mule 4.9.22 with MUnit 3.7.5). The recording would then keep a result that the application never produces.

## The recording is complete when

- every call that leaves these flows is in the recorded list: each `http:request` with its method, path, body and the headers that the flow sets, each publish, each database or file write, each commit and stored value;
- a header or a field that is sent only under a condition, such as `if (!isEmpty(vars.orderId))`, was sent in one case: set the variable that it needs;
- every system that the flows call answers with an error, once for each way in which the error handlers treat it, such as an error that is tried again and one that goes to a dead-letter topic;
- a flow that maps or sends a list gets a list with two different items;
- one case goes through each flow that calls the flow you will change;
- every branch ran. When coverage is on, `coverage.uncovered` of a run of all suites lists the processors that no test reached; it cannot show an `if` inside a script or a `choice` without `otherwise` that no case skipped;
- your answer names each outbound call as recorded or not recorded, with the reason. Only a limit that this page describes, or a command that was refused, is a reason. When a case is missing only because you did not write it, the recording is not complete: write it now.

A suite that checks only the reply is not enough. In trials on real applications, suites whose mock matched only the `doc:name` of the request noticed none of five planted changes in it: method, path, the type of a field, a missing field and a missing header.

## Record what leaves, not only the result

A scheduler or a Kafka flow often ends with a payload that says nothing. Its behaviour is what it sends and stores: requests, published records, commits, watermarks. Keep these in one list, in the order in which they leave, in MUnit's own storage, which needs no connector:

```xml
<sub-flow name="record">
  <munit-tools:retrieve key="calls" target="calls"/>
  <munit-tools:store key="calls"><munit-tools:value>#[output application/java --- vars.calls + vars.record]</munit-tools:value></munit-tools:store>
</sub-flow>

<sub-flow name="record-change">
  <set-variable variableName="record" value="#[output application/java --- {call: 'publish order-changes', payload: payload}]"/>
  <flow-ref name="record"/>
</sub-flow>
```

Start the list in the `munit:behavior` of every test: `<munit-tools:store key="calls"><munit-tools:value>#[[]]</munit-tools:value></munit-tools:store>`. Record a binary payload as text: `payload as String {encoding: 'UTF-8'}`. Without the start value, `munit-tools:retrieve` raises `MUNIT-TOOLS:MISSING_KEY`. After the flow, read the list with `<munit-tools:retrieve key="calls" target="calls"/>`.

- **HTTP requests:** send them to a stub flow in the suite, because a mock does not show what was sent. First read the `http:request-connection` of the application and choose one of the three ways at the end of "A suite for an HTTP call" below. A mock is only for the third way; say in your answer which attribute of the connection made it necessary.
- **Other operations,** such as `kafka:publish` or `kafka:commit`: mock the operation, and add a `spy` with the same attributes whose `before-call` calls the recording sub-flow. A mock without `then-return` fits only when no later step reads the result. For an operation such as `db:insert` or `sftp:read`, return what the real one returns ([mocking.md](mocking.md)).

  ```xml
  <munit-tools:spy processor="kafka:publish">
    <munit-tools:with-attributes><munit-tools:with-attribute attributeName="doc:name" whereValue="Publish change"/></munit-tools:with-attributes>
    <munit-tools:before-call><flow-ref name="record-change"/></munit-tools:before-call>
  </munit-tools:spy>
  ```

- **Do not record with `then-call`.** Inside an error handler, a mock with `then-call` failed with `MULE:UNKNOWN`, also when its answer flow did nothing, so a dead-letter publish looked broken. The spy worked there and in the normal flow.
- **Record the variables too.** When the key, the topic or a header of a publish reads a variable, add that variable to the record: the spy sees it, for example `{call: 'publish order-changes', payload: payload, correlationId: vars.correlationId}`.
- **What a spy cannot see.** It gets the event, not the parameters. When the operation sends `#[payload]` or a variable, the record is complete. When `kafka:message`, a key or `os:value` has its own expression, the test does not see a change in it. `verify-call` does not match such values either ([mocking.md](mocking.md)). Name each of these expressions in your answer as not covered. When the change touches one, record everything else first. Then, with the user's agreement, move the expression into a new variable before the operation (`<set-variable variableName="changeKey" .../>`, `key="#[vars.changeKey]"`), check that the recorded tests still pass, and record the variable too. In the sample application, the suite then noticed a changed key. Do not move it into the payload, which later steps can read.
- **Parallel scopes:** in `parallel-foreach` the list loses calls: measured, 4 of 30 stayed. In `scatter-gather` it was the same: 30 and 32 of 80 calls stayed in two runs with eight routes. Store each call under a key of its own there, such as `key="#['call-' ++ payload.id]"`, and compare them one by one (30 of 30).
- **Object stores of the application:** do not mock them. Clear them in `munit:behavior`, store a start value when the case needs one, and read the stored value after the flow.

### A suite for an HTTP call

Copy this suite and change the names, the properties and the answers. It needs no change in `pom.xml`, in a property file or in `src/main`. The application has a `book-shipment` flow that sends a `POST` to the system `shipping`:

```xml
<munit:config name="book-shipment-suite.xml">
  <munit:parameterizations><munit:parameterization name="stub"><munit:parameters>
    <munit:parameter propertyName="shipping.protocol" value="HTTP"/>
    <munit:parameter propertyName="shipping.host" value="localhost"/>
    <munit:parameter propertyName="shipping.port" value="18091"/>
  </munit:parameters></munit:parameterization></munit:parameterizations>
</munit:config>
<http:listener-config name="shipping-stub"><http:listener-connection host="localhost" port="${shipping.port}"/></http:listener-config>

<flow name="shipping-stub-flow">
  <http:listener config-ref="shipping-stub" path="/*"><http:response statusCode="#[vars.answer.status]"/></http:listener>
  <munit-tools:retrieve key="calls" target="calls"/>
  <munit-tools:store key="calls"><munit-tools:value>#[output application/java --- vars.calls + {
    call: attributes.method ++ ' ' ++ attributes.requestUri,
    headers: attributes.headers filterObject ((value, name) -> ['x-api-key'] contains lower(name as String)),
    body: if ((payload.^mimeType default '') contains 'xml') payload.^raw as String else payload}]</munit-tools:value></munit-tools:store>
  <munit-tools:retrieve key="answer" target="answer"/>
  <set-payload value="#[output application/json --- vars.answer.body]"/>
</flow>

<munit:test name="book-shipment-two-parcels" description="Recorded: the request to shipping and the reply">
  <munit:enable-flow-sources><munit:enable-flow-source value="shipping-stub-flow"/></munit:enable-flow-sources>
  <munit:behavior>
    <munit-tools:store key="calls"><munit-tools:value>#[[]]</munit-tools:value></munit-tools:store>
    <munit-tools:store key="answer"><munit-tools:value>#[output application/java --- {status: 200, body: {number: 'S1'}}]</munit-tools:value></munit-tools:store>
  </munit:behavior>
  <munit:execution>
    <munit:set-event><munit:payload value="#[output application/json --- {id: 'A1', parcels: [{kg: 2}, {kg: 3.5}]}]"/></munit:set-event>
    <flow-ref name="book-shipment"/>
    <munit-tools:retrieve key="calls" target="calls"/>
  </munit:execution>
  <munit:validation>
    <munit-tools:assert-equals actual="#[output application/json --- {reply: payload, calls: vars.calls}]" expected="#['SHOW']"/>
  </munit:validation>
</munit:test>

<munit:test name="book-shipment-shipping-down" description="Recorded: shipping answers 503">
  <munit:enable-flow-sources><munit:enable-flow-source value="shipping-stub-flow"/></munit:enable-flow-sources>
  <munit:behavior>
    <munit-tools:store key="calls"><munit-tools:value>#[[]]</munit-tools:value></munit-tools:store>
    <munit-tools:store key="answer"><munit-tools:value>#[output application/java --- {status: 503, body: {message: 'down'}}]</munit-tools:value></munit-tools:store>
  </munit:behavior>
  <munit:execution>
    <munit:set-event><munit:payload value="#[output application/json --- {id: 'A1', parcels: [{kg: 2}]}]"/></munit:set-event>
    <set-variable variableName="result" value="no error"/>
    <try>
      <flow-ref name="book-shipment"/>
      <error-handler><on-error-continue type="ANY">
        <set-variable variableName="result" value="#[error.errorType.namespace ++ ':' ++ error.errorType.identifier]"/>
      </on-error-continue></error-handler>
    </try>
    <munit-tools:retrieve key="calls" target="calls"/>
  </munit:execution>
  <munit:validation>
    <munit-tools:assert-equals actual="#[output application/json --- {result: vars.result, reply: payload, calls: vars.calls}]" expected="#['SHOW']"/>
  </munit:validation>
</munit:test>
```

- **Namespaces:** the root element needs `http`, `munit` and `munit-tools`, and `tls` for the second way below.
- **The body:** XML is recorded as text, because as a Java value it loses repeated elements and attributes. An empty list is recorded as `[]` and a request without a body as an empty text.
- **The parameters** replace protocol, host and port of the application's request configuration. Measured on Mule 4.9.9 with MUnit 3.4.0 and on Mule 4.9.22 with MUnit 3.7.5, also with `HTTPS` in the property file. They do not stay in their suite: in a run of all suites, the other suites saw the same values (measured with MUnit 3.7.5). That does no harm to suites that mock this request. When two suites use a stub for the same system, give both the same values. Run all suites before you change the flow; when another suite breaks, tell the user: `<clearParameters>true</clearParameters>` in the configuration of the `munit-maven-plugin` kept the values apart, but it changes `pom.xml`.
- **The port** is a fixed number in the parameter. Take one that no other suite of the project and no local program uses. When the suite also calls a listener of the application, give that port as a parameter too. Write values, not `${...}`, into the parameters: with MUnit 3.7.5, a parameter that named a `munit:dynamic-port` worked when the suite ran alone, but the application did not start for the suites after it (`Couldn't find configuration property value`). `munit:dynamic-port` does not help here either: in a suite with parameters, the listener still opened the port from the property file (443 with MUnit 3.7.5, 8081 with 3.4.0).
- **The headers:** name every header that the flow sets in the `contains` list, in lower case: they arrive like that (measured: `X-Mixed-Case` arrived as `x-mixed-case`). Set the variables that they need in `munit:set-event`.
- **OAuth client credentials:** set the token address to the stub too (`http://localhost:18091/token`), give test values for the client ID and the secret, and add a flow with `config-ref="shipping-stub"` and `path="/token"` that answers `{access_token: 't', token_type: 'Bearer', expires_in: 3600}`. Enable it in every test. Measured on Mule 4.9.9 with MUnit 3.4.0.
- **Several systems:** one stub flow per system, each with its own path or port. When the flows call one system several times, give the answers as a list and take the next one, or choose the answer by the path.

Which way fits depends on the `http:request-connection` of the application:

1. **No `tlsContext`, `protocol` is a property or missing** (missing means HTTP), and host and port are properties: the suite above. Without a protocol property, leave that parameter out.
2. **It has a `tlsContext` whose trust store is `insecure="true"`,** and host and port are properties: the protocol must stay `HTTPS`, or the application does not start (`TlsContext cannot be configured with protocol HTTP`, measured). Leave the protocol parameter out and give the stub a certificate. Create it once with `keytool -genkeypair -alias stub -keyalg RSA -validity 3650 -dname CN=localhost -storetype PKCS12 -keystore src/test/resources/stub.p12 -storepass changeit`, and change the listener of the stub (measured on Mule 4.9.22 with MUnit 3.7.5):

   ```xml
   <http:listener-config name="customs-stub">
     <http:listener-connection protocol="HTTPS" host="localhost" port="${customs.port}">
       <tls:context><tls:key-store type="pkcs12" path="stub.p12" password="changeit" keyPassword="changeit"/></tls:context>
     </http:listener-connection>
   </http:listener-config>
   ```

3. **Everything else,** such as a host written into the configuration, no property for the port, or a trust store that does not accept the stub's certificate: a mock on the `doc:name`, a spy that records the body, and a `verify-call` for the method and the path. Keep the method and the path out of the mock: when a mock does not match, the real request is sent.

   ```xml
   <munit-tools:mock-when processor="http:request">
     <munit-tools:with-attributes><munit-tools:with-attribute attributeName="doc:name" whereValue="Declare parcel"/></munit-tools:with-attributes>
     <munit-tools:then-return><munit-tools:payload value="#[output application/json --- {accepted: true}]" mediaType="application/json"/></munit-tools:then-return>
   </munit-tools:mock-when>
   <munit-tools:spy processor="http:request">
     <munit-tools:with-attributes><munit-tools:with-attribute attributeName="doc:name" whereValue="Declare parcel"/></munit-tools:with-attributes>
     <munit-tools:before-call><flow-ref name="record-declaration"/></munit-tools:before-call>
   </munit-tools:spy>
   ```

   In `munit:validation`, next to the assertion:

   ```xml
   <munit-tools:verify-call processor="http:request" times="1">
     <munit-tools:with-attributes>
       <munit-tools:with-attribute attributeName="doc:name" whereValue="Declare parcel"/>
       <munit-tools:with-attribute attributeName="method" whereValue="POST"/>
       <munit-tools:with-attribute attributeName="path" whereValue="/declarations"/>
     </munit-tools:with-attributes>
   </munit-tools:verify-call>
   ```

   `record-declaration` is a sub-flow like `record-change` above; record an XML payload with `write(payload, 'application/xml')`. For a request with a `target`, let the mock return a variable, not a payload ([mocking.md](mocking.md)). Name in your answer what this way does not record: the headers, a body that the request builds in `http:body`, the values of `http:uri-params` (the path is compared as it is written, such as `/orders/{id}`) and `http:query-params`.

## Read the values from a first run

Compare everything of one case in **one** assertion against a placeholder. The first failed assertion ends a test, so several of them need several runs.

```xml
<munit-tools:assert-equals actual="#[output application/json --- {status: attributes.statusCode, reply: payload, calls: vars.calls}]" expected="#['SHOW']"/>
```

Keep `output application/json` in the expression: a Java value is printed with the class of every field, and a binary one in Base64. For a reply in XML, compare `#[output application/json --- {reply: write(payload, 'application/xml')}]`: as JSON it loses its attributes, and `write(...)` as the whole expression fails with "Trying to output non-whitespace characters outside main element tree".

Run the suite. Each finding of `munit_run.py` shows the actual value after `but:`. Read it critically: when a field that the script maps is missing, check your test data first. Then copy it, up to the last ` as Object {encoding`, without a change into a file of its own, and compare with that file. The printed value is DataWeave, so nothing needs escaping:

```xml
expected="#[readUrl('classpath://testdata/existing-behaviour/create-order-standard.dwl', 'application/dw')]"
```

From then on, a failure names the place and both values, for example `Expected: 24 ... but: 29 at (root).calls[1].body.amount`.

When a value is long, the message says that it is cut; the whole value is in the file that `log` names.

Values that change on every run (`uuid()`, `now()`, a generated number) need a fixed text, also inside lists. Replace a value only when it has the right form, so that a value that turns into `null` still fails the test:

```
import mapLeafValues from dw::util::Tree
output application/json
---
payload mapLeafValues ((value, path) ->
  if (['createdAt', 'checkedAt'] contains (path[-1].selector as String))
    (if (value is String and (value matches /\d{4}-\d\d-\d\dT.*/)) '<time>' else value)
  else value)
```

## Entries

- **HTTP:** call the listener when status codes, headers or error replies matter, otherwise the implementation flow.
- **Scheduler:** call the flow with `flow-ref`. Record a first run, a later run with a stored watermark, and a run without data.
- **Kafka listener:** call the flow with `flow-ref`, a binary payload and the attributes the flow reads. Record a normal end, an error that a handler takes and an error that leaves the flow, with the commits of each. For an error that leaves the flow, put the `flow-ref` in a `try` with an `on-error-continue` and record the error type, as in the suite above: with `expectedErrorType` the validation does not run. Redelivery does not happen in such a test ([mocking.md](mocking.md)).
- **Batch job:** test the flows that the steps call. Tell the user about logic that sits directly in a step.

## Before and after the change

1. **Check that the tests can fail.** In a copy of the project, change one mapping, one branch condition and one outbound value, and run the suite there. A change that no test notices needs another case. Coverage does not show this: the recorded suite of the sample application covered 100 percent. It failed for 12 of 14 planted changes and missed the two in a Kafka message expression and a Kafka key.
2. **Behaviour that looks wrong stays in the test.** Say so in the `description` of the test and tell the user. Do not repair it in the same change.
3. **After the change, only the cases that the task means to change may fail.** Read each failure, update those expected values on purpose, and list them in your answer. Any other failure is a break: fix the application, not the test.
