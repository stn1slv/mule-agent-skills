%dw 2.0
import dw::Formats
output application/json
---
{total: Formats::money(sum(payload.lines map ($.qty * $.price)))}
