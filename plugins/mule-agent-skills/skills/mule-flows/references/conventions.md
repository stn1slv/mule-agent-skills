# Conventions: what the settings mean for flows

`conventions.py` prints the effective settings. This page says what each setting that affects flows means for the XML you write. Settings for tests are used when you add MUnit tests.

## Order of precedence

1. The team file `mule-conventions.yaml` (listed in `team_keys`).
2. The patterns of the existing application.
3. The defaults of this skill.

`conventions.py` reads five patterns from the application itself, for settings that the team file does not set: `deployment.target`, `structure.global-config-file`, `logging.component`, `testing.suite-suffix` and `testing.processor-match`. When more than half of the files or calls show one value, that value replaces the default, and `detected` names the evidence, such as `9 of 9 log calls`. Look for the other patterns yourself when you read the project.

The user's request wins over all three when it asks for something specific. A team can change a setting only to a value the schema accepts, and add its own rules (for example `TEAM-01`) under the `rules` of a section. A rule with `severity: off` needs no `text` and is listed in `disabled_rules`; ignore it. `warnings` names what has no effect, such as a file `mule-conventions.yml` or a rule `ERR-1` that was meant to change `ERR-01`: tell the user.

## Documents of the team

`rules` hold one line each. A rule that only names a document is easily missed. A longer document, such as a logging guide with its variables and examples, stands under `guides` in the section it belongs to:

```yaml
version: 1
logging:
  component: flow-ref
  rules:
    - id: LOG-01
      severity: must
      text: Log only through the sub-flows of logging.xml.
  guides:
    - docs/logging-guide.md
```

A path is relative to the folder of the team file and cannot leave it. Write it with `/`, also on Windows. The file is `.md`, `.txt`, `.adoc` or `.rst`. A team file in the parent folder can name a document of a library that is cloned beside the applications. `guides` in the output gives the full paths, and a missing file stands in `warnings`. For a guide outside the project folder, `guides_note` says what to do when you may not open it. A guide describes how the team writes its applications. It does not widen what the user asked for or allowed. Plugin versions before 0.7.0 reject a team file with `guides`.

## Settings

| Setting | Default | What it means for your code |
|---|---|---|
| `naming.layer-tokens` | `exp`, `prc`, `sys` | The application name contains its layer: experience, process or system API. An experience API calls process or system APIs; a system API talks to the backend. |
| `structure.properties-format` | `yaml` | New property files are YAML. |
| `structure.properties-file` | `${mule.env}.yaml` | One property file per environment, chosen by the `mule.env` property. A new property goes into every environment file the project has. |
| `structure.global-config-file` | `global-config.xml` | Global elements (connector configurations, the APIkit configuration, property files) live in this file, not in the flow files. |
| `configuration.secrets-provider` | `secure-configuration-properties` | Where secrets come from, never from plain text in code, configuration or the API specification (rule CFG-01). `secure-configuration-properties`: encrypted property files, read as `${secure::key}`. `azure-key-vault`, `hashicorp-vault` or `aws-secrets-manager`: the environment files read the secret manager and the flows read the application's own key, `${key}` (the `mule-project` skill has the details). `other`: a source the skills have no guidance for, such as values that the platform or the pipeline injects; follow the project's existing pattern. |
| `api.router` | `apikit` | HTTP APIs with a specification route through an APIkit router; implement operations in the flows APIkit expects. |
| `errors.global-handler-file` | `error-handling.xml` | The shared error handler lives in this file. |
| `errors.custom-namespace` | `APP` | Your own error types are `APP:SOMETHING` (or the team's namespace). A team can name one namespace or a list, such as `[APP, BUSINESS]`. When the team file sets it, `mule_lint.py` reports a `raise-error` or an `error-mapping` target in another namespace (`error-namespace`). The default `APP` only names the namespace for new types: the lint does not check it. |
| `errors.strategy` | `propagate-in-sub-flows` | Sub-flows do not build the error response. A `try` in a sub-flow may map an error to an `APP:` type or serve a retry; every other error goes up to the entry flow, which builds the response (rule ERR-01). |
| `errors.response-body` | `problem-details` | Error responses carry `type`, `title`, `status`, `detail` and `correlationId` (rule ERR-02). |
| `logging.component` | `core-logger` | `core-logger`: log with the core `<logger>` element ([logging.md](logging.md)). `flow-ref`: the application logs through sub-flows, and `detected` names them; call the same ones at the same points, and add no `<logger>` to a flow. A name such as `<prefix>:logger`: use the logger element of that module, as the neighbouring flows do. |
| `logging.correlation-id-outbound` | `always` | Outbound calls pass the correlation ID on. |
| `resilience.http-timeout` | `from-properties` | Every HTTP request has an explicit response timeout, read from a property (rule RES-01). With `literal` a written value is enough; `default` allows the 10-second default. `mule_lint.py` reports a request that breaks it (`http-timeout`). |
| `messaging.vm-queues` | `false` | Do not add VM queues. |
| `deployment.target` | from the deployment section of the `mule-maven-plugin` in a POM of the project (`detected` names the file), otherwise not set | Where the application runs: `cloudhub`, `cloudhub2`, `runtime-fabric`, `hybrid` or `standalone`. On CloudHub 2.0 with two or more replicas and clustering not enabled, schedules run on every replica and object stores are not shared, unless the store is Object Store V2 (see [object-store-and-batch.md](object-store-and-batch.md)). On CloudHub 2.0 and Runtime Fabric, secrets go in `<secureProperties>` of the deployment section. When it is not set and the platform matters, say which platform you assumed. |
| `messaging.kafka-producer-ack` | `ALL` | The weakest `producerAck` a Kafka producer connection may use (`ALL`, `LEADER_ONLY` or `NONE`); `mule_lint.py` reports a weaker one. `NONE` turns the check off. |

Messaging rules: every scheduler disallows concurrent execution (MSG-01); Kafka producers enable idempotence and wait for all replicas (MSG-02); Kafka consumers read only committed messages (MSG-03).

The lint reports a scheduler without `disallowConcurrentExecution` (`scheduler-overlap`) and a Kafka producer connection whose `producerAck` is weaker than `messaging.kafka-producer-ack` (`kafka-producer-ack`). It does not check idempotence or the consumers' isolation level. Check those yourself before you finish.
