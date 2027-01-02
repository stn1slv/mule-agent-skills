# AWS Secrets Manager properties provider

Use this page when the conventions say `configuration.secrets-provider: aws-secrets-manager`, or when the project already has an `aws-secrets-manager-properties-override:config` element. Measured on Mule 4.9.9 with MUnit 3.4.0 and the provider `com.mulesoft.module:mule4-aws-secrets-manager-properties-provider` 1.2.2, against a local Secrets Manager emulator (moto) through the `endpoint` setting: reading string and JSON secrets, and what a start does with wrong settings. Not measured: real AWS permission errors, `role-connection` (STS), the default regional endpoint, instance and container roles, and binary secrets.

## Set up

The dependency, with the `mule-plugin` classifier. The compatibility tables say Mule 4.3.0 and later; only release 1.1.3 asks for Mule 4.9.9 or later on Mule 4.9 (its release notes):

```xml
<dependency>
  <groupId>com.mulesoft.module</groupId>
  <artifactId>mule4-aws-secrets-manager-properties-provider</artifactId>
  <version>1.2.2</version>
  <classifier>mule-plugin</classifier>
</dependency>
```

One configuration in the global configuration file, without access keys:

```xml
<mule xmlns="http://www.mulesoft.org/schema/mule/core"
  xmlns:aws-secrets-manager-properties-override="http://www.mulesoft.org/schema/mule/aws-secrets-manager-properties-override"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
  xsi:schemaLocation="http://www.mulesoft.org/schema/mule/core http://www.mulesoft.org/schema/mule/core/current/mule.xsd
  http://www.mulesoft.org/schema/mule/aws-secrets-manager-properties-override http://www.mulesoft.org/schema/mule/aws-secrets-manager-properties-override/current/mule-aws-secrets-manager-properties-override.xsd">

  <configuration-properties file="${mule.env}.yaml"/>
  <aws-secrets-manager-properties-override:config name="Orders_Secrets">
    <aws-secrets-manager-properties-override:basic-connection region="${aws.region}"/>
  </aws-secrets-manager-properties-override:config>
</mule>
```

- `region` is required by the schema. Measured: without the attribute the build stops ("Attribute 'region' must appear on element 'aws-secrets-manager-properties-override:basic-connection'"), also when the `aws.region` system property is set. Read it from a property that the platform sets, as above, or write the region.
- Credentials: leave `accessKey` and `secretKey` out. The provider then uses the AWS SDK default credential chain: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `AWS_SESSION_TOKEN` as environment variables or `aws.accessKeyId`, `aws.secretAccessKey` and `aws.sessionToken` as system properties, then profiles and instance or container roles (documentation; system properties measured). With keys in the configuration the provider logs that this is "only intended for testing purposes". `project_check.py` reports keys written in the configuration, a `global-property` or a property file (`asm-credentials`).
- `role-connection` (`roleARN`, `externalId`, `stsEndpoint`) assumes a role in another account (documentation, not measured). Write it next to `basic-connection`, not instead of it: the region and the base credentials still come from `basic-connection` (the provider's code). The external ID is not a secret.
- `endpoint` (1.2.0 and later) replaces the regional endpoint, for an AWS VPC endpoint or a local emulator. Measured: a value without `http://` or `https://` stops the start even when no secret is read ("Invalid endpoint ... scheme must be http or https").

Measured: a provider setting can be a literal, a system property or a `global-property`, but not a key from a `configuration-properties` file (`endpoint="${aws.endpoint}"` with the key only in `dev.yaml`: "Couldn't find configuration property value for key ${aws.endpoint}"). `project_check.py` warns (`asm-attribute-property`), and also when the project reads secrets but holds no provider configuration (`asm-config-missing`). A setting that reads `${aws-secrets::...}` itself is reported too (`asm-self-read`).

In your answer, list what the deployment must supply: the region, the credentials or role, and the secret names that the environment files read.

## Only one configuration

A read cannot name a configuration. Measured with two configurations: the start succeeds, and every read goes to the first configuration that Mule loads; the second one is never used. With the first one wrong, the start fails even when the second one is right. The documentation suggests several configurations for several endpoints, but the measurement and the provider's code show that reads never reach the second one. `project_check.py` reports a second configuration (`asm-config-count`).

## Reading a secret

Read secrets in the property file of each environment, not in the flows:

```yaml
# src/main/resources/prod.yaml
orders:
  api:
    key: "${aws-secrets::orders-api-key}"
  credentials: "${aws-secrets::orders-json}"
```

The flows read the application's own keys: `${orders.api.key}`, or for a field of a JSON secret, `#[read(p('orders.credentials'), 'application/json').apiKey]`. Do not write `#[${orders.credentials}.apiKey]`: the placeholder is replaced before the script is parsed, so the whole secret becomes the text of the script, and an error in that expression writes it to the log and to `error.description` (measured on Mule Kernel 4.9.22 with a plain property instead of the provider; with `read(p(...))` the error showed only the expression). The test environment's file holds plain values for the same keys (see Tests).

| Written as | Result |
|---|---|
| `${aws-secrets::orders-api-key}` | the secret's text (measured). AWS also accepts the secret's ARN and names with `/` (AWS documentation; not measured here). |
| `#[${aws-secrets::orders-json}.apiKey]` | a field of a JSON secret: the provider returns the JSON text, and DataWeave reads the field (measured). A key with dots: `#[${aws-secrets::orders-json}.'my.key']` (measured). It works, but an error in the expression shows the whole secret: use `read(p(...), 'application/json')` as above. |
| `${aws-secrets::secret::orders-api-key}` | reads the secret named `secret`: the provider ignores everything from the second `::` on (measured), and AWS secret names never contain `::`. `project_check.py` warns (`asm-key-extra`). A read without a name is an error (`asm-key`). |
| `p('aws-secrets::orders-api-key')` in DataWeave | measured: reads the secret when the expression runs. Prefer the YAML form above. |

Do not use `$` in secret values (documentation).

## When the provider cannot read

Since version 1.1.2 the provider connects on the first read, not at deployment (release notes). Measured, each stops the start at once when a `${...}` read needs Secrets Manager:

| Cause | Message |
|---|---|
| no server at the endpoint | "Failed to reach AWS endpoint '<url>': connection attempt failed. Verify the endpoint is correct and reachable from the Mule runtime." |
| no credentials anywhere | the same message, although the endpoint can be reached. The provider reports every client-side SDK error this way, so check the credentials before the network. |
| no secret with that name | "The requested secret was not found in AWS Secrets Manager" |

Not measured: wrong keys or a missing `secretsmanager:GetSecretValue` permission on real AWS ("Failed to Get Secret from AWS SM" in the provider's code). A start without any read does not contact AWS and needs no credentials (measured): this is what makes tests without AWS possible.

## Tests

The conventions setting `testing.secrets` says how tests get secret values.

- `test-properties` (default): the tests never reach AWS. The test environment's file holds a plain test value for each key that other environments read from Secrets Manager. A JSON secret becomes a quoted JSON text, not a YAML map: `credentials: '{"apiKey": "test-only-value"}'`. The MUnit plugin passes only what the configuration needs to start:

  ```xml
  <systemPropertyVariables>
    <mule.env>test</mule.env>
    <aws.region>us-east-1</aws.region>
  </systemPropertyVariables>
  ```

  Measured with exactly this setup (`region="${aws.region}"`, no endpoint, no credentials, a JSON test value read with `#[${orders.credentials}.apiKey]`, which works but can write the secret to the log, see above): the suite passes without AWS. A flow that reads `${aws-secrets::...}` directly fails without AWS: move the read into the environment files.
- `provider`: the tests read a development or test account, or a local emulator through `endpoint`. CI passes the credentials as system properties or environment variables from its own secret store; never write them in `pom.xml`. Tests then fail on a machine without access, which is a limit of the machine, not of the application.

## Checks

- `project_check.py` (static) covers every environment file, including reads of Secrets Manager in YAML values.
- `project_check.py --start <env>` uses the MUnit plugin's system properties. Start an environment that reads Secrets Manager only from a machine that may reach that account; otherwise rely on the static check.
