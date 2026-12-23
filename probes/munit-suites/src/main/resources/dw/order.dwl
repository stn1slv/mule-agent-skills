%dw 2.0
fun status(document) = do {
  var lines = document.order.*line default []
  ---
  if (document.order.@cancelled != "true") "OPEN"
  else if (!isEmpty(lines) and isEmpty(lines filter ($.@void != "true"))) "VOIDED"
  else "CANCELED"
}
