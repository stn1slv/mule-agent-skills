# Interfaces across several applications

An interface often spans more than one Mule application. A common split names them by layer: an experience application gives a channel its API, a process application orchestrates and maps between domains, and a system application wraps one backend. Not every interface needs every layer: follow the applications that the specification or the existing landscape names.

This page is common practice, except where a line says "Measured". The details it points to are measured in the references of the other skills.

## Plan

- One Mule project per application, each with its own `pom.xml`, property files and tests.
- When the specification adds to an application that already exists, extend it instead of creating a new one, and keep its operations, names and tests.
- Write down the contract between each caller and callee: method, path, request and response payloads, status codes and error bodies. When an API specification (RAML or OAS) exists, it is the contract; change it only when the task asks, as the API contracts reference of `mule-flows` describes. For messaging such as Kafka, write down the topic, the key, the headers, the payload and the error or dead-letter handling.

## A shared parent POM

Applications of one team often inherit from a parent POM, which can hold the runtime and MUnit versions, the plugins and the dependencies. Read the parent before you change a `pom.xml`:

- A plugin or a version that is missing from the application's `pom.xml` can come from the parent, so do not add it again. `mvn help:effective-pom` shows what Maven uses. Measured with Maven 3.9.16: an application whose `pom.xml` held only the parent, its `artifactId` and its packaging built, and its MUnit tests ran.
- For a new application, copy the `<parent>` element from an existing application of the same team, with its version and `relativePath`.
- A change in the parent reaches every application that uses it. To change one application, override the property or the setting in its own `pom.xml`. Change the parent only when the task asks for it, and name the other applications it affects.
- Maven looks for the parent at `relativePath` (by default `../pom.xml`), then in the repositories. When it finds none, the checks that run Maven stop: `mule_validate.py` and `munit_run.py` report `environment` with "Non-resolvable parent POM". `mule_lint.py` and `project_check.py` without `--start` do not run Maven and still work. Report the missing parent, and do not copy guessed versions into the application.

## Build order

Build the callee before the caller: system, then process, then experience. A caller's tests then mock the responses that the callee really returns.

## Calls between applications

- Configure each `http:request-config` with host, port, base path and response timeout from properties per environment, never with a fixed URL on `http:request`. See the `mule-flows` HTTP reference.
- Give each caller a response timeout longer than the slowest answer of the application it calls. Add up that application's calls in sequence; a call that `until-successful` retries can take its own timeout (plus its connection timeout, if one is set) times `maxRetries + 1`, plus `millisBetweenRetries` times `maxRetries`. Measured on Mule 4.9.9 with HTTP connector 1.11.1: a caller with `responseTimeout="1000"` called an application whose `until-successful` (`maxRetries="2"`, `millisBetweenRetries="1500"`) took about 3 seconds. The caller got `HTTP:TIMEOUT` after about 1.4 seconds, and the called flow kept running and finished its retries. So a shorter timeout above does not stop the work below: the caller reports a failure while the call can still succeed, and a retry from the caller repeats it. The timeout is not exact: when the answer came after 1.27 seconds, the same caller got no timeout.
- Carry one correlation ID through every application, so that one request can be followed in all their logs. An HTTP request sends it as `x-correlation-id` through `sendCorrelationId` on its configuration; add a header yourself only for a call that is not HTTP or a contract that names another header.
- For HTTP calls, errors cross the boundary as statuses. The callee chooses the status and the body; the caller maps the `HTTP:` error types to its own. Some statuses have no `HTTP:` error type: see the `mule-flows` error-handling reference.

## Tests

- Test each application alone. Mock the call to the next application with a response or an error from the contract; a mocked error carries no error body (see the `mule-munit` mocking reference). Do not start the other application in a test.
- When a contract changes, change the callee's tests and every caller's mocks in the same piece of work.

## Checks

Run the checks for each application with `--project` set to its folder, and report the results per application.
