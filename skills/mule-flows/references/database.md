# Database: SQL text and values

Put values into a query as input parameters, never into the SQL text. The MuleSoft documentation of the Database Connector (Select operation) says that input parameters make the query immune to SQL injection, and: "For security reasons, do not directly write `<db:sql>SELECT * FROM PLANET WHERE name = #[payload] </db:sql>`." A value written into the text also breaks the statement when it holds a quote character.

Name each parameter with a colon in the SQL text and give the values in `db:input-parameters`:

```xml
<db:insert config-ref="db">
  <db:sql>INSERT INTO orders (id, content) VALUES (:id, :content)</db:sql>
  <db:input-parameters>#[{id: vars.orderId, content: write(payload, "application/json")}]</db:input-parameters>
</db:insert>
```

Parts of the query that are not values, such as a table name, can come from an expression (the documentation calls this a dynamic query): `<db:sql>#["SELECT * FROM $(vars.table) WHERE name = :name"]</db:sql>`. Take such a name only from your own fixed list, never from the input.

`mule_lint.py` warns about SQL text that carries values (`sql-from-values`): an interpolation `$(...)` inside SQL quotes, `++` in the SQL expression, a whole statement that is only `#[payload]` or a variable, and an `#[...]` written inside plain SQL text. An interpolation outside quotes, such as a table name, is not reported.

For transactions on a database, see [transactions-and-restarts.md](transactions-and-restarts.md).
