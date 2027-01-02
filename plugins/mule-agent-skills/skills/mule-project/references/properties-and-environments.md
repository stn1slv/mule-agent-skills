# Property files and environments

Measured on Mule 4.9.9 with MUnit 3.4.0, unless a line says otherwise.

## One file per environment

```xml
<global-property doc:name="Default environment" name="mule.env" value="dev"/>
<configuration-properties doc:name="Environment properties" file="${mule.env}.yaml"/>
```

`src/main/resources/dev.yaml` and `prod.yaml` then hold the values of each deployed environment. Put the file for the tests, `test.yaml`, in `src/test/resources`: Mule loads it there in MUnit (measured), and it does not ship inside the deployable application. When the project already keeps its test file in `src/main/resources`, leave it there. The platform sets `mule.env` when it deploys the application; the MUnit plugin sets it for the tests:

```xml
<systemPropertyVariables><mule.env>test</mule.env></systemPropertyVariables>
```

Write the `file` as a path below `src/main/resources` that ends in `.yaml` or `.properties`. Measured on Mule 4.9.22: `${mule.env}.yml`, `classpath:common.yaml` and `config\${mule.env}.yaml` (`\$` makes the placeholder plain text) stop the start; `./common.yaml` and `config/${mule.env}.yaml` load. A `.properties` file with a single backslash before `u`, such as `dir=C:\users`, stops the start too: write `C:\\users` or `C:/users`.

Which `mule.env` wins, measured with all three set: a `-Dmule.env=prod` option wins over the plugin's `systemPropertyVariables` (`test`), which wins over the `global-property` (`dev`). So `mvn test` checks only the `test` files; the other environments are never loaded by the tests.

With this default, a deployment that forgets `mule.env` starts with the values of `dev` and no error (follows from the order above, not measured on a platform). Name `mule.env` in your answer as a value the deployment must set, or leave the default out, so that a missing value stops the start.

## Values are text

Mule reads YAML property files with YAML 1.1 rules and accepts only text values. A value that YAML reads as something else stops the start in that environment:

```
YAML configuration properties only supports string values, make sure to wrap the value with " so you force the value to be an string. Offending property is carrier.sys.port with value 443.
```

| Value without quotes | Result |
|---|---|
| `8081`, `-5`, `0x1F`, `12:30` (read as 750) | does not start (a number) |
| `0123` | does not start; read as the octal number 83 |
| `1.5` | does not start (a number) |
| `true`, `yes`, `no`, `on` | does not start (a boolean) |
| `null`, `~`, an empty value (`timeout:`) | does not start (a null) |
| `2024-01-31` | does not start (a date) |
| `dev`, `4.9.0`, `https://example.com/a` | works (text) |
| `""` | works (empty text) |

Write every value in double quotes: `port: "8081"`. For a value with a backslash, such as a regular expression or a Windows path, use single quotes: `pattern: '\d+'`. Measured on Mule 4.9.22: in double quotes `"\d+"` stopped the start, and `"a\tb"` became a text with a tab, without an error; in single quotes the text stayed as written. The error appears only when that environment's file is loaded, so a number in `prod.yaml` passes every test that runs in `test`.

Quote a key that looks like a number or a boolean too: `"404": "Not found"`, `"no": "Norway"`. Measured on Mule 4.9.22: `404:` and `no:` (also `yes`, `on`, `off`, `true` and `false`) stopped the start with "class java.lang.Integer cannot be cast to class java.lang.String", or the same for `java.lang.Boolean`. A key such as `404.message` is text.

A tab in the indentation also stops the start: "Couldn't read from file dev.yaml: while scanning for the next token".

A YAML list is read as one text value with the items joined by commas. Measured on Mule 4.9.9: a block list (`- alpha`, `- beta`) gave the String `"alpha,beta"` through `p()` and through `${...}`, and an inline list (`[gamma, delta]`) gave `"gamma,delta"` through `p()`. Split it in DataWeave (`p('orders.regions') splitBy ","`), and do not use a list for items that contain a comma. Quote every item that looks like a number or a boolean: `["400", "404"]` gave `"400,404"`, while `[400, 404]`, or a block list with an unquoted `400` or `true`, stopped the start with "List of complex objects are not supported as property values" (measured on Mule 4.9.22). `project_check.py` reports such a list (`yaml-type`).

## Keys written twice

- The same key twice under the same parent: the later value wins, without an error.
- A top-level block written twice replaces the whole earlier block. With

  ```yaml
  carrier:
    sys:
      host: "carrier-sys.example.com"
      basePath: "/api/v1"
  carrier:
    sys:
      basePath: "/api/v2"
  ```

  `carrier.sys.host` is gone, and the start fails with "Couldn't find configuration property value for key ${carrier.sys.host}". Change the value inside the existing block instead of adding a block.

## The same key in two files

Many projects load a common file and an environment file:

```xml
<configuration-properties doc:name="Environment properties" file="${mule.env}.yaml"/>
<configuration-properties doc:name="Common properties" file="config.yaml"/>
```

When both files define a key, the file declared first wins. Measured in both orders: with `config.yaml` declared first, its value was used and the environment file could not override it; with `${mule.env}.yaml` declared first, the environment value was used. So declare the environment file first when its values must override the common ones. Inside one file, the later key wins (see above).

## Every key in every environment

A key read by the configuration and missing in one environment's file stops the start there: "Couldn't find configuration property value for key ${carrier.sys.timeout}". This holds for `${key}`. A `p('key')` for a missing key does not stop the start: it gives `null` when the flow runs (measured), so `project_check.py --start` does not find it. When you add a key, add it to every environment's file, with that environment's value. Some teams set certain values on the platform instead (for example as Runtime Manager properties); keep to what the project already does for that kind of key.

Port properties listed in the MUnit plugin's `dynamicPorts`, such as `http.port`, get a free port in the tests.

## Checking other environments

`project_check.py --project .` reads every environment's files and reports the problems above with file and line. `project_check.py --project . --start prod` starts the application with `prod` in a throwaway copy: every flow is created, but listeners and schedulers do not start (a scheduler flow with a logger did not run in the measurement). Global configurations are created, and some connectors may open connections then, for example database pools, brokers or token providers; that was not measured. Start only environments whose systems you may reach from this machine. A start resolves every `${...}` placeholder; a `p()` call in an expression runs only when the flow runs, so a start did not fail for a `p('secure::...')` value encrypted with another key.

A `-Dmule.env` in the MUnit plugin's `<argLines>` cannot override the value that `--start` writes. Measured on Mule 4.9.22 with MUnit 3.7.5: `<argLines><argLine>-Dmule.env=dev</argLine></argLines>` alone made the application read the `dev` file, but with `mule.env` set to `prod` in `systemPropertyVariables` as well, which is where `--start` writes it, the application read the `prod` file.
