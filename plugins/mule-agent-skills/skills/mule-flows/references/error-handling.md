# Error handling

## How a handler picks an error

An error handler checks its `on-error-propagate` and `on-error-continue` elements from top to bottom and runs the first one that matches. Put specific types first and `ANY` last: a handler for `ANY` above a specific type catches that type too, and the specific handler never runs. The same holds for two handlers of one type: only the first runs. Measured: with two `on-error-continue` handlers for the same type, the second never ran, even with `when="#[true]"`. To treat one type in two ways, give the first handler a `when` condition (measured: with `when="#[false]"` on the first handler, the second ran), or use one handler with a `choice` inside. Measured on Mule 4.9.9: `type="ANY"` (or `MULE:ANY`) above `type="APP:X"` builds and starts, and the `ANY` handler takes `APP:X`; a handler with neither `type` nor `when` above another one stops the build ("Every handler (except for the last one) within an 'error-handler' must specify a 'when' or 'type' attribute"). A handler for a parent type takes its child types too. Measured on Mule 4.9.9 with HTTP connector 1.11.1: `HTTP:UNAUTHORIZED` and `HTTP:FORBIDDEN` are under `HTTP:CLIENT_SECURITY`, then `MULE:CLIENT_SECURITY` and `MULE:SECURITY`; `HTTP:CONNECTIVITY` is under `MULE:CONNECTIVITY`; the other `HTTP:` types measured (400, 404, 405, 406, 415, 429, 500, 502, 503, 504 and `HTTP:TIMEOUT`) are directly under `MULE:ANY`. Measured on Mule 4.9.22: `MULE:RETRY_EXHAUSTED` (`until-successful`) is under `MULE:CONNECTIVITY`, `MULE:COMPOSITE_ROUTING` (`parallel-foreach`, `scatter-gather`) under `MULE:ROUTING` and `MULE:DUPLICATE_MESSAGE` (`idempotent-message-validator`) under `MULE:VALIDATION`, and a handler for the parent above took each of them. A handler for `HTTP:CLIENT_SECURITY` above one for `HTTP:UNAUTHORIZED` took the 401, and so did `SECURITY` above `HTTP:FORBIDDEN`: a type without a namespace is a `MULE:` type. Put the child types first. `mule_lint.py` reports a handler that can never run (`unreachable-handler`), also through these parents.

- `on-error-propagate` runs its processors, then the flow fails with the error. The caller gets the error: an HTTP listener answers with its `http:error-response`, and a `flow-ref` caller gets the error to handle.
- `on-error-continue` runs its processors, and their result becomes the result of the flow, as if no error happened. An HTTP listener answers with its normal `http:response`.

A `type` can list several types: `type="HTTP:CONNECTIVITY, HTTP:TIMEOUT"`. Inside the handler, `error.errorType` is the type (`error.errorType.namespace`, `error.errorType.identifier`) and `error.description` the message. It is usually a String, but not always: `kafka:publish` without a reachable broker raised `KAFKA:CONNECTIVITY` with a null `error.description` (Mule 4.9.9, see [kafka.md](kafka.md)). So write `"Failed: " ++ (error.description default "")` when you join it with `++`. Without the parentheses, `default` takes the whole concatenation and the text before `++` is lost. Measured on Mule 4.9.22 with MUnit 3.7.5, these were Strings: a `raise-error` without a description gives `An error occurred.`, and a description expression that returns null gives the text `null`. A mocked error with only a `typeId` gives an empty string, and a mocked cause without a message gives `unknown description`. HTTP and DataWeave errors give their message.

## Where handlers live

- A flow can have an `error-handler` at its end. A sub-flow cannot: errors in a sub-flow go to the flow that called it. To handle an error inside a sub-flow, wrap the processors in a `try` scope.
- A global handler is an `error-handler` with a `name` at the top level of a configuration file. A flow uses it with `<error-handler ref="name"/>`, and `<configuration defaultErrorHandler-ref="name"/>` makes it the default for every flow without its own handler. In a `try` of a sub-flow that a `foreach` calls, a handler used with `ref` can hang on Mule 4.9.9 to 4.9.11 and maybe later, see [loops-parallel-and-duplicates.md](loops-parallel-and-duplicates.md).
- An error inside an `async` scope reaches neither of them. Measured on Mule 4.9.22: the caller went on, and neither the flow's own `error-handler` nor the handler of `defaultErrorHandler-ref` ran; the same error outside `async` went to the default handler. The MuleSoft documentation says: "To handle errors in an Async scope, use the Try scope." Put a `try` inside the `async` scope around the work that can fail.

## Your own error types

Use the namespace from the conventions (`APP` by default), never a connector namespace such as `HTTP`. A custom type exists only while something in the application produces it:

- `raise-error` throws it: `<raise-error type="APP:CUSTOMER_ID_MISSING" description="The customer ID is missing."/>`
- `error-mapping` on an operation turns a connector error into it:

  ```xml
  <http:request method="GET" config-ref="customers-sys-config" path="/customers/{customerId}">
    <error-mapping sourceType="HTTP:NOT_FOUND" targetType="APP:CUSTOMER_NOT_FOUND"/>
    <http:uri-params><![CDATA[#[import encodeURIComponent from dw::core::URL --- {customerId: encodeURIComponent(vars.customerId)}]]]></http:uri-params>
  </http:request>
  ```

Always set `sourceType`. Without it the mapping takes every error of the operation (the schema default is `ANY`). Measured on Mule 4.9.9: with `<error-mapping targetType="APP:MAPPED"/>` on an `http:request`, a mocked `HTTP:CONNECTIVITY` and a mocked `HTTP:TIMEOUT` both arrived as `APP:MAPPED`, so the handlers for those two types never ran. `mule_lint.py` warns about such a mapping (`error-mapping-any`); write `sourceType="ANY"` when you mean every error.

On an `http:request`, do not end several mappings with one for `ANY`. The last mapping then takes every real error, also the types mapped before it. Measured on Mule 4.9.22 (HTTP connectors 1.11.1 and 1.12.4) and 4.9.24 (1.11.1): with `HTTP:NOT_FOUND` mapped to `APP:ONE` and then `ANY` to `APP:OTHER`, a real 404 arrived as `APP:OTHER`, and a refused connection mapped in the same way too. A mapping without `sourceType` at the end did the same. MUnit does not show it: the mocked `HTTP:NOT_FOUND` arrived as `APP:ONE`. `mule_lint.py` reports it (`error-mapping-lost`). Map each type you need and leave `ANY` out, or catch the errors in a `try`:

```xml
<try>
  <http:request method="GET" config-ref="customers-sys-config" path="/customers"/>
  <error-handler>
    <on-error-propagate type="HTTP:NOT_FOUND">
      <raise-error type="APP:CUSTOMER_NOT_FOUND" description="The customer does not exist."/>
    </on-error-propagate>
    <on-error-propagate type="ANY">
      <raise-error type="APP:CUSTOMERS_FAILED" description="The customer system failed."/>
    </on-error-propagate>
  </error-handler>
</try>
```

The same two mappings worked on `db:select`, `file:read`, `os:retrieve` and `wsc:consume`: the specific type arrived. Other operations were not measured.

Write error types in upper case. Measured on Mule 4.9.22: Mule changes a namespace to upper case (`app:X` was raised as `APP:X`, and a handler for `app:X` took it), and the whole target of an `error-mapping` too (`app:lower` arrived as `APP:LOWER`). It does not change the identifier of a `raise-error`: `<raise-error type="APP:lower_id"/>` stopped the start with `Could not find error 'APP:lower_id'`. A handler for `APP:upper` started but never took `APP:UPPER`. `mule_lint.py` reports both (`error-type-case`).

When the team's `mule-conventions.yaml` sets `errors.custom-namespace` (one namespace or a list), `mule_lint.py` warns about a `raise-error` or an `error-mapping` target in another namespace (`error-namespace`). `MULE:` types are not reported. Without the setting there is no check: applications often use several namespaces on purpose.

If you remove the last `raise-error` or `error-mapping` that produces a type, every handler that names it fails validation with `Could not find error 'APP:...'`. Remove or change those handlers too.

Connector types such as `HTTP:NOT_FOUND`, `HTTP:SERVICE_UNAVAILABLE`, `HTTP:CONNECTIVITY` and `HTTP:TIMEOUT` exist while the connector is in the application. A type that no connector and no mapping produces fails validation.

### Statuses without an error type

The HTTP connector has error types for the common statuses only. Measured with the default response validator (HTTP connector 1.11.1): 400, 403, 404 and 502 raised `HTTP:BAD_REQUEST`, `HTTP:FORBIDDEN`, `HTTP:NOT_FOUND` and `HTTP:BAD_GATEWAY`; 409, 410, 412 and 422 raised `MULE:UNKNOWN`. In every case, `error.errorMessage.attributes.statusCode` held the status. There is no `HTTP:CONFLICT` or `HTTP:GONE`.

When a backend's statuses carry meaning for the flow, accept every status and branch on `attributes.statusCode` after the request:

```xml
<http:request method="POST" config-ref="vendor-config" path="/orders/{orderId}/cancel">
  <http:uri-params><![CDATA[#[import encodeURIComponent from dw::core::URL --- {orderId: encodeURIComponent(vars.orderId)}]]]></http:uri-params>
  <http:response-validator>
    <http:success-status-code-validator values="100..599"/>
  </http:response-validator>
</http:request>
<choice>
  <when expression="#[attributes.statusCode == 200]">
    <set-variable variableName="answer" value="#[payload]"/>
  </when>
  <when expression="#[attributes.statusCode == 410]">
    <raise-error type="APP:ORDER_GONE" description="The order no longer exists."/>
  </when>
  <otherwise>
    <raise-error type="APP:BACKEND_FAILED" description="The backend answered with an unexpected status."/>
  </otherwise>
</choice>
```

With the default validator, select such a status in a handler that has only a `when` and no `type`: `when="#[(error.errorMessage.attributes.statusCode default 0) == 410]"`. `MULE:UNKNOWN` cannot be named in `type`: measured, the build stops with "Could not find error 'MULE:UNKNOWN'". Do not select it by a Java exception class: in MUnit, a mocked `HTTP:CONFLICT` raised `MULE:UNKNOWN` with a `java.util.NoSuchElementException` cause, so a handler for that class matches a test artefact and, in production, unrelated errors.

## Retries with until-successful

Without `millisBetweenRetries`, the scope waits 60000 ms (one minute) between tries (MuleSoft documentation), so `maxRetries="5"` can hold the event for five minutes. Set it.

`until-successful` retries on every error, also on one that a retry cannot fix. Measured on Mule 4.9.9 with `maxRetries="2"` around an `http:request` whose mock raised `HTTP:BAD_REQUEST`: the request ran 3 times, and the scope then raised `MULE:RETRY_EXHAUSTED`. `error.errorType` no longer says that the cause was a 400.

A handler outside the scope can still match the original type, because Mule keeps the original error as a suppressed error. Measured on Mule 4.9.22 with MUnit 3.7.5: for an `APP:X` raised in the scope, `on-error-continue type="APP:X"` above `type="MULE:RETRY_EXHAUSTED"` took the error, although `error.errorType` was `MULE:RETRY_EXHAUSTED`. So put the `MULE:RETRY_EXHAUSTED` handler first when exhausted retries need their own treatment.

To retry only the errors that can pass on a later try, catch the others inside the scope and raise them after it:

```xml
<set-variable variableName="rejected" value="#[false]"/>
<until-successful maxRetries="2" millisBetweenRetries="1000">
  <try>
    <http:request config-ref="orders-sys-config" method="GET" path="/orders"/>
    <error-handler>
      <on-error-continue type="HTTP:BAD_REQUEST">
        <set-variable variableName="rejected" value="#[true]"/>
      </on-error-continue>
    </error-handler>
  </try>
</until-successful>
<choice>
  <when expression="#[vars.rejected]">
    <raise-error type="APP:REJECTED" description="The backend rejected the request."/>
  </when>
</choice>
```

Measured with the same mock: the request ran once, and the flow raised `APP:REJECTED`. Name in `type` every error that a retry cannot fix, for example `HTTP:BAD_REQUEST, HTTP:UNAUTHORIZED, HTTP:FORBIDDEN, HTTP:NOT_FOUND`.

Statuses without an error type, such as 409 and 422, cannot be named in `type`. Measured on Mule 4.9.22 with MUnit 3.7.5 and `maxRetries="2"`: with a handler that named only types, a request that got a 422 ran 3 times and ended with `MULE:RETRY_EXHAUSTED`. With a second handler that selects the status, it ran once, and a 503 was still retried:

```xml
<on-error-continue when="#[[409, 410, 412, 422] contains (error.errorMessage.attributes.statusCode default 0)]">
  <set-variable variableName="rejected" value="#[true]"/>
</on-error-continue>
```

Which errors are worth a retry is a choice by error class, and by what the call does:

- Usually worth a retry: `HTTP:CONNECTIVITY` (no connection, or a connection that broke before the answer came), `HTTP:TIMEOUT`, `HTTP:SERVICE_UNAVAILABLE`, `HTTP:BAD_GATEWAY`, `HTTP:GATEWAY_TIMEOUT` and `HTTP:TOO_MANY_REQUESTS` (wait at least as long as the `Retry-After` header asks, when the system sends one). These error types are listed in the HTTP connector documentation.
- Not worth a retry: the other 4xx errors, such as `HTTP:BAD_REQUEST`, `HTTP:UNAUTHORIZED`, `HTTP:FORBIDDEN` and `HTTP:NOT_FOUND`. The same request fails the same way.
- A call that changes data, such as a `POST` or a `PATCH`, can have been applied even when it ended with `HTTP:CONNECTIVITY`, `HTTP:TIMEOUT` or a 5xx error. Measured with HTTP connector 1.11.1: a server read a whole `POST` and closed the connection without an answer, and the flow got `HTTP:CONNECTIVITY`. A retry can then create a duplicate. Retry it only when the target ignores a repeated request, for example through an idempotency key or a check for an ID it already has; otherwise report the error instead of retrying. A `GET`, `PUT` or `DELETE` is safe to repeat by the HTTP specification, as long as the target follows it. The connector itself repeats these: when the server closed the connection without an answer, it sent a `GET`, `PUT` or `DELETE` 4 times and a `POST` once (Mule Kernel 4.9.22, HTTP connector 1.11.1). `until-successful` multiplies that number.
- Retrying only `CONNECTIVITY` is too narrow: a timeout or a 503 then fails at once, often the very errors that pass on a later try. Choose the list with the same care in both directions. In the pattern above, `on-error-continue` takes the errors that a retry cannot fix, so it stops the retry for them: name those types in full there, such as `HTTP:BAD_REQUEST`, and leave out the ones worth a retry.

`mule_lint.py` reports an `until-successful` that holds an `http:request` but no `try` with an `on-error-continue` (or a shared handler) as `retry-unfiltered`: it retries every error. It does not judge a request that has its own `http:response-validator`.

An error raised inside the scope is retried in the same way. Measured with `maxRetries="2"`: a `raise-error`, a `flow-ref` to a flow that raises the error, and a `try` whose `on-error-propagate` handles it each ran 3 times and ended with `MULE:RETRY_EXHAUSTED`; a `try` whose `on-error-continue` handles it ran once. So raise an error inside the scope on purpose only to poll, for example while a status is still pending. Raise an error that a retry cannot fix after the scope, as above.

A DataWeave error inside the scope is retried in the same way, and `error.errorType` does not show it either. Measured on Mule 4.9.22 with MUnit 3.7.5 and `maxRetries="2"`: an `ee:transform` inside the scope whose script failed (`vars.missing as Date`) ran 3 times, and the flow raised `MULE:RETRY_EXHAUSTED`; the same transform after the scope ran once, and the flow raised `MULE:EXPRESSION`. So keep only the outbound call and its status check inside `until-successful`, and map the response after the scope.

A handler inside the scope must not take every error. Measured on Mule 4.9.22: with a `try` inside `until-successful` whose `on-error-continue` had no `type` (or `type="ANY"`) and no `when`, the try ended without an error and the body ran once, without a retry. With a handler for another type, or one that raised an error again, the scope retried until `MULE:RETRY_EXHAUSTED`. `mule_lint.py` warns about such a handler (`retry-catch-all`).

## A reply that cannot be read

A reply whose body does not match its `Content-Type`, for example an HTML error page sent as `application/json`, does not fail the `http:request`. It fails the first processor that parses the payload, with `MULE:EXPRESSION`. Measured on such a body: `payload.field` and `write(payload, "application/json")` failed; a core `<logger message="#[payload]"/>` did not. A shared logging step that serializes the payload parses it too. When a system may answer with an unreadable body, parse the reply once, right after the request and before anything else reads it, and turn a failure into your own error:

```xml
<ee:transform doc:name="Read reply">
  <ee:message>
    <ee:set-payload><![CDATA[%dw 2.0
import try from dw::Runtime
output application/java
var reply = try(() -> payload as Object)
---
if (reply.success) reply.result else { unreadable: true }]]></ee:set-payload>
  </ee:message>
</ee:transform>
<choice doc:name="Readable?">
  <when expression="#[payload.unreadable default false]">
    <raise-error type="APP:INVALID_REPLY" description="The system answered with a body that cannot be read."/>
  </when>
</choice>
```

This script is for a reply in JSON. `as Object` accepts a JSON object; when the system answers with a JSON array, use `as Array` instead. An empty body fails too: measured, a 204 gave `unreadable: true`, so leave the check out for a call that may answer without a body.

Do not use it for a reply in XML. The Java output keeps only the last of repeated elements and loses attributes, without an error (measured: `<order id="7"><line>a</line><line>b</line></order>` became `{order: {line: "b"}}`). Leave the XML payload as it is and set only a flag:

```xml
<ee:transform doc:name="Check reply">
  <ee:variables>
    <ee:set-variable variableName="readable"><![CDATA[%dw 2.0
import try from dw::Runtime
output application/java
---
try(() -> write(payload, "application/xml")).success]]></ee:set-variable>
  </ee:variables>
</ee:transform>
```

Measured on Mule 4.9.22 with MUnit 3.7.5: `vars.readable` was `true` for that order, whose payload stayed complete, and `false` for XML that was cut off. A well-formed HTML page sent as XML is readable too, so also check that the root element you expect is there.

## A reply or an input without the fields you need

A readable body that lacks a field the flow needs fails nothing at first. DataWeave gives `null` for a missing field, a field inside it, `null map ...` and `upper(null)`, so the `null` travels on: into a request, a database or a reply. Some later step may fail with an unclear error: `"id-" ++ null` fails, and `null as Number` fails with `Cannot coerce Null (null) to Number`. Measured on Mule 4.9.9. The `mule-dataweave` skill lists the `null` rules.

Check the fields you need where the data enters the application:

- a `2xx` reply from another system, once the body can be read (see the section above);
- every input that APIkit does not validate against the API specification: Kafka, JMS and VM messages, files, data that a scheduler reads, a listener without APIkit, and a query parameter or header that the specification does not declare.

When the system publishes a JSON or XML schema for the document, validating it against the schema checks every field at once; [validation.md](validation.md) says which error types that raises and what the handler can read. Otherwise, raise one error that names every missing field, such as `APP:INVALID_REPLY` for a reply or `APP:BAD_REQUEST` for an input, and map it to the response the specification asks for. Measured on Mule 4.9.9: this check raised `APP:INVALID_REPLY` with the description `The reply has no amount` for `{"orderId": "o1", "amount": null}`, and passed `{"orderId": "o1", "amount": 0}`. Check only the fields that the system's contract marks as required and that your mapping needs: a field that the contract marks as optional can be absent from a valid reply, so map it with a default instead of raising an error.

```xml
<ee:transform doc:name="Find missing fields">
  <ee:variables>
    <ee:set-variable variableName="missing"><![CDATA[%dw 2.0
output application/java
---
["orderId", "amount"] filter (field) -> payload[field] == null]]></ee:set-variable>
  </ee:variables>
</ee:transform>
<choice doc:name="Fields missing?">
  <when expression="#[!isEmpty(vars.missing)]">
    <raise-error type="APP:INVALID_REPLY" description="#['The reply has no ' ++ (vars.missing joinBy ', ')]"/>
  </when>
</choice>
```

Check a value's form too when the flow depends on it, such as a number, a date or one of a few allowed values: `as Number` and `as Date` fail on text that does not match, with a `MULE:EXPRESSION` error and a message such as `Cannot coerce String (abc) to Number`.

## Reading the error

Read the message of the error from `error.errorMessage`, for example `error.errorMessage.attributes.statusCode` for the status of a failed HTTP request, and the errors inside it from `error.childErrors`. `error.muleMessage` and `error.errors` are internal fields. The MuleSoft documentation on Java support says to replace them on Java 17, the Java of Mule 4.9. Measured on Mule 4.9.22 with an HTTP 404: `error.muleMessage.attributes.statusCode` was `null`, `error.errorMessage.attributes.statusCode` was `404` (also written `StatusCode`), `error.errors` was `null` and `error.childErrors` an empty list. `mule_lint.py` reports the internal fields as `error-field`.

## Error responses

With the `problem-details` convention, the error response body has `type`, `title`, `status`, `detail` and `correlationId`. `type` is a reserved word in DataWeave, so quote it as a key:

```dataweave
%dw 2.0
output application/json
---
{
  "type": "about:blank",
  title: "Customer not found",
  status: 404,
  detail: "No customer has the requested ID.",
  correlationId: correlationId
}
```

Set the HTTP status in a variable that the listener's `http:error-response` reads (see http-and-apikit.md), in the same handler that builds the body. Every handler sets both: a status that the flow set earlier stays in the variable, and an error would go out as a success ([http-and-apikit.md](http-and-apikit.md)). Do not put upstream URLs, stack traces or other internal details into `detail`.

Build the body in one place, for example a sub-flow that each handler calls with `flow-ref`, so all error responses keep the same shape. When a handler adds or changes fields of that shared body, remove each changed field before `++` adds it again: `(vars.base - "detail") ++ {detail: "Try again later."}`. A plain `++` keeps both fields with the old one first: DataWeave and MUnit read the old value from the JSON, and other clients may read either one (see flows-and-properties.md).
