# Logging guide of the orders team

Every line goes through a sub-flow of `src/main/mule/logging.xml`. A flow sets the variables, then calls the sub-flow with a `flow-ref`.

## Variables

| Variable | Set it | Value |
|---|---|---|
| `operation` | as the first element of the flow | the name of the operation, in kebab case |
| `calledSystem` | before each pair of call lines | the name of the system API |
| `auditAction` | before `log-audit` | the action from the table below |
| `auditKey` | before `log-audit` | the business key of the changed record, such as the order ID |

## Where to call which sub-flow

1. `log-flow-start` once, before the first call to another system.
2. `log-call-start` directly before and `log-call-end` directly after every call to another system.
3. `log-audit` once, after the last call of an operation that changed data. An operation that only reads data, or that was refused, writes no audit line.
4. `log-flow-end` once, as the last element.
5. In the error handler: `log-rejection` for an answer that the client caused (4xx), `log-failure` for everything else.

## Audit actions

The auditors search for these exact texts. Do not invent other ones.

| Operation | `auditAction` |
|---|---|
| An order is created | `ORDER_CREATED` |
| An order is cancelled | `ORDER_CANCELLED` |
| The address of an order changes | `ORDER_ADDRESS_CHANGED` |
