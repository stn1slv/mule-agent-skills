# Dates, times and numbers

Measured with DataWeave 2.9 on Mule 4.9.9.

## Dates and times

- `|2024-01-31|` is a `Date` literal.
- `"2024-01-31" as Date` is `|2024-01-31|`: without a format, the text must be ISO 8601.
- `"31/01/2024" as Date` fails: "Cannot coerce String (31/01/2024) to Date".
- `"31/01/2024" as Date {format: "dd/MM/yyyy"}` is the date, and it keeps that format: JSON output writes `"31/01/2024"`.
- `("31/01/2024" as Date {format: "dd/MM/yyyy"}) as String {format: "yyyy-MM-dd"}` is `"2024-01-31"`.
- `|2024-01-31| as String {format: "dd.MM.yyyy"}` is `"31.01.2024"`.
- `"2024-01-31 10:00" as LocalDateTime {format: "yyyy-MM-dd HH:mm"}` is a date and time without a zone.
- `|2024-01-31T10:00:00Z| >> "Europe/Amsterdam"` is `|2024-01-31T11:00:00+01:00|`: the same moment in another zone.
- A local time without a zone, given in Vienna, to UTC: `(("14.03.2026 05:12" as LocalDateTime {format: "dd.MM.yyyy HH:mm"}) ++ ("Europe/Vienna" as TimeZone)) >> "UTC"` is `|2026-03-14T04:12:00Z|`, and the same script gives the summer offset in July. `|Europe/Vienna|` is no literal: the script does not compile. Where the clock changes there is no error: 02:30 in the lost hour of March became 01:30 UTC (03:30 local), and 02:30 in the double hour of October was read as summer time (measured on Mule 4.9.22).
- `|2024-01-31| + |P1M|` is `|2024-02-29|`: adding a period keeps the date valid.
- `(|2024-03-01| - |2024-01-31|).days` is `30`. `.hours` and `.minutes` give only the rest: two days and 1.5 hours have `.hours` 1. For the total write `(b - a) as Number {unit: "hours"}`, which gives 49. `.months` is `null` (measured on Mule Kernel 4.9.22).
- `|2024-01-31T00:00:00Z| as Number` is `1706659200`, the seconds since 1970.

- A date parsed with a format keeps it only while the value itself is written: JSON output gives `"31/01/2024"`, but `as String` without a format and `++` with a text gave `"2024-01-31"`, and `+ |P1D|` gave `"2024-02-01"` (measured). Give the format each time you write a date.
- Reading a date with a format does not refuse a day that does not exist: `"31/02/2024" as Date {format: "dd/MM/yyyy"}` is 29 February, without an error (measured).
- Patterns follow Java: `yyyy` year, `MM` month, `dd` day, `HH` hour (0 to 23), `mm` minute, `ss` second, `XXX` zone offset. `mm` is minutes, `MM` is months.
- Letters that look right and are wrong, measured on Mule 4.9.22:
  - `YYYY` is the week-based year: `|2024-12-30| as String {format: "YYYY-MM-dd"}` is `"2025-12-30"`, and the 31st also became 2025. Which days of a year's last week belong to the next year depends on the locale's week rules. Use `yyyy`.
  - `hh` is the hour from 1 to 12: 15:04 became `"03:04"`. Use `HH`, or add `a` for AM and PM.
  - `DD` is the day of the year: 2024-12-30 gave `365`. Use `dd`.
  - `mm` in the place of the month is the minute: `|2024-12-30T15:04:05| as String {format: "dd/mm/yyyy"}` is `"30/04/2024"`, and `|2024-12-30| as String {format: "yyyy-mm-dd"}` fails. Use `MM`.
  - `MM` in the place of the minute is the month: 15:04:05 on 30 December became `"15:12:05"` with `HH:MM:ss`. Use `mm`.
  - A letter `T` must be quoted: `'T'`. `"yyyy-MM-ddTHH:mm:ss"` fails with "Unknown pattern letter: T" in a coercion to String and in reading a String. A DateTime that carries such a format failed when it was written out, while comparing it worked.
  - `mule_lint.py` reports these as `date-pattern`.
- A `Z` in quotes, `'Z'`, is only a letter and no time zone (measured on Mule 4.9.22):
  - Reading a text fails: `"2026-11-01T06:30:00.000Z" as DateTime {format: "yyyy-MM-dd'T'HH:mm:ss.SSS'Z'"}`. A text in this form needs no format, `as DateTime`, or `X` in place of `'Z'`.
  - Writing gives a wrong time without an error when the value is not in UTC: `|2026-11-01T06:30:00+01:00|` with that format is `"2026-11-01T06:30:00.000Z"`, one hour off. Convert first: `(value >> "UTC") as String {format: ...}` is `"2026-11-01T05:30:00.000Z"`.
- `now()` is the current date and time; `today()` needs `import * from dw::core::Dates`.

## Numbers

| Expression | Result |
|---|---|
| `"12.5" as Number` | `12.5` |
| `"1,5" as Number` | fails: "Cannot coerce String (1,5) to Number" |
| `0.1 + 0.2` | `0.3`: numbers are decimals, not binary floating point |
| `round(2.5)`, `round(-2.5)` | `3`, `-3`: halves round away from zero |
| `floor(2.7)`, `ceil(2.1)` | `2`, `3` |
| `1234.5 as String {format: "#,##0.00", locale: "en"}` | `"1,234.50"` |
| `2.345 as String {format: "0.00"}` | `"2.35"` |

- A number that must keep its decimals in the output, such as an amount, is a string with a format (`"6.00"`); as a number, JSON writes `6`.
- A format follows a locale: `1234.5 as String {format: "#,##0.00", locale: "de"}` is `"1.234,50"`. Without `locale` it uses the default locale of the Java VM (English on the machine where this was measured), so set `locale: "en"` when the output must always use a decimal point. Write the locale as `"de"` or `"de-DE"`: `"de_DE"` is ignored without an error.
- To read a number with a decimal comma, give the format and the locale: `"1.234,5" as Number {format: "#,##0.0", locale: "de"}` is `1234.5`. Without the locale the comma is a thousands separator: `"1,5" as Number {format: "#,##0.0"}` is `15`. Text after the number is dropped: `"12abc" as Number {format: "0"}` is `12`. Both without an error (measured).
- For a simple decimal comma without thousands separators, replacing the comma also works: `("1,5" replace "," with ".") as Number` is `1.5`.
