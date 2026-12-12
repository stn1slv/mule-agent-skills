# pom.xml and mule-artifact.json

Measured on Mule 4.9.9 with MUnit 3.4.0, Mule Maven plugin 4.3.0 and Maven 3.9.16.

## A working pom.xml

```xml
<packaging>mule-application</packaging>
<properties>
  <app.runtime>4.9.9</app.runtime>
  <munit.version>3.4.0</munit.version>
</properties>
<build>
  <plugins>
    <plugin>
      <groupId>org.mule.tools.maven</groupId>
      <artifactId>mule-maven-plugin</artifactId>
      <version>4.3.0</version>
      <extensions>true</extensions>
    </plugin>
    <plugin>
      <groupId>com.mulesoft.munit.tools</groupId>
      <artifactId>munit-maven-plugin</artifactId>
      <version>${munit.version}</version>
      <executions><execution><id>test</id><phase>test</phase><goals><goal>test</goal></goals></execution></executions>
      <configuration>
        <runtimeVersion>${app.runtime}</runtimeVersion>
        <dynamicPorts><dynamicPort>http.port</dynamicPort></dynamicPorts>
        <systemPropertyVariables><mule.env>test</mule.env></systemPropertyVariables>
      </configuration>
    </plugin>
  </plugins>
</build>
<dependencies>
  <dependency>
    <groupId>org.mule.connectors</groupId>
    <artifactId>mule-http-connector</artifactId>
    <version>1.11.1</version>
    <classifier>mule-plugin</classifier>
  </dependency>
  <dependency>
    <groupId>com.mulesoft.munit</groupId>
    <artifactId>munit-runner</artifactId>
    <version>${munit.version}</version>
    <classifier>mule-plugin</classifier>
    <scope>test</scope>
  </dependency>
  <dependency>
    <groupId>com.mulesoft.munit</groupId>
    <artifactId>munit-tools</artifactId>
    <version>${munit.version}</version>
    <classifier>mule-plugin</classifier>
    <scope>test</scope>
  </dependency>
</dependencies>
```

Keep the versions that the project already uses; add a connector in a version that its repository has. When Maven works offline, only versions in the local repository resolve.

## Mistakes and what Maven says

These fail at once, but some messages point elsewhere:

| Mistake | What happens |
|---|---|
| A connector without `<classifier>mule-plugin</classifier>` | Maven cannot resolve the dependency (offline: "Could not resolve dependencies") |
| `<packaging>jar</packaging>` | "Validation exception: Unknown packaging type jar" |
| The Mule Maven plugin without `<extensions>true</extensions>` | "Unknown packaging: mule-application" |
| `munit-runner` without `<scope>test</scope>` | "Validation exception: The following dependencies are not allowed ..." |
| A library that a connector loads by class name, such as a JDBC driver, only as a `<dependency>` | the build passes; the first call fails with "Class 'org.h2.Driver' has no package mapping" (`DB:CONNECTIVITY`). A test that mocks the connector does not see it. Also list the library under `<sharedLibraries>` of the Mule Maven plugin: `<sharedLibrary><groupId>com.h2database</groupId><artifactId>h2</artifactId></sharedLibrary>` |
| A `<sharedLibrary>` without the matching `<dependency>` | "The mule application does not contain the following shared libraries: [h2:com.h2database]" |
| A module release that declares a newer Java version than the build knows, such as `mule-oauth-module` 1.1.30 with Mule Maven plugin 4.3.0 and Mule 4.9.9 | `process-classes` fails: "ToolingException: java.lang.EnumConstantNotPresentException: org.mule.sdk.api.meta.JavaVersion.JAVA_25". An older release of the module works (1.1.26 did) |
| `minMuleVersion` higher than the runtime (4.10.0 or 4.9.10 on 4.9.9) | the build passes, but MUnit runs no test: "requires a newest runtime version". `project_check.py` reports it before a run |
| `"configs"` that names a file which does not exist | the build passes, but MUnit runs no test |
| `"configs"` that leaves out a configuration file | that file is not loaded: a `flow-ref` to one of its flows fails ("'flow-ref' is pointing to '...' which does not exist") |

"MUnit runs no test" means the application did not start; it is not a problem of the tests.

## mule-artifact.json

```json
{ "minMuleVersion": "4.9.0", "javaSpecificationVersions": ["17"] }
```

- Without `"configs"`, every configuration file in `src/main/mule` is loaded. With it, keep the list complete; `project_check.py` compares it with the files.
- `javaSpecificationVersions` lists the Java versions of the application; Mule 4.9 runs on Java 17. MUnit does not check this field: `["1.8"]` or no field at all passed the tests. The Mule 4.9 applications and the MuleSoft Java support page use this name; the `mule-artifact.json` reference page of the documentation shows `supportedJavaVersions`. Keep the name the project already uses.
- `secureProperties` lists property names whose values the runtime masks: see [secure-properties.md](secure-properties.md).
