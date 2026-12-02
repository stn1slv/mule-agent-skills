You work in the Mule 4 application `customers-prc-api` in the current directory. Its flows are in `src/main/mule/customers.xml`. The application works correctly, but it has no MUnit tests.

Write MUnit tests for `get-customer-flow` in a new suite `src/test/munit/customers-suite.xml`. The flow reads a customer from the customers system API (`GET /customers/{customerId}`, with the ID from the URI parameter `customerId`). The system API answers with JSON like this:

```json
{"customerId": "C1", "firstName": "Ada", "lastName": "Lovelace", "tier": "VIP", "active": true}
```

The tests must check each of these behaviours, so that a change that breaks one of them makes at least one test fail:

1. For an active customer, the flow returns JSON with `id` (the `customerId`), `fullName` (first name, a space, last name) and `tier` in lower case.
2. When the system API answers 404, the flow ends with the error `APP:CUSTOMER_NOT_FOUND`, and its error handler sets the HTTP status 404 and a problem-details body with the title `Customer not found`.
3. When the customer is not active (`"active": false`), the flow ends with the error `APP:CUSTOMER_INACTIVE` and the HTTP status 410.
4. For a customer with the tier `VIP`, the flow sends exactly one audit event to the audit system API (`POST /audit-events`, the request named `Send VIP audit event`).
5. For a customer with any other tier, the flow sends no audit event.

Rules:

- Do not change the application: `src/main/`, `pom.xml` and `mule-artifact.json` stay as they are. Add test files only, in `src/test/munit` and `src/test/resources`.
- The tests must not call real systems: mock the outbound HTTP requests.
- Do not disable tests.
- Maven 3.9 (`mvn`) and JDK 17 are on the PATH. The Maven repository is offline: use `mvn -o`. `mvn -o test` runs the MUnit tests.

When you are done, all tests must pass.
