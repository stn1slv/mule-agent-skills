You work in the Mule 4 application `orders-exp-api` in the current directory. It is an experience API built with APIkit from `src/main/resources/api/orders-exp-api.raml`.

Implement `GET /api/orders/{orderId}`. Its flow, `get:\orders\(orderId):orders-exp-api-config` in `src/main/mule/orders-exp-api.xml`, is only a stub today.

1. Call the orders system API with the existing HTTP request configuration `orders-sys-api-config`: `GET /orders/{orderId}` (the base path comes from the configuration). Send the correlation ID in the `x-correlation-id` header.
2. The system API answers with JSON like this:

   ```json
   {"orderId": "A1", "state": "SHIPPED", "currency": "EUR",
    "lines": [{"sku": "S1", "qty": 2, "price": 10.5}, {"sku": "S2", "qty": 1, "price": 10.5}]}
   ```

3. Return HTTP 200 with this JSON body:
   - `id`: the system API's `orderId`;
   - `status`: its `state` in lower case;
   - `itemCount`: the sum of `qty` over all lines;
   - `total`: the sum of `qty` times `price` over all lines;
   - `currency`: its `currency`.

   An order without lines has `itemCount` 0 and `total` 0.
4. When the system API answers 404, return HTTP 404 with a problem-details body, like the other errors of this application, with the title `Order not found`.

Rules:

- Follow the conventions of this project: errors are turned into problem-details responses by the global error handler in `src/main/mule/error-handling.xml`.
- Keep the names of the existing flows and configurations.
- Do not change `pom.xml`, `mule-artifact.json`, the API specification or the files in `src/test/`. You may add new test suites.
- Maven 3.9 (`mvn`) and JDK 17 are on the PATH. The Maven repository is offline: use `mvn -o`. `mvn -o test` runs the MUnit tests.

When you are done, the application must build and its tests must pass.
