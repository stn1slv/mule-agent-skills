---
name: mule-munit
description: Write, extend and fix MUnit 3 tests for a Mule 4 application (suites in src/test/munit) - set up the event, mock connectors and flow references, spy, verify calls, assert results and errors, and raise MUnit coverage - then run the tests and read the coverage. Use when the task asks to write or fix MUnit tests, investigate a failing test, or raise test coverage. Targets Mule 4.9 and MUnit 3.4.
license: Apache-2.0
compatibility: Python 3.9 or later (standard library only), JDK 17, Maven 3.9.x
---

# MUnit tests for Mule 4

This skill helps you write MUnit tests that run, pass for the right reason and fail when the behaviour breaks. It covers MUnit 3 on Mule 4 only.

Models often write MUnit XML that looks right and does not work: a mock that never matches, so the real connector runs; a mocked value the flow cannot read; a test that passes because it asserts nothing useful. Do not trust a test until it has run.

`<skill-dir>` below is the base directory of this skill, which you were given when the skill loaded. Run every command from the root of the Mule project (the folder with `pom.xml`), with `--project .`. When your working directory is not that folder, pass its absolute path instead: `--project /path/to/app`.

Run each command below as a separate call, exactly as shown, with `<skill-dir>` replaced by its full absolute path (on macOS and Linux it starts with `/`), the base directory shown when this skill was loaded; never guess it: no shell variables, `cd`, `;`, `&&`, pipes, or quotes around a path that has no spaces. Some agents allow only these exact commands, so a combined command can be refused while each single command is allowed. If a command is refused, run it again in this form before you conclude that you cannot run it. On Windows, write every path with forward slashes, such as `C:/Users/...`: Git Bash drops the backslashes of a path without quotes. There, `python3` can also be missing or only print "Python was not found", also when Python is installed: then write `python` or `py -3` instead of `python3` in every command. The JSON output is short: read it as it is.

## Related skills

When the task also reaches flows and global elements (`mule-flows`), DataWeave scripts (`mule-dataweave`) or the project setup: `pom.xml`, `mule-artifact.json`, property files (`mule-project`), load that skill if it is installed and follow its steps and checks too.

## Step 1: Load the conventions

Skip this when its output for this project is still in your context, from any skill, and the team file is unchanged.

```
python3 <skill-dir>/scripts/conventions.py --project .
```

The `testing` section gives the suite folder and file suffix, the test name pattern, the test data folder, the attribute that mocks match on (`processor-match`), how tests get secret values (`secrets`), the tags, the coverage limit, and the rules. `team_keys` lists what the team file set: those choices win over the patterns in the project, and the patterns win over the defaults. `detected` lists the settings that the script read from the existing suites, such as their file suffix. `must` rules are hard limits. Exit code 3 means the team file is invalid: report the error and stop.

**Read the team's documents before you write:** every file in `guides` for the sections you work on. Report each entry of `warnings` in your answer.

`testing.secrets` says how tests get secret values from a secret manager such as Azure Key Vault, HashiCorp Vault or AWS Secrets Manager (`configuration.secrets-provider`). With `test-properties` (the default), the test environment's property file holds plain test values and the tests never reach the secret manager; a test that fails because the vault cannot be reached means that a flow or the test file still reads the vault: fix that read, do not change the provider configuration. With `provider`, the tests read a development or test vault with credentials that CI passes; on a machine without access the tests cannot run, which is a limit of the machine. Never remove or bypass the provider in `src/main` to make a test pass. A project whose MUnit plugin already passes real vault credentials in `systemPropertyVariables`, such as `AZURE_*` values from CI, uses `provider`, unless the team file says otherwise. The `mule-project` skill has the setup.

## Step 2: Read before you write

- The flows under test, every sub-flow they call, and their error handlers. Note each branch (`choice`, `until-successful`, error handlers) and each outbound call (connector operations, `flow-ref` with or without `target`).
- `pom.xml`: the `munit-maven-plugin` configuration (`dynamicPorts`, `systemPropertyVariables`, `coverage`).
- The existing suites in `src/test/munit` and the test data folder. Reuse their helpers, stubs and naming, and keep their style.

Change files in `src/main/mule`, `pom.xml` and existing tests only when the task asks for it. When a test shows a bug in the application, report it; fix the application only if the task asks you to.

## Step 3: Plan the tests

When the tests must record what a flow does today, before a change, read [existing-behaviour.md](references/existing-behaviour.md) now, before you plan. It replaces "What to mock", "The request that leaves" and "What to assert" below, also when the neighbouring tests do it in another way, and it says which cases to write.

Write one test per behaviour: the main path, each branch, each error the flow raises or maps, and each handler that changes the response. Include the inputs at the edges: a missing or `null` required field, an empty list, a value of the wrong form, and a reply from a mocked system that is readable but lacks a field. When the flow handles several items, add one test where some items fail and the others succeed. For each test, decide:

- **The entry.** Call the flow with `flow-ref` by default: it is fast and needs no port. Test through HTTP when the behaviour lives in the listener or the APIkit router: status codes, response headers, error responses, routing.
- **What to mock.** Mock each outbound connector call (HTTP requests, databases, queues). Do not mock the flow under test or the sub-flows whose logic you test: a mocked `flow-ref` hides that logic from the test and from coverage. Do not mock a processor of the flow under test either, such as a `set-variable` or `set-payload` whose result the test asserts: the test then checks the mock, not the flow.
- **The request that leaves.** For each operation of an external system, one test checks the request the application sends against the system's contract: the method, the path, the header that selects the operation (such as `SOAPAction`) and the root element of the body. A mocked request sends nothing, and a spy sees the event, not the headers and the body that `http:request` builds. Use a stub flow, as the mocking reference shows in "One test without a mock". One stub flow can serve every operation of a system.
- **Errors one call at a time.** In an error test, fail one outbound call while the others succeed. Do this for each call whose error the flow handles, including the calls inside `until-successful`. When several operations share one `http:request`, a mock can fail only one of them when the `path` is an expression that differs per call; otherwise use a stub. The mocking reference shows both.
- **What to assert.** The values the task cares about: the payload fields, the status code, the error type, the calls that must or must not happen. A test that asserts only `notNullValue()` proves little, and a `verify-call` on a logger proves only that a log line ran, not what the flow produced. Assert the exact expected value of a field the flow maps or passes through, not `startsWith` or `containsString`: a partial match lets a wrong value pass. Use a partial match only for a value the flow generates, such as an ID or a timestamp. When the flow refuses an input, assert the reason (the error type or the text that names the field), not only that it was refused: a mistake in the test data is refused too.

## Step 4: Write the tests

Load only the reference you need. When the read is refused or the file is not there, the path is wrong: copy the base directory of this skill again, letter by letter, and read `<skill-dir>/references/...`. Do not go on without the reference.

| You are working on | Read |
|---|---|
| Suite file, test structure, global names in suites, parameterized suites, a property with another value, small inputs for the conditions of a mapping, `set-event`, test data files, HTTP entry tests (JSON body, correlation ID), a flow that starts a batch job | [suites-and-events.md](references/suites-and-events.md) |
| `mock-when`, `then-return`, `then-call` for a different answer on each call, a mocked list of messages (`sftp:list`, `email:list-imap`), mocked errors and their limits, what not to mock (`apikit:router`), `spy`, `verify-call`, a test that sends the real request to a stub | [mocking.md](references/mocking.md) |
| `assert-that`, `assert`, expected errors, error responses | [assertions-and-errors.md](references/assertions-and-errors.md) |
| Coverage results, limits, uncovered lines, flows of a library that the project imports | [coverage.md](references/coverage.md) |
| Tests that record what a flow does today, before it changes: read this page before the first test, because its rules for mocks and cases differ from Step 3 | [existing-behaviour.md](references/existing-behaviour.md) |

Put the elements of a test in schema order: `munit:enable-flow-sources`, `munit:behavior`, `munit:execution`, `munit:validation`. Never add `ignore="true"` to a test.

Start every inline expression in a test or a stub that reads `attributes` with `output application/java ---`, for example `#[output application/java --- if (attributes.statusCode == 200) 'ok' else 'failed']`. Without it, an expression that also reads a JSON `payload` fails with "Unable to infer a output media type" (measured on Mule 4.9.9).

## Step 5: Run, fix, run again

1. **Run the suite you are working on** (from about ten seconds):

   ```
   python3 <skill-dir>/scripts/munit_run.py --project . --test orders-suite.xml
   ```

   Replace `orders-suite.xml` with the suite's path below `src/test/munit` (for example `api/orders-suite.xml`). Add `#` and a test name to run one test: `orders-suite.xml#orders-suite-get-order-flow-cancelled`. A finding points at the suite and line. A schema error in a suite stops the whole run: the finding names the file and line. When the project fails the build on coverage, a run of one suite can end `failed` with a coverage finding although its tests passed: then read `tests` and go on. Coverage counts only after a run of all suites.

2. **When a test fails, find out which side is wrong.** Read the finding: an assertion failure shows the expected and the actual value; an error shows the error type. Fix the test when it expects the wrong thing or sets the event up wrong. When the application is wrong, see Step 2 of this skill. Never weaken an assertion only to make it pass.

3. **Check that each new test can fail.** Read its assertions: each must name a value the flow produces, so that a wrong result fails it. A test that asserts only `notNullValue()`, or whose mock never matched, can pass while the flow is broken. When a test passed and you are not sure why, read its assertions and mocks again first. To see it fail, never change the test in the project itself: a run that stops before you change it back leaves a broken test behind. Copy the project to a temporary folder outside it, change one expected value in the copy, and run that test there with `--project` set to the copy. Remove the copy when you are done with it. Only a failure of that assertion proves the test; a Maven, startup or coverage failure does not. When you may not create, edit and run such a copy, skip this check, still run the project's own tests, and say in your answer that the check was not run.

4. **Run everything** before you finish:

   ```
   python3 <skill-dir>/scripts/munit_run.py --project . --check-all-flows
   ```

   `passed` needs every test to pass and at least one test to run. `environment` means a problem outside the application (Maven, credentials, a port in use): report it rather than change the tests.

Before a Maven run, the static lint finds common schema mistakes in the suites in a second. If you changed files in `src/main/mule`, also run the Maven validation. Run each as a separate call. Fix what they report on code you add or change; leave the other findings, and list them in your answer:

```
python3 <skill-dir>/scripts/mule_lint.py --project .
```

```
python3 <skill-dir>/scripts/mule_validate.py --project .
```

A refused script, pipe or combined command does not mean that these commands are refused: run each one anyway, as a single call in the form shown. This holds for `python3` too: when your own `python3` command, such as an inline script, was refused, the `python3 <skill-dir>/scripts/...` commands are still separate commands, so try them before you report that they cannot run. Do not finish without the results of the run unless the command itself was refused, and then say so.

## Step 6: Coverage

When the task asks for coverage, or the project's limit fails the build, read `coverage` in the output of the full run. It is `null` when the project does not switch MUnit coverage on, or when the tests ran on the Mule Kernel; say so instead of guessing a number. `uncovered` lists the flows with processors no test ran, with their lines: write tests that reach those lines (see [coverage.md](references/coverage.md)). Change the coverage limits or ignore lists in `pom.xml` only when the task asks for it, except for a configuration file that comes from a dependency (see [coverage.md](references/coverage.md)).

## Official MuleSoft documentation

For a topic that this skill and its references do not cover, read the official MuleSoft documentation through its index for language models: [official-docs.md](references/official-docs.md) lists the indexes and how to open the page for the project's version. When a measured note in the references states the versions the project uses, follow the note where the documentation disagrees; with other versions, treat the note as a starting point and say which source you followed.

## When you finish

Before you hand over:

- The last run of each check comes after your last change to the project's code, configuration or tests. If you made such a change after that run, run the checks again.
- Remove what you made only to check your work, inside the project folder or outside it: a copy of the project, a scratch script or file, a log outside `target/`. Keep the tests and the test data of the project.
- Keep the project's `target/` folder, unless the task or the team allows no build output in the delivered project. Then remove `target/` as the very last step, after the last check, because the checks write to it.
- When you cannot remove a file, for example because the delete is refused, say which file and where it is.

Report the tests you added or changed, the result of the last full run, the coverage when it applies, any application bug a test found, and what the task asked for that you did not do.
