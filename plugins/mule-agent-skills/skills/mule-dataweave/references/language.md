# DataWeave language

Measured with DataWeave 2.9 on Mule 4.9.9. The examples read this payload:

```json
{"customer": {"name": "Ada", "email": null}, "lines": [{"sku": "A", "qty": 2, "price": 1.5}, {"sku": "B", "qty": 1, "price": 3}], "tags": []}
```

## The shape of a script

```dataweave
%dw 2.0
import capitalize from dw::core::Strings
output application/json
var vatRate = 0.21
fun lineTotal(line) = line.qty * line.price
---
{
  customer: capitalize(payload.customer.name),
  total: sum(payload.lines map lineTotal($)),
  vat: sum(payload.lines map lineTotal($)) * vatRate
}
```

Output: `{"customer": "Ada", "total": 6, "vat": 1.26}` (with the writer's default indentation).

The header holds the version, imports, the `output` directive, `var` and `fun`; the body follows `---`. An `if` expression needs `else`: `if (x) "a"` alone does not compile ("Missing Else"). A conditional field or list item does not: `{a: 1, (b: 2) if (x)}`.

## Selectors

| Expression | Result |
|---|---|
| `payload.customer.name` | `"Ada"` |
| `payload.lines.sku` | `["A", "B"]`: a selector on an array selects in every element, one list deep. For `orders` with lists of `lines`, `payload.orders.lines.qty` is `null` without an error; write `(payload.orders flatMap $.lines).qty` |
| `payload.lines[0].qty` | `2` |
| `payload.lines[5]` | `null`: an index out of range is `null`, not an error |
| `payload.customer.phone` | `null`: a missing field is `null` |
| `payload.customer.phone.number` | `null`: selectors on `null` stay `null` |
| `payload."type"` | for keys that are reserved words: `type`, `default`, `if`, `as` and others must be quoted, as keys and as selectors. An unquoted one, as in `{case: 1}`, fails to compile with "The name `case` is a reserved word" and, unlike most compile errors, with no line number |

For repeated XML elements and attributes, see [formats.md](formats.md).

## null and default

- `default` replaces `null`, not an empty value. `payload.tags default ["none"]` is `[]`, because the list is empty, not `null`. Use `if (isEmpty(payload.tags)) ["none"] else payload.tags` when an empty value must be replaced too. `isEmpty(null)` is `true`.
- `default` behind `map` does not catch the error of an item: `(list map ($ as Number)) default []` raised an error. Put it inside: `list map ($ as Number default null)` (measured on Mule Kernel 4.9.22).
- `default` does not catch every error. Measured on Mule 4.9.22 with `minMuleVersion` 4.9.0: it gave its value for a failed coercion (`("abc" as Number) default 0` is `0`, and the same for `"abc" as Date`), for `++` with a null operand and for an invalid date format. It did not for a read error, a division by zero, `upper` of an object, a selector on a String or `dw::Runtime::fail`: these raised `MULE:EXPRESSION`. With `minMuleVersion` 4.4.0, `fail` was caught too, because the DataWeave language level follows `minMuleVersion` (DataWeave documentation).
- With `read`, `default` gave its value only for a null input or the JSON text `null`. `read("not json", "application/json") default "fallback"` and `read("", "application/json") default "fallback"` raised `MULE:EXPRESSION`. To fall back when a text cannot be read, use `dw::Runtime::try(() -> read(...))` and check its `success`. It was `false` also for an error in the middle of the text (`{"a": 1, bad}`).
- `++` and `default` group from left to right. So `payload.customer.email default "n/a" ++ "!"` is `(payload.customer.email default "n/a") ++ "!"`, but `"Customer " ++ payload.customer.email default "n/a"` is `("Customer " ++ payload.customer.email) default "n/a"`: when the email is null, the result is `"n/a"` and the text before `++` is lost. Measured on Mule 4.9.22: `"a" ++ null default "d"` is `"d"`, and `"a" ++ (null default "d")` is `"ad"`. Put the parentheses around the operand that can be null. `mule_lint.py` warns about `a ++ b default c` without parentheses (`concat-default`).
- Many core functions return `null` for `null`: `upper(null)`, `sizeOf(null)` and `null map $` are `null`. Operators do not: `"Customer " ++ payload.customer.email` fails with "You called the function '++' with these arguments: 1: String, 2: Null". Guard each value that can be `null`: `"Customer " ++ (payload.customer.email default "")`.

## Operators and comparison

- `1 == "1"` is `false`: values of different types are never equal. Convert first: `payload.id as String == "1"`.
- `"2" + 1` is `3`: arithmetic converts a numeric string. `"1,5" as Number` fails ("Cannot coerce String (1,5) to Number"); `"12.5" as Number` is `12.5`.
- `"true" as Boolean` is `true`. `p('key')` always returns a String, also for `true` or `8081` in the property file. Measured: `{ flag: p('flag') }` wrote `{"flag": "true"}`. Cast before you write it as JSON: `p('flag') as Boolean`, `p('limit') as Number`.
- String interpolation: `"Total: $(sum(payload.lines.qty))"` is `"Total: 3"`.
- `$` inside a string always starts interpolation, also in single quotes. Measured: `"cost 5$"` does not compile ("Unable to resolve reference of: `$`"), and `"id $abc"` and `'id $abc'` read a variable named `abc`. Write a literal dollar sign as `\$`: `"cost 5\$"` is `cost 5$`.
- Put parentheses around each comparison and each `map` that another operator follows. These group differently than they read:

  | Expression | Result |
  |---|---|
  | `["a", "b"] contains "a" and false` | fails: "Cannot coerce String (a) to Boolean" (`contains` takes `"a" and false`) |
  | `vars.flags contains vars.flag or true`, with `flags` `[false]` and `flag` `false` | `false`, without an error: `contains` takes `vars.flag or true`. `(vars.flags contains vars.flag) or true` is `true` |
  | `"ab" == "a" ++ "b"` | `"falseb"`, without an error: `("ab" == "a") ++ "b"` |
  | `[1, 2, 3] map (n) -> {v: n} filter ($.v > 1)` | fails: "You called the function 'filter' with these arguments: 1: Object" (the `filter` is inside the lambda) |
  | `([1, 2, 3] map (n) -> {v: n}) filter ($.v > 1)` | `[{"v": 2}, {"v": 3}]` |

  `startsWith`, `endsWith` and `matches` between two operands behave like `contains`: measured, each one failed with an `and` or `or` after its right operand, also when that operand was a call such as `trim(vars.t)`. The left operand runs in the same way to the start of the expression, and `mod` behaves like them. Measured on Mule 4.9.22, with `t` = `"abc"` and `n` = 7:

  | Expression | Result |
  |---|---|
  | `t is String and t matches /a.*/` | fails: "Cannot coerce String (abc) to Boolean" (`matches` takes `t is String and t`) |
  | `not t contains "z"` | fails: `contains` takes `not t` |
  | `n mod 2 == 1` | fails: `mod` takes `2 == 1` |
  | `1 + n mod 4` and `n mod 4 + 1` | `0` and `2`, without an error; with parentheses, `1 + (n mod 4)` is `4` |

  Brackets around the right operand alone do not help: `"abc" contains('a') and false` and `7 mod(2) == 0` failed too (Mule 4.9.22). Put them around the call, or write `contains(vars.t, "a")`.

  A comparison after such a call goes into its right operand too, also for `joinBy`, `splitBy`, `find`, `scan` and `replace ... with`. Measured on Mule 4.9.22:

  | Expression | Result |
  |---|---|
  | `["a"] contains "a" == true` | `false`, without an error: `contains` takes `"a" == true` |
  | `["a", "b"] joinBy "," == "a,b"` | `"afalseb"`, without an error |
  | `"a,b" splitBy "," == ["a", "b"]` | `["a,b"]`, without an error |
  | `"a-b" replace "-" with "+" == "a+b"` | `"afalseb"`, without an error |
  | `"abc" matches /a.*/ == true` | fails: "Expecting Type: `Regex`, but got: `Boolean`" |

  `not` also takes everything up to the end of the expression, and `!` does not. Measured on Mule 4.9.22:

  | Expression | Result |
  |---|---|
  | `not true and false` | `true`, without an error: it is `not (true and false)`. `!true and false` is `false` |
  | `not false or true` | `false`: it is `not (false or true)`. `!false or true` is `true` |

  Write `!isEmpty(payload.lines) and vars.ok`, or put parentheses around the `not`: `(not isEmpty(payload.lines)) and vars.ok`.

  `default` takes a comparison, a calculation and an `and` or `or` on its right as the fallback. Measured on Mule 4.9.22, with `x` = 5 and `ok` = `true`, each without an error:

  | Expression | Result |
  |---|---|
  | `x default 0 > 1` | `5`: it is `x default (0 > 1)`. `(x default 0) > 1` is `true` |
  | `x default 0 + 1` | `5`. `(x default 0) + 1` is `6` |
  | `ok default false and false` | `true`. `(ok default false) and false` is `false` |

  Put parentheses around each such call: `(t is String) and (t matches /a.*/)`, `(n mod 2) == 1`. The form `contains(t, "b")` needs none. `mule_lint.py` reports these (`infix-precedence`).

  In the guard of a `case`, a condition that starts with a parenthesis must stand in parentheses as a whole: `case s if ((s contains "a") and ok) -> 1`. Without the outer ones, `case s if (s contains "a") and ok -> 1` does not compile ("Invalid input"), and `case n if (n mod 2) == 1 -> 1` does not either (measured on Mule 4.9.22).

## Objects

- `++` on two objects that share a key keeps both entries, so JSON output writes the key twice. To change a field, remove it first: `(payload.customer - "email") ++ {email: "ada@example.com"}`.
- `update` changes a value at a path and keeps the rest: `payload update { case .customer.name -> "Grace" }`. A path does not go through a list: `case .lines.qty` changed nothing, without an error. Write `case l at .lines -> l map ($ update { case .qty -> 9 })`.
- **A number selects by position, not by key.** With `{"1": "open", "2": "closed"}`, `status[1]` is `"closed"`. For a lookup table write `status[payload.code as String]`.
- `mapObject`, `pluck`, `filterObject` work on keys and values; `keysOf(obj)` lists the keys.

## Arrays

- `map`, `filter`, `reduce`, `flatMap`, `distinctBy`, `orderBy`, `groupBy`, `joinBy`, `sum`, `max`, `min`, `sizeOf` are core functions: no import.
- `sum([])` is `0`; `max([])` is `null`.
- `distinctBy $.id` treats all records without an `id` as one value and keeps only the first. Separate them first: `(list filter ($.id != null) distinctBy $.id) ++ (list filter ($.id == null))`.
- `find` gives `[]` when nothing is found, so `(list find "z") != null` is always true: use `contains`. `list[?($.qty > 5)]` without a match is `null`, while `filter` gives `[]`. `isEmpty` is true for both.
- `orderBy` with numbers and texts in one list depends on the order of the input. Convert first: `orderBy ($.qty as Number)`.
- `orderBy` sorts in ascending order; for descending numbers, negate: `payload.lines orderBy -$.qty`.
- `groupBy` returns an object. Select a group with a string, also when the grouping value is a number: `(payload.lines groupBy $.qty)["2"]`.
- An object key (`$$`, `keysOf`) has the type `Key` and never equals a string with `==`. Measured: `filterObject ($$ == "2")` gave `{}` without an error, and `filterObject (($$ as String) == "2")` gave the group.
- `null filter (...)` and `null map (...)` are `null`.
- A range slice that reaches outside the list or the text is `null`, not a shorter slice: `["x", "y"][0 to 5]` and `"abc"[0 to 5]` are `null`, so "take the first 5" loses a shorter list. Measured: `["x", "y"][0 to -2]` is `["x"]`, but `["x"][0 to -2]` is `null`. A `reduce` that rebuilds its list with such a slice loses the list; keep the parts in an accumulator object instead.
- `skipNullOn="everywhere"` removes null entries from arrays, but it does not renumber values computed before. Measured: `["a", null, "c"] map ((v, i) -> if (v == null) null else {seq: i, v: v})` wrote `seq` 0 and 2. When sequence numbers must have no gaps, remove the entries first, then number them.

## Functions that need an import

Only the functions of `dw::Core` are available without an import. Import the others from their module, or write the full name (`dw::core::Strings::capitalize("ada")`). The short name alone fails with "Unable to resolve reference of: `capitalize`" (or `countBy`, and so on):

| Module | Examples |
|---|---|
| `dw::core::Strings` | `capitalize`, `camelize`, `leftPad`, `rightPad`, `substringBefore`, `substringAfter`, `isNumeric` |
| `dw::core::Arrays` | `countBy`, `some`, `every`, `sumBy`, `divideBy`, `firstWith` |
| `dw::core::Objects` | `mergeWith`, `keySet`, `valueSet` |
| `dw::core::Dates` | `today`, `date`, `atBeginningOfMonth`; `atBeginningOfWeek` gives the Sunday |
| `dw::Crypto` | `HMACWith`, `HMACBinary`, `hashWith`. Always name the algorithm: without it they use SHA-1. `HMACWith` gives hexadecimal text; for a Base64 signature use `toBase64(HMACBinary(secret, content, "HmacSHA256"))`, with `toBase64` from `dw::core::Binaries` |

```dataweave
%dw 2.0
import capitalize, leftPad from dw::core::Strings
import countBy from dw::core::Arrays
output application/json
---
{
  name: capitalize("ada lovelace"),
  code: leftPad("7", 3, "0"),
  bigLines: payload.lines countBy ($.qty > 1)
}
```

Output: `{"name": "Ada Lovelace", "code": "007", "bigLines": 1}`.

## Modules of the project

A `.dwl` file under `src/main/resources` can be imported as a module: `src/main/resources/dw/Formats.dwl` is imported as `dw::Formats`. A module holds only `var`, `fun`, `type`, `ns` and `import` declarations: no `output` directive and no body. Use only letters, digits and underscores in the folder and file names of a module: a hyphen breaks the import (measured on Mule 4.9.9: `import * from dw::my-helpers` fails with `Invalid input "-h"`, and a folder `my-dw` the same way). A hyphen is fine in a script that is only loaded with `resource=`.

```dataweave
%dw 2.0
fun money(n: Number): String = n as String {format: "0.00"}
```

```dataweave
%dw 2.0
import dw::Formats
output application/json
---
{total: Formats::money(sum(payload.lines map ($.qty * $.price)))}
```

Output: `{"total": "6.00"}`.

Plain `p()` cannot be called inside a module; `Mule::p('key')` can (both measured). A module function that called `p('routing.providers')` failed when the script ran, with "Unable to resolve reference of: `p`", reported against the importing script; `mule_validate.py` and `--check-all-flows` did not find it. Use `Mule::p`, or keep the module free of properties, so that it can be tested alone: pass the values, or pass `p` itself as a function argument:

```dataweave
%dw 2.0
fun providerFor(code: String, prop: (String) -> Any): String = prop('routing.' ++ code)
```

and call it as `providerFor(vars.code, p)`. `import * from dw::Formats` makes `money` usable without the prefix. `mule_lint.py` warns (`dw-module`) when an imported module is neither in the DataWeave library nor a file of the project or of a dependency jar in the local Maven repository, and reports an error when a module name has a hyphen.
