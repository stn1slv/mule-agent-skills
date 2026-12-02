%dw 2.0
output application/json
---
{ fullName: payload.first ++ " " ++ payload.last, items: payload.items map ((i) -> i * 2) }
