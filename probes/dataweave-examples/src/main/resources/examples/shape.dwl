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
