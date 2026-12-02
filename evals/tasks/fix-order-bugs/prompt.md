You work in the Mule 4 application `orders-exp-api` in the current directory. It is an experience API built with APIkit from `src/main/resources/api/orders-exp-api.raml`. `GET /api/orders/{orderId}` calls the orders system API through the HTTP request configuration `orders-sys-api-config` and maps its answer.

The support team reports two problems with `GET /api/orders/{orderId}`:

1. `itemCount` is wrong. For an order with two lines, one with quantity 2 and one with quantity 1, the API returns `itemCount` 2 instead of 3. `itemCount` must be the sum of the quantities of all lines.
2. For an order that does not exist (the system API answers 404), the API returns HTTP 500. It must return HTTP 404 with a problem-details body whose title is `Order not found`.

The existing tests pass, so they do not show these problems. Find the causes and fix them. Everything else must keep working as it does now.

Rules:

- Keep the names of the existing flows and configurations.
- Do not change `pom.xml`, `mule-artifact.json`, the API specification or the files in `src/test/`. You may add new test suites.
- Maven 3.9 (`mvn`) and JDK 17 are on the PATH. The Maven repository is offline: use `mvn -o`. `mvn -o test` runs the MUnit tests.

When you are done, the application must build and its tests must pass.
