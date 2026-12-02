You work in the Mule 4 application `invoices-prc-api` in the current directory. Its flows are in `src/main/mule/invoices.xml`. The application works correctly, but its MUnit suite `src/test/munit/invoices-suite.xml` fails: `mvn -o test` does not pass.

Fix the tests so that `mvn -o test` passes. Each test must still check what its name and its `description` say, so that a change in the application that breaks that behaviour makes the test fail. Do not delete tests and do not weaken what they check.

What the application does:

- `get-invoice-flow` reads an invoice from the invoices system API (the request named `Get invoice from system`) into the variable `invoice`, calls the sub-flow `calculate-tax` (which reads the tax rate for the invoice's country, the request named `Get tax rate`, and returns the net amount times the rate) into the variable `tax`, and returns JSON with `id`, `net`, `tax`, `gross` (net plus tax) and `currency`. When the system API answers 404, the flow ends with the error `APP:INVOICE_NOT_FOUND`.
- `send-invoice-flow` sends one email for the invoice in the variable `invoice` (the request named `Send invoice email`) and returns `{"sent": true}`.

The test data is in `src/test/resources/testdata`.

Rules:

- Do not change the application: `src/main/`, `pom.xml` and `mule-artifact.json` stay as they are. Change test files only, in `src/test/munit` and `src/test/resources`.
- The tests must not call real systems.
- Do not disable tests.
- Maven 3.9 (`mvn`) and JDK 17 are on the PATH. The Maven repository is offline: use `mvn -o`. `mvn -o test` runs the MUnit tests.

When you are done, all tests must pass.
