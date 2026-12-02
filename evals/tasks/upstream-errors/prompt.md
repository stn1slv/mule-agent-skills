You work in the Mule 4 application `orders-exp-api` in the current directory. It is an experience API built with APIkit from `src/main/resources/api/orders-exp-api.raml`. `GET /api/orders/{orderId}` calls the orders system API through the HTTP request configuration `orders-sys-api-config`.

Today every failure of the system API, except 404, reaches the client as HTTP 500. Map the failures as follows. All responses keep the problem-details body of this application (`type`, `title`, `status`, `detail`, `correlationId`):

| System API failure | HTTP status | `title` | `detail` |
|---|---|---|---|
| Connection error, timeout, or HTTP 503 | 503 | `Orders service unavailable` | `The orders service is not available.` |
| HTTP 500 or HTTP 502 | 502 | `Bad gateway` | `The orders service returned an error.` |

The `detail` texts are fixed: they must not reveal the system API's address or its error text.

The existing behaviour stays: a found order returns 200 with its mapped body, and an unknown order returns 404 with the title `Order not found`.

Rules:

- Follow the conventions of this project: errors are turned into problem-details responses by the global error handler in `src/main/mule/error-handling.xml`.
- Keep the names of the existing flows and configurations.
- Do not change `pom.xml`, `mule-artifact.json`, the API specification or the files in `src/test/`. You may add new test suites.
- Maven 3.9 (`mvn`) and JDK 17 are on the PATH. The Maven repository is offline: use `mvn -o`. `mvn -o test` runs the MUnit tests.

When you are done, the application must build and its tests must pass.
