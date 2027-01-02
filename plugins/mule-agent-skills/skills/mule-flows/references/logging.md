# Logging with the core logger and log4j2

This page covers the core `<logger>` element and log4j2. Many applications log in another way. `logging.component` in the output of `conventions.py` names it, from the team file or from the application (`detected`):

- **`flow-ref`:** the flows call logging sub-flows, their own or those of a shared library. Read these sub-flows, or a flow that calls them, before you write: which variables they need, and which one belongs to which point (start, before and after a call, end, error). Call them at the same points in the new flow. Do not add a core `<logger>` beside them.
- **`<prefix>:logger`:** the flows use the logger element of a module. Copy its attributes from a neighbouring flow, and keep the same configuration.

The rules and guides of the team file (`logging.rules`, `guides`) win over what you see in the flows. "What not to log" below holds for every way of logging.

"Measured" below means Mule 4.9.22 with HTTP connector 1.11.1 and MUnit 3.7.5. The probe `logging` repeats it.

## The logger element

- **Always set `message`.** A logger without one writes the whole message: the payload (a stream shows only as an object reference) and all attributes. Measured.
- **Set `category`.** The default level is `INFO`, and the default category is `org.mule.runtime.core.internal.processor.LoggerMessageProcessor`, the same for every logger of every application. With a category such as `com.example.orders`, log4j2 can change the level of one application or one flow. A level on a parent category applies to its children. Measured: with `com.example` at `DEBUG`, a `DEBUG` logger with `category="com.example.orders"` wrote its line, and a `DEBUG` logger without a category wrote nothing.
- **Write optional values with the template form.** `message="order #[vars.orderId] received"` wrote `order null received` when the variable was missing. `message="#['order ' ++ vars.orderId]"` failed with `MULE:EXPRESSION`, so a logger stopped a flow that would otherwise have worked. Measured.
- **Write Java values as JSON.** A logger of an `application/java` value wrote its Java text, such as `{id=O-1, amount=5}`. Use `#[write(payload, 'application/json', {indent: false})]` or select the fields you need. Measured.
- A logger whose level is off does not evaluate its message, and a logger of `#[payload]` at an enabled level reads a stream that can be read once: [flows-and-properties.md](flows-and-properties.md).
- Loggers cannot be mocked in MUnit, and a `verify-call` on a logger proves little: see the `mule-munit` skill.

## What not to log

- **Whole attributes, headers or query parameters.** Measured with an HTTP listener request: the text of `#[attributes]`, and of a logger without a message, showed `authorization`, `proxy-authorization` and `client_secret` as `****`. It showed an `x-api-key` header, a cookie and an `apiKey` query parameter in clear text. `write(attributes.headers, 'application/json')` showed the `Authorization` token too. Log the fields you need, such as the method, the path and the correlation ID.
- **The HTTP service category at `DEBUG`.** Measured with an HTTP request to a listener: with `org.mule.service.http` at `DEBUG` in log4j2, its message logger (`org.mule.service.http.impl.service.HttpMessageLogger`) wrote the request, on the requester and on the listener side, with every header and query parameter in clear, including `authorization`, `proxy-authorization` and `client_secret`, which `#[attributes]` masks. `org.mule.extension.http` at `DEBUG` wrote none of them. Keep `org.mule.service.http` at `INFO` or above in `log4j2.xml`, and set `DEBUG` only for a short local investigation.
- **Secrets.** Never put a secure property, a password, a token or an API key in a logger. The log gets the value as it is.
- **The runtime's own error entry.** `on-error-continue` and `on-error-propagate` log the error at `ERROR` with its description, which can hold the value that failed (`logException`, `true` by default). Measured on Mule Kernel 4.9.22: with a handler that logged only the error type, the log still held `Cannot coerce String (<the value>) to Number`; with `logException="false"` on `on-error-propagate` it did not, also when the error left a flow with a listener. Where payloads hold personal data, set `logException="false"` and log the error type and an identifier yourself, or the error leaves no trace.
- **A scope or a called flow without its own handler.** `logException="false"` on the outer handler does not reach it. Measured on Mule Kernel 4.9.22 with a refused `db:insert`, whose text quoted the value of the row: the text went to the log from a `try` without a handler (with and without a transaction), from a flow without a handler that was called with `flow-ref`, and from `async`. It did not from `foreach`, `scatter-gather` and `until-successful`. Give such a `try` or flow `<error-handler><on-error-propagate logException="false"/></error-handler>`: nothing was logged then.
- **An error raised inside a handler.** `raise-error` in an `on-error-propagate` or `on-error-continue` with `logException="false"` still wrote an `ERROR` entry ("Exception during exception strategy execution") with the new description. For an expected case, such as an answer 409, set a variable in `on-error-continue` and raise the error after the `try`.
- **Whole payloads at `INFO` or above.** They can hold personal data and can be large. Log identifiers and counts. A payload logger at `DEBUG` writes everything as soon as someone sets the category to `DEBUG` in production, so keep even those to fields where you can.
- `mule_lint.py` warns about a logger that reads a `secure::` property (`logger-secret`), and about a logger at `INFO` or above without a message, or whose message is only `#[message]`, `#[attributes]`, `#[attributes.headers]` or `#[attributes.queryParams]`, or writes the headers or query parameters as a whole (`logger-attributes`).

## What to log

- One line when a flow starts work on an input, with its identifier; one line when it ends, with the result in a few fields; one line in each error handler, with `error.errorType`, `error.description` and the identifier. The description of a DataWeave error can hold the value that failed (measured with `dw_run.py`: "Cannot coerce String (<the value>) to Number"), so where payloads hold personal data, leave the description out or log it at `DEBUG`.
- The correlation ID in every line. log4j2 gets it from the logging context: `%X{correlationId}` in a pattern wrote the event's correlation ID, and `%X{processorPath}` the place of the logger, such as `get-order-flow/processors/2`. Measured. A pattern you write yourself needs these keys, or the lines cannot be joined to one request. How the ID travels to other applications: [http-and-apikit.md](http-and-apikit.md).

## log4j2 configuration

- The application's configuration is `src/main/resources/log4j2.xml`. MUnit uses `src/test/resources/log4j2-test.xml` when it exists. Measured: with both files, only the test file's appenders wrote; the file of the main configuration was never created.
- **JSON lines.** Measured in MUnit: `JsonTemplateLayout` failed with "invalid element", and `JsonLayout` failed with `NoClassDefFoundError` for a Jackson class, also with `log4j-layout-template-json` added to `pom.xml` (that variant was measured once, outside the probe). log4j logged an `ERROR` at start, the application started, and both appenders wrote only the bare message. Whether a deployed runtime behaves the same was not measured. A `PatternLayout` that encodes each value worked: every line was valid JSON, also for messages with line breaks. Encode every value with `%enc{...}{JSON}`, also the correlation ID, which can come from a caller's `x-correlation-id` header. Keep `%throwable` inside a field and put `%ex{none}` before the final `%n`: per the log4j documentation, a pattern without a throwable converter gets the stack trace appended after the line, which breaks the JSON (not measured here). Do not write `%nopex` or `%noException` there: measured, log4j read them as `%n` followed by the text `opex` or `oException`, so every line broke:

```xml
<PatternLayout pattern="{&quot;time&quot;:&quot;%d{ISO8601}&quot;,&quot;level&quot;:&quot;%p&quot;,&quot;logger&quot;:&quot;%enc{%c}{JSON}&quot;,&quot;correlationId&quot;:&quot;%enc{%X{correlationId}}{JSON}&quot;,&quot;processorPath&quot;:&quot;%enc{%X{processorPath}}{JSON}&quot;,&quot;message&quot;:&quot;%enc{%m}{JSON}&quot;,&quot;error&quot;:&quot;%enc{%throwable}{JSON}&quot;}%ex{none}%n"/>
```

- Where the platform keeps the log (CloudHub, CloudHub 2.0, Runtime Fabric), log forwarding, and asynchronous loggers were not measured here. Check the platform documentation before you change the appenders of a deployed application.
