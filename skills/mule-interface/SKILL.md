---
name: mule-interface
description: "Implement a whole Mule 4 integration interface (one or more applications) from an interface specification document: plan the applications, flows and tests, ask only questions that block the build, build it with mule-flows, mule-dataweave, mule-munit and mule-project, and report each requirement with its flow and test. Use only to implement a complete interface; for a bug fix or a single flow, mapping, test or config change, even one that cites a specification, use those skills directly. Targets Mule 4.9."
license: Apache-2.0
compatibility: Python 3.9 or later (standard library only), JDK 17, Maven 3.9.x
---

# Mule 4 interface from a specification

This skill is the entry point for building an interface from its specification. It holds the order of the work, not the Mule rules: those, and the checks, are in four other skills. The specification is the file named after the command or in the request.

## Load the skill before you write

Before you write each kind of file, load its skill and follow its steps and checks. Do not write it from memory first.

| You are about to | Load first |
|---|---|
| Write or change flows, global elements, error handling, HTTP, APIkit, SOAP or Kafka | `mule-flows` |
| Write or change a RAML or OAS contract | `mule-flows`, and read its API contracts reference first |
| Write DataWeave: `ee:transform` scripts, `.dwl` modules, `#[...]` expressions with mapping logic | `mule-dataweave` |
| Write or change MUnit tests, mocks or coverage | `mule-munit`, and read its mocking reference before the first mock |
| Create a project, change `pom.xml`, `mule-artifact.json`, property files or secure properties | `mule-project` |

When one of these skills is not installed or cannot be loaded, do not write the files it covers from memory: stop before you change them, and say which skill to install.

A refused command is not a reason to stop. Before you conclude anything:

- A refused shell command, such as `ls`, `cat` or a combined command, does not mean that the skills' check scripts are refused.
- A refused read or write of a path outside the folder you work in, such as a temporary folder or a path that misses a folder level, does not mean that reads or writes are refused. Compare the path with the folder you work in, write scratch files under `target/dw-scratch/` of the project, and try again inside that folder.
- Before you conclude that the checks cannot run, run one check script as a single call in the exact form its skill shows: the full absolute path of the script (on macOS and Linux it starts with `/`, on Windows write it with forward slashes; never a relative path), no `cd`, no variables, no pipes, and no quotes around a path that has no spaces. Compare every refused check call with that form, also late in the work, and check that its path starts with the base directory shown when that skill was loaded: a guessed path, such as a default plugin folder, is refused where the real one is allowed.
- Load each build skill even when the checks cannot run: the skills hold the Mule, DataWeave and MUnit rules, not only the checks.
- When that exact call is refused too, and someone can answer, stop and show the refused command so that it can be allowed. When no one can answer, or the task asks you to build anyway, build the interface and say at the top of your answer that no checks ran and which command was refused.

## Step 0: Start with a check

Load `mule-flows` now. Make its conventions command your first shell command: a single call in exactly the form the skill shows, with `--project` set to the absolute path of the folder you work in. It shows the team's choices, and it proves that the check commands run here. Some environments allow only these check commands: a refused `ls`, `cat`, `find`, pipe or combined command later on does not change that, so read and search files with your file tools. Do not list or search the local Maven repository (`~/.m2`) either: it is often outside what you may read. Take versions from the existing projects and from `pom-and-artifact.md` of `mule-project`, write the `pom.xml`, and run `mule_validate.py`: when an artifact or version is missing, its message names the versions the local repository has. A refused look into `~/.m2` says nothing about the checks.

## Step 1: Read

Read the whole specification, to its end. When a read stops before the end of a file, read the rest. In a file with very long lines, search it with a pattern instead.

Then find the machine-readable contracts in the specification's folder and its attachments. Search them by content, not by file name, for `wsdl:definitions`, `soapui-project` (a SoapUI project can contain the WSDL of the service), `openapi:`, `swagger:`, `#%RAML` and `xs:schema`. Open the contracts of the systems that this interface exposes or calls, and take the operations, the SOAP actions, the paths and the schemas from them, not from the examples in the text. A SoapUI project is large and often holds test credentials: search it for `soapAction`, `wsdl:operation` and `xsd:element` instead of reading it whole, and never copy a credential from it.

When the specification links to pages that set rules for the build, such as security, logging, the error format, an implementation pattern or a shared service the interface must call, read them before the plan. Look for these links also in the header and property tables at the top of the specification, not only in its text. A page that only lists links, such as a references page, counts as part of the specification: open it and apply this rule to each link on it, but do not follow a further page that only lists links. Skip the other links. List a rule page you could not open as an open question.

Then read each application it touches that already exists: `pom.xml`, `src/main/mule`, the API specification, the property files, `mule-conventions.yaml` if there is one (in the application folder or in the folder that holds the applications), and the tests. When the interface spans more than one application, also read [multi-app.md](references/multi-app.md).

Existing code shows the project's layout and naming, not always the current rules. Before you copy a pattern from it, check that pattern against the skills, for example how it sends secrets, follows redirects, sets timeouts and maps errors. Report a defect you find in existing code instead of repeating it in new flows.

## Step 2: Plan

Write a short plan in your answer before you change any file:

- the applications: which exist, which are new, and what each one does;
- the contract of each API the interface exposes or calls: an existing contract used unchanged, a new one the task asks for or allows, a revision the task asks for, or no machine-readable contract; read the API contracts reference of `mule-flows` to choose;
- for each requirement of the specification: the flow or element that implements it, and the test that will cover it; keep the specification's own requirement IDs when it has them;
- the mappings, the errors (which ones, and the status, retry or handling for each), and the properties and secrets per environment;
- the environments of each application: take them, and the hosts you know, from the specification's deployment and system pages, and plan one property file for each;
- assumptions: where the specification is silent, the choice you make;
- open questions: only those whose answer would change the design.

Stop and wait for answers only when the request asks for a plan first, or when an open question blocks the build because no assumption is safe. Otherwise keep the assumptions in the plan and continue.

## Step 3: Build

Work one application at a time, callee before caller. When the application exists, run the lint of `mule-flows` before you change any file, and note its errors. When it has MUnit tests, run them with the MUnit check of `mule-flows` before you change any file, after your first change to an existing flow, and after each change to a sub-flow that more than one flow calls. A test that passed before your change and fails after it shows a break that you caused: fix it before you go on. Report a test that failed already before your change; fix it only when the task asks for it. In each application:

1. `pom.xml`, `mule-artifact.json` and the property files: load `mule-project` first.
2. A new or revised contract, when the plan has one: write it before the flows that implement it.
3. `src/main/mule`: load `mule-flows`, and also `mule-dataweave` before you write any `ee:transform` or `.dwl` file.
4. `src/test/munit`: load `mule-munit` and read its mocking reference first.

## Step 4: Check every application

Run the checks of each skill you used, as that skill describes them, with `--project` set to the application: the lint and the validation of `mule-flows`, the MUnit run and the coverage check of `mule-munit`, `dw_run.py` of `mule-dataweave` for the scripts you wrote, and `project_check.py` of `mule-project` for every environment. Fix what they report and run them again until they pass. Do not finish with a failing check; a finding that was already a lint error in your run before the first change, in code that the interface does not touch, is the one exception: report it. When a check cannot run, say which one and why. A check cannot run only when its own call, in the exact form of Step 0, was refused or failed: quote that call. A refused `ls`, `cd`, `find`, loop or file search is not such a reason. Before you write that no checks ran, call the lint of `mule-flows` on each application now, in that form.

## Step 5: Report

Before the report, in each application:

- The last run of each check comes after your last change to the project's code, configuration or tests. If you made such a change after that run, run the checks again.
- Remove what you made only to check your work, inside the project folder or outside it: a copy of a project, a scratch script or file, an output folder of `dw_run.py --output-dir`, a log outside `target/`. Keep the tests and the test data of the project.
- Keep the project's `target/` folder, unless the task or the team allows no build output in the delivered project. Then remove `target/` as the very last step, after the last check, because the checks write to it.
- When you cannot remove a file, for example because the delete is refused, say which file and where it is.

End with:

- first, each team convention from `mule-conventions.yaml` that you could not meet: the key, the cause, and what it takes to meet it before deployment (see `mule-project`);
- what you built or changed in each application;
- a table with one row per requirement: the requirement, the flow or element, and the test;
- the final status of each check, per application;
- what the specification asks for that you did not build, and why;
- the assumptions you made and the questions that are still open;
- the properties and secrets that each environment must supply;
- one line per rule area of the pages from Step 1 (security between the layers and to the systems, API registration, logging, the error format, the implementation pattern): met, not met, or left to a platform policy, and why. Name a rule you did not build even when the existing code does not build it either.
