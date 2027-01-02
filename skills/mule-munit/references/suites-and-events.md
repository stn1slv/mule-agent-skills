# Suites, tests and events

Measured on Mule 4.9.9 with MUnit 3.4.0, and again with MUnit 3.7.5 on Mule 4.9.9 and 4.9.22 with the same results. The examples test this application flow, which reads an order from a system API and returns two of its fields:

```xml
<flow name="get-order-flow">
  <set-variable variableName="orderId" value="#[attributes.uriParams.orderId]" doc:name="Set order ID"/>
  <flow-ref name="fetch-order" target="order" doc:name="Fetch order"/>
  <choice doc:name="Cancelled?">
    <when expression="#[vars.order.status == 'CANCELLED']">
      <raise-error type="APP:ORDER_CANCELLED" description="The order is cancelled."/>
    </when>
  </choice>
  <ee:transform doc:name="Build response">...{id: vars.order.id, total: vars.order.total}...</ee:transform>
  <error-handler>
    <on-error-propagate type="APP:ORDER_CANCELLED">
      <set-variable variableName="httpStatus" value="409"/>
      <set-payload value='#[output application/json --- {title: "Order cancelled", status: 409}]'/>
    </on-error-propagate>
  </error-handler>
</flow>

<sub-flow name="fetch-order">
  <http:request method="GET" config-ref="orders-sys-config" path="/orders/{orderId}" doc:name="Get order from system">
    <error-mapping sourceType="HTTP:NOT_FOUND" targetType="APP:ORDER_NOT_FOUND"/>
    <http:uri-params><![CDATA[#[import encodeURIComponent from dw::core::URL --- {orderId: encodeURIComponent(vars.orderId)}]]]></http:uri-params>
  </http:request>
</sub-flow>
```

## The suite file

A suite is a Mule configuration file in `src/test/munit` whose name ends with the suffix from the conventions (`-suite.xml` by default). `munit:config` names it; use the file name.

```xml
<?xml version="1.0" encoding="UTF-8"?>
<mule xmlns="http://www.mulesoft.org/schema/mule/core" xmlns:munit="http://www.mulesoft.org/schema/mule/munit"
 xmlns:munit-tools="http://www.mulesoft.org/schema/mule/munit-tools" xmlns:doc="http://www.mulesoft.org/schema/mule/documentation"
 xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
 xsi:schemaLocation="http://www.mulesoft.org/schema/mule/core http://www.mulesoft.org/schema/mule/core/current/mule.xsd
 http://www.mulesoft.org/schema/mule/munit http://www.mulesoft.org/schema/mule/munit/current/mule-munit.xsd
 http://www.mulesoft.org/schema/mule/munit-tools http://www.mulesoft.org/schema/mule/munit-tools/current/mule-munit-tools.xsd">

  <munit:config name="orders-suite.xml"/>

  <!-- tests -->
</mule>
```

Add the namespace and schema location of every other prefix the suite uses, for example `http` for HTTP entry tests.

Give the global elements of a suite, such as an HTTP request configuration for tests, names that no other suite and no application file uses. The name of a `munit:test` counts too: a test with the name of a flow stopped the start with "Global name ... must be unique" (measured on Mule Kernel 4.9.22), so do not give a test the bare name of its flow. Measured: two suites that both declared `orders-api-client` failed with "Two (or more) configuration elements have been defined with the same global name. Global name 'orders-api-client' must be unique". It appeared only when a test used the configuration: two suites that declared it without using it passed. When the clashing name was in a parameterized suite, the error did not appear.

## Parameterized suites

`munit:parameterizations` belongs in `munit:config` and repeats every test of the suite once per parameterization. Each parameter is read as `${name}`:

```xml
<munit:config name="orders-status-suite.xml">
  <munit:parameterizations>
    <munit:parameterization name="notFound">
      <munit:parameters>
        <munit:parameter propertyName="systemStatus" value="404"/>
        <munit:parameter propertyName="expectedStatus" value="404"/>
      </munit:parameters>
    </munit:parameterization>
    <munit:parameterization name="serverError">
      <munit:parameters>
        <munit:parameter propertyName="systemStatus" value="500"/>
        <munit:parameter propertyName="expectedStatus" value="502"/>
      </munit:parameters>
    </munit:parameterization>
  </munit:parameterizations>
</munit:config>
```

A test then uses, for example, `#[{statusCode: ${systemStatus} as Number}]` in a mock and `#[MunitTools::equalTo(${expectedStatus} as Number)]` in an assertion. This example fits a flow that reads `attributes.statusCode` itself. A mock with only a `statusCode` of 404 raises no error, while a real request with the default response validator raises `HTTP:NOT_FOUND`: measured, the `error-mapping` of the flow above did not run with such a mock, and it ran with `<munit-tools:error typeId="HTTP:NOT_FOUND"/>`. Inside `munit:test`, `munit:parameterizations` is a schema error that stops the whole run (`cvc-complex-type.2.4.a: Invalid content was found starting with element '{"http://www.mulesoft.org/schema/mule/munit":parameterizations}'`). Put the tests that need parameters in their own suite.

### A property with a value that is not the default

A test that runs only with the default of a property also passes when the flow ignores the property. For a value or a list, the simplest way is the property file of the test environment: give the property another value there, for example one more entry in the list, and test that entry. A switch that needs both values goes into a parameterized suite of its own. Its parameters do not stay in that suite: measured on Mule 4.9.22 with MUnit 3.7.5, two suites that expected the default failed after a suite that had set `on`, and MUnit did not run the parameterizations in the order of the file, so a last parameterization with the default does not reliably restore it. `<clearParameters>true</clearParameters>` in the configuration of the `munit-maven-plugin` kept the values apart. It changes `pom.xml`: in an existing project, propose it to the user first.

## The test

```xml
<munit:test name="orders-suite-get-order-flow-open-order" tags="smoke"
            description="An open order returns its ID and total">
  <munit:behavior>
    <munit-tools:mock-when processor="http:request">
      <munit-tools:with-attributes>
        <munit-tools:with-attribute attributeName="doc:name" whereValue="Get order from system"/>
      </munit-tools:with-attributes>
      <munit-tools:then-return>
        <munit-tools:payload value="#[MunitTools::getResourceAsString('testdata/get-order/order-open.json')]" mediaType="application/json"/>
      </munit-tools:then-return>
    </munit-tools:mock-when>
  </munit:behavior>
  <munit:execution>
    <munit:set-event>
      <munit:attributes value="#[{uriParams: {orderId: 'A1'}}]"/>
    </munit:set-event>
    <flow-ref name="get-order-flow"/>
  </munit:execution>
  <munit:validation>
    <munit-tools:assert-that expression="#[payload]" is="#[MunitTools::equalTo({id: 'A1', total: 10})]"/>
  </munit:validation>
</munit:test>
```

- **Name:** the conventions' `test-name` pattern. With the default `{suite}-{flow}-{scenario}`, `{suite}` is the suite file name without `.xml`, so `orders-suite.xml` gives `orders-suite-get-order-flow-open-order`. Names must be unique in the suite.
- **Tags:** from the conventions' `tags` (by default `smoke` for the main path, `error-handling` for error tests).
- **Order:** `munit:enable-flow-sources`, `munit:behavior`, `munit:execution`, `munit:validation`. Each is optional, but another order is a schema error that stops the whole run: `cvc-complex-type.2.4.d: Invalid content was found starting with element 'munit:behavior'` for `munit:behavior` after `munit:validation`, and `cvc-complex-type.2.4.a` with "One of ... is expected" for `munit:behavior` after `munit:execution`.
- **Never** `ignore="true"`: a disabled test hides a failure.
- **Stopped flows:** a flow with `initialState="stopped"` cannot be called with `flow-ref` when all flows start (measured with `--check-all-flows` and `--test` for that test: "Cannot process event as ... is stopped"). In a default run the same call worked. With two or more suites, `--check-all-flows` takes the test results from a normal run, so the test passed there too, unless it was in the first suite, which starts every flow. A passing test does not show that the call works when all flows start. MUnit starts no flow source unless a test enables it, so a scheduler or listener flow can stay started and be called with `flow-ref`; do not stop it only for the tests.
- **Batch jobs:** a flow with `batch:job` does not wait for the job, so a test must wait for `on-complete`, and batch needs the Enterprise runtime. Both are in the mule-flows skill, references/object-store-and-batch.md.

## The event

`munit:set-event` goes in `munit:execution`, right before the `flow-ref`. It is in the `munit` namespace; `munit-tools:set-event` does not exist and is a schema error.

```xml
<munit:set-event>
  <munit:payload value="#[readUrl('classpath://testdata/get-order/request.json', 'application/json')]"/>
  <munit:attributes value="#[{uriParams: {orderId: 'A1'}, queryParams: {expand: 'lines'}}]"/>
  <munit:variables>
    <munit:variable key="correlationId" value="#['test-correlation-id']"/>
  </munit:variables>
</munit:set-event>
```

JSON inside an expression needs plain quotes, `&quot;` in an XML attribute: `#['{&quot;id&quot;: &quot;A1&quot;}']`. Do not escape them: in a DataWeave string in single quotes, `\"` keeps its backslash, so `'{\"id\": \"A1\"}'` is not JSON (measured on Mule 4.9.22 with MUnit 3.7.5, in an attribute and in CDATA). A test that a message without an `id` is refused then passes only because the message cannot be read. `#[output application/json --- {id: 'A1'}]` needs no quotes at all. Do not use `write({id: 'A1'}, 'application/json')` there: it gives the flow a string, and `payload.id` failed with `MULE:EXPRESSION`, also with `mediaType="application/json"` (measured on Mule Kernel 4.9.22).

Write every `value` as an expression (`#[...]`). Use realistic values: a flow that parses an ID or a path breaks on a placeholder such as `{orderId}`. Set the variables the flow reads but does not set itself, such as values a caller or the listener flow normally provides. Set them in `munit:variables`: `munit:set-event` replaces the whole event, so a variable from `munit:behavior` was null in the flow. With `cloneOriginalEvent="true"` it stayed (measured on Mule Kernel 4.9.22 with MUnit 3.7.5).

## State between tests

An Object Store keeps its entries from one test to the next. Measured on Mule Kernel 4.9.22 with MUnit 3.7.5 and Object Store connector 1.3.4: a key stored in one test was there in the next test of the same suite, for every store. With `persistent="true"` and in the default store it was also there in the next suite of the same run. So a test of a counter, a watermark or a duplicate check can pass or fail depending on the order, and MUnit does not use the order of the file: two copies of one project in different folders ran the same tests in a different order. Clear the store before each test:

```xml
<munit:before-test name="orders-suite-clear-store">
  <os:clear objectStore="processed-orders"/>
</munit:before-test>
```

## Test data files

Keep payloads in files under the conventions' `testdata-dir` (by default `src/test/resources/testdata`, read as `classpath://testdata/...`), one folder per flow. There are two ways to load a file, and the media type decides which one works:

| You need | Write |
|---|---|
| The parsed value (object, array) for the event, a variable or an expected value | `#[readUrl('classpath://testdata/get-order/order-open.json', 'application/json')]` with **no** `mediaType` attribute on the element |
| The payload of a mock: the file as text with a media type, as a connector returns it | `#[MunitTools::getResourceAsString('testdata/get-order/order-open.json')]` with `mediaType="application/json"` |

Always give `readUrl` the content type as its second argument (`application/json`, `application/xml`, `application/csv`). Without it, DataWeave reads the file as a DataWeave script. Measured on Mule 4.9.22 with MUnit 3.7.5: plain JSON worked, but `"$5"` in a JSON file failed, `"x $(1+1) y"` became `"x 2 y"` without an error, and XML and CSV files failed.

For an XML payload with attributes or repeated elements, do not use `readUrl` alone: in `munit:payload` it gives Java maps, so two `item` elements became one and the attributes were lost, without an error. `value="#[MunitTools::getResourceAsString('testdata/order.xml')]"` with `mediaType="application/xml"`, or `#[output application/xml --- readUrl('classpath://testdata/order.xml', 'application/xml')]`, kept them (measured on Mule 4.9.22 with MUnit 3.7.5).

Measured: `readUrl(...)` together with the attribute `mediaType="application/json"` fails as soon as the flow reads a field (`'application/json' requires a Stream Compatible content but found ... LinkedHashMap`). `getResourceAsString(...)` returns a String, so in a variable without a `mediaType`, `vars.order.status` fails (`You called the function 'Value Selector' with these arguments: 1: String`). A mock payload without `mediaType` takes the media type of the payload before the call, so the same mock can pass in one test and fail in another ([mocking.md](mocking.md)).

## Small inputs for a mapping

A condition in a mapping, such as "all lines are cancelled", needs several inputs: all lines, some lines, no line. With the functions in a module (`src/main/resources/dw/order.dwl`), one test checks them all, and nothing has to pass a schema:

```xml
<munit:test name="order-suite-status-by-lines">
  <munit:execution>
    <set-variable variableName="result" value="#[import * from dw::order output application/java ---
      [
        '&lt;order cancelled=&quot;true&quot;/>',
        '&lt;order cancelled=&quot;true&quot;>&lt;line void=&quot;true&quot;/>&lt;line void=&quot;false&quot;/>&lt;/order>',
        '&lt;order cancelled=&quot;true&quot;>&lt;line void=&quot;true&quot;/>&lt;line void=&quot;true&quot;/>&lt;/order>'
      ] map ((xml) -> status(read(xml, 'application/xml')))]"/>
  </munit:execution>
  <munit:validation>
    <munit-tools:assert-equals actual="#[vars.result]" expected="#[output application/java --- ['CANCELED', 'CANCELED', 'VOIDED']]"/>
  </munit:validation>
</munit:test>
```

When a row is wrong, the message names its position: `Expected: "CANCELED" ... but: "VOIDED" ... at (root)[1]`, counted from 0. Such a test runs no flow, so it adds no coverage, and it does not test how the flow calls the module: keep one or two tests with a complete message.

For a script in a transform, send the small input through the sub-flow and mock the validation: `<munit-tools:mock-when processor="xml-module:validate-schema"/>`, or `json:validate-schema`. Measured on Mule 4.9.9 with MUnit 3.4.0: with this mock a message with two elements reached the mapping, and without it the validation refused the message.

## Tests through HTTP

Test through the listener when the behaviour is in the listener or the router: status codes, headers, error responses. The test starts the listener flow, calls it with an HTTP request and accepts every status so it can assert error responses:

```xml
<http:request-config name="orders-api-client">
  <http:request-connection host="localhost" port="${http.port}"/>
</http:request-config>

<munit:test name="orders-suite-orders-api-main-cancelled-order" tags="error-handling">
  <munit:enable-flow-sources>
    <munit:enable-flow-source value="orders-api-main"/>
  </munit:enable-flow-sources>
  <munit:behavior>
    <munit-tools:mock-when processor="http:request">
      <munit-tools:with-attributes>
        <munit-tools:with-attribute attributeName="doc:name" whereValue="Get order from system"/>
      </munit-tools:with-attributes>
      <munit-tools:then-return>
        <munit-tools:payload value="#[MunitTools::getResourceAsString('testdata/get-order/order-cancelled.json')]" mediaType="application/json"/>
      </munit-tools:then-return>
    </munit-tools:mock-when>
  </munit:behavior>
  <munit:execution>
    <http:request config-ref="orders-api-client" method="GET" path="/api/orders/A1">
      <http:response-validator>
        <http:success-status-code-validator values="100..599"/>
      </http:response-validator>
    </http:request>
  </munit:execution>
  <munit:validation>
    <munit-tools:assert-that expression="#[attributes.statusCode]" is="#[MunitTools::equalTo(409)]"/>
    <munit-tools:assert-that expression="#[payload.title]" is="#[MunitTools::equalTo('Order cancelled')]"/>
  </munit:validation>
</munit:test>
```

- The listener port must be a dynamic port, so tests never clash with a port in use: `<dynamicPorts><dynamicPort>http.port</dynamicPort></dynamicPorts>` in the `munit-maven-plugin` configuration of `pom.xml`, or `<munit:dynamic-port propertyName="http.port"/>` in the suite (both measured). In a suite with `munit:parameterizations`, the listener still opened the port from the property file with the second form (measured with MUnit 3.4.0 and 3.7.5): give the port as a parameter there. Keep the form the project uses.
- The mock matches the request by `doc:name`, so the test's own `http:request` (no `doc:name`) is not mocked.
- With an APIkit router, enable the router flow **and** each implementation flow the test reaches. With only the router flow, the router answered `APIKIT:NOT_IMPLEMENTED` when the implementation flow was in another file and no other test of the suite used that flow; in the same file as the router, the call worked. Enable both either way.
- Keep the response validator: it accepts every status, so the validation can read error responses. To check a redirect, also set `followRedirects="false"` on the test's request: without it, the test got the 200 of the new location instead of the 302 (measured).
- Send a JSON body as JSON: `<http:body><![CDATA[#[output application/json --- {id: 'A1'}]]]></http:body>`. Without `output application/json`, the body is a Java object, and APIkit answered 415 (`APIKIT:UNSUPPORTED_MEDIA_TYPE`) in the measurement. The same holds for a body loaded with `readUrl(...)`.
- The test's request sends escapes in a literal `path` as written. Measured with HTTP connector 1.11.1: `path="/plain/products/ABCD%0A/price"` arrived with `attributes.rawRequestPath` `/plain/products/ABCD%0A/price`, not encoded again. So a test can send a line feed (`%0A`) or an encoded slash (`%2F`). An escaped value in `http:uri-params` is sent unchanged too, and encoded again when you wrap it in `encodeURIComponent` (measured).
- Test input that the API must reject at the boundary, such as an identifier with a trailing `%0A` or with `%2F`, besides the cases the specification names. For each case, assert the status and the exact body, and add `verify-call` with `times="0"` on the outbound call (see the mocking reference). Add a valid case with `times="1"` on the same call, so that the zero means the request was rejected, not that the call is never reached. What the listener and APIkit do with these characters is in the `mule-flows` HTTP reference.
- An `http:request-config` sends its own `x-correlation-id` by default (`sendCorrelationId="AUTO"`). Measured: the application received the test event's ID, a random UUID, as `x-correlation-id`. When a test checks how the application reads or creates the correlation ID, set `sendCorrelationId="NEVER"` on the test's request configuration and send the headers the test needs yourself.
