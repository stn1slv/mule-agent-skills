---
name: mule-flows
description: Write, change and fix Mule 4 flows and their XML configuration in src/main/mule (flows, sub-flows, global elements, HTTP listeners and requests, APIkit routers, SOAP calls, Kafka listeners and producers, error handlers, error mappings, properties), then check the result with a static lint, the Mule Maven plugin validation and an MUnit run. Use for any change to a Mule 4 application's configuration files. Targets Mule 4.9.
license: Apache-2.0
compatibility: Python 3.9 or later (standard library only), JDK 17, Maven 3.9.x
---

# Mule 4 flows

This skill helps you write Mule 4 configuration that loads, starts and behaves as asked, and that follows the project's conventions. It covers Mule 4 only.

Models often get the Mule DSL wrong in ways that look right: an element in the wrong order, an error type that does not exist, a property no file defines. Do not trust a change until the checks in step 4 pass.

`<skill-dir>` below is the base directory of this skill, which you were given when the skill loaded. Run every command from the root of the Mule project (the folder with `pom.xml`), with `--project .`. When your working directory is not that folder, pass its absolute path instead: `--project /path/to/app`.

Run each command below as a separate call, exactly as shown, with `<skill-dir>` replaced by its full absolute path (on macOS and Linux it starts with `/`), the base directory shown when this skill was loaded; never guess it: no shell variables, `cd`, `;`, `&&`, pipes, or quotes around a path that has no spaces. Some agents allow only these exact commands, so a combined command can be refused while each single command is allowed. If a command is refused, run it again in this form before you conclude that you cannot run it. On Windows, write every path with forward slashes, such as `C:/Users/...`: Git Bash drops the backslashes of a path without quotes. There, `python3` can also be missing or only print "Python was not found", also when Python is installed: then write `python` or `py -3` instead of `python3` in every command. The JSON output is short: read it as it is.

## Related skills

When the task also reaches DataWeave scripts (`mule-dataweave`), MUnit tests (`mule-munit`) or the project setup: `pom.xml`, `mule-artifact.json`, property files (`mule-project`), load that skill if it is installed and follow its steps and checks too.

## Step 1: Load the conventions

Skip this when its output for this project is still in your context, from any skill, and the team file is unchanged.

```
python3 <skill-dir>/scripts/conventions.py --project .
```

The output holds the defaults, changed by the application's own patterns (`detected`) and by the team file `mule-conventions.yaml` of the project root, or else of its parent folder (`team_file`).

- **Read the team's documents before you write:** every file in `guides` for the sections you work on. Report `warnings` in your answer.
- `team_keys` lists what the team file set. It wins over the project's patterns, which win over the defaults.
- `must` rules are hard limits. `should` rules apply unless the user or the application clearly differs. `disabled_rules` are off.
- Exit code 3: the team file is invalid. Report the error and stop.

What the settings mean: [conventions.md](references/conventions.md).

## Step 2: Read the project before you write

Read `pom.xml` (connector versions, MUnit configuration, system properties for tests), every file in `src/main/mule`, the property files in `src/main/resources`, the API specification if there is one, and the tests in `src/test/munit`.

- Reuse the global elements that exist. Before you add a configuration, check whether one with the same purpose is there, usually in the global configuration file named in the conventions.
- Keep the names the project uses. Flow names that an APIkit router or a test refers to must not change.
- The first `doc:name` in a file needs `xmlns:doc="http://www.mulesoft.org/schema/mule/documentation"` on `<mule>`.
- Change `pom.xml`, `mule-artifact.json`, the API specification and existing tests only when the task asks for it.
- When `src/test/munit` has tests, run them now with the MUnit check of Step 4, before you change any file and before any `dw_run.py` call. Note which tests pass. A test that passes here and fails later was broken by your change. When some tests fail already, or the run cannot finish, note that, go on, and report it in your answer; fix those failures only when the task asks for it.
- In an existing application, run the lint of Step 4 now too and note its errors.
- When the user asks you to record first what a flow does today, load the `mule-munit` skill, if it is installed, read its `references/existing-behaviour.md`, and finish that recording before you change the flow. This also holds when the project has no tests yet. Without such a request, do not record; propose it when you plan a larger rework of a flow that no test covers. After a small change in such a flow, say in your answer that no test covers it.

## Step 3: Write the change

Load only the reference you need:

| You are working on | Read |
|---|---|
| HTTP listener or request, OAuth client credentials on a request and token errors, APIkit router, routes with a custom method such as `{id}:cancel`, the success status (204, 201), a trailing slash, a request body that allows more than one type, encoded characters in the path, special characters in path parameters (`http:uri-params`), redirects, element order inside them, MUnit tests that call the API over HTTP, API Manager autodiscovery (`api-gateway:autodiscovery`), platform credentials, gatekeeper in tests | [http-and-apikit.md](references/http-and-apikit.md) |
| Write or change a RAML or OAS contract: who may change it, what decides its content, optional, null, open types and patterns | [api-contracts.md](references/api-contracts.md) |
| Error handlers, error mappings, raised errors, retries with `until-successful`, error responses, statuses without an `HTTP:` error type (409, 410, 412), a reply whose body cannot be read, a reply or an input without the fields the flow needs | [error-handling.md](references/error-handling.md) |
| Flows, sub-flows, loops over pages (use `foreach`, not a flow that calls itself), variables, properties (also optional ones read with `p()`), expressions, plain-text attribute values, what each script of one `ee:transform` reads, an XML response kept with `target` and `targetValue`, streams that can be read once, loggers whose level is off | [flows-and-properties.md](references/flows-and-properties.md) |
| SOAP services: Web Service Consumer or HTTP, RPC WSDLs, the envelope and WS-Security, reading replies and faults | [soap.md](references/soap.md) |
| `foreach`, `parallel-foreach` and `scatter-gather` when an item fails (report failed items, call several systems at once), what they return, which variables survive, `maxConcurrency`, a collection that may be null or a single object, a list of messages such as the result of `email:list-imap` or `sftp:list`; duplicate messages (idempotency, deduplication) with `idempotent-message-validator` and an object store | [loops-parallel-and-duplicates.md](references/loops-parallel-and-duplicates.md) |
| Object store operations and expiry (`entryTtl`, `expirationInterval`), the cache scope (`ee:cache`, its key and invalidation), a watermark for a scheduled sync, `batch:job` (failed records, `acceptPolicy`, `on-complete`, the Enterprise runtime in tests, tests that wait for a job) | [object-store-and-batch.md](references/object-store-and-batch.md) |
| Transactions on a database, VM or JMS: `transactionalAction`, a `try` that begins one, which error handler commits or rolls back, nested transactions, a second resource, XA; a transactional listener with `redelivery-policy` and `REDELIVERY_EXHAUSTED`; what an object store, a persistent VM queue or a redelivery count keeps after a restart or redeploy | [transactions-and-restarts.md](references/transactions-and-restarts.md) |
| Database: input parameters in SQL text, a table name from an expression; error types and the SQLSTATE of a duplicate key, a lock or a timeout; `queryTimeout`, pool and `maxWait`; `db:bulk-insert`, generated keys, times in UTC | [database.md](references/database.md) |
| JMS: a message of another system (`inboundContentType`), names in the attributes, `persistentDelivery`, `maxRedelivery`, ack modes and what a failing flow does to the message, `jms:publish-consume`, error types | [jms.md](references/jms.md) |
| Kafka listener, batch listener, publish, consume: ack modes and redelivery, retry and dead-letter publish, defaults that can lose records, binary headers | [kafka.md](references/kafka.md) |
| Validating a message, a file or a reply against a JSON or XML schema (`json:validate-schema`, `xml-module:validate-schema`), a schema or a message with a `DOCTYPE`, single values with the Validation module (`validation:is-not-null`, `validation:all`), the error types they raise and what a handler can read | [validation.md](references/validation.md) |
| Email: `email:list-imap` in a `foreach`, attachments (CSV, content types, reading them too late), the time zone of `receivedDate`, `email:move-to-folder`, which mails `email:listener-imap` takes and what a failing flow does to them, `email:send` with recipients and attachments, error types | [email.md](references/email.md) |
| SFTP and File: listeners and their post actions (`autoDelete`, `moveToDirectory`, `renameTo`, a file read again on every poll), `sftp:read`, `sftp:write`, `sftp:move`, `sftp:list`, paths and `workingDir`, media types of files, error types | [file-and-sftp.md](references/file-and-sftp.md) |
| Loggers and logging: `message`, `category` and level, what never to log (attributes, headers, secrets), the correlation ID in a pattern, `log4j2.xml` and `log4j2-test.xml`, JSON lines | [logging.md](references/logging.md) |
| A check result you do not understand | [check-ladder.md](references/check-ladder.md) |

Keep the change small. Put every element in the order its schema requires: the references list the orders that are easy to get wrong.

When you are not sure how to write an element of a connector, ask for its attributes, allowed values and children instead of guessing or unpacking the connector's jar. The answer comes from the schema of the version in `pom.xml`; for core elements from the Mule version that its last line names, which can be newer than the project's. `email:` lists all elements of a namespace. The first call takes about ten seconds.

For an operation or a source, the answer ends with what it returns: the payload and the names of the fields in `attributes`. Ask for them before a flow or a mock reads a field of `attributes` that the references do not name. A wrong name is null at runtime, and a test whose mock has the same wrong name still passes.

```
python3 <skill-dir>/scripts/mule_schema.py describe email:send sftp:list --project .
```

When the task needs DataWeave scripts and `.dwl` modules, MUnit tests, new projects, `pom.xml` or property files, load the matching related skill above before you write them.

## Step 4: Check, fix, check again

Run the three checks in this order before you finish, also after a small change such as a rename, a new logger or a pom.xml edit. Fix what a check reports, then run the checks again from the first one. Stop only when all three pass.

When the project had tests in Step 2, do not wait for the end. Run the lint and the MUnit check after your first change to an existing flow, and after each change to a sub-flow that more than one flow calls, before you change anything else. Fix a test that passed in Step 2 and fails now first.

A refused script, pipe or combined command does not mean that the check commands are refused: run each check anyway, as a single call in the form shown. This holds for `python3` too: when your own `python3` command, such as an inline script, was refused, the `python3 <skill-dir>/scripts/...` checks are still separate commands, so try them before you report that they cannot run. Do not finish without the check results unless a check command itself was refused, and then say which one.

1. **Static lint** (a second or less, no Maven):

   ```
   python3 <skill-dir>/scripts/mule_lint.py --project .
   ```

   Exit 1 (`"status": "errors"`): a file is not well-formed XML, uses an undeclared namespace prefix, or breaks an error rule (`flow-ref`, `unreachable-handler`, `error-mapping-lost`, `json-text`, `http-protocol`, `wsc-address`, `status-code-text`, `kafka-attribute`, `kafka-serializer`, `infix-precedence`, `autodiscovery-flow`, `error-field`, `error-type-case`, `dw-module`, `schema`). Fix it before you run Maven. A finding that was already an error in Step 2, in code that the task does not touch, is not yours: leave it, and list it in your answer. Warnings (`config-ref`, `property`, `dw-module`, `event-before-spy`, `mock-target`, `error-mapping-any`, `json-text`, `store-default-null`, `credentials-redirect`, `transform-variable`, `parallel-unbounded`, `scheduler-overlap`, `kafka-producer-ack`, `kafka-poll-timeout`, `kafka-value-once`, `http-timeout`, `retry-unfiltered`, `date-pattern`, `error-namespace`, `concat-default`, `variable-name-space`, `retry-catch-all`, `expression-brackets`, `oauth-refresh-condition`, `sql-from-values`, `cron-time-zone`, `cache-invalidate-strategy`, `schema-file`, `logger-secret`, `logger-attributes`, `error-field`, `error-type-case`) do not fail the check. A few rules can give either; `severity` in the finding decides. Each finding names its rule; [check-ladder.md](references/check-ladder.md) says what each rule means and how to fix it. Fix the warnings on the flows, transforms, requests and mappings you add or change, and each one that is a typo or a missing definition. On existing code that the task does not touch, leave `transform-variable`, `error-mapping-any`, `credentials-redirect`, `parallel-unbounded`, `scheduler-overlap`, `kafka-producer-ack`, `kafka-poll-timeout`, `kafka-value-once`, `store-default-null`, `http-timeout`, `retry-unfiltered`, `date-pattern`, `error-namespace`, `concat-default`, `retry-catch-all`, `oauth-refresh-condition`, `sql-from-values`, `cron-time-zone`, `cache-invalidate-strategy`, `logger-attributes` and `logger-secret` findings as they are and list them in your answer; a `transform-variable` read of the old value on purpose, such as a swap or a counter, can stay. A `property` warning is expected for a value that `pom.xml` sets for tests (for example a dynamic port or `mule.env`) or that the deployment supplies. If `"complete"` is `false`, a file could not be read: the findings say which, and that file is unchecked.

2. **Maven validation** (a few seconds):

   ```
   python3 <skill-dir>/scripts/mule_validate.py --project .
   ```

   Exit 1: a schema error (wrong element, attribute or order), an unknown error type, a missing `flow-ref` target or a `config-ref` that names no global element. The plugin stops at the first file with schema errors, so run it again after each fix until `"status"` is `"clean"` and `"complete"` is `true`.

3. **MUnit run** (from about ten seconds):

   ```
   python3 <skill-dir>/scripts/munit_run.py --project . --check-all-flows
   ```

   `--check-all-flows` starts every flow, not only the ones a test calls, so a missing property or a DataWeave syntax error anywhere stops the start. It does not run those flows: only a test that runs an expression proves that it works, for example that a function exists. Exit 1 (`"failed"`): read the findings; a test failed or the application could not start. Exit 0 needs `"status": "passed"` with at least one test run.

Exit 3 from either Maven check means the check could not finish; it says nothing about your code yet. `mule_validate.py` reports `"partial"` when the schemas passed but the model checks could not run, and `"environment"` when Maven could not do the check. The finding names the cause and what to do: the JDK or Maven version, the credentials, a dependency Maven cannot resolve (which can also be a wrong name or version in `pom.xml`), an artifact missing in offline mode (run once without `--offline`), a port in use. Add `--offline` when there is no network and the local Maven repository already has every artifact. If `--check-all-flows` fails only because an unused listener cannot get its port or TLS material, run without it and say so in your answer. Report any other environment problem instead of working around it.

If the project has no MUnit tests, the `mule-project` skill can still start the application: `project_check.py --project . --start <env>` starts every flow with a generated empty test. Run it when that skill is installed; otherwise say that the runtime check did not run. Add a test for new behaviour when the task asks for tests or the project already tests similar flows. A test that calls an APIkit API over HTTP must enable both the router flow and the implementation flow of the operation as flow sources, besides any stub flow it uses (see [http-and-apikit.md](references/http-and-apikit.md)). When only a test you added fails while the application starts, check the test setup as well as the new flow.

A check counts as passed only with exit 0 and, for the lint and the validation, `"complete": true`. One exception: the lint also counts as passed with exit 1 when `"complete"` is `true` and every error it still shows was already an error in Step 2, in code that the task does not touch.

## Official MuleSoft documentation

For a topic that this skill and its references do not cover, read the official MuleSoft documentation through its index for language models: [official-docs.md](references/official-docs.md) lists the indexes and how to open the page for the project's version. When a measured note in the references states the versions the project uses, follow the note where the documentation disagrees; with other versions, treat the note as a starting point and say which source you followed.

## When you are done

Before you hand over:

- The last run of each check comes after your last change to the project's code, configuration or tests. If you made such a change after that run, run the checks again.
- Remove what you made only to check your work, inside the project folder or outside it: a scratch script or file, a log outside `target/`. Keep the tests and the test data of the project.
- Keep the project's `target/` folder, unless the task or the team allows no build output in the delivered project. Then remove `target/` as the very last step, after the last check, because the checks write to it.
- When you cannot remove a file, for example because the delete is refused, say which file and where it is.

Say what you changed, which checks you ran and their final status, anything you could not check, and what the task asked for that you did not do.
