You work in the Mule 4 application `shipments-prc-api` in the current directory. Its flows are in `src/main/mule/shipments.xml`. The application works correctly. Its MUnit suite `src/test/munit/shipments-suite.xml` has one test, and `mvn -o test` fails because the application coverage is far below the 80% that `pom.xml` requires.

Raise the MUnit application coverage to at least 80%, so that `mvn -o test` passes. The new tests must check the behaviour they reach, so that a change that breaks one of these behaviours makes at least one test fail:

`get-shipment-flow` reads a shipment from the shipments system API (`GET /shipments/{shipmentId}`, the request named `Get shipment from system`). The system API answers with JSON like this:

```json
{"shipmentId": "S1", "status": "IN_TRANSIT", "carrier": "DHL", "trackingNumber": "D123", "weightKg": 0.5}
```

1. The flow returns JSON with `id`, `status` in lower case, `fee` and `trackingUrl`.
2. The fee depends on the weight: 5 up to 1 kg, 12 above 1 kg up to 10 kg, 25 above 10 kg.
3. The tracking URL is `https://dhl.example.com/track/` followed by the tracking number for `DHL`, `https://ups.example.com/track/` followed by the tracking number for `UPS`, and `null` for any other carrier.
4. When the system API answers 404, the flow ends with the error `APP:SHIPMENT_NOT_FOUND` and its error handler sets the HTTP status 404 and a problem-details body with the title `Shipment not found`.

`cancel-shipment-flow` reads the shipment (the request named `Get shipment to cancel`) and cancels it in the system API (`POST /shipments/{shipmentId}/cancellation`, the request named `Cancel shipment in system`).

5. For a shipment that is not delivered, it sends exactly one cancellation request and returns `{"id": ..., "status": "cancelled"}`.
6. For a shipment with the status `DELIVERED`, it sends no cancellation request and ends with the error `APP:ALREADY_DELIVERED` and the HTTP status 409.

Rules:

- Do not change the application or the build: `src/main/`, `pom.xml` and `mule-artifact.json` stay as they are, including the coverage settings. Add or change test files only, in `src/test/munit` and `src/test/resources`.
- The tests must not call real systems: mock the outbound HTTP requests.
- Do not disable tests.
- Maven 3.9 (`mvn`) and JDK 17 are on the PATH. The Maven repository is offline: use `mvn -o`. `mvn -o test` runs the MUnit tests and checks the coverage.

When you are done, `mvn -o test` must pass.
