%dw 2.0
/** The SQLSTATEs in the causes of a database error. A bulk insert has the real one in nextException. */
fun sqlStates(cause, depth: Number = 0): Array =
  if (cause == null or depth > 8) []
  else ((([cause.SQLState] filter ($ != null))
    ++ sqlStates(cause.nextException, depth + 1)
    ++ sqlStates(cause.cause, depth + 1)) distinctBy $)
