# mule-agent-skills

[![Release](https://img.shields.io/github/v/release/stn1slv/mule-agent-skills?sort=semver)](https://github.com/stn1slv/mule-agent-skills/releases/latest) [![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE) [![CI](https://github.com/stn1slv/mule-agent-skills/actions/workflows/ci.yml/badge.svg)](https://github.com/stn1slv/mule-agent-skills/actions/workflows/ci.yml)

Agent Skills for MuleSoft development on Mule 4.9 LTS, in the [Agent Skills](https://agentskills.io) format.

AI coding agents often get the Mule DSL wrong. They invent attributes, reference configs that do not exist and call DataWeave functions that are not there. These skills give the agent the Mule knowledge it lacks. They also let it check its own output with a static lint, the validation built into the Mule Maven plugin and an MUnit run, and fix what the checks report before it hands the code back.

This is a community project. It is not affiliated with, endorsed by or supported by MuleSoft or Salesforce. Mule, MuleSoft, DataWeave, MUnit and Anypoint are trademarks of their respective owners.

## Scope

- **Runtime:** Mule 4 only, with Mule 4.9 LTS as the main target. Later LTS versions are added when they are released. Mule 3 and MEL are not supported.
- **Agents:** Claude Code first. Other agents that read `SKILL.md` (GitHub Copilot CLI, Codex and others) follow.
- **First focus:** writing Mule code. **Second focus:** reviewing it.

## Install

The plugin `mule-agent-skills` is in the marketplace file of this repository.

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

Copilot CLI loads the same plugin. The skills have been evaluated mainly with Claude Code. The skills run their check scripts from the installed plugin folder, `~/.copilot/installed-plugins/mule-agent-skills/mule-agent-skills`, which is outside the project, so Copilot asks for access to it the first time a skill runs a script. To allow it from the start, add `--add-dir ~/.copilot/installed-plugins/mule-agent-skills/mule-agent-skills` to the `copilot` command. With `copilot -p`, no one can answer the question, so the scripts are refused without this option.

The plugin also has a session-start hook. When a session starts in a Mule 4 project, or in a folder that has one in a direct subfolder, the hook tells the agent to load the matching skill before it changes flows, DataWeave, MUnit tests or `pom.xml`. In other folders it does nothing. It needs Python 3 on the PATH as `python3`, `python` or `py`, and tries them in that order. On Windows it has not been tested yet. Without the hook, Haiku in Copilot CLI often did not load the skills at all.

Other agents that read `SKILL.md`, with the GitHub CLI:

```
gh skill install stn1slv/mule-agent-skills plugins/mule-agent-skills/skills/mule-flows --agent <agent>
```

Use `mule-munit`, `mule-dataweave`, `mule-project` or `mule-interface` instead of `mule-flows` for the other skills. `mule-interface` only routes the work to the other four, so install them too. Give the full path: the skill name alone selects the source folder in `skills/`, which does not hold the scripts the skill runs.

## Update

Refresh the marketplace, then update the plugin. The refresh does no harm when the update already finds the new version.

Claude Code (restart Claude Code afterwards to load the new version):

```
claude plugin marketplace update mule-agent-skills
claude plugin update mule-agent-skills@mule-agent-skills
```

GitHub Copilot CLI:

```
copilot plugin marketplace update mule-agent-skills
copilot plugin update mule-agent-skills@mule-agent-skills
```

Skills installed with the GitHub CLI:

```
gh skill update
```

## Getting started

Open the Mule project in Claude Code or Copilot CLI and ask for the interface, for example "Implement the interface described in docs/interface-spec.md". The `mule-interface` skill loads by itself. To start it by name, use the skill command:

```
/mule-agent-skills:mule-interface docs/interface-spec.md
```

in Claude Code, or `/mule-interface docs/interface-spec.md` in Copilot CLI. The skill writes a plan, builds the applications with the other skills, runs the checks and ends with a table of each requirement, its flow and its test. To review the plan before any file changes, ask for it: "Show me the plan first".

For a smaller task, such as a bug fix or one flow, mapping or test, just describe it: the matching skill loads by itself.

## Skills

| Skill | Status | Purpose |
|---|---|---|
| `mule-interface` | Available | Build a whole interface from its specification: plan, build with the other four skills, check every application, report each requirement with its flow and test |
| `mule-flows` | Available | Write flows and connector configuration |
| `mule-munit` | Available | Write MUnit tests and raise coverage |
| `mule-dataweave` | Available | Write DataWeave and run it on sample inputs through MUnit |
| `mule-project` | Available | Set up property files per environment, secrets, `pom.xml` and `mule-artifact.json`, and check every environment |

## Secrets

`mule-project` supports four sources of secrets: Secure Configuration Properties (encrypted property files, the default) and the properties providers for Azure Key Vault, HashiCorp Vault and AWS Secrets Manager. A team chooses one in its `mule-conventions.yaml`, together with how tests get secret values:

```yaml
version: 1
configuration:
  secrets-provider: hashicorp-vault   # or secure-configuration-properties, azure-key-vault, aws-secrets-manager, other
testing:
  secrets: test-properties            # or provider: tests read a development secret manager
```

With `test-properties` and one of the three providers, the test environment's property file holds plain test values, so MUnit runs without access to the secret manager. `project_check.py` checks the provider configuration, the form of each secret read and credentials kept in the project. The guidance was measured against a local HashiCorp Vault server and an AWS Secrets Manager emulator; for Azure Key Vault, reading a real secret was not measured. Each reference says which lines were measured.

## Evaluation

The `mule-flows` skill was compared with a baseline on 9 reserved tasks in 54 runs. Both conditions solved almost every task, so the comparison shows no proven difference in task success. No skill run left an application that does not build, and 2 baseline runs did. The skill costs about 1.8 times the tokens and time. See [evals/RESULTS.md](evals/RESULTS.md) for the method and the limits.

The `mule-munit` skill was compared with a baseline on 3 held-out tasks in 18 runs. The skill solved 9 of 9 runs and the baseline 6 of 9. All 3 differences come from one task, so this is too few to prove an effect. The skill cost about as many tokens as the baseline.

The `mule-dataweave` skill was compared with a baseline on 3 held-out tasks in 18 runs. The skill solved 9 of 9 runs and the baseline 8 of 9, so there is no proven difference in task success. The skill used fewer tokens in 7 of 9 pairs, 29% fewer on average, but most of that comes from one task.

The `mule-project` skill was compared with a baseline on 3 held-out tasks in 18 runs. Both conditions solved 9 of 9 runs. The skill used 44% more tokens and 59% more time per run, because it runs extra checks and starts the application in each environment.

The whole plugin was compared with no plugin on 9 held-out tasks that each need at least 2 skills, in 3 rounds with `claude-sonnet-5-5` and 3 rounds with `claude-haiku-5-5` (108 runs). Sonnet solved 23 of 27 runs with the plugin and 22 of 27 without it; Haiku solved 10 of 27 in both conditions. So the plugin shows no proven effect on task success. With Sonnet, it used 24% more tokens per run.

Five later re-evaluations, before 0.4.2 to 0.5.0, ran 1 Sonnet round each on the same 9 tasks. The ones since 0.4.4 used a clean run setup (the earlier ones also loaded skills synced from the author's claude.ai account; see [evals/RESULTS.md](evals/RESULTS.md)). Before 0.5.0 both conditions solved 9 of 9 tasks, the plugin used 55% more tokens per run, and the new `mule-interface` skill was not called in any of these small tasks. One round cannot show a small change in task success. The `mule-interface` skill was also run once from a synthetic interface specification, with and without it: see [evals/RESULTS.md](evals/RESULTS.md).

Later rounds used change tasks written to be harder: a larger existing application, requirements spread over several documents, two environments. With 40M tokens per run, `claude-haiku-5-5` without the plugin passed every hidden test of the two hardest tasks, so the share of tests passed cannot show a gain on tasks of this size. The evaluations are now a no-harm check for each release. The checks are measured instead on about 200 real Mule 4 applications, read-only. See [evals/RESULTS.md](evals/RESULTS.md).

Haiku can stop checking its own work when tool calls are refused. In 42 builds from real interface specifications with `claude-haiku-5-5` (Claude Code 2.1.345 and 2.1.346, `--permission-mode dontAsk` with a fixed list of allowed commands), 39 runs had refused tool calls. Most were file searches (68, mostly in the local Maven repository) and shell commands chained with `&&` or `;` (66), although four of the five skills ask for one command per call; the check scripts themselves, run as one command, were refused 6 times. In 5 of these runs, by earlier notes on single runs, Haiku then stopped running the checks and reported that the shell was denied. When you run a build with Haiku in a mode that refuses commands, allow the commands the build needs and check in the session that the checks really ran.

## Team conventions

The skills ship with an opinionated default set of naming and implementation conventions. A team can replace or extend them with a `mule-conventions.yaml` file in the project root. A file in the parent folder of the project counts when the project has none, so one file can serve all applications of a folder that holds several; the search goes no higher, and a file in the project replaces the parent file instead of merging with it.

## Requirements

To use the skills:

- Python 3.9 or later (standard library only), see [Installing Python](#installing-python)
- JDK 17
- Maven 3.9.x (Maven 3.10 does not work with the Mule Maven plugin). Without `--maven` or a Maven wrapper in the project, when `mvn` on the `PATH` is 3.10 or later, the scripts use a Maven 3.9 that a Maven wrapper downloaded or SDKMAN installed, if there is one
- Access to the MuleSoft Enterprise Maven repository, for MUnit runs, `dw_run.py` and `project_check.py --start`

### Installing Python

The skill scripts and the session-start hook need Python 3.9 or later on the `PATH` as `python3`, `python` or `py`.

- **macOS**: the `python3` of the Xcode Command Line Tools (3.9) is enough. For a newer version: `brew install python@3.14`.
- **Windows**: Windows has no Python by default, and the `python3` it offers is only a link to the Microsoft Store. Install Python with `winget install Python.Python.3.14`, then open a new terminal. The installer usually also adds the `py` launcher, which the hook tries too.
- **Linux**: use the `python3` package of the distribution.

Check it with `python3 --version`, or `py -3 --version` on Windows.

To develop the skills: [uv](https://docs.astral.sh/uv/) and `make`. Run `make setup`, then `make lint` and `make test`. `make build` writes self-contained skill folders to `dist/skills/` and the plugin to `dist/claude-plugin/`, and copies the plugin to `plugins/mule-agent-skills/`. That folder is committed because the marketplace installs from it; edit `skills/` and `shared/`, never the copy, and commit the rebuilt copy with the change. CI fails when the copy does not match the sources. Claude Code caches an installed plugin by its version, so raise `version` in `pyproject.toml` for every release that changes the plugin. After the version bump, `make release-check VERSION=x.y.z` checks that `pyproject.toml`, `uv.lock` and the plugin manifest name the new version, that the committed plugin matches a fresh build, and that the tag does not exist yet. It changes nothing.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems as [SECURITY.md](SECURITY.md) describes.

## License

[Apache License 2.0](LICENSE)
