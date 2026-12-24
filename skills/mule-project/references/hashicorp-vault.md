# HashiCorp Vault properties provider

Use this page when the conventions say `configuration.secrets-provider: hashicorp-vault`, or when the project already has a `hashicorp-vault-properties:config` element. Measured on Mule 4.9.9 with MUnit 3.4.0 and the provider `com.mulesoft.module:mule4-hashicorp-vault-properties-provider` 1.0.0, against a local Vault 2.2.2 server in development mode: reading secrets with a token and with AppRole, and what a start does with wrong settings. LDAP login was not measured.

## Set up

The dependency, with the `mule-plugin` classifier. Version 1.0.0 needs Mule 4.6.0 or later (release notes):

```xml
<dependency>
  <groupId>com.mulesoft.module</groupId>
  <artifactId>mule4-hashicorp-vault-properties-provider</artifactId>
  <version>1.0.0</version>
  <classifier>mule-plugin</classifier>
</dependency>
```

One configuration in the global configuration file, with the address and the credentials read from properties that the platform sets:

```xml
<mule xmlns="http://www.mulesoft.org/schema/mule/core"
  xmlns:hashicorp-vault-properties="http://www.mulesoft.org/schema/mule/hashicorp-vault-properties"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
  xsi:schemaLocation="http://www.mulesoft.org/schema/mule/core http://www.mulesoft.org/schema/mule/core/current/mule.xsd
  http://www.mulesoft.org/schema/mule/hashicorp-vault-properties http://www.mulesoft.org/schema/mule/hashicorp-vault-properties/current/mule-hashicorp-vault-properties.xsd">

  <configuration-properties file="${mule.env}.yaml"/>
  <hashicorp-vault-properties:config name="Orders_Vault" address="${vault.address}" mount="secret">
    <hashicorp-vault-properties:authentication>
      <hashicorp-vault-properties:token-authentication token="${vault.token}"/>
    </hashicorp-vault-properties:authentication>
  </hashicorp-vault-properties:config>
</mule>
```

- `address` is the origin of the Vault server only, `https://vault.example.com:8200`, without a path. Measured: another value stops the start ("Vault address must be an origin-only http(s) URI"), even when no secret is read.
- `mount` is a KV version 2 secrets engine (default `secret`). Measured: a KV version 1 mount gives "Vault secret was not found or is not visible", which hides the real cause. The Vault policy needs `read` on the `data/` paths of the secrets (documentation).
- `authentication` holds exactly one of `token-authentication` (`token`), `approle-authentication` (`roleId`, `secretId`, `authMount`, default `approle`) or `ldap-authentication` (`ldapUsername`, `ldapPassword`, `ldapAuthMount`, default `ldap`). Without it the build stops in `process-classes`: "Element <hashicorp-vault-properties:config> is missing required parameter 'authentication'" (measured).
- `namespace` is the Vault Enterprise or HCP namespace. A nested `tls:context` must be the first child of the configuration, before `authentication`; a `tlsContext` attribute alone does not apply it (documentation).

Every attribute of the configuration and of its authentication is resolved at start, also when no secret is read. Measured:

- A placeholder that nothing defines stops the start: "Couldn't find configuration property value for key ${vault.token}". An empty value in the MUnit plugin's `systemPropertyVariables` counts as not defined.
- A key from a `configuration-properties` file cannot be used: `token="${vault.token}"` with `vault.token` only in `dev.yaml` stops the start with the same message. A system property or a `global-property` works. `project_check.py` warns (`hcv-attribute-property`). It also warns when the project reads from Vault but holds no provider configuration (`hcv-config-missing`).
- Never put the token, the AppRole `secretId` or the LDAP password in the project, also not in a `global-property`. `project_check.py` reports them (`hcv-credentials`). The documentation also forbids reading these settings from Vault itself (`hcv-self-read`).

In your answer, list what the deployment must supply: the Vault address, the credentials and the secret paths that the environment files read.

## Only one configuration

The documentation allows one configuration per application: the `hashicorp::` prefix cannot name a configuration. Measured with two configurations: the start succeeds, and every read goes to the first configuration that Mule loads; the second one is never used. With the first one wrong, the start fails even when the second one is right. `project_check.py` reports a second configuration (`hcv-config-count`). For secrets in two mounts or two servers, keep one configuration and move the secrets, or use another source for the second set.

## Reading a secret

Read secrets in the property file of each environment, not in the flows:

```yaml
# src/main/resources/prod.yaml
orders:
  api:
    key: "${hashicorp::applications/orders#apiKey}"
```

The flows read the application's own key, `${orders.api.key}` or `p('orders.api.key')`. The test environment's file then holds a plain value for the same key (see Tests).

| Written as | Result |
|---|---|
| `${hashicorp::applications/orders#apiKey}` | the `apiKey` field of the secret at `applications/orders` in the mount (measured). |
| `${hashicorp::applications/nested#/credentials/0/key}` | a nested value: a JSON Pointer after `#` (measured). In the pointer, `~1` stands for `/` and `~0` for `~`. |
| `${hashicorp::applications/orders}` | the start fails: "Vault property key must match hashicorp::path#field" (measured). Exactly one `#`; the path must not be empty, start or end with `/`, or contain `//`, `.` or `..` segments (documentation and the provider's code). `project_check.py` reports it (`hcv-key`). |
| a field that holds a value that is not a JSON string | the start fails: "Vault field is not a JSON string" (measured for a number; documentation: only strings are supported). `vault kv put path key=3` stores the text `"3"`, which works. |
| `p('hashicorp::applications/orders#apiKey')` in DataWeave | measured: reads Vault when the expression runs. The provider has no cache (documentation), so every evaluation calls Vault. Prefer the YAML form above. |

The provider reads only the latest version of a secret (documentation).

## When Vault cannot be reached or refuses

Measured, each stops the start at once when a `${...}` read needs Vault:

| Cause | Message |
|---|---|
| no server at the address | "Vault endpoint is unavailable: <url>" |
| a token that Vault does not accept; also expected for a policy without `read` on the path (the provider gives this message for HTTP 403, read from its code) | "Vault denied the request to <url>" |
| no secret at the path (HTTP 404) | "Vault secret was not found or is not visible at <url>" |
| no such field | "Vault field was not found at <url>: <field>" |

A server that does not answer at all waits for the connection timeout first (10 seconds by default, documentation; not measured). A start without any read of Vault does not contact the server (measured): this is what makes tests without Vault possible.

## Tests

The conventions setting `testing.secrets` says how tests get secret values.

- `test-properties` (default): the tests never reach Vault. The test environment's file holds a plain test value for each key that other environments read from Vault, and the MUnit plugin passes settings that are valid but never used:

  ```xml
  <systemPropertyVariables>
    <mule.env>test</mule.env>
    <vault.address>https://vault.invalid</vault.address>
    <vault.token>test-not-used</vault.token>
  </systemPropertyVariables>
  ```

  Measured: the suite passes without a Vault server. The address must still be an origin URI and the token must not be empty. A flow that reads `${hashicorp::...}` directly gets the Vault value in the tests or fails without Vault: move the read into the environment files.
- `provider`: the tests read a development or test Vault. CI passes the address and the credentials to the MUnit plugin as system properties, from its own secret store; never write them in `pom.xml`. Tests then fail on a machine without access to that Vault, which is a limit of the machine, not of the application.

## Checks

- `project_check.py` (static) covers every environment file, including reads of Vault in YAML values.
- `project_check.py --start <env>` uses the MUnit plugin's system properties, so it gets the test settings. Start an environment that reads Vault only from a machine that may reach that Vault, with `--property vault.address=<url> --property vault.token=<token>` if needed, and only with a token you were given for local work; otherwise rely on the static check.
