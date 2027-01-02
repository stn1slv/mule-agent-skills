# Secure Configuration Properties

Measured on Mule 4.9.9 with MUnit 3.4.0 and the module `com.mulesoft.modules:mule-secure-configuration-property-module` 1.3.0, unless a line says otherwise.

## Set up

The dependency, with the `mule-plugin` classifier:

```xml
<dependency>
  <groupId>com.mulesoft.modules</groupId>
  <artifactId>mule-secure-configuration-property-module</artifactId>
  <version>1.3.0</version>
  <classifier>mule-plugin</classifier>
</dependency>
```

The configuration, next to the plain property files, with one secure file per environment:

```xml
<mule xmlns="http://www.mulesoft.org/schema/mule/core"
  xmlns:secure-properties="http://www.mulesoft.org/schema/mule/secure-properties"
  xmlns:doc="http://www.mulesoft.org/schema/mule/documentation"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
  xsi:schemaLocation="http://www.mulesoft.org/schema/mule/core http://www.mulesoft.org/schema/mule/core/current/mule.xsd
  http://www.mulesoft.org/schema/mule/secure-properties http://www.mulesoft.org/schema/mule/secure-properties/current/mule-secure-properties.xsd">

  <secure-properties:config doc:name="Secure properties" name="secure-properties-config"
    file="secure-${mule.env}.yaml" key="${mule.key}">
    <secure-properties:encrypt algorithm="AES" mode="CBC"/>
  </secure-properties:config>
</mule>
```

`src/main/resources/secure-prod.yaml`:

```yaml
carrier:
  sys:
    apiKey: "![PL7dMM5Hk45T24PKaY8R9A==]"
```

Each value is the encrypted text inside `![...]`, in double quotes like every YAML value. This example is `example-api-key` encrypted with the key `example-key-16ch`.

## Reading a secure value

| Written as | Result |
|---|---|
| `${secure::carrier.sys.apiKey}` | the decrypted value |
| `#[p('secure::carrier.sys.apiKey')]` | the decrypted value |
| `${carrier.sys.apiKey}` | the application does not start: "Couldn't find configuration property value for key ${carrier.sys.apiKey}" |
| `#[p('carrier.sys.apiKey')]` | `null`, without an error; an HTTP header set from it is sent empty |

The last row passes the tests unless a test checks the value that is sent. `project_check.py` reports both forms without the prefix (`secure-prefix`).

## The encryption key

- Read it from a property that the platform sets: `key="${mule.key}"`. Never write it in a configuration file, a property file or a `global-property`.
- A key written in the configuration (`key="shipments-dev-16"`) works in the environments encrypted with that key and fails in every environment whose values were encrypted with another key, such as `prod`. `project_check.py` reports it (`secure-key`).
- For the tests, the MUnit plugin can pass the key of the test environment: `<systemPropertyVariables><mule.env>test</mule.env><mule.key>...</mule.key></systemPropertyVariables>`. Put only a key meant for local work and tests there, never a production key.
- A value that is not inside `![...]` is read as plain text, without an error. A secret stored that way is not protected; `project_check.py` warns (`secure-plain`).
- With `fileLevelEncryption="true"` on `secure-properties:config` the whole file is encrypted text, not single values (MuleSoft documentation; not measured). `project_check.py` cannot see the keys of such a file and says so (`secure-file`).

## Encrypting a value

The values of AES in mode CBC can be produced with OpenSSL, using the key as the initialisation vector; the module decrypted them in the measurement (key of 16 characters, AES-128):

```
openssl enc -aes-128-cbc -K <key as hex> -iv <key as hex> -base64 -A
```

Pass the value on standard input without a line feed at the end (`printf '%s' "$VALUE"`, not `echo`), and wrap the output in `![...]`. Measured on Mule 4.9.22 with MUnit 3.7.5: a value encrypted from `echo` came back with the line feed at its end, so a password made that way is wrong, and nothing reports it.

This command does not fit a configuration with `useRandomIVs="true"` on `secure-properties:encrypt` (the default is `false`). The module then takes the first 16 bytes as the initialisation vector: measured, `jdbc:mysql://db.example.com/orders` came back as `example.com/orders`, without an error. Match the algorithm, the mode and `useRandomIVs` of the existing configuration, and use MuleSoft's secure properties tool for random vectors. A team usually has its own tool for this; use it when there is one, and never write a production key in a command that is logged.

## Masking in mule-artifact.json

`secureProperties` in `mule-artifact.json` lists property names whose values the runtime masks where it would otherwise show configuration, for example in logs (Mule documentation, "mule-artifact.json"). Per the documentation, write a property of this module with its prefix, and list the key too: `"secureProperties": ["secure::carrier.sys.apiKey", "mule.key"]`. The field does not encrypt values in the application's files, and on CloudHub 2.0 it does not hide them in Runtime Manager: protect them there or in `<secureProperties>` of the deployment section ([pom-and-artifact.md](pom-and-artifact.md)). None of this was measured here.
