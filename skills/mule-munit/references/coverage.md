# Coverage

Measured on Mule 4.9.9 with MUnit 3.4.0 and Maven 3.9.16, and again with MUnit 3.7.5 on Mule 4.9.9 and 4.9.22 with the same results, except the library of sub-flows below, which was measured with 3.4.0 only.

## Where coverage comes from

MUnit measures coverage only when `pom.xml` switches it on in the `munit-maven-plugin` configuration. It cannot be switched on from the command line: measured with MUnit 3.7.5, `-Dmunit.coverage.runCoverage=true`, a name that occurs in the plugin's code, changed nothing.

Coverage needs the Enterprise Edition. The build runs an application without an `ee:` element on the Mule Kernel (see `pom-and-artifact.md` of the `mule-project` skill). Measured on Mule 4.9.22 with MUnit 3.7.5: such an application with `failBuild` and `requiredApplicationCoverage` 100 passed the build, with no coverage and only the warning "Coverage is a EE only feature and you've selected to run over CE". `munit_run.py` repeats it as a warning. With `"requiredProduct": "MULE_EE"` in `mule-artifact.json`, MUnit measured the coverage and the limit failed the build.

```xml
<coverage>
  <runCoverage>true</runCoverage>
  <failBuild>true</failBuild>
  <requiredApplicationCoverage>80</requiredApplicationCoverage>
</coverage>
```

- `requiredApplicationCoverage`, `requiredResourceCoverage` (each configuration file) and `requiredFlowCoverage` (each flow) are percentages. A level that is not set has no limit.
- With `failBuild` true, a level that is not reached fails the build even when every test passes.
- `ignoreFlows` and `ignoreFiles` leave flows or configuration files out of the count. Measured with `ignoreFlows`: the ignored flow is not counted and does not appear in `uncovered`.

The coverage limit in the conventions (`coverage-application`, `coverage-fail-build`) is what the team expects. Whether the build enforces it depends on `pom.xml`.

## What munit_run.py reports

`coverage` in the output of `munit_run.py`:

- `null`: coverage is not switched on in `pom.xml`, MUnit did not get far enough to measure it, or the tests ran on the Mule Kernel (see above).
- `application_percent`: the application coverage MUnit printed.
- `below_limit`: each limit that failed, as MUnit printed it, for example `Flow: orders.xml -> notify-flow coverage is below defined limit. Required: 90.0% - Current: 00.00%`.
- `uncovered`: the flows with processors no test ran, at most 25 (`uncovered_truncated` is `true` when there are more): the file, the flow, the number of processors, how many did not run, and at most 20 line numbers. A global `error-handler` with a name counts as a flow here; a handler inside a flow is listed under that flow. `null` when the details could not be read; the other fields still hold.
- `note`: appears with a list in `uncovered` when all suites ran. It matters only before you change one of these flows: see [existing-behaviour.md](existing-behaviour.md).
- `selected_tests_only`: true when `--test` ran only some suites. The numbers then count only those tests, so run all suites before you report coverage.

## Raising coverage

Work from `uncovered`. Open the file at each line and find what the tests do not reach:

| Not run | Test to add |
|---|---|
| A whole flow or sub-flow | A test that calls it, or calls a flow that reaches it |
| A `choice` branch | A test whose mock returns the value that selects the branch |
| An error handler or one of its `on-error-*` scopes | A test whose mock returns an error of that type (`then-return` with `munit-tools:error`) |
| A processor after a call that fails in every test | A test with a successful mock for that call |
| The listener or router flow | A test through HTTP ([suites-and-events.md](suites-and-events.md)) |
| A flow that starts with a Kafka or other message listener | A test that calls that flow itself with `flow-ref` and an event shaped like the source's output. The source does not start. Measured with a Kafka batch listener flow and no broker: the flow counted 100%, also with `--check-all-flows` |

- Each new test must assert the behaviour of the branch it reaches. A test that only runs code, without assertions about it, raises the number and tests nothing.
- Do not mock the flows you want covered. Measured: when a test mocked `<flow-ref name="fetch-order">`, the sub-flow `fetch-order` counted as not run.
- Change limits, `ignoreFlows` or `ignoreFiles` in `pom.xml` only when the task asks for it. One exception: a configuration file that comes from a dependency, such as a shared library of sub-flows loaded with `<import file="..."/>`, counts like the application's own files. Measured with such a library: each of its sub-flows appeared in `below_limit` at 0% and failed `requiredFlowCoverage`. Leave that file out with `<ignoreFiles><ignoreFile>library-file.xml</ignoreFile></ignoreFiles>` and say so in your answer.
- When a line cannot be reached in a test, for example a processor that needs a live system and cannot be mocked, report it instead of forcing it.
