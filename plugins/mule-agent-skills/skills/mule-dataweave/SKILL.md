---
name: mule-dataweave
description: "Write, change and fix DataWeave 2 scripts in a Mule 4 application (ee:transform scripts, .dwl files and modules in src/main/resources, #[...] expressions) - mappings between JSON, XML, CSV and Java, dates, numbers, null handling - then run each script on sample inputs with dw_run.py and compare the real output with what the task asks for. Use for any transformation or mapping work and for DataWeave errors. Targets Mule 4.9 (DataWeave 2.9)."
license: Apache-2.0
compatibility: Python 3.9 or later (standard library only), JDK 17, Maven 3.9.x
---

# DataWeave for Mule 4

This skill helps you write DataWeave that produces exactly the output a task asks for, and proves it by running the script on sample inputs. It covers DataWeave 2 in Mule 4 only.

Models often write DataWeave that looks right and gives a different result: a function that needs an import, `default` that does not replace an empty list, a date written in the wrong format, CSV numbers that stay strings, an XML selector that returns only the first element. Do not trust a script until you have seen its output.

`<skill-dir>` below is the base directory of this skill, which you were given when the skill loaded. Run every command from the root of the Mule project (the folder with `pom.xml`), with `--project .`. When your working directory is not that folder, pass its absolute path instead: `--project /path/to/app`.

Run each command below as a separate call, exactly as shown, with `<skill-dir>` replaced by its full absolute path (on macOS and Linux it starts with `/`), the base directory shown when this skill was loaded; never guess it: no shell variables, `cd`, `;`, `&&`, pipes, or quotes around a path that has no spaces. Some agents allow only these exact commands, so a combined command can be refused while each single command is allowed. If a command is refused, run it again in this form before you conclude that you cannot run it. This holds for `python3` too: when your own `python3` command, such as an inline script, was refused, the `python3 <skill-dir>/scripts/...` commands are still separate commands, so try them. On Windows, write every path with forward slashes, such as `C:/Users/...`: Git Bash drops the backslashes of a path without quotes. There, `python3` can also be missing or only print "Python was not found", also when Python is installed: then write `python` or `py -3` instead of `python3` in every command. The JSON output is short: read it as it is.

## Related skills

When the task also reaches flows and global elements (`mule-flows`), MUnit tests (`mule-munit`) or the project setup: `pom.xml`, `mule-artifact.json`, property files (`mule-project`), load that skill if it is installed and follow its steps and checks too.

## Step 0: Start with the tests

When you change a script in an existing project that has test suites in `src/test/munit`, your first command, before any edit, is this one, exactly as shown. This holds for a small mapping change too:

```
python3 <skill-dir>/scripts/munit_run.py --project . --check-all-flows
```

Note which tests pass and which fail already, and run them again after the change. `dw_run.py` runs a script alone, so it does not show what the change breaks in the flows around it.

When the user asks you to record first what the flow does today, load the `mule-munit` skill, if it is installed, and follow its `references/existing-behaviour.md` before you edit, also when the project has no tests yet. Otherwise, when no test runs the script you change (`coverage.uncovered` lists its line, or no test calls the flow), say so in your answer.

## Step 1: Read before you write

- The flow around the script: what reaches it (`payload`, `vars`, `attributes`) and with which media type. A payload from an HTTP request or a listener is read with its `Content-Type`; a variable set with `target` holds what that processor returned.
- The modules in `src/main/resources` (for example `dw/*.dwl`) and the scripts that already exist: reuse their functions and keep their style.
- Sample data in the tests (`src/test/resources`) and in the API specification, and any example in the task.

## Step 2: Write the script

Load only the reference you need:

| You are working on | Read |
|---|---|
| Selectors, `null` and `default`, operators and their precedence, string interpolation and `$`, `p()` values, objects, functions, imports and modules | [language.md](references/language.md) |
| JSON, XML or CSV input or output, reader and writer properties, Java output | [formats.md](references/formats.md) |
| Dates, times, time zones, numbers, rounding and formats | [dates-and-numbers.md](references/dates-and-numbers.md) |

Functions such as `some`, `every`, `countBy` and `divideBy` come from `dw::core::Arrays` and need `import * from dw::core::Arrays` in the script header. Measured with `dw_run.py` on Mule 4.9.9: without the import, `[1, 2] some ($ > 1)` did not compile ("Unable to resolve reference of: `some`"); with it, the result was `true`.

Scripts of `ee:transform` go in `ee:message/ee:set-payload` or `ee:variables/ee:set-variable`, inline in `<![CDATA[...]]>` or in a file named by `resource` (relative to `src/main/resources`).

## Step 3: Run it on sample inputs

Write sample inputs as files: the example from the task, and the cases the task implies, such as an empty list, a missing or `null` field, one element versus several, and a value at a boundary. Put them in the test data folder of the conventions (`src/test/resources/testdata/<flow>/` by default), so MUnit tests can use them later. Then run the script on all of them in one call; each call takes about 15 seconds. A helper script or input that you write only for a check goes under `target/`, for example `target/dw-scratch/`, never in `src/` or the project root: `dw_run.py` reads `--script` and `--input` from there (measured), and a delete that is refused later then leaves nothing in `src/` or in the packaged application.

A script in a `.dwl` file:

```
python3 <skill-dir>/scripts/dw_run.py --project . --script src/main/resources/dw/order-to-invoice.dwl --input src/test/resources/testdata/get-order/order.json --input src/test/resources/testdata/get-order/order-no-lines.json
```

The payload script of an `ee:transform` in a flow, found by its `doc:name`:

```
python3 <skill-dir>/scripts/dw_run.py --project . --config src/main/mule/orders.xml --doc-name "Build invoice" --input src/test/resources/testdata/get-order/order.json
```

- The media type of each input comes from its extension (`.json`, `.xml`, `.csv`, `.yaml`, `.txt`), or from `--input-type`, for example `--input-type 'application/csv; separator=";"'`.
- Give each input the media type that the script gets in the flow. A request body or a response with a structured Content-Type, such as `text/csv`, `application/json` or `application/xml`, arrives parsed, so `payload as String` fails on it. Measured on Mule 4.9.22: an HTTP body with `text/csv` and an HTTP response with `application/xml` both failed with "Cannot coerce ... to String", and so did `dw_run.py` with `.csv`, `.xml`, `.json` or `--input-type text/csv`; with `--input-type text/plain` the same script passed. So an error that appears with the right media type is a bug in the script: fix the script, and never switch the input to `text/plain` to make the error go away. `dw_run.py` adds a `warning` to a case that reads such a file as text. For the text of a parsed payload, use `write(payload, "application/csv")` (measured: it gave the CSV text), or set `outputMimeType="text/plain"` on the `http:request` when the flow needs the response only as text (measured: `as String` then worked).
- `--variable NAME` with `--config` runs the script of that transform's `ee:set-variable` instead of its payload script, for example for a transform that sets only variables.
- `--var NAME=FILE` sets a variable (read as a value, with the media type of the file extension), `--attributes FILE` sets the attributes from a JSON object. Repeat `--var` for each variable.
- The script runs in a throwaway copy of the project under `target/`, which is deleted afterwards. It can import the project's modules. `p()` has no values unless you pass `--property KEY=VALUE`; Java classes of the project are not available.

Read the result:

- `"status": "ok"`: every input produced output. `cases[].output` is the exact text the script's writer produced, with its writer properties; `media_type` says which writer. Java output (`application/java`) is shown as DataWeave. Output longer than 16,000 characters is cut (`"truncated": true`); run again with `--output-dir DIR` to get each full output in `DIR/case-N.txt` (`cases[].output_file`), and read that file before you compare.
- `"status": "error"`: `error` (the script does not compile) or `cases[].error` (it failed on that input) gives the message, `line` and `column` in the script. `kind` is `compile`, `run`, or `input` when the input could not be read with its media type.
- `"status": "environment"`: Maven, the credentials or the machine failed. Report it; do not change the script for it.

Compare each output with what the task asks for, field by field: names, types (`"2"` is not `2`), order, `null` versus a missing field, number and date formats. Fix the script and run it again until every case is right.

## Step 4: Check the application

When the script is part of a flow, run the checks of the project after the change, each as a separate call. Fix every finding on code you add or change; leave the other findings, and list them in your answer:

```
python3 <skill-dir>/scripts/mule_lint.py --project .
```

```
python3 <skill-dir>/scripts/mule_validate.py --project .
```

```
python3 <skill-dir>/scripts/munit_run.py --project . --check-all-flows
```

The lint warns about a DataWeave module that does not exist (`dw-module`; a hyphen in the name of a module is an error) and about a script that reads a variable set in the same `ee:transform` (`transform-variable`: it gets the value from before the transform), and about a date format whose letters mislead, such as `YYYY` or an unquoted `T` (`date-pattern`), and about `a ++ b default c` without parentheses, where `default` takes the whole concatenation (`concat-default`), and reports `contains`, `startsWith`, `endsWith` or `matches` that runs into an `and` or `or` without parentheses (`infix-precedence`, an error), and `error.muleMessage` or `error.errors`, which are null on Java 17 (`error-field`, an error when the application runs only on Java 17 or later). The validation finds XML and schema errors around the script. The MUnit run proves that the application starts and that its tests still pass; only a test that runs a script proves that the script works inside the flow.

A refused script, pipe or combined command does not mean that these commands are refused: run each one anyway, as a single call in the form shown. Do not finish without the results of `dw_run.py` and the checks, unless a command itself was refused, and then say which one.

## Official MuleSoft documentation

For a topic that this skill and its references do not cover, read the official MuleSoft documentation through its index for language models: [official-docs.md](references/official-docs.md) lists the indexes and how to open the page for the project's version. When a measured note in the references states the versions the project uses, follow the note where the documentation disagrees; with other versions, treat the note as a starting point and say which source you followed.

## When you finish

Before you hand over:

- The last run of each check comes after your last change to the project's code, configuration or tests. If you made such a change after that run, run the checks again.
- Remove what you made only to check your work, inside the project folder or outside it: a scratch script, an output folder of `dw_run.py --output-dir`, a log outside `target/`. Keep the sample inputs in the test data folder: they are test data.
- Keep the project's `target/` folder, unless the task or the team allows no build output in the delivered project. Then remove `target/` as the very last step, after the last check, because the checks write to it.
- When you cannot remove a file, for example because the delete is refused, say which file and where it is.

Report the script you changed, the sample inputs you ran with their outputs (or a short form of them), the result of the checks, and what the task asked for that you did not do.
