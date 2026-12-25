<p align="center">
  <img src="assets/banner.png" alt="mule-agent-skills: Agent Skills for Mule 4 development" width="800">
</p>

[![Release](https://img.shields.io/github/v/release/stn1slv/mule-agent-skills?sort=semver&label=Release)](https://github.com/stn1slv/mule-agent-skills/releases/latest) [![CI](https://github.com/stn1slv/mule-agent-skills/actions/workflows/ci.yml/badge.svg)](https://github.com/stn1slv/mule-agent-skills/actions/workflows/ci.yml) [![Mule 4.9 LTS](https://img.shields.io/badge/Mule-4.9_LTS-00A0DF)](#scope) [![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)](#requirements) [![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)

Agent Skills for MuleSoft development on Mule 4.9 LTS, in the [Agent Skills](https://agentskills.io) format.

AI coding agents often get the Mule DSL wrong: they invent attributes, point to configs that do not exist and call DataWeave functions that are not there. These skills give the agent the missing Mule knowledge and let it check its own work with a static lint, the Mule Maven plugin validation and MUnit before it hands the code back.

This is a community project. It is not affiliated with, endorsed by or supported by MuleSoft or Salesforce. Mule, MuleSoft, DataWeave, MUnit and Anypoint are trademarks of their respective owners.

## Scope

- **Runtime:** Mule 4 only, mainly Mule 4.9 LTS. New LTS versions are added after their release. No Mule 3 or MEL.
- **Agents:** Claude Code first, then other agents that read `SKILL.md` (GitHub Copilot CLI, Codex and others).
- **Focus:** writing Mule code first, reviewing it second.

## Install

Check the [requirements](#requirements) first: the checks need JDK 17, Maven 3.9 and Python.

Claude Code:

```
claude plugin marketplace add stn1slv/mule-agent-skills
claude plugin install mule-agent-skills@mule-agent-skills
```

GitHub Copilot CLI:

```
copilot plugin marketplace add stn1slv/mule-agent-skills
copilot plugin install mule-agent-skills@mule-agent-skills
```

The skills were tested mainly with Claude Code. In Copilot CLI the check scripts run from the plugin folder outside the project, so Copilot asks for access the first time. Add `--add-dir ~/.copilot/installed-plugins/mule-agent-skills/mule-agent-skills` to skip the question. With `copilot -p` nobody can answer questions. The scripts then also need `--allow-tool='shell(python3:*)'`, or Copilot refuses to run them.

The plugin includes a session-start hook. When the folder holds a Mule 4 project, or one in a direct subfolder, it tells the agent to load the matching skill; in other folders it does nothing. We added it because Haiku in Copilot CLI often did not load the skills on its own. When Claude Code compacts a long conversation, the text of the reference files is lost, so the hook then tells the agent to open the ones it needs again. The hook needs [Python](#installing-python).

A second hook checks each edit. After the agent changes a file of a Mule 4 application, the hook runs `mule_lint.py` and shows the agent the findings that were not there before, also in files the agent did not touch. Renaming a configuration in one file, for example, can break references in another.

The hook stays silent when an edit adds no finding. It never blocks an edit and never changes a file. It sees edits made with the agent's edit tools, not those made by a shell command. A silent hook does not mean the code is right, so the agent still runs the full checks. The hook keeps a small state file per session and deletes it after 7 days. The file holds names of your configuration files, but no content.

To switch this hook off, set the environment variable `MULE_AGENT_SKILLS_EDIT_CHECK=off` before you start the agent.

Both hooks also run on Windows, with or without Git Bash.

Other agents that read `SKILL.md`, with the GitHub CLI:

```
gh skill install stn1slv/mule-agent-skills plugins/mule-agent-skills/skills/mule-flows --agent <agent>
```

Repeat for `mule-munit`, `mule-dataweave`, `mule-project` and `mule-interface` (which needs the other four). Use the full path: the skill name alone picks the source folder `skills/`, which does not hold the scripts. This route has no hooks.

## Update

These commands update a plugin that is already installed. If it is not, they fail with "not found" for the marketplace or the plugin: use the commands in [Install](#install).

Claude Code (restart it afterwards):

```
claude plugin marketplace update mule-agent-skills
claude plugin update mule-agent-skills@mule-agent-skills
```

GitHub Copilot CLI:

```
copilot plugin marketplace update mule-agent-skills
copilot plugin update mule-agent-skills@mule-agent-skills
```

Skills installed with the GitHub CLI: `gh skill update`.

## Getting started

Open the project folder and ask the agent to implement an interface, for example "Implement the interface described in docs/interface-spec.md". The `mule-interface` skill loads on its own. You can also call it by name: `/mule-agent-skills:mule-interface docs/interface-spec.md` in Claude Code, `/mule-interface docs/interface-spec.md` in Copilot CLI. It writes a plan, builds the applications, runs the checks and ends with a table that maps each requirement to its flow and test. Say "Show me the plan first" to review the plan before any file changes.

For a smaller task, such as a bug fix or one flow, mapping or test, just describe it.

## Skills

| Skill | Purpose |
|---|---|
| `mule-interface` | Build a whole interface from its specification with the other four skills, and report each requirement with its flow and test |
| `mule-flows` | Write flows and connector configuration |
| `mule-munit` | Write MUnit tests and raise coverage |
| `mule-dataweave` | Write DataWeave and run it on sample inputs through MUnit |
| `mule-project` | Set up property files per environment, secrets, `pom.xml` and `mule-artifact.json`, and check every environment |

## Connector syntax

Most connector jars do not contain the XML schema, so an agent has to guess how an element is written or unpack the jar. `mule_schema.py describe` answers from the real schema of the connector version in `pom.xml`:

```
python3 <skill folder>/scripts/mule_schema.py describe email:send --project .
```

It prints the attributes, the allowed values and the child elements in their order. For an operation or a source it also prints what comes back: the payload and the fields of `attributes`. The `mule-flows` skill tells the agent to use it, and you can run it yourself.

The script uses the Mule Maven plugin to generate the schemas. It needs version 4.10 or later of `mule-maven-plugin` in the local Maven repository. Your project can use an older one. The script downloads nothing: if the plugin is missing, it says so, and the other checks work as before.

The first call for a project takes about ten seconds. The schemas are kept in the `target` folder of the project, and about 150 MB of the plugin's files in the temporary folder of the system.

## Secrets

`mule-project` supports Secure Configuration Properties (the default), Azure Key Vault, HashiCorp Vault and AWS Secrets Manager. Choose one in `mule-conventions.yaml`:

```yaml
version: 1
configuration:
  secrets-provider: hashicorp-vault   # or secure-configuration-properties, azure-key-vault, aws-secrets-manager, other
testing:
  secrets: test-properties            # or provider: tests read a development secret manager
```

With `test-properties`, MUnit reads plain test values from the test property file and does not need the secret manager. The guidance was checked against a local HashiCorp Vault and an AWS Secrets Manager emulator; reading a real Azure Key Vault secret was not tested.

## Team conventions

The skills come with [default naming and implementation conventions](shared/assets/conventions-default.yaml). A `mule-conventions.yaml` in the project root replaces or extends them. If the project has none, a file in the parent folder is used, so one file can serve several applications. A project file replaces the parent file; the two are not merged.

Some conventions come from your application. If most of its test suites end in `-test-suite.xml`, new suites get the same ending. The team file wins over these patterns.

Rules in the team file are one line each. For a longer document, such as a logging guide, list its path under `guides`. The agent reads it before it writes:

```yaml
version: 1
logging:
  guides:
    - docs/logging-guide.md
```

The path is relative to the team file, and the document must be in the folder of the team file or below it. `guides` needs version 0.7.0 or later.

The document can also be in another repository next to the application. Then put the team file in the folder that holds both. An agent often needs your permission to read outside the application. The plugin asks it to say at the start of its answer when it could not read the document.

## Evaluation

We compare the plugin with the same agent without it, on held-out tasks. On small tasks both score about the same, and the plugin usually costs more tokens. On harder tasks the plugin scored as high or higher in most rounds and often used fewer tokens, but the samples are small and no gain is proven. On the two hardest change tasks, Haiku without the plugin passed every hidden test once it had enough tokens, so pass rates can no longer show a gain on tasks of this size. Since then the evaluations only check that a release does no harm, and the checks are measured, read-only, on about 200 real Mule 4 applications. See [evals/RESULTS.md](evals/RESULTS.md) for the numbers, the method and the limits.

If you run Claude Code with Haiku and `--permission-mode dontAsk`, allow the commands the build needs. Chained commands such as `a && b` are often refused. In 5 of 42 such builds, Haiku stopped running the checks after refused calls and reported that the shell was denied. Look in the session log to confirm that the checks ran.

## Requirements

- Python 3.9 or later, standard library only (no `pip install`), see [Installing Python](#installing-python)
- JDK 17
- Maven 3.9.x. Maven 3.10 does not work with the Mule Maven plugin; the scripts fall back to a Maven 3.9 from a Maven wrapper or SDKMAN if they find one.
- Access to the MuleSoft Enterprise Maven repository, to run MUnit, run DataWeave on sample inputs and start the application per environment

### Installing Python

The hooks try `python3`, `python` and `py` on the `PATH`, in that order. The skills name `python3` and tell the agent to use `python` or `py -3` when it does not work.

- **macOS:** the `python3` from the Xcode Command Line Tools is enough, or `brew install python@3.14`.
- **Windows:** the built-in `python3` only opens the Microsoft Store. Run `winget install Python.Python.3.14` and open a new terminal.
- **Linux:** the distribution's `python3` package.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for the development setup and rules. To report a security problem, see [SECURITY.md](SECURITY.md).

## License

[Apache License 2.0](LICENSE)
