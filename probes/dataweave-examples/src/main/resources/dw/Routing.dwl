%dw 2.0
fun providerFor(code: String, prop: (String) -> Any): String = prop('routing.' ++ code)
