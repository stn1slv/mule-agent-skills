# Azure Key Vault properties provider

Use this page when the conventions say `configuration.secrets-provider: azure-key-vault`, or when the project already has an `azure-key-vault-properties-provider:config` element. Measured on Mule 4.9.9 with MUnit 3.4.0 and the provider `com.mulesoft.module:mule4-azure-key-vault-properties-provider` 2.2.4, without a real vault: what a start does with a missing, unreachable or misnamed vault. Reading a real secret was not measured; those lines follow the MuleSoft documentation and say so.

## Set up

The dependency, with the `mule-plugin` classifier. The compatibility tables of 2.2.1 to 2.2.4 say Mule 4.4.0 and later; only release 2.2.1 asks for Mule 4.9.9 or later on Mule 4.9 (its release notes). The measurement used Mule 4.9.9:

```xml
<dependency>
  <groupId>com.mulesoft.module</groupId>
  <artifactId>mule4-azure-key-vault-properties-provider</artifactId>
  <version>2.2.4</version>
  <classifier>mule-plugin</classifier>
</dependency>
```

One configuration, without credentials, in the global configuration file:

```xml
<mule xmlns="http://www.mulesoft.org/schema/mule/core"
  xmlns:azure-key-vault-properties-provider="http://www.mulesoft.org/schema/mule/azure-key-vault-properties-provider"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
  xsi:schemaLocation="http://www.mulesoft.org/schema/mule/core http://www.mulesoft.org/schema/mule/core/current/mule.xsd
  http://www.mulesoft.org/schema/mule/azure-key-vault-properties-provider http://www.mulesoft.org/schema/mule/azure-key-vault-properties-provider/current/mule-azure-key-vault-properties-provider.xsd">

  <configuration-properties file="${mule.env}.yaml"/>
  <azure-key-vault-properties-provider:config name="Orders_Vault"/>
</mule>
```

The provider reads its settings from outside the application:

| Setting | Where it comes from |
|---|---|
| Vault name | the `keyVaultName` attribute, else the system property `MULE_AZURE_KEY_VAULT_NAME`. Measured: the same name as an operating system environment variable is not read, and the start fails: "The vault name must be set in the Azure Key Vault properties provider configuration or in the system property 'MULE_AZURE_KEY_VAULT_NAME'". |
| Credentials | the `tenantId`, `clientId` and `clientSecret` attributes, else the Azure SDK default credential, which reads `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and `AZURE_CLIENT_SECRET` (documentation). The SDK reads these from system properties as well as environment variables (its code, not measured). Measured: setting only some of the three attributes does not stop the start; the provider then falls back to the default credential (its code), so set all three or none. |
| `uriOverride` | the URI of the vault, when it is not the default one (documentation; the release notes of 2.0.0 name a vault outside the Azure commercial cloud). |

Measured with 2.2.4: a provider attribute can be a literal, a system property or a `global-property` (older versions do not resolve placeholders there, per the release notes of 2.2.4), but not a key from a `configuration-properties` file. `keyVaultName="${vault.name}"` with `vault.name` only in `dev.yaml` stops the start: "Couldn't find configuration property value for key ${vault.name}". `project_check.py` warns (`akv-attribute-property`).

Never write `clientSecret` in the project. Leave the three credential attributes out, and let them come from outside the application, for example from the deployment's settings (how a given platform passes them was not measured). In your answer, list what the deployment must supply: the vault name, the credentials and the secret names that the environment files read. `project_check.py` reports a client secret in the configuration, a `global-property` or a property file (`akv-credentials`).

## Reading a secret

Read secrets in the property file of each environment, not in the flows:

```yaml
# src/main/resources/prod.yaml
orders:
  api:
    password: "${azure-key-vault-properties-provider::secret::orders-api-password}"
```

The flows read the application's own key, `${orders.api.password}` or `p('orders.api.password')`. The test environment's file then holds a plain value for the same key (see Tests).

| Written as | Result |
|---|---|
| `${azure-key-vault-properties-provider::secret::name}` | the secret. The legacy form: valid only while the application has one provider configuration (the only form before 2.2.0). |
| `${azure-key-vault-properties-provider::Orders_Vault::secret::name}` | the secret from the configuration named `Orders_Vault` (2.2.0 and later; measured to parse with one configuration too). Required when there are several configurations; give each of them its own `keyVaultName`, because configurations without it all use the same `MULE_AZURE_KEY_VAULT_NAME` (documentation). Measured: the legacy form with two configurations fails: "Legacy-format property key '...' cannot be used because multiple Azure Key Vault configurations are defined". `project_check.py` reports it (`akv-legacy`), and a name that no configuration has (`akv-config-unknown`). |
| `...::secret::name::<version>` | a version of the secret (accepted by the parser, measured; reading it was not). |
| `...::certificate::name` | do not use it: the start accepts it, but 2.2.4 gives an empty text and does not call the vault (measured on Mule 4.9.22 with a vault name that does not exist: `p(...)` and `${...}` gave an empty text without an error). `project_check.py` reports it (`akv-certificate`). |
| `p('azure-key-vault-properties-provider::secret::name')` in DataWeave | measured: the provider is called when the expression runs, not at start, so a missing secret or an unreachable vault shows up only in that flow. Prefer the YAML form above. |

A configuration named `secret` or with `::` in its name stops the start (measured); the provider's code rejects `certificate` in the same way. `project_check.py` reports it (`akv-config-name`). It also warns when the project reads from the vault but holds no provider configuration (`akv-config-missing`).

## When the vault cannot be reached

Measured: the start fails at once with "Unknown host: https://<vault>.vault.azure.net" when a `${...}` read reaches a vault that does not exist or that this machine cannot reach. The release notes of 2.2.2 say that reads fail at once when the vault is unreachable, instead of waiting for a timeout on each secret; the provider's code keeps this for 30 seconds after a failure (`-Dmule.azure.keyvault.unreachableWindowSeconds`, not measured). The message is the same for a typo in the vault name and for a machine without network access, so do not decide which one it is from the message alone.

The provider reads the vault only when a value is read: a start with a vault name and no read of the vault succeeds without credentials or network (measured). This is what makes tests without a vault possible.

## Tests

The conventions setting `testing.secrets` says how tests get secret values.

- `test-properties` (default): the tests never reach a vault. The test environment's file holds a plain test value for each key that other environments read from the vault, and the MUnit plugin passes a vault name that is never contacted:

  ```xml
  <systemPropertyVariables>
    <mule.env>test</mule.env>
    <MULE_AZURE_KEY_VAULT_NAME>test-not-used</MULE_AZURE_KEY_VAULT_NAME>
  </systemPropertyVariables>
  ```

  Measured: the suite passes offline. Without the vault name, the start fails even when no test reads the vault. A flow that reads `${azure-key-vault-properties-provider::...}` directly fails in the tests with "Unknown host": move the read into the environment files.
- `provider`: the tests read a development or test vault. CI passes the vault name and the credentials to the MUnit plugin as system properties, from its own secret store; never write them in `pom.xml`. Tests then fail on a machine without access to that vault, which is a limit of the machine, not of the application.

## Checks

- `project_check.py` (static) covers every environment file, including reads of the vault in YAML values.
- `project_check.py --start <env>` uses the MUnit plugin's system properties, so it gets the test vault name. Start an environment that reads the vault only from a machine that may reach that vault, with `--property MULE_AZURE_KEY_VAULT_NAME=<name>` if needed; otherwise rely on the static check.
