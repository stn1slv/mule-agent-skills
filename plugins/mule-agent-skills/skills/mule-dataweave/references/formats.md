# Formats: JSON, XML, CSV and Java

Measured with DataWeave 2.9 on Mule 4.9.9.

## Readers and writers

The media type of the input decides how DataWeave reads it; the `output` directive decides how the script writes. Properties of the reader go into the media type, properties of the writer into the `output` directive:

- Reader: `application/csv; separator=";"`. Quote a property value that holds `;` or another special character: `application/csv; separator=;` cannot be parsed. `dw_run.py` reports that as an `input` error.
- Writer: with `output application/json indent=false, skipNullOn="everywhere"`, the body `{name: "Ada", gone: null, a: 1}` is written as `{"name": "Ada","a": 1}`: one line, without the `null` field. `output application/csv separator=";"` writes `sku;qty`.

`dw_run.py` shows the exact text the writer produced, so a wrong writer property is visible in its output.

## JSON

- A field whose value is `null` is written as `null` unless the writer has `skipNullOn`.
- An object built with `++` from two objects that share a key writes that key twice: see [language.md](language.md).

## XML input

```xml
<orders xmlns:o="http://example.com/orders"><order id="1"><o:sku>A</o:sku><qty>2</qty></order><order id="2"><o:sku>B</o:sku><qty>3</qty></order></orders>
```

| Expression | Result |
|---|---|
| `payload.orders.order.@id` | `"1"`: a selector on repeated elements returns the first one only |
| `payload.orders.*order.@id` | `["1", "2"]`: `*` selects every repeated element |
| `payload.orders.order.qty` | `"2"`: element text is a string |
| `payload.orders.order.qty as Number` | `2` |
| `payload.orders.order.sku` | `"A"`: a namespaced element is found without its prefix |
| `payload.orders.order.o#sku` | `"A"`, with `ns o http://example.com/orders` in the header: selects by namespace |
| `payload.orders.order.nothing` | `null` |

An empty element is `null` too: for `<order id="1"/>`, `payload.order != null` is `false` although the element is there and has an attribute. To ask whether the element is there, test the key: `payload.order?` is `true` for it, and `false` when it is missing (measured on Mule 4.9.9 and 4.9.22).

For repeated elements at two levels, repeat the `*`: `*order.*line`. `payload.orders.*order.@id` leaves out an order without the attribute; when positions count, write `payload.orders.*order map $.@id`. On a JSON list, `payload.*lines` is a list in a list, so use `payload.lines` there.

Use `*` whenever an XML element can repeat, also when the sample has only one: with one element, `payload.orders.*order` is still an array. With no matching element it is `null`, so write `payload.orders.*order default []` before `map` or `filter`.

## XML output

XML has exactly one root element, so the body must be an object with exactly one key. `output application/xml` with `{a: 1, b: 2}` fails: "Trying to output second root, <b>, while writing Xml". Wrap the content: `{order: {a: 1, b: 2}}`. Attributes are written with `@`: `{order @(id: "1"): {sku: "A"}}`.

Write a list with parentheses, `{items: {(list map {item: $})}}` (measured on Mule Kernel 4.9.22):

| Script | Two values | Empty list |
|---|---|---|
| `{items: {(list map {item: $})}}` | `<items><item>1</item><item>2</item></items>` | `<items/>` |
| `{items: list map {item: $}}` | `<items>` twice, with one item in each | `<items/>` |
| `{item: list map $}` | `<item>1</item><item>2</item>` | `<item/>`: the receiver reads one empty item |

## CSV input and output

```csv
sku,qty
A,2
B,3
```

- With a header row (the default), each row becomes an object, and every value is a string: `payload[0]` is `{"sku": "A", "qty": "2"}`.
- Arithmetic converts numeric strings (`sum(payload.qty)` is `5`), but a value copied to the output stays a string: `{qty: payload[0].qty}` writes `"qty": "2"`. Convert each field that must be a number: `$.qty as Number`.
- For a file without a header row, use `application/csv; header=false`; the columns are then `column_0`, `column_1` and so on. When a title line stands above the header, set `headerLineNumber=2`: the lines count from 1.
- `output application/csv` takes an array of flat objects. The keys of the first object become the header, and every later row is written by position, not by key. Measured: `[{a: 1, b: 2}, {b: 3, a: 4}]` wrote `3,4` under `a,b`, and a row without `a` put `b` under `a`, both without an error. Build every row with the same keys in the same order, with an empty text for a missing value.

## Java output

`output application/java` produces Java objects (maps, lists, strings, numbers), for example to set a variable that later processors read with selectors. It has no text form: `dw_run.py` shows it as DataWeave, with `media_type` `application/dw`.

Do not put an XML value into Java output. It becomes Java maps: a repeated element keeps only its last occurrence, and attributes are lost, without an error (measured on Mule 4.9.22 with an `http:request` `targetValue` and an `ee:set-variable`). Select the plain values and attributes you need from the XML in the script, not an XML subtree, keep the XML as the payload or in a `target` without `targetValue`, or keep its text with `write(payload, "application/xml")`.

`skipNullOn` works for JSON, XML, YAML and NDJSON output, not for Java or CSV (measured). Measured with `dw_run.py` on Mule 4.9.9: `output application/java skipNullOn="everywhere"` failed at run time with "Option `skipNullOn` is not valid". To leave out a null field in Java output, write the key conditionally: `(middleName: payload.middleName) if (payload.middleName != null)`.
