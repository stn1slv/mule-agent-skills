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

## Encrypting a value

The values of AES in mode CBC can be produced with OpenSSL, using the key as the initialisation vector; the module decrypted them in the measurement (key of 16 characters, AES-128):

```
openssl enc -aes-128-cbc -K <key as hex> -iv <key as hex> -base64 -A
```

Pass the value on standard input, and wrap the output in `![...]`. A team usually has its own tool for this; use it when there is one, and never write a production key in a command that is logged.

## Masking in mule-artifact.json

`secureProperties` in `mule-artifact.json` lists property names whose values the runtime masks where it would otherwise show configuration, for example in logs (Mule documentation, "mule-artifact.json"). It does not encrypt anything and was not measured here.
