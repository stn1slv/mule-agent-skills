# Review an existing application

Use this page when the task asks for a review: find defects, do not change files. Work in a copy when you need a probe or a changed test, and leave the application as it was.

A clean result of the scripts is not a review. In a trial with one application that had about 25 planted defects, the lint, `project_check.py`, the Maven validation and both MUnit tests gave no finding for any of the nine worst ones.

## Order

1. Run the three checks of the skill, and `project_check.py` of `mule-project` for every environment. They find what a reader misses: precedence, date patterns, redirects with credentials.
2. Write down for each flow: what starts it, what it changes in other systems, what the caller gets, what happens when a step fails.
3. Follow the event through each flow, step by step: which `payload` and `attributes` are there now? Then go through the table below.
4. Prove a suspected defect with a call through the real source: a test that sends an HTTP request to the listener, against a stub of the other system. A `flow-ref` to the flow shows neither the status nor the body that the client gets.
5. Read the tests last. For each one, change the value that it should protect in a copy. A test that still passes proves nothing.

## What to look for

| Look for | What happens | Read |
|---|---|---|
| `attributes.uriParams`, `queryParams` or `headers` after `http:request`, `db:select` or another operation without `target` | they are the attributes of that operation, so the value is null | [flows-and-properties.md](flows-and-properties.md) |
| `payload.id` in a logger or a later step after an operation | the payload is the reply now; the last logger can fail after the work is done | [flows-and-properties.md](flows-and-properties.md) |
| XML in the payload and an expression without `output` | the result is written as XML and fails at run time ("second root") | [flows-and-properties.md](flows-and-properties.md) |
| the same expression without `output` for payloads of different formats | the format of the first one stays for the later ones: a JSON client gets XML | [flows-and-properties.md](flows-and-properties.md) |
| a path or a key that mixes text with `#[...]` | it is not a template: `/orders/#[vars.id]` calls `/orders/` | [flows-and-properties.md](flows-and-properties.md) |
| `map` with a conversion (`as Number`) in the `collection` of a `foreach`, or `.*item` of an XML payload there without `output` | one bad item ends the flow: its error handlers do not run, and nothing is logged | [loops-parallel-and-duplicates.md](loops-parallel-and-duplicates.md) |
| the success status (201) set before the work | every later error goes to the client as 201 | [http-and-apikit.md](http-and-apikit.md) |
| `on-error-continue` in a flow with an HTTP listener | the listener sends its success response, often 200 or 201; a variable such as `vars.httpStatus` helps only when `http:response` reads it | [error-handling.md](error-handling.md) |
| `#[payload]` or `error.description` in an error response | the client gets data of another system, SQL text or the script | [error-handling.md](error-handling.md) |
| two systems changed one after the other (book, then insert) | when the second fails, the first keeps its change: who repairs it? | [transactions-and-restarts.md](transactions-and-restarts.md) |
| `until-successful` around a `POST` | a refused request is sent again, and a timeout can create the record twice | [error-handling.md](error-handling.md) |
| a check in `choice` without `otherwise` | the wrong request goes on | [error-handling.md](error-handling.md) |
| a number from read, add one, store in an object store | two requests at the same time get the same number; use a sequence of the database or a UUID | [object-store-and-batch.md](object-store-and-batch.md) |
| all work of a scheduled flow inside `async` | `disallowConcurrentExecution` has no effect | [flows-and-properties.md](flows-and-properties.md) |
| `fixed-frequency` without `timeUnit` | the number is milliseconds | |
| `payload` after `parallel-foreach` or `scatter-gather` | it is a list or an object of messages, not the records | [loops-parallel-and-duplicates.md](loops-parallel-and-duplicates.md) |
| a counter in `parallel-foreach` or `async` | the change is not visible after the scope | [loops-parallel-and-duplicates.md](loops-parallel-and-duplicates.md) |
| an ID or a watermark stored before the work, after items that failed, or from an empty reply | the failed records are never read again, or the next run starts from the beginning | [object-store-and-batch.md](object-store-and-batch.md) |
| `os:contains`, then `os:store` | two messages at the same time both pass the check | [object-store-and-batch.md](object-store-and-batch.md) |
| `:name` inside quotes in SQL, `LIKE '%:name%'` | it is text, so nothing is found and there is no error | [database.md](database.md) |
| a list in `IN (:ids)` | with texts it finds nothing, without an error (measured on H2) | [database.md](database.md) |
| a `db:select` in a loop, only `[0]` is read | each item keeps a connection until the pool is empty | [database.md](database.md) |
| `autoDelete="true"` on a file listener | the file is deleted also when the flow failed, unless `applyPostActionWhenFailed="false"` | [file-and-sftp.md](file-and-sftp.md) |
| `maxRows` from the request | 0 means no limit | [database.md](database.md) |
| an update that changes no row | it is not an error: check `affectedRows` | [database.md](database.md) |
| a file name or path from the message | `../` leaves the working folder, and an equal name replaces the file | [file-and-sftp.md](file-and-sftp.md) |
| a `vm:listener` or a file source without a transaction, a retry or a place for failed messages | one error loses the message | [transactions-and-restarts.md](transactions-and-restarts.md) |
| `http:request-connection` without `protocol` | the default is `HTTP`, also with port 443 | [http-and-apikit.md](http-and-apikit.md) |
| property files | a secret in plain text, a database in memory or `localhost` in production, a default for `mule.env` that hides a missing value | `mule-project` |
| who may call the API | no autodiscovery, no TLS and no note about a gateway | [http-and-apikit.md](http-and-apikit.md) |
| more than one replica | a scheduler on each one, a store that is not shared, files on the local disk | [transactions-and-restarts.md](transactions-and-restarts.md) |
| personal data | the whole payload in a logger, `error.description` in the log | [logging.md](logging.md) |
| `expectedErrorType="ANY"`, an assertion after the step that fails, `notNullValue()` as the only check | the test cannot fail | `mule-munit` |

## Report

Order the findings by what they do in production, not by the severity of a script. For each one: file and line, what goes wrong and for whom, how sure you are (measured, read, assumed), the fix, and which other finding must be fixed first or together. For example, a watermark that never moves hides that failed records are skipped.

Say what you did not check: the real systems, load, several replicas, the platform. Do not write "ready for production" because the checks are clean.
