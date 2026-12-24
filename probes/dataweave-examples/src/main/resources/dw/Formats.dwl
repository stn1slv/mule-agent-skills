%dw 2.0
fun money(n: Number): String = n as String {format: "0.00"}
