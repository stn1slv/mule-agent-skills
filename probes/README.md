# Probes

Each folder here is a small Mule 4 application whose MUnit tests measure a behaviour that a reference or a script of this plugin relies on. `probe.json` says which files state the behaviour and what the plugin's script must report on the probe. The assertions hold when the statement holds, so a probe that passes confirms it.

| Probe | What it checks | Script |
|---|---|---|
| `object-store` | Object Store errors, default values, null values, `failIfPresent`, `os:clear`, a watermark kept on an empty run and on a failure | `munit_run.py` |
| `batch` | accept policies, the default `maxFailedRecords`, aggregator sizes, variables in steps and `on-complete` | `munit_run.py` |
| `max-concurrency-placeholder` | mule-maven-plugin 4.3.0 stops the build on `maxConcurrency="${...}"`, and the finding names the file and line | `mule_validate.py` |
| `missing-property` | with every flow initialised, a missing property stops the start, and the finding names the property | `munit_run.py --check-all-flows` |
| `transform-variables` | a script of an `ee:transform` reads a variable that a sibling `ee:set-variable` sets: null or the old value, also with `default` and a conversion; a self-read, a swap and a later transform | `munit_run.py` |
| `until-successful-expression` | a DataWeave error inside `until-successful` is retried and arrives as `MULE:RETRY_EXHAUSTED`; after the scope it runs once and keeps `MULE:EXPRESSION` | `munit_run.py` |
| `parsed-payload-as-string` | an HTTP body with `text/csv` and an HTTP response with `application/xml` arrive parsed: `payload as String` fails, `write()` gives the text, `outputMimeType="text/plain"` on the request keeps it text | `munit_run.py` |
| `xml-in-java-map` | an XML response put into an `output application/java` value (`targetValue` or `ee:set-variable`) keeps only the last of repeated elements and loses attributes; no `target`, `target` without `targetValue`, `write()` and fields selected before Java output keep the XML data; a mock without `mediaType` keeps the media type of the payload before the call; a mocked `target` variable skips `targetValue` | `munit_run.py` |
| `yaml-list-values` | a YAML list of quoted items is read as one text value joined by commas through `p()` and `${...}` | `munit_run.py` |
| `p-missing-key` | `p()` for a key that no file defines: the application starts with every flow initialised, `p()` gives null when the flow runs, and a `default` applies | `munit_run.py --check-all-flows` |
| `yaml-list-unquoted` | a YAML list with unquoted numbers stops the start, and the finding names the cause | `munit_run.py` |
| `argline-environment` | `systemPropertyVariables`, where `project_check.py --start` writes the environment, wins over `-Dmule.env` in the MUnit plugin's `<argLines>` | `munit_run.py` |
| `missing-property-file` | a `configuration-properties` file that the application does not hold stops the start, and the finding names the file | `munit_run.py` |
| `variable-names` | a space inside `variableName` stays part of the name (`vars.flag` is null after `variableName="Set flag"`), spaces at the ends are removed, names ignore case, and `value="vars.x"` without `#[ ]` is plain text | `munit_run.py` |
| `async-error` | an error inside `async` reaches neither the flow's handler nor the default handler; a `try` inside `async` takes it | `munit_run.py` |
| `non-repeatable-stream` | a `<non-repeatable-stream/>` payload can be read once: the second read is empty for text and fails for JSON; an enabled `#[payload]` logger is a read; a logger whose level is off does not evaluate its message | `munit_run.py` |
| `retry-catch-all` | a catch-all `on-error-continue` in a `try` inside `until-successful` ends the try without an error, so the scope never retries; a handler for another type, or one that raises again, lets it retry | `munit_run.py` |
| `oauth-refresh` | OAuth module 1.1.32: without `refreshTokenWhen` or with a check for 401, a 401 gives one new token and one retry; `#[true]` sends a 200 request twice; a check of the body fails on a 401 with an empty body | `munit_run.py` |
| `oauth-refresh-hang` | a `refreshTokenWhen` that is false for a 401 leaves the request without a response and without an error, also after its `responseTimeout` | `munit_run.py` |
| `cache-scope` | an `ee:cache` key is stored as written (a secret in it is clear text); a second call uses the cache; `ee:invalidate-cache` clears only the strategy it names | `munit_run.py` |
| `read-default` | which failures `default` catches with `minMuleVersion` 4.9.0: a failed coercion, `++` with null and an invalid date format yes; a read error, a division by zero, `upper` of an object, a selector on a String and `dw::Runtime::fail` no; with `read` it gives its value only for a null input or a JSON null; `dw::Runtime::try` catches the read error; `++` and `default` group from left to right | `munit_run.py` |
| `default-operator-4.4` | with `minMuleVersion` 4.4.0, `default` also catches `dw::Runtime::fail`; a read error and a division by zero still fail | `munit_run.py` |
| `tls-insecure-path`, `tls-insecure-path-4.4` | a `tls:trust-store` with a `path` and `insecure="true"`: on a request it skips the server certificate check with `minMuleVersion` 4.9.0 and 4.4.0 alike; on a listener it requires a client certificate only with 4.4.0 | `munit_run.py` |
| `scheduler-overlap` | a fixed-frequency scheduler starts a new run while the previous one still runs; `disallowConcurrentExecution="true"` stops the overlap | `munit_run.py` |
| `autodiscovery` | with every flow initialised and no platform credentials, the listener paired by `api-gateway:autodiscovery` answers 503 and an unpaired one 200; a `flowRef` to a flow without a listener does not stop the start; `requiredProduct` `MULE_EE` | `munit_run.py --check-all-flows` |
| `autodiscovery-kernel` | an application with `api-gateway:autodiscovery` and no `ee:` element does not start on the Mule Kernel, and the finding names the schema | `munit_run.py` |
| `error-fields-and-dates` | on Java 17 `error.muleMessage` and `error.errors` are null after an HTTP 404, `error.errorMessage` and `error.childErrors` work; `YYYY` is the week-based year, `hh` the hour of 12, `DD` the day of the year, an unquoted `T` fails where the pattern is used | `munit_run.py` |
| `correlation-header` | an `x-correlation-id` header set in `http:headers` replaces the one the connector sends, with `sendCorrelationId` `ALWAYS`, `AUTO` or `NEVER`; the receiver gets one value; `correlationId="vars.myId"` without `#[ ]` sends the text | `munit_run.py` |
| `error-description` | `error.description` was a String in every case measured here: a `raise-error` without a description, a description expression that returns null, mocked errors, HTTP and DataWeave errors | `munit_run.py` |
| `error-type-case` | Mule keeps error types in upper case. A namespace in lower or mixed case becomes upper case, in `raise-error` and in a handler. The whole target of an `error-mapping` becomes upper case too. A handler whose identifier has lower-case letters starts but never takes the error | `munit_run.py` |
| `error-type-case-raise` | a `raise-error` whose identifier has lower-case letters stops the start with "Could not find error" | `munit_run.py` |
| `http-default-timeout` | an `http:request` without `responseTimeout` fails with `HTTP:TIMEOUT` after 10 seconds | `munit_run.py` |
| `backslash-property-path` | a `configuration-properties` file path with a Windows backslash (`config\dev.yaml`) is found on macOS, so the checks read it as a folder separator | `munit_run.py` |
| `stale-matchers` | a `mock-when`, `spy` or `verify-call` that matches no processor is ignored and the tests pass; matching is exact; a shared `doc:id` counts both processors; the script warns about each such matcher | `munit_run.py` |
| `transactions` | on Derby, VM and HTTP: which error handler commits or rolls back (also after a SQL error, in a called flow, in an inner try), `NOT_SUPPORTED` operations and HTTP calls stay, a `vm:publish` is rolled back, a second resource in a local transaction and a nested `ALWAYS_BEGIN` fail, `BEGIN_OR_JOIN` joins, scopes inside roll back with it and `until-successful` keeps failed attempts, a transactional `vm:listener` with a redelivery policy, with the default count, without a policy and with a catch-all `on-error-continue`; `parallel-foreach` and `scatter-gather` run one after the other inside a transaction, `async` runs outside it and has no default concurrency limit | `munit_run.py` |

Run them all, or some by name:

```
make probes
uv run python tools/probes.py batch object-store
```

To check that the measured behaviour still holds on another runtime, such as a new patch of the LTS line or the next LTS version, run them with `--runtime` (and `--munit` for another MUnit version): `uv run python tools/probes.py --runtime 4.9.24`. The expected results stay the same, so a mismatch shows a behaviour that changed. The runtime must be in the local Maven repository first: one MUnit run without `--offline` downloads it. On 2026-12-18 every probe matched on 4.9.24, the latest 4.9 LTS patch then.

Each probe runs offline in a temporary copy, so no build output stays here. Maven must find every artifact in the local repository: Mule 4.9.22, MUnit 3.7.5, mule-maven-plugin 4.10.3 and 4.3.0, the Object Store connector 1.3.4, for `transactions` the Database connector 1.16.6, Derby 10.16.1.1 (derby, derbyshared, derbytools), the VM connector 2.0.4 and the HTTP connector 1.11.1, for `non-repeatable-stream` the File connector 1.5.7, for `oauth-refresh` and `oauth-refresh-hang` the OAuth module 1.1.32, and for `batch`, `autodiscovery` and `cache-scope` the Enterprise Edition runtime, which needs access to the MuleSoft Enterprise repository. A run online once, outside this tool, fills the local repository. A probe whose script reports `environment`, for example because an artifact is missing, shows as "not run", not as a difference. CI never runs probes.

To add a probe, see "Checking behaviour with a probe" in [CONTRIBUTING.md](../CONTRIBUTING.md). Put only deterministic values in the assertions: a count that changes from run to run belongs in the reference text, not in a probe.
