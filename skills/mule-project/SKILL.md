---
name: mule-project
description: Set up and change the project configuration of a Mule 4 application - property files per environment (${mule.env}.yaml), secrets (Secure Configuration Properties, or the Azure Key Vault, HashiCorp Vault or AWS Secrets Manager properties provider), pom.xml (Mule Maven plugin, MUnit plugin, connector dependencies) and mule-artifact.json - then check every environment with project_check.py, not only the one the tests use. Use when you add or change a property, an environment, a secret or a dependency, or when the application does not start or behaves differently in one environment. Targets Mule 4.9.
license: Apache-2.0
compatibility: Python 3.9 or later (standard library only), JDK 17, Maven 3.9.x
---

# Project configuration for Mule 4

This skill helps you change the configuration of a Mule 4 application so that it starts and works in every environment, and proves it. It covers Mule 4 only.

The tests of a Mule project run in one environment, usually `test` (the `mule.env` value in the MUnit plugin's `systemPropertyVariables`). A mistake in another environment's files passes `mvn test` and shows up only at deployment: a number without quotes in `prod.yaml`, a key added to `dev.yaml` but not to `prod.yaml`, a block written twice, a secure value read without `secure::`. Do not trust a configuration change until every environment has been checked.

`<skill-dir>` below is the base directory of this skill, which you were given when the skill loaded. Run every command from the root of the Mule project (the folder with `pom.xml`), with `--project .`. When your working directory is not that folder, pass its absolute path instead: `--project /path/to/app`.

Run each command below as a separate call, exactly as shown, with `<skill-dir>` replaced by its full absolute path (on macOS and Linux it starts with `/`), the base directory shown when this skill was loaded; never guess it: no shell variables, `cd`, `;`, `&&`, pipes, or quotes around a path that has no spaces. Some agents allow only these exact commands, so a combined command can be refused while each single command is allowed. If a command is refused, run it again in this form before you conclude that you cannot run it. This holds for `python3` too: when your own `python3` command, such as an inline script, was refused, the `python3 <skill-dir>/scripts/...` commands are still separate commands, so try them. On Windows, write every path with forward slashes, such as `C:/Users/...`: Git Bash drops the backslashes of a path without quotes. There, `python3` can also be missing or only print "Python was not found", also when Python is installed: then write `python` or `py -3` instead of `python3` in every command. The JSON output is short: read it as it is.

## Related skills

When the task also reaches flows and global elements (`mule-flows`), DataWeave scripts (`mule-dataweave`) or MUnit tests (`mule-munit`), load that skill if it is installed and follow its steps and checks too.

## Step 1: Load the conventions and read before you change

Skip this when its output for this project is still in your context, from any skill, and the team file is unchanged.

```
python3 <skill-dir>/scripts/conventions.py --project .
```

The output holds the effective conventions: the defaults of this skill, changed by the team file `mule-conventions.yaml` if there is one: in the project root, or else in its parent folder. `team_file` names the file used. Two settings matter here: `configuration.secrets-provider` (where secrets come from: `secure-configuration-properties`, `azure-key-vault`, `hashicorp-vault`, `aws-secrets-manager`, or `other` for a source this skill has no guidance for, such as values that the platform or the pipeline injects: then follow the project's existing pattern) and `testing.secrets` (with an external secret manager: whether tests use plain test values or reach the secret manager; encrypted property files keep their own test file). `team_keys` lists what the team file set: those choices win over the patterns of the project, and the patterns win over the defaults. Exit code 3 means the team file is invalid: report the error and stop.

**Read the team's documents before you write:** every file in `guides` for the sections you work on. Report each entry of `warnings` in your answer.

When you cannot meet a choice of the team file, for example because Maven cannot resolve the provider that `configuration.secrets-provider` names, first fix the cause. Check dependency resolution with `mule_validate.py` (Step 4), not by running Maven yourself: its message names the cause, such as the repository that offline Maven needs for an artifact in the local repository. If the convention still cannot be met, continue without it, but never silently:

- Keep the parts of the convention that you can: the flows read property keys, never values written in the flow; test values are in the test property file; real secret values stay out of the project.
- Do not leave configuration that fails the checks, such as a provider element whose dependency is missing. This is about a provider that cannot be built. A provider that works stays, also when a test cannot reach the secret manager: see the tests without a vault in the provider's reference and in `mule-munit`.
- Put the deviation at the top of your answer, as work to do before deployment: the convention key, why you could not meet it, and what it takes to meet it.

Then read:

- The `<configuration-properties>`, `<secure-properties:config>`, `<azure-key-vault-properties-provider:config>`, `<hashicorp-vault-properties:config>` and `<aws-secrets-manager-properties-override:config>` elements (often in `src/main/mule/global-config.xml`): which files they load, and the default `mule.env` in a `<global-property>`.
- Every environment's files in `src/main/resources`, not only the one you are told about: their keys, their nesting and their quoting.
- In `pom.xml`, the MUnit plugin's `systemPropertyVariables` (which environment the tests use) and `dynamicPorts`.

## Step 2: Make the change

Load only the reference you need:

| You are working on | Read |
|---|---|
| Property files, environments, where the test property file goes, YAML values, which value wins, the same key in a common and an environment file | [properties-and-environments.md](references/properties-and-environments.md) |
| Secrets with Secure Configuration Properties, encrypted values, the encryption key | [secure-properties.md](references/secure-properties.md) |
| Secrets from Azure Key Vault, the provider configuration, its credentials, tests without a vault | [azure-key-vault.md](references/azure-key-vault.md) |
| Secrets from HashiCorp Vault, the provider configuration, token, AppRole or LDAP login, tests without Vault | [hashicorp-vault.md](references/hashicorp-vault.md) |
| Secrets from AWS Secrets Manager, the provider configuration, credentials and region, JSON secrets, tests without AWS | [aws-secrets-manager.md](references/aws-secrets-manager.md) |
| `pom.xml`, dependencies, `mule-artifact.json`, build errors with misleading messages | [pom-and-artifact.md](references/pom-and-artifact.md) |

The rules that break most often:

- Write every YAML value in double quotes: `port: "443"`, `enabled: "true"`, `timeout: "20000"`. Use single quotes for a value with a backslash: `pattern: '\d+'`. Mule does not start with a value that YAML reads as a number, boolean, null or date.
- When you add or rename a key, do it in every environment's file. Keep one block per top-level key: a second `carrier:` block replaces the first one.
- When a common file and an environment file define the same key, the file declared first wins: declare `${mule.env}.yaml` before the common file.
- With Secure Configuration Properties, read a secure value as `${secure::key}` or `p('secure::key')`. Without the prefix, `${key}` stops the start and `p('key')` returns `null` without an error.
- Never write the encryption key in the project. The configuration reads it from a property, such as `key="${mule.key}"`, that the platform sets.
- With Azure Key Vault, HashiCorp Vault or AWS Secrets Manager, read secrets in the environment files (`key: "${azure-key-vault-properties-provider::secret::name}"`, `key: "${hashicorp::path#field}"` or `key: "${aws-secrets::name}"`) and let the flows read `${key}`. Keep the credentials out of the project. A HashiCorp Vault or AWS Secrets Manager application has one provider configuration.

## Step 3: Check every environment

```
python3 <skill-dir>/scripts/project_check.py --project .
```

It finds every environment from the file names (`dev.yaml`, `prod.yaml`, `secure-prod.yaml`, ...) and the property that chooses them (`environment_property`: `mule.env`, or the one the project uses, such as `env`), and reports, with file and line:

- errors: YAML problems (`yaml-type`, a value without quotes that stops the start; `yaml-tab`, `yaml-syntax`, `yaml-duplicate`), `property-bom` (a file that starts with an invisible byte order mark, so Mule does not find its first key), `file-name` (the name of a property file that Mule does not load, such as one that ends in `.yml` or starts with `classpath:`), `properties-syntax` (a `.properties` file with `\u` that is no Unicode escape), secure property problems (`secure-prefix`, `secure-missing`, `secure-key`: the encryption key in the configuration), secret manager configuration problems (codes starting with `akv-`, `hcv-` or `asm-`), `artifact` problems that stop the start, and `driver-library` (the JDBC driver class of a Database connection, also one that a property names in one environment, is in no shared library, so the first database operation fails);
- warnings: `memory-database` (an environment such as `prod` uses an H2, Derby or HSQLDB database in memory), `database-login` (a connection to a database server in such an environment has no user, password or other login), `plain-http-port` (an `http:request-connection` without `protocol` has port 443), `env-parity` (a key that the configuration reads is missing for an environment, or an environment has no file), `env-unknown` (a property file is chosen by another property than the one that names the environment, so its files were not checked), `yaml-duplicate` (a key set both nested and with dots), `secure-plain` (a value in a secure file that is not encrypted), `secure-file` (a file encrypted as a whole, so its keys were not checked), `secure-placeholder` (`![...]` text that Mule's Base64 decoder rejects, such as `![REPLACE_WITH_KEY]`), `plain-secret` (a value that looks like a secret in a plain property file or a `global-property`), `deploy-plain-secret` (a secret in the plain `<properties>` of a CloudHub 2.0 or Runtime Fabric deployment section), `property-files` (no file matches the name of a property file, or the configuration reads properties but loads no property file itself, so none was checked), `config-unread` (a configuration file cannot be read as XML, so nothing in it was checked), `conventions-invalid` (the team's `mule-conventions.yaml` is not valid, so none of its settings was used), `conventions-ignored` (a part of the team's conventions has no effect, such as a file with the ending `.yml` or an unknown rule id), `deployment-target` (a POM deploys to another platform than `deployment.target` of the team file), `deployment-java` (a `cloudhub2Deployment` of Mule 4.9 or later without `javaVersion`), secret manager warnings (`akv-`, `hcv-`, `asm-`), `secrets-provider` (the team's `mule-conventions.yaml` names a source of secrets that the project does not configure, while it configures another one), `old-runtime` (the POM runs or deploys the application on a Mule version before 4.9), and an `artifact` warning for the Java version.

Each finding has its code, file and line; the secure properties and each secret manager's reference explain their codes.

Fix every error. Treat each `env-parity` warning about a key you added or changed as an error. For other keys, the platform may set the value (for example as a Runtime Manager property); leave those as they are and mention them.

A `secure-placeholder` warning is a value that the environment must still supply. When you do not have the real value, leave the placeholder, and list the key and the environment in your answer as an input to supply before deployment, not as done. Never replace it with an example or made-up encrypted value: the check then passes, but the application cannot use it.

Then start the application in each environment whose settings you may use from this machine:

```
python3 <skill-dir>/scripts/project_check.py --project . --start dev --start prod
```

The start runs in a throwaway copy under `target/` with an empty test, so the project's own tests do not run. Every flow is created, but listeners and schedulers do not start. Global configurations are created too, and some connectors may open connections to the environment's systems at that moment (database pools, brokers, token providers). For an environment with secure properties, pass its key with `--property mule.key=<key>`, but only a key you were given for local work or tests; an environment whose key you do not have cannot start here, so rely on the static check for it. The same holds for an environment that reads Azure Key Vault, HashiCorp Vault or AWS Secrets Manager: start it only from a machine that may reach that secret manager. The start gets the system properties of the MUnit plugin, such as a test vault name; pass another with `--property`. `starts[].status` is `started`, `failed` (with the error that stopped the start) or `environment` (Maven or the machine).

A start proves that the configuration loads, not that a value is right. It resolves the `${...}` placeholders, but a value read with `p()` in an expression is read only when that expression runs: a `p('secure::...')` that cannot be decrypted with the given key still starts. So: never change a value only to make a start or a test pass, unless the task gives you that value.

## Step 4: Check the application

Run the checks of the project after the change, each as a separate call. Fix every finding on code and properties you add or change; leave the other findings, and list them in your answer:

```
python3 <skill-dir>/scripts/mule_lint.py --project .
```

```
python3 <skill-dir>/scripts/mule_validate.py --project .
```

```
python3 <skill-dir>/scripts/munit_run.py --project . --check-all-flows
```

The validation proves that the project builds with its `pom.xml`. The MUnit run proves that the tests pass in the test environment.

A refused script, pipe or combined command does not mean that these commands are refused: run each one anyway, as a single call in the form shown. Do not finish without the results of `project_check.py` and the checks, unless a command itself was refused, and then say which one.

## Official MuleSoft documentation

For a topic that this skill and its references do not cover, read the official MuleSoft documentation through its index for language models: [official-docs.md](references/official-docs.md) lists the indexes and how to open the page for the project's version. When a measured note in the references states the versions the project uses, follow the note where the documentation disagrees; with other versions, treat the note as a starting point and say which source you followed.

## When you finish

Before you hand over:

- The last run of each check comes after your last change to the project's code, configuration or tests. If you made such a change after that run, run the checks again.
- Remove what you made only to check your work, inside the project folder or outside it: a scratch script or file, a log outside `target/`. Keep the tests and the test data of the project.
- Keep the project's `target/` folder, unless the task or the team allows no build output in the delivered project. Then remove `target/` as the very last step, after the last check, because the checks write to it.
- When you cannot remove a file, for example because the delete is refused, say which file and where it is.

Report the files you changed per environment, the result of `project_check.py` (and of each `--start`), the environments you could not start and why, the result of the checks, and what the task asked for that you did not do.
