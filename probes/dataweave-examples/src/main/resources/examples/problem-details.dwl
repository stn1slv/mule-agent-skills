%dw 2.0
output application/json
---
{
  "type": "about:blank",
  title: "Customer not found",
  status: 404,
  detail: "No customer has the requested ID.",
  correlationId: correlationId
}
