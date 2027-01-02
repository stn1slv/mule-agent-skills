# Database

## SQL text and values

Put values into a query as input parameters, never into the SQL text. The MuleSoft documentation of the Database Connector (Select operation) says that input parameters make the query immune to SQL injection, and: "For security reasons, do not directly write `<db:sql>SELECT * FROM PLANET WHERE name = #[payload] </db:sql>`." A value written into the text also breaks the statement when it holds a quote character.

Name each parameter with a colon in the SQL text and give the values in `db:input-parameters`:

```xml
<db:insert config-ref="db">
  <db:sql>INSERT INTO orders (id, content) VALUES (:id, :content)</db:sql>
  <db:input-parameters>#[{id: vars.orderId, content: write(payload, "application/json")}]</db:input-parameters>
</db:insert>
```

Parts of the query that are not values, such as a table name, can come from an expression (the documentation calls this a dynamic query): `<db:sql>#["SELECT * FROM $(vars.table) WHERE name = :name"]</db:sql>`. Take such a name only from your own fixed list, never from the input.

`mule_lint.py` warns about SQL text that carries values (`sql-from-values`): an interpolation `$(...)` inside SQL quotes or in the place of a value (`WHERE id = $(vars.id)`, `IN ($(...))`, `VALUES ($(...))`), `++` in the SQL expression, a whole statement that is only `#[payload]` or a variable, and an `#[...]` written inside plain SQL text. Another interpolation, such as a table name after `FROM` or `ORDER BY`, is not reported.

A parameter is one value. Measured with Database connector 1.16.6 on H2:

- `name LIKE '%:name%'` found nothing, without an error: inside quotes `:name` is plain text. Write `name LIKE :name` and give `"%" ++ vars.name ++ "%"`.
- `id IN (:ids)` with a list of numbers failed with `DB:QUERY_EXECUTION`. With a list of texts, or a joined text such as `"a,b"`, it found nothing, without an error. Write one parameter for each value:

```xml
<db:select config-ref="db">
  <db:sql>#["SELECT id, name FROM orders WHERE id IN ($((vars.ids map ":id$($$)") joinBy ", "))"]</db:sql>
  <db:input-parameters>#[{(vars.ids map {("id$($$)"): $})}]</db:input-parameters>
</db:select>
```

An empty list gives `IN ()`, which is wrong syntax in most databases: skip the query then. `mule_lint.py` reports a `:name` that the parameters do not give, one inside quotes and `IN (:ids)` with a list (`sql-parameter`).

For transactions on a database, see [transactions-and-restarts.md](transactions-and-restarts.md).

## Errors

Measured with Database connector 1.16.6 on H2 2.4.240 and Derby 10.16.1.1, in memory (probe `database-errors`) and as servers, here and in the sections below. Other databases were not measured.

| What happened | Error type |
|---|---|
| The database refused the row: duplicate key, foreign key, check constraint, missing mandatory value, text too long | `DB:QUERY_EXECUTION` |
| The wait for a lock ran out | `DB:QUERY_EXECUTION` |
| `queryTimeout` ended the statement | `DB:QUERY_EXECUTION`; `DB:CONNECTIVITY` with the driver of the embedded Derby |
| Wrong syntax, unknown table or column | `DB:BAD_SQL_SYNTAX` |
| No connection: the database is not there, the login is refused (measured on H2), or the pool has no free connection within `maxWait` | `DB:CONNECTIVITY` |
| A `:name` in the SQL text that `db:input-parameters` does not hold | `MULE:UNKNOWN` |

So the type does not tell a duplicate key from a lock, and it can depend on the driver. The SQLSTATE does, and DataWeave can read it from the causes of the error, without a Java class. Put this function in a module, for example `src/main/resources/dw/sql.dwl`:

```dataweave
%dw 2.0
fun sqlStates(cause, depth: Number = 0): Array =
  if (cause == null or depth > 8) []
  else ((([cause.SQLState] filter ($ != null))
    ++ sqlStates(cause.nextException, depth + 1)
    ++ sqlStates(cause.cause, depth + 1)) distinctBy $)
```

```xml
<on-error-continue when="#[import sqlStates from dw::sql --- sqlStates(error.cause) contains '23505']">
  <logger level="INFO" message="The row is already stored"/>
</on-error-continue>
```

- Codes differ between databases, so look yours up. Measured on H2 and Derby: duplicate key `23505` on both, foreign key `23506` and `23503`, lock `HYT00` and `40XL1`, `queryTimeout` `57014` and `XCL52`.
- For `db:bulk-insert` the description can hold no reason (Derby server: "Non-atomic batch failure"). The real code is in `nextException`, which the function reads.
- `error.description` can quote values of the row (measured on both for a text that is too long). Do not send it to a caller, and do not log it when the values are confidential.
- In a transaction, catch the error outside the `try` that began it: an `on-error-continue` inside commits ([transactions-and-restarts.md](transactions-and-restarts.md)).

## Timeouts

- **Do not rely on `queryTimeout` to end a wait for a lock.** With 1 second it ended a long `SELECT` in time, but an update of a locked row waited for the lock timeout of the database (4 seconds in the probe). Set that timeout in the database or the connection too.
- **Give a `db:pooling-profile` a `maxWait`.** Without it, a call to a database that is not there failed only after 30 seconds or more, and with `maxWait="1"` after 1 second. `maxWait` also limits the wait for a free connection. Set `maxWaitUnit` with it.
- **A `db:select` keeps its connection until its rows are read to the end, or until the event ends.** `payload[0]` and `isEmpty(payload)` do not read to the end, also for one row. So a lookup in a loop takes one more connection for each item. Measured on Mule Kernel 4.9.22 with Database connector 1.16.6 and H2: with `maxPoolSize="3"`, the fourth item of a `foreach` failed with `DB:CONNECTIVITY` ("An attempt by a client to checkout a Connection has timed out"), which looks like a database that is down. Copy the rows with `targetValue="#[output application/java --- payload map $]"`: 8 of 8 items passed, and in a transaction too. `maxRows="1"` or `repeatable-in-memory-iterable` did not help. Better, read all rows with one query before the loop. `mule_lint.py` reports the mistake (`db-pool`).

## Reading rows

Measured on Mule Kernel 4.9.22 with Database connector 1.16.6 and H2:

- **`db:select` replaces `attributes` too.** `attributes.queryParams` of the listener is null after it. Give the select a `target`, or save the values first.
- **The names of the columns ignore case.** `payload[0].NUMBER` read a column that the database calls `number` (measured with H2 and lower-case names), so a query works on H2 and on a database with lower-case names. A mock or JSON made from the rows keeps the names as they are.
- **`maxRows="0"` means no limit:** all rows came back. Check a limit that comes from the request.

Measured with the probe `database-values` on H2 and Derby:

- **A `CHAR(n)` column arrives padded with spaces.** `AB` in a `CHAR(5)` column came as `"AB   "`, so `payload[0].CODE == "AB"` is false and the spaces go into the output. The `WHERE` clause ignored them: `CODE = :c` with `AB` found the row. Use `RTRIM(CODE) AS CODE` in the SQL, or `trim()` in DataWeave.
- **On Derby, `CHAR(...)` of a timestamp or a number is padded too.** `CHAR(CHANGED)` gave `"2026-11-18 07:05:12.45       "`, which is then not a valid date text. `CAST(CHANGED AS VARCHAR(30))` gave no spaces.
- **A parameter must fit the column.** `ID > :n` on an `INTEGER` column failed on every call with `DB:QUERY_EXECUTION` (SQLSTATE 22003) for `-2147483649` and for `2147483648`. For a start value below every ID, use the smallest value of the type, `-2147483648`, or a query without the condition.

A test that mocks the `db:` operation never runs the SQL, so it shows none of this.

## Writing rows

- **An update that finds no row is not an error.** `payload.affectedRows` was 0 (measured). Check it when the row must exist, for example to answer 404, or with a status in the condition (`WHERE ID = :id AND STATUS = 'NEW'`) to answer 409.
- **Insert or update in one statement** when a message can arrive twice. The statement depends on the database. Measured on H2 with `db:update`: `MERGE INTO ORDERS KEY(ID) VALUES (:id, ...)` gave `affectedRows` 1. PostgreSQL writes `INSERT ... ON CONFLICT ... DO UPDATE` (not measured).
- **`db:bulk-insert` is not all or nothing.** Without a transaction, the rows before a refused row stayed, and on H2 and the Derby server also the rows after it (in-memory Derby stopped at the refused row). In a `try transactionalAction="ALWAYS_BEGIN"` whose error propagates, no row stayed. An empty list is no error.
- **Generated keys** come back only with `autoGenerateKeys="true"`; otherwise `payload.generatedKeys` is empty. The driver chooses the name of the key: `ID` on H2, `1` on Derby. `valuesOf(payload.generatedKeys)[0]` works for both.
- **A time for a `TIMESTAMP` column without a time zone:** a `DateTime` such as `now()` can be stored in the time zone of the JVM, without an error (H2: `|2026-07-14T10:00:00Z|` was stored as 12:00 on a machine in central Europe). Derby refuses `DateTime` and `LocalDateTime`. Convert to the zone that the column holds, for example `(now() >> "UTC") as LocalDateTime` (H2 stored it unchanged). When the driver refuses that, pass a text and let the SQL convert it. On Derby `CAST(CAST(:at AS VARCHAR(19)) AS TIMESTAMP)` took a text in the format `yyyy-MM-dd HH:mm:ss`.
