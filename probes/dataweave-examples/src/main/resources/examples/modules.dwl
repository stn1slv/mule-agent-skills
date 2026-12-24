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
