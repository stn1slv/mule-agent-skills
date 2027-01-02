# Assertions and errors

Measured on Mule 4.9.9 with MUnit 3.4.0, and again with MUnit 3.7.5 on Mule 4.9.9 and 4.9.22 with the same results, with the flows in [suites-and-events.md](suites-and-events.md).

## assert-that

`munit-tools:assert-that` evaluates `expression` and checks it with a matcher in `is`:

```xml
<munit-tools:assert-that expression="#[payload]" is="#[MunitTools::equalTo({id: 'A1', total: 10})]"/>
<munit-tools:assert-that expression="#[payload.total]" is="#[MunitTools::greaterThan(0)]"/>
<munit-tools:assert-that expression="#[payload.id]" is="#[MunitTools::startsWith('A')]"/>
<munit-tools:assert-that expression="#[sizeOf(payload)]" is="#[MunitTools::equalTo(2)]"/>
```

- `everyItem(...)` passes on an empty list, so check the size of the list too.
- **An empty response body has size -1, not 0.** Measured: `sizeOf(payload)` of an empty HTTP response (a 204, and a 200 with an empty body) was -1. Assert `#[output application/java --- isEmpty(payload.^raw)]`: it passed for an empty response with every `Content-Type`. `isEmpty(payload)` failed for an empty response with `Content-Type: application/json`, which a 204 can have too ("Unable to parse empty input", measured on Mule Kernel 4.9.22 with MUnit 3.7.5).
- **Compare structured payloads with a DataWeave value, not with a string.** A JSON payload compared with the object `{id: 'A1', total: 10}` passes. Compared with the string `'{"id": "A1", "total": 10}'`, it fails, because the payload is read as an object.
- **With an XML or CSV payload, start an expression that selects a value or calls a function with `output application/java ---`.** Without it, `#[payload.order.sku]`, `#[sizeOf(payload)]` or `#[payload.^raw as String]` fails with an error from the payload's writer: "CSV Structure should be either an `Array<Object>` or an `Object` but got String" or "Trying to output non-whitespace characters outside main element tree". `#[output application/java --- payload.order.sku]` passes.
- **Compare a whole payload with `#[payload]`, without the directive.** An XML payload compared with `MunitTools::equalTo(readUrl('classpath://expected.xml', 'application/xml'))` passes, and fails when an attribute differs. With `#[output application/java --- payload]`, the same comparison fails even on identical XML ("Expected: Attributes { id: "1" }"), because the Java output drops the attributes. On a CSV payload, `#[payload]` compared with an array of objects passes.
- The writer is chosen when an expression first runs, and later tests with the same expression text keep it. `#[payload.^raw as String]` on a JSON payload failed with the XML error after an earlier test had used the same expression on an XML payload, and passed on its own. This holds across all suites of one run, and MUnit did not run the tests in file order; the order also differed between MUnit 3.4.0 and 3.7.5. So a test can pass alone and fail in the full run, and which test fails can change with the MUnit version; the directive above avoids this.
- To compare with a file, read it as a value: `MunitTools::equalTo(readUrl('classpath://testdata/get-order/response.json', 'application/json'))`.
- Leave out fields that change on every run (IDs, timestamps) before you compare: `expression="#[payload - 'createdAt']"`.
- A variable set with `value="409"` holds the string `'409'`: `vars.httpStatus` then needs `MunitTools::equalTo('409')`. With `value="#[409]"` it is a number.

**Give `not(...)` a Java value.** `containsString`, `hasItem`, `hasSize` and `hasKey` are never met by a JSON or XML payload, so `is="#[MunitTools::not(MunitTools::containsString('secret'))]"` on `#[payload]` passed although the text was there (measured on Mule Kernel 4.9.22 with MUnit 3.7.5, probe `munit-green-by-mistake`). With `expression="#[output application/java --- payload.^raw as String]"`, or `#[output application/java --- payload.lines]` for `hasItem`, the check failed as it should. `mule_lint.py` reports it as `assert-never-fails`.

## assert with dw::test::Asserts

`munit-tools:assert` takes one DataWeave expression with the `dw::test::Asserts` matchers:

```xml
<munit-tools:assert>
  <munit-tools:that><![CDATA[#[import * from dw::test::Asserts --- payload must equalTo({id: 'A1', total: 10})]]]></munit-tools:that>
</munit-tools:assert>
```

The two sets of matchers do not mix (MUnit documentation): `MunitTools::` matchers only in `assert-that`, `dw::test::Asserts` matchers only in `assert`.

## Expected errors

When the flow under test ends with an error, set `expectedErrorType` on the test. MUnit fails the test when no error or another error arrives.

```xml
<munit:test name="orders-suite-get-order-flow-cancelled" tags="error-handling" expectedErrorType="APP:ORDER_CANCELLED">
  <munit:behavior>
    <munit-tools:mock-when processor="http:request">
      <munit-tools:with-attributes>
        <munit-tools:with-attribute attributeName="doc:name" whereValue="Get order from system"/>
      </munit-tools:with-attributes>
      <munit-tools:then-return>
        <munit-tools:payload value="#[MunitTools::getResourceAsString('testdata/get-order/order-cancelled.json')]" mediaType="application/json"/>
      </munit-tools:then-return>
    </munit-tools:mock-when>
  </munit:behavior>
  <munit:execution>
    <munit:set-event>
      <munit:attributes value="#[{uriParams: {orderId: 'A1'}}]"/>
    </munit:set-event>
    <flow-ref name="get-order-flow"/>
  </munit:execution>
</munit:test>
```

- Leave out `munit:validation` when it has nothing to check. An empty `<munit:validation/>` is a schema error that stops the whole run (`The content of element 'munit:validation' is not complete`).
- Name the exact type, never `ANY`: with `expectedErrorType="ANY"` a failed assertion in `munit:execution` counts as the expected error, and the test passes (measured on Mule Kernel 4.9.22 with MUnit 3.7.5; with the exact type it failed). `MULE:ANY` is the same, and a parent type matches its children: `MULE:CONNECTIVITY` passed for `HTTP:CONNECTIVITY`.
- **The error can come from any part of the test.** With `expectedErrorType`, an error of that type in `munit:behavior`, `munit:set-event` or `munit:validation` also made the test pass, although the flow raised nothing (measured on Mule Kernel 4.9.22 with MUnit 3.7.5). Leave out the validation, and for `MULE:EXPRESSION` also set `expectedErrorDescription`.
- `expectedErrorDescription` also checks the error's description. It passes when the description contains the text (measured with MUnit 3.7.5: `te` matched `text`), so write a long part of it.

### Checking what the error handler produced

`expectedErrorType` ends the test at the error, so the validation does not run and cannot read the response that `on-error-propagate` built. Measured: a test with `expectedErrorType` and `<munit-tools:fail/>` in its validation passed. `munit_run.py` reports such a validation as a warning. To check it, catch the error inside the test:

```xml
<munit:execution>
  <munit:set-event>
    <munit:attributes value="#[{uriParams: {orderId: 'A1'}}]"/>
  </munit:set-event>
  <try>
    <flow-ref name="get-order-flow"/>
    <error-handler>
      <on-error-continue type="APP:ORDER_CANCELLED"/>
    </error-handler>
  </try>
</munit:execution>
<munit:validation>
  <munit-tools:assert-that expression="#[payload.status]" is="#[MunitTools::equalTo(409)]"/>
  <munit-tools:assert-that expression="#[vars.httpStatus]" is="#[MunitTools::equalTo('409')]"/>
</munit:validation>
```

Measured: after the `try`, the payload and the variables are the ones the flow's error handler set. Name the exact error type in `on-error-continue`, so that another error still fails the test.

When the flow has an HTTP listener, testing through HTTP checks the real response instead: see [suites-and-events.md](suites-and-events.md).

### Errors the flow handles itself

When `on-error-continue` handles the error, the flow ends normally. Assert the payload it returns, and use `verify-call` to check the calls the handler must make or skip ([mocking.md](mocking.md)).
