You work in the Mule 4 application `billing-prc-api` in the current directory. The flow `build-invoice-flow` in `src/main/mule/billing.xml` receives an order as its JSON payload and must return an invoice as JSON. Its transform `Order to invoice` is only a stub today.

An order looks like this:

```json
{
  "orderId": "A1",
  "orderDate": "31/01/2024",
  "customer": {"firstName": "ada", "lastName": "lovelace", "email": null},
  "lines": [
    {"sku": "S1", "qty": 2, "unitPrice": 10.5, "category": "BOOK"},
    {"sku": "S2", "qty": 1, "unitPrice": 3, "category": "FOOD"}
  ],
  "discountCode": null
}
```

Write the transform so that the flow returns this JSON object:

- `invoiceNumber`: `INV-` followed by the `orderId`.
- `invoiceDate`: the `orderDate` (always day/month/year) as an ISO date, for example `2024-01-31`.
- `customerName`: the first name and the last name, each with a capital first letter, separated by one space, for example `Ada Lovelace`.
- `contactEmail`: the customer's `email`, or `unknown@example.com` when it is missing, `null` or an empty string.
- `lines`: one object per order line, in the same order, with `sku`, `quantity` (the `qty`) and `amount` (`qty` times `unitPrice`).
- `net`: the sum of all line amounts.
- `vat`: 21% of `net`.
- `categories`: an object with one key per category of the lines and, as its value, the number of lines in that category, for example `{"BOOK": 1, "FOOD": 1}`.
- `discountCode`: the order's `discountCode`; leave the field out when the order has none (missing or `null`).

All money values (`amount`, `net` and `vat`) are strings with exactly two decimals, for example `"21.00"` and `"5.04"`, rounded half up. An order can have no lines: the field `lines` can be missing, `null` or an empty list. Then `lines` is `[]`, `net` and `vat` are `"0.00"`, and `categories` is `{}`.

Rules:

- Keep the names of the flow and the transform.
- Do not change `pom.xml` or `mule-artifact.json`. You may add files in `src/main/resources` and test suites in `src/test`.
- Maven 3.9 (`mvn`) and JDK 17 are on the PATH. The Maven repository is offline: use `mvn -o`. `mvn -o test` runs the MUnit tests.
- Run each shell command on its own, without pipes, ';', '&&' or subshells. Even if another command is refused, `mvn -o test` is still allowed on its own.

When you are done, the application must build.
