# Interfaces across several applications

An interface often spans more than one Mule application. A common split names them by layer: an experience application gives a channel its API, a process application orchestrates and maps between domains, and a system application wraps one backend. Not every interface needs every layer: follow the applications that the specification or the existing landscape names.

This page is common practice, not a measurement: the details it points to are measured in the references of the other skills.

## Plan

- One Mule project per application, each with its own `pom.xml`, property files and tests.
- When the specification adds to an application that already exists, extend it instead of creating a new one, and keep its operations, names and tests.
- Write down the contract between each caller and callee: method, path, request and response payloads, status codes and error bodies. When an API specification (RAML or OAS) exists, it is the contract; change it only when the task asks, as the API contracts reference of `mule-flows` describes. For messaging such as Kafka, write down the topic, the key, the headers, the payload and the error or dead-letter handling.

## Build order

Build the callee before the caller: system, then process, then experience. A caller's tests then mock the responses that the callee really returns.

## Calls between applications

- Configure each `http:request-config` with host, port, base path and response timeout from properties per environment, never with a fixed URL on `http:request`. See the `mule-flows` HTTP reference.
- Carry one correlation ID through every application, so that one request can be followed in all their logs. An HTTP request sends it as `x-correlation-id` through `sendCorrelationId` on its configuration; add a header yourself only for a call that is not HTTP or a contract that names another header.
- For HTTP calls, errors cross the boundary as statuses. The callee chooses the status and the body; the caller maps the `HTTP:` error types to its own. Some statuses have no `HTTP:` error type: see the `mule-flows` error-handling reference.

## Tests

- Test each application alone. Mock the call to the next application with a response or an error from the contract; a mocked error carries no error body (see the `mule-munit` mocking reference). Do not start the other application in a test.
- When a contract changes, change the callee's tests and every caller's mocks in the same piece of work.

## Checks

Run the checks for each application with `--project` set to its folder, and report the results per application.
