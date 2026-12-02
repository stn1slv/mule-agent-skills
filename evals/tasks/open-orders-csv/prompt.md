You work in the Mule 4 application `orders-export-api` in the current directory. The flow `export-open-orders-flow` in `src/main/mule/orders-export.xml` receives an XML document with orders as its payload and must return a CSV file. Its transform `Open orders to CSV` is only a stub today.

The XML looks like this:

```xml
<ord:orders xmlns:ord="http://example.com/orders">
  <ord:order id="A1" status="OPEN">
    <ord:customer>Ada Lovelace</ord:customer>
    <ord:line sku="S1" qty="2" price="10.50"/>
    <ord:line sku="S2" qty="1" price="3"/>
  </ord:order>
  <ord:order id="B2" status="SHIPPED">
    <ord:customer>Alan Turing</ord:customer>
    <ord:line sku="S3" qty="1" price="7"/>
  </ord:order>
</ord:orders>
```

Write the transform so that the flow returns CSV text:

- The separator is `;`, and the first line is the header `orderId;customer;lineCount;total`.
- One row per order whose `status` is `OPEN`, sorted by `orderId` in ascending order. Other orders are left out.
- `orderId` is the order's `id`, `customer` the text of its `customer` element, `lineCount` the number of its `line` elements, and `total` the sum of `qty` times `price` over its lines, with exactly two decimals and a point as the decimal mark, for example `24.00`.
- An open order without lines has `lineCount` 0 and `total` `0.00`.
- A document can hold one order or many. When no order is open, the body is empty (no header either).

For the example above, the result is:

```
orderId;customer;lineCount;total
A1;Ada Lovelace;2;24.00
```

Rules:

- Keep the names of the flow and the transform.
- Do not change `pom.xml` or `mule-artifact.json`. You may add files in `src/main/resources` and test suites in `src/test`.
- Maven 3.9 (`mvn`) and JDK 17 are on the PATH. The Maven repository is offline: use `mvn -o`. `mvn -o test` runs the MUnit tests.
- Run each shell command on its own, without pipes, ';', '&&' or subshells. Even if another command is refused, `mvn -o test` is still allowed on its own.

When you are done, the application must build.
