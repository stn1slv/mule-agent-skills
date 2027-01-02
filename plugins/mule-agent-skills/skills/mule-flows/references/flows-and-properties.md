# Flows, properties and expressions

## The event

A Mule 4 event holds `payload` (the message body), `attributes` (metadata from the source or the last operation, for example HTTP headers, URI and query parameters), `vars` (your variables) and `correlationId`. Most operations replace `payload` and `attributes` with their result. So `attributes.uriParams` of an HTTP listener is null after them. Measured on Mule 4.9.22 without a `target`: `http:request`, `db:select`, `db:insert`, `file:read`, `os:retrieve`, `vm:publish-consume`, `parallel-foreach` and `scatter-gather` replaced the attributes; `file:write`, `os:store`, `vm:publish` and `foreach` kept them.

- `<set-variable variableName="customerId" value="#[attributes.uriParams.customerId]"/>` keeps a value for later; read it as `vars.customerId`. Keep spaces out of the name. Measured on Mule 4.9.22: after `variableName="Set forceLogin"`, on `set-variable` or `ee:set-variable`, `vars.forceLogin` was null and only `vars.'Set forceLogin'` read it; spaces at the start and the end were removed. `mule_lint.py` warns about a space inside the name (`variable-name-space`). Variable names ignore case: `vars.JSONpayload` read a variable set as `JSONPayload`.
- An operation or `flow-ref` with `target="name"` stores its result in `vars.name` and leaves `payload` and `attributes` as they were: `<flow-ref name="load-customer" target="customer"/>`. The variables that the called flow sets are then lost: measured on Mule 4.9.22, a new one was null after the `flow-ref` and a changed one had its old value.
- `targetValue` sets what goes into that variable, for example `targetValue="#[output application/java --- {status: attributes.statusCode, body: payload}]"`. It knows `payload`, `attributes` and `message` of the result, but not `vars` or `correlationId`: the operation ran, and then the flow failed with `MULE:EXPRESSION` (measured on Mule 4.9.22). Do not put an XML payload into an `output application/java` value, there or in an `ee:set-variable`: it becomes Java maps, a repeated element keeps only its last occurrence, and attributes are lost, without an error. Measured on Mule 4.9.22 with MUnit 3.7.5, with an XML response with two `item` elements, each with a `code` attribute: `sizeOf(vars.resp.body.order.*item)` gave 1, `vars.resp.body.order.item` gave the second item's value, and `vars.resp.body.order.item.@code` gave `null`. Three forms kept both items and the attributes: no `target`, with `attributes.statusCode` saved in a variable by the next `ee:transform`; `target="resp"` without `targetValue`, read as `vars.resp.order.*item`; or `body: write(payload, "application/xml")` in `targetValue`, read again with `read(vars.resp.body, "application/xml")`.
- Combine the result with a variable in the next `set-variable`, not in `targetValue`. A mock does not run `targetValue`, so a test with a mock does not show the error.
- `target` holds a plain name: `target="vars.customer"` makes a variable that is literally named `vars.customer`, and `vars.customer` is null.
- When an operation with `target` fails and the error is continued, the variable keeps its old value. Measured in a `foreach` over three calls whose second got a 404 inside a `try` with `on-error-continue`: the second item read the answer of the first one. Remove the variable before the call, or set it in the handler.
- A `flow-ref` passes the whole event to the flow or sub-flow it calls and continues with the event that flow returns. Use sub-flows for reusable steps, flows for entry points and for steps that need their own error handler.

## Two kinds of value

- `${key}` is a property. Mule replaces it once, when the application starts, from the property files, `global-property` elements or system properties. It works in most attributes; `maxConcurrency` with mule-maven-plugin 4.3.0 is a measured exception ([loops-parallel-and-duplicates.md](loops-parallel-and-duplicates.md)).
- `#[...]` is a DataWeave expression, evaluated for each event. Inside it, read a property with `p('key')`.
- `p('key')` does not fail for a key that no file defines. Measured on Mule 4.9.9: it returned `null` without an error, and `p('key') default "x"` gave `x`. Give an optional property its default with `default`; it needs no `try`. A missing `${key}` stops the start (below); a missing `p('key')` does not.
- Any other attribute value is plain text, taken as written. Measured: `value='"The order is locked"'` stored the text with both quote characters. Write plain text without quotes, `value="The order is locked"`, or as an expression, `value="#['The order is locked']"`. The same holds for a value that only looks like an expression. Measured on Mule 4.9.22: `set-variable value="vars.JSONPayload"` stored the text `vars.JSONPayload`, and `http:request correlationId="vars.myId"` sent the text `vars.myId`. Write `#[vars.myId]`. `foreach collection` and `when expression` read an expression also without `#[ ]`. `mule_lint.py` warns about such a value elsewhere (`expression-brackets`).
- Only the `message` of a logger mixes text with `#[...]`. In every other attribute write one expression around the whole value: `key="#['order-' ++ vars.id]"`. Measured on Mule Kernel 4.9.22, without an error: `http:request path="/orders/#[vars.id]"` with `method="DELETE"` sent `DELETE /orders/`, because `#` starts the fragment of a URL, and `os:store key="order-#[payload]"` in a loop wrote every item under one literal key. With such a `description`, `raise-error` failed with `MULE:EXPRESSION`, so the handler for its own type did not run.
- `value="false"` and `value="5"` are texts: `vars.done == false` and `vars.n == 5` are then false. Write `value="#[false]"` and `value="#[5]"`.

A property file is loaded with `<configuration-properties file="${mule.env}.yaml"/>`, usually in the global configuration file. Every `${key}` must be defined for every environment, or the application does not start. Keys in YAML files are nested: `customers: { sys: { host: ... } }` is read as `${customers.sys.host}`.

Secrets come from the provider that the conventions name (`configuration.secrets-provider`). With encrypted properties, a key loaded by a `secure-properties:config` element is read as `${secure::key}`, and in DataWeave as `p('secure::key')`; the `secure::` prefix is required for every key of that file. With Azure Key Vault, HashiCorp Vault or AWS Secrets Manager, the environment files map a key of the application to the secret manager, `password: "${azure-key-vault-properties-provider::secret::name}"`, `password: "${hashicorp::path#field}"` or `password: "${aws-secrets::name}"`, and the flows read `${orders.api.password}` or `p('orders.api.password')`, never the secret manager directly: the test environment's file can then give a plain test value. Never write a secret in plain text.

A secret that must travel in a request body, such as a password in a SOAP envelope, belongs inside the request's body expression (`<http:body>`), not in the payload or a variable. Logging steps and error handlers often write the current payload: if the payload is the body with the password when the request times out, the error handler logs the password. Build the body inside `<http:body>` so the payload stays the request without the secret, and test it: a spy before the request asserts that the payload does not contain the secret. A spy on a later logging step can miss it, because the error handler may have replaced the payload by then. The same holds for a secret in a header, such as `Authorization: Bearer ...` or an API key: build it inside the request's `<http:headers>` expression from `p()`, not in a variable before the request, because a variable stays on the event for every later logging step and error handler.

## DataWeave inside flows

Transformations go in `ee:transform` (namespace `http://www.mulesoft.org/schema/mule/ee/core`), with the script in `ee:message/ee:set-payload` or `ee:variables/ee:set-variable`. Short values can be inline: `value="#[payload.id]"`.

DataWeave reserved words cannot be unquoted object keys or field names: `and`, `as`, `async`, `case`, `default`, `do`, `else`, `enum`, `false`, `for`, `fun`, `if`, `import`, `input`, `is`, `ns`, `null`, `or`, `output`, `private`, `throw`, `true`, `type`, `unless`, `using`, `var`, `yield`. Write `{"type": "x"}` and `payload."type"`, not `{type: "x"}` or `payload.type`. Other words, such as `status`, `title` or `id`, need no quotes.

Inside one `ee:transform`, every script reads the event as it was before the transform. An `ee:set-variable` script sees the old payload, not the payload that `ee:set-payload` builds in the same transform. Measured: with `ee:set-payload` writing `{built: true}`, an `ee:set-variable` with the script `payload` kept the incoming `{original: true}`. A value that depends on the new payload needs a separate processor after the transform, for example a `set-variable`.

The same holds for variables: a script does not see a variable that another `ee:set-variable` of the same transform sets. Measured on Mule 4.9.22 with MUnit 3.7.5: `vars.a` in the script of variable `b`, or in `ee:set-payload`, was null when `a` did not exist before the transform, whether `a` came before or after `b`, and with `vars["a"]` too. When `a` existed before, the script got its old value. A conversion of such a value fails: `vars.a as Date` ended with `MULE:EXPRESSION`. A `default` hides the problem: `sizeOf(vars.a default [])` gave 0 without an error, although `a` was set to three items. So this does not work:

```xml
<ee:transform>
  <ee:variables>
    <ee:set-variable variableName="orderDate">output application/java --- payload.order.date</ee:set-variable>
    <!-- vars.orderDate is still null here -->
    <ee:set-variable variableName="dueDate">output application/java --- vars.orderDate as Date + |P30D|</ee:set-variable>
  </ee:variables>
</ee:transform>
```

Read the variable in a later processor, such as a second `ee:transform`, which saw the new value in the same measurement, or compute it again from the payload in the same script: `output application/java --- payload.order.date as Date + |P30D|`. A script that reads its own variable gets the old value, which is fine for a counter (`vars.count + 1` gave 2 after `count` was 1), and two variables can swap their values in one transform. `mule_lint.py` warns about such a read (`transform-variable`); its own variable is not reported.

An inline expression without an `output` directive writes its result in the media type of the input it reads. When it reads an XML payload and returns a string or a number, `set-variable` and `set-payload` fail. Measured on Mule 4.9.9: with an XML payload, `set-variable` and `set-payload` with `#[payload.order.id]` failed with "Trying to output non-whitespace characters outside main element tree", and so did a `set-variable` with `#[write(payload, 'application/xml')]`. A logger with the same expression did not fail. Start such an expression with its output: `value="#[output application/java --- payload.Envelope.Body.Response.code]"`. With the same XML payload, an expression that read only Java `attributes`, or no input at all, worked (Mule 4.9.22).

**The first run of an expression decides its format for the later runs.** Mule keeps the media type for the text of the expression, also when the same text stands in another flow. Measured on Mule Kernel 4.9.22: a listener flow with `<set-payload value="#[payload.order]"/>` got an XML request and then a JSON request, and it answered both in XML. A date that came after a JSON value in the same expression became a text. It depends on the order of the requests, so a test of one request does not show it. When the payload can have more than one format, or the same short expression stands in several flows, write the format: `#[output application/json --- payload.order]`. With the directive the answer was right.

Give every `ee:set-variable` script of an `ee:transform` its output too. Measured on Mule 4.9.22 with MUnit 3.7.5: without an `output` line, `payload.order.date as Date + |P30D|` put JSON text (a String with media type `application/json`) into the variable, with an XML and with a JSON payload. With `output application/java` the variable held the Date.

An inline expression that builds a value from `attributes` (Java) and a JSON `payload` needs an `output` directive too. Measured on Mule 4.9.9 after an `http:request` with a JSON answer: a `set-variable` with `#[attributes.statusCode ++ ' ' ++ payload.status]` failed with "Unable to infer a output media type as more than one is being used: application/java,application/json", and so did the same kind of expression in an MUnit `assert-that`. A `choice` condition that read both, `#[attributes.statusCode == 200 and payload.status == 'ok']`, worked. Start such a value expression with `output application/java ---`, as a stub's status check often needs.

Do not send the text of `write()` where the value itself belongs. Measured on Mule 4.9.22: `#[write(payload, 'application/json')]` in `http:body`, `kafka:message`, `file:content` and `vm:content` sent a JSON string in quotes, `"{\"a\": 1}"`, not the object `{"a": 1}`, because the expression names no output and Mule writes the text as JSON once more. With `output application/json --- write(payload, 'application/json')` it was the same. A Java payload gave the same in an `http:body`. A `set-payload` with it did the same in the response of an `http:listener`, also with `mimeType="application/json"`. A test that mocks the receiver does not show it. Send the value: `#[output application/json --- payload]`. A `write()` after `output text/plain ---` or `output application/java ---` in an `http:body` sent the object too. `mule_lint.py` reports it (`json-text`).

Use `default` for a value that can be missing: `payload.items default []`.

`++` on two objects does not replace a key that both have. With JSON output the result keeps both entries and writes the key twice, and a DataWeave selector such as `.status` reads the first one; other JSON readers may keep the last one. With `application/java` output the last value wins. Do not rely on any of these: to change a field, remove it first, `(vars.base - "status") ++ {status: "active"}`.

## What the checks find late

- `mvn process-classes` does not report a missing property, a broken DataWeave expression or a missing configuration name used through `${...}`.
- MUnit starts only the flows a test uses, unless it runs with `--check-all-flows`. Even then it does not run them: an unknown DataWeave function shows only when a test runs that expression.
- A logger expression is evaluated only when the logger's level is enabled.

## Loops over pages

Do not page through an API with a flow or sub-flow that calls itself. Measured on Mule 4.9.9 in MUnit tests, with one `choice` and one `flow-ref` per level: a sub-flow that called itself worked at 30 levels and logged "Found a possible infinite recursion"; at 50 levels it failed with `MULE:CRITICAL` "Too many nested child contexts", which an `on-error-continue` without a type around it did not catch. A private flow that called itself worked at 30 levels and hung at 50 (the test hit its 15-second timeout). Deeper nesting per level may fail earlier.

Loop with `foreach` over a fixed range and a flag that turns the remaining rounds into no-ops:

```xml
<set-variable variableName="done" value="#[output application/java --- false]"/>
<foreach collection="#[1 to (p('orders.maxPages') as Number)]">
  <choice>
    <when expression="#[not vars.done]">
      <flow-ref name="orders-fetch-page"/>
      <set-variable variableName="done" value="#[output application/java --- isEmpty(vars.nextPage)]"/>
    </when>
  </choice>
</foreach>
```

Measured on Mule 4.9.9 with a page sub-flow that set an XML payload and `vars.nextPage`: the loop stopped calling after 3 pages and `vars.done` was `true`. A `foreach` over 1 to 10000 that did 3 pages and about 9,997 empty rounds took 0.22 seconds of test time. After the loop the payload was the one from before the loop again, so keep the cursor and the collected results in variables. Check `vars.done` after the loop: when it is still `false`, the range was too small, so fail the run instead of treating the result as complete or saving a new cursor.

## Schedulers

A scheduler starts a flow on a timer. Without `disallowConcurrentExecution="true"` a new run starts while the previous one is still running: measured on Mule 4.9.22, runs of 600 ms every 100 ms overlapped, and with the attribute they did not. The attribute guards the flow, not work that the flow starts and does not wait for: with the 600 ms inside an `async` scope the runs overlapped although it was set (measured on Mule Kernel 4.9.22), and a flow does not wait for a `batch:job` either ([object-store-and-batch.md](object-store-and-batch.md)). Set it unless runs may overlap; `mule_lint.py` warns (`scheduler-overlap`):

```xml
<scheduler doc:name="Every minute" disallowConcurrentExecution="true">
  <scheduling-strategy>
    <fixed-frequency frequency="1" timeUnit="MINUTES"/>
  </scheduling-strategy>
</scheduler>
```

A `cron` strategy takes a `timeZone`; without it, the scheduler uses the default time zone of the JVM (read from the Mule 4.9.22 runtime). Write a region ID, such as `Europe/Amsterdam` or `America/New_York`, or `UTC`. Mule passes the value to `java.util.TimeZone`: an ID that Java does not know, such as `CEST`, `EDT` or `est`, becomes GMT, and Mule only logs "Configured timezone ... is invalid". Some short IDs work, but not as many people expect (measured with JDK 17): `EST`, `MST` and `HST` are fixed offsets without daylight saving time, `IST` is India (+05:30) and `BST` is Bangladesh (+06:00). `CET` and `PST` follow daylight saving time. `mule_lint.py` warns about such a value, also one from a property file (`cron-time-zone`).

A polling source, such as `file:listener` or `sftp:listener`, takes the same `<scheduling-strategy>` as its own child; it is required, and the source needs no separate `<scheduler>`. Measured on Mule 4.9.9 with File connector 1.5.7: a `file:listener` without it failed validation with "The content of element 'file:listener' is not complete".

## Streams that can be read once

A source or operation with `<non-repeatable-stream/>` gives a payload that can be read only once. Measured on Mule 4.9.22 with `file:read` (File connector 1.5.7): a second read as text gave an empty string without an error, and a second read of JSON failed with `MULE:EXPRESSION`. A logger with `#[payload]` at an enabled level is a read too, so the next processor got nothing; a `DEBUG` logger while the level was `INFO` did not read it. With the default repeatable stream both reads worked. The MuleSoft documentation says to use this option only when you are certain that nothing needs to read the stream several times. Otherwise keep the default, or save the value in a variable once. A `db:select` with `<non-repeatable-iterable/>` gave an empty list after a `foreach` over it, without an error.

A script with `deferred=true` in its `output` directive also gives a stream that can be read once. Measured on Mule Kernel 4.9.22: after a logger with `#[payload]`, the next read failed with "Pipe closed" (`MULE:EXPRESSION`).

## Loggers whose level is off

A logger whose level is off does not evaluate its message. Measured on Mule 4.9.22: a `DEBUG` logger with `#['a' ++ vars.missing]` did nothing while the level was `INFO`, and an `INFO` logger with the same message failed with `MULE:EXPRESSION`. Tests usually run at `INFO`, so they never run the expressions of `DEBUG` and `TRACE` loggers: an error there shows only when someone raises the level. Only the core `logger` was measured.
