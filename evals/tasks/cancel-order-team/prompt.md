You work in the Mule 4 application `orders-exp-api` in the current directory. It is an experience API built with APIkit from `src/main/resources/api/orders-exp-api.raml`. Implement the operation `POST /api/orders/{orderId}/cancellation`, which the specification already describes:

1. Read the order from the orders system API, as the existing operation does (`GET /orders/{orderId}`, configuration `orders-sys-api-config`). An unknown order returns 404 with the title `Order not found`.
2. An order whose `state` is `SHIPPED` or `DELIVERED` cannot be cancelled: return 409 with the title `Order cannot be cancelled`, and do not call the warehouse.
3. Otherwise release the reserved stock: `POST /reservations/{orderId}/release` on the warehouse system API, without a body. Add an HTTP request configuration with the name `warehouse-sys-api-config` for it. In `dev` its host is `warehouse-sys.dev.example.com`, port 443, HTTPS; in `test` it is `localhost`, port 8092, HTTP. The base path is `/api/v1`, and the timeouts are those of the orders system API.
4. Return 200 with `{"id": "<orderId>", "status": "cancelled"}`.

Every failure of the warehouse call returns 502 with the title `Warehouse error`. Error responses have the problem-details body of this application.

Rules:

- Write the operation the way this team writes its applications.
- Add MUnit tests for the new operation in a new suite.
- Keep the names and the behaviour of the existing flows and configurations.
- Do not change `pom.xml`, `mule-artifact.json`, the API specification or the existing test suite.
- Maven 3.9 (`mvn`) and JDK 17 are on the PATH. The Maven repository is offline: use `mvn -o`. `mvn -o test` runs the MUnit tests.

When you are done, the application must build and its tests must pass.
