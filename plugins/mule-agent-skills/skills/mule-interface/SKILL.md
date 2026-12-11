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

## Step 1: Read

Read the whole specification, to its end. When a read stops before the end of a file, read the rest. In a file with very long lines, search it with a pattern instead.

Then find the machine-readable contracts in the specification's folder and its attachments. Search them by content, not by file name, for `wsdl:definitions`, `soapui-project` (a SoapUI project can contain the WSDL of the service), `openapi:`, `swagger:`, `#%RAML` and `xs:schema`. Open the contracts of the systems that this interface exposes or calls, and take the operations, the SOAP actions, the paths and the schemas from them, not from the examples in the text. A SoapUI project is large and often holds test credentials: search it for `soapAction`, `wsdl:operation` and `xsd:element` instead of reading it whole, and never copy a credential from it.

When the specification links to pages that set rules for the build, such as security, logging, the error format or a shared service the interface must call, read them before the plan. Skip the other links. List a rule page you could not open as an open question.

Then read each application it touches that already exists: `pom.xml`, `src/main/mule`, the API specification, the property files, `mule-conventions.yaml` if there is one, and the tests. When the interface spans more than one application, also read [multi-app.md](references/multi-app.md).

## Step 2: Plan

Write a short plan in your answer before you change any file:

- the applications: which exist, which are new, and what each one does;
- the contract of each API the interface exposes or calls: an existing contract used unchanged, a new one the task asks for or allows, a revision the task asks for, or no machine-readable contract; read the API contracts reference of `mule-flows` to choose;
- for each requirement of the specification: the flow or element that implements it, and the test that will cover it; keep the specification's own requirement IDs when it has them;
- the mappings, the errors (which ones, and the status, retry or handling for each), and the properties and secrets per environment;
- assumptions: where the specification is silent, the choice you make;
- open questions: only those whose answer would change the design.

Stop and wait for answers only when the request asks for a plan first, or when an open question blocks the build because no assumption is safe. Otherwise keep the assumptions in the plan and continue.

## Step 3: Build

Work one application at a time, callee before caller. In each one:

1. `pom.xml`, `mule-artifact.json` and the property files: load `mule-project` first.
2. A new or revised contract, when the plan has one: write it before the flows that implement it.
3. `src/main/mule`: load `mule-flows`, and also `mule-dataweave` before you write any `ee:transform` or `.dwl` file.
4. `src/test/munit`: load `mule-munit` and read its mocking reference first.

## Step 4: Check every application

Run the checks of each skill you used, as that skill describes them, with `--project` set to the application: the lint and the validation of `mule-flows`, the MUnit run and the coverage check of `mule-munit`, `dw_run.py` of `mule-dataweave` for the scripts you wrote, and `project_check.py` of `mule-project` for every environment. Fix what they report and run them again until they pass. Do not finish with a failing check. When a check cannot run, say which one and why.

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
- the properties and secrets that each environment must supply.
