# The check scripts

All three scripts print one JSON object and use the same exit codes: 0 success, 1 a problem in the application, 2 a usage error (for example `--project` is not a Mule project), 3 the check could not finish (an environment problem, or for `mule_validate.py` a `partial` result). Exit 0 alone is not enough for the lint and the validation: `complete` must also be `true`, or some input was not checked. Each finding has a `severity`, a `file` and `line` when known, and a `message`.

## mule_lint.py: static lint

No Maven, so it is fast. Output: `check`, `status` (`clean` or `errors`), `complete`, `findings`. Each finding names its `rule`:

- `xml` (error): a file in `src/main/mule` is not well-formed XML or uses an undeclared namespace prefix. Mule cannot load it.
- `config-ref` (warning): a literal `config-ref` names no global element in the project's files or in files that they import from a dependency jar in the local Maven repository. It can be right when the element comes from an imported file that the check cannot read; then one warning lists all missing names. `mule_validate.py` gives the certain answer.
- `property` (warning): a `${key}` has no definition in the property files the configuration loads (also from a dependency jar), in a `global-property` or among the built-in properties. When an imported file cannot be read, one warning lists all missing keys. It is expected for a value that `pom.xml` sets for tests (for example a dynamic port or `mule.env`) or that the deployment supplies; otherwise it is usually a missing definition. Keys that a deployment section of `pom.xml` sets, such as the `properties` of `runtimeFabricDeployment`, are one warning that names them: a test or local run needs a value from another source, such as a test property file.
- `dw-module` (warning): a DataWeave script imports a module that is neither in the DataWeave 2.9 library nor a `.dwl` file of the project or of a dependency jar in the local Maven repository.
- `unreachable-handler` (error): an `on-error-propagate` or `on-error-continue` can never run, because an earlier handler of the same error handler has no `when` and takes all of its errors, also through a measured parent type, such as `HTTP:CLIENT_SECURITY` above `HTTP:UNAUTHORIZED` ([error-handling.md](error-handling.md)).
- `status-code-text` (error): `attributes.statusCode` is compared with `==` or `!=` to a string, such as `'401'`. The status code is a Number, so the condition is always false (`!=`: always true).
- `infix-precedence` (error): `contains`, `startsWith`, `endsWith` or `matches` between two operands, followed by `and` or `or` outside parentheses, such as `payload.tags contains "a" and vars.ok`. The call takes the `and` and what follows as its right operand, so the expression fails or gives a wrong value. Write `(payload.tags contains "a") and vars.ok` (`language.md` of `mule-dataweave`).
- `transform-variable` (warning): a script of an `ee:transform` reads `vars.name` while another `ee:set-variable` of the same transform sets that variable. The script gets the value from before the transform: null for a new variable, otherwise the old value. Read it in a later processor or compute the value in the script ([flows-and-properties.md](flows-and-properties.md)). A swap of two variables on purpose can stay. Not reported: a read of the old value while the other script sets `null`, and `vars.name default <literal>` read with the same default.
- `error-mapping-any` (warning): an `error-mapping` has no `sourceType`, so it maps every error of the operation, connectivity and timeout errors too. Set the type you mean; write `sourceType="ANY"` when mapping every error is intended. A mapping on a `validation:` operation is not reported: it makes no connection.
- `kafka-producer-ack` (warning): a Kafka producer connection uses a weaker `producerAck` than `messaging.kafka-producer-ack` of the team's conventions (`ALL` by default; a missing attribute means `NONE`). With `NONE`, `kafka:publish` returns before the broker stores the record, and a rejected record is lost without an error. Set the required value; see [kafka.md](kafka.md) and [conventions.md](conventions.md).
- `kafka-attribute` (error): a Kafka connection has a `bootstrapServers` or `topicPatterns` attribute. The schema accepts it, but Mule reads a fixed or `${...}` value as the name of another element and refuses a `#[...]` value, so the application does not start. Use the child elements `kafka:bootstrap-servers` and `kafka:topic-patterns` ([kafka.md](kafka.md)).
- `autodiscovery-flow` (error): the `flowRef` of an `api-gateway:autodiscovery` names no flow, a sub-flow, or a flow without an `http:listener` source. Point it at the flow whose source is the API's listener. MUnit does not show it by default; see [http-and-apikit.md](http-and-apikit.md).
- `credentials-redirect` (warning): an `http:request` sends credentials (an `Authorization`, API key or client secret header, or authentication or such a default header in its configuration) and follows redirects, so a redirect to another host receives them. Set `followRedirects="false"` on the request or on its `http:request-config`. Headers taken from a variable (`#[vars.headers]`) count when the project sets that variable to a map with such a header.
- `parallel-unbounded` (warning): a `parallel-foreach` without `maxConcurrency` calls a connector or a flow, so it starts every item at once. Set `maxConcurrency` to what the called system can take ([loops-parallel-and-duplicates.md](loops-parallel-and-duplicates.md)). Calls of the validation, Object Store and JSON logger modules do not count.
- `scheduler-overlap` (warning): a `scheduler` without `disallowConcurrentExecution="true"`, so a new run starts while the previous one still runs. Set it unless runs may overlap ([flows-and-properties.md](flows-and-properties.md)).

`complete: false` means a file could not be analysed; the findings say which.

## mule_validate.py: Maven validation

Runs `mvn process-classes`. The Mule Maven plugin validates every configuration file against the schemas of the connector versions in `pom.xml`, reports unknown error types and missing `flow-ref` targets, and the script then reports each literal `config-ref` that names no global element.

- `status`: `clean`, `errors`, `partial` (the schemas passed, but the model checks could not run) or `environment`.
- The plugin stops at the first file with schema errors, so files after it are not checked yet. Fix and run again.
- It does not find missing properties or broken DataWeave. The MUnit run does.
- `--offline` runs Maven offline. Use it when there is no network; drop it when an artifact is missing from the local repository.
- `--maven PATH` uses that Maven executable instead of `./mvnw` or `mvn` on the `PATH`. Maven 3.10 does not work with the Mule Maven plugin (`maven-incompatible`). Without `--maven` or `./mvnw`, when `mvn` on the `PATH` is missing or 3.10 or later, the scripts use the newest Maven 3.9.x that a Maven wrapper downloaded to `~/.m2/wrapper/dists` or that SDKMAN installed; the `maven.command` field of the result shows which one ran. Otherwise pass a Maven 3.9.x executable. `munit_run.py`, `dw_run.py` and `project_check.py` accept the same option.
- A warning `... is not a valid url: Illegal character ...` on an `http:request` whose `url` is an expression (`url="#[...]"`) comes from the plugin reading the expression as text. It does not mean the request is wrong; a test that calls the URL proves it.

## munit_run.py: MUnit run

Runs `mvn test` with the project's MUnit tests.

- `status`: `passed`, `failed` or `environment`. `tests` holds the counts, or `null` when MUnit did not run. `passed` needs at least one test run.
- `--check-all-flows` starts every flow and global element, not only the ones a test uses. A missing property or a DataWeave syntax error anywhere then stops the start. It also starts an `api-gateway:autodiscovery`: without Anypoint Platform credentials its paired HTTP listener then answers 503, so a test that calls that listener needs `--property anypoint.platform.gatekeeper=disabled` (see [http-and-apikit.md](http-and-apikit.md)). It does not run the flows, so an unknown DataWeave function is found only by a test that runs it. MUnit cannot do this with more than one suite in a run, so with several suites the script first starts every flow with one suite (`startup_check` names it and says whether the application started) and then runs all suites normally for the results.
- `--test PATTERN` runs only matching suites (`name-suite.xml`, or `name-suite.xml#test-name`).
- `log` names `target/munit-run.log`: Maven's full output of the run whose results are shown, with `--property` values masked. Search it for the application's own log lines, for example a logger you added to debug a test, instead of running Maven again by hand. It is `null` when Maven made no `target` folder.
- `--property KEY=VALUE` passes a value the tests need, for example `mule.env=test`, when `pom.xml` does not set it already.
- When the application cannot start, the finding holds the cause Mule reported. When every test passes but the coverage limit fails the build, the finding says so.
- `environment`: Maven or the JDK is missing, the MuleSoft repository credentials are missing, a port is in use or TLS material is missing. These are not defects of the application.
