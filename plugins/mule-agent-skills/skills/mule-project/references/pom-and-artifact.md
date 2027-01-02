# pom.xml and mule-artifact.json

The pom below was measured on Mule 4.9.22 with MUnit 3.7.5, Mule Maven plugin 4.10.3 and Maven 3.9.16; the rest of this page on Mule 4.9.9 with MUnit 3.4.0 and plugin 4.3.0, unless a line says otherwise.

## A working pom.xml

```xml
<packaging>mule-application</packaging>
<properties>
  <app.runtime>4.9.22</app.runtime>
  <munit.version>3.7.5</munit.version>
</properties>
<build>
  <plugins>
    <plugin>
      <groupId>org.mule.tools.maven</groupId>
      <artifactId>mule-maven-plugin</artifactId>
      <version>4.10.3</version>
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
<repositories>
  <repository>
    <id>mulesoft-releases</id>
    <url>https://repository.mulesoft.org/releases/</url>
  </repository>
</repositories>
<pluginRepositories>
  <pluginRepository>
    <id>mulesoft-releases</id>
    <url>https://repository.mulesoft.org/releases/</url>
  </pluginRepository>
</pluginRepositories>
```

The block goes inside `<project>`, after `modelVersion`, `groupId`, `artifactId` and `version`. The Mule Maven plugin and the connectors are not in Maven Central: without a repository for them, in the POM or in `settings.xml`, Maven stops with "Unresolveable build extension". When the sibling applications name another repository, such as a company mirror, copy theirs.

Keep the versions that the project already uses; add a connector in a version that its repository has. When Maven works offline, only versions in the local repository resolve.

### Version sets that worked together

The runtime, MUnit and the Mule Maven plugin must fit each other. These sets built a test project with the HTTP connector and ran its MUnit tests, offline, with Java 17 and Maven 3.9.16:

| Mule runtime (`app.runtime`) | MUnit (`munit.version`) | Mule Maven plugin |
|---|---|---|
| 4.9.9, 4.9.10 or 4.9.11 | 3.4.0 | 4.3.0; on 4.9.9 also 4.10.3 |
| 4.9.9 | 3.7.5 | 4.10.3 |
| 4.9.22 | 3.7.5 | 4.10.3 (the pom above; also 4.5.3 or 4.6.1) |
| 4.9.22 | 3.7.0 | 4.5.3; one test failed with an assertion where the other sets ended with an error, so prefer 3.7.5 |

These failed (see the table below): MUnit 3.4.0 on Mule 4.9.12 to 4.9.24, MUnit 3.5.0 and 3.6.2 on 4.9.22, and MUnit 3.7.5 with plugin 4.3.0. On 4.9.22 with MUnit 3.7.5 and plugin 4.10.3, `munit_run.py` gave the same test results as with 4.9.10, MUnit 3.4.0 and plugin 4.3.0, and its coverage and `--check-all-flows`, `dw_run.py` and `project_check.py --start` worked.

Choose the versions in this order:

- The runtime is the one in the project's `pom.xml`, or the one that the task, the team file or the sibling applications name. The team file's `runtime.mule` (default `4.9`) may name only a minor version: then take the patch version from the sibling applications. When it names `4.9` and no sibling gives the patch version, use the pom above: on 4.9.9 to 4.9.11 a `foreach` can hang on the second item that fails (`loops-parallel-and-duplicates.md` of `mule-flows`). When Maven works offline and the local repository does not have this set, take a set of the table that it has, and say so in your answer; for another minor version, ask the user for the patch version and treat the runtime as not listed. Never change the runtime to make MUnit or the plugin fit.
- Keep the project's MUnit and plugin versions while they work. When the task changes the runtime, or the project's versions fail as in the table below, take a set for that runtime from this table.
- For a runtime that this table does not list, take MUnit 3.7.5 and plugin 4.10.3, run the tests, and report the versions as not measured here.
- In a new project, use the set. In an existing project, propose the change to the user first.

## Mistakes and what Maven says

These fail at once, but some messages point elsewhere:

| Mistake | What happens |
|---|---|
| A connector without `<classifier>mule-plugin</classifier>` | Maven cannot resolve the dependency (offline: "Could not resolve dependencies") |
| `<packaging>jar</packaging>` | "Validation exception: Unknown packaging type jar" |
| The Mule Maven plugin without `<extensions>true</extensions>` | "Unknown packaging: mule-application" |
| `munit-runner` without `<scope>test</scope>` | "Validation exception: The following dependencies are not allowed ..." |
| A library that a connector loads by class name, such as a JDBC driver, only as a `<dependency>` | the build passes; the first call fails with "Class 'org.h2.Driver' has no package mapping" (`DB:CONNECTIVITY`). A test that mocks the connector does not see it. Also list the library under `<sharedLibraries>` of the Mule Maven plugin: `<sharedLibrary><groupId>com.h2database</groupId><artifactId>h2</artifactId></sharedLibrary>`. List the library that holds the driver class itself: with `derbyclient` 10.16.1.1 in the list, `org.apache.derby.jdbc.ClientDriver` was not found, because `derbytools` holds that class. With only `derbytools` in the list, the class was found and the call failed with "No suitable driver found". This client driver needs `derbyclient` and `derbytools` in the list, and `org.apache.derby.jdbc.EmbeddedDriver` needs `derby` and `derbytools`. A library that is a dependency of a listed one is loaded too (all measured on Mule 4.9.22). For a Database connection, `project_check.py` reports this as `driver-library` |
| A `<sharedLibrary>` without the matching `<dependency>` | "The mule application does not contain the following shared libraries: [h2:com.h2database]" |
| A module that declares, or loads a module that declares, a newer Java version than the Mule Maven plugin knows, such as `mule-oauth-module` 1.1.30 with plugin 4.3.0 and Mule 4.9.9 | `process-classes` fails: "ToolingException: java.lang.EnumConstantNotPresentException: org.mule.sdk.api.meta.JavaVersion.JAVA_25". The OAuth module itself declares Java 8, 11 and 17; it loads `mule-http-connector` 1.12.1 and `mule-sockets-connector` 1.2.9, which declare Java 25, so the failing module can be missing from `mvn dependency:tree` of the application (http 1.12.1 was, because the application's own HTTP connector won). `mule-http-connector` 1.12.1, `mule-http-connector` 1.12.2 (it loads `mule-sockets-connector` 1.2.9) and `mule-sockets-connector` 1.2.9 failed the same way without the OAuth module. An older release of the OAuth module works (1.1.26 did), and 1.1.30 built with plugin 4.5.3, 4.6.1 and 4.10.3 |
| MUnit 3.4.0 with a runtime from 4.9.12 on (measured on 4.9.12, 4.9.17, 4.9.20, 4.9.22 and 4.9.24, with Java 17 and Maven 3.9.16) | the build passes, but every suite ends with "Cannot create embedded container"; under `Caused by`, the log shows a Java module error. 3.4.0 ran on 4.9.9, 4.9.10 and 4.9.11. On 4.9.22, MUnit 3.5.0 and 3.6.2 failed the same way; 3.7.0 (with Mule Maven plugin 4.5.3) and 3.7.5 (with 4.5.3, 4.6.1 or 4.10.3) ran. Other runtimes from 4.9.12 on were not measured with 3.7.x. The causes differ: MUnit 3.4.0 on 4.9.12, and 3.5.0 and 3.6.2 on 4.9.22, gave "javax.naming is not open to module org.mule.runtime.jpms.utils"; MUnit 3.4.0 on 4.9.17 to 4.9.24 gave "Modules org.codehaus.plexus.util and plexus.utils export package ..." (the two names in either order). The MUnit 3.6.3 release notes list a fix that opens the `java.naming` module to the MUnit starter, "preventing access errors when running tests on newer Mule runtime versions" (W-20335051); 3.6.3 was not measured. Do not change the runtime of a project for this: report the conflict and propose a set from "Version sets that worked together" |
| MUnit 3.7.5 with Mule Maven plugin 4.3.0 (on 4.9.9 and on 4.9.22) | `process-classes` fails: "ToolingException: java.lang.EnumConstantNotPresentException: org.mule.sdk.api.meta.JavaVersion.JAVA_21". The plugins 4.5.3, 4.6.1 and 4.10.3 built it on both runtimes. `mule_validate.py` and `munit_run.py`, and through them `dw_run.py` and `project_check.py --start`, report this and the `mule-oauth-module` 1.1.30 row with one message (`mule_validate.py` and `munit_run.py` put it on `pom.xml`) |
| An offline run (`--offline`) for a runtime whose artifacts are not in the local Maven repository | every suite ends with an error, and the log names the missing artifact ("has not been downloaded from it before"): MUnit 3.4.0 printed "Cannot create embedded container" (`mule-runtime-impl-no-services-bom`, runtime 4.9.13), MUnit 3.7.0 and 3.7.5 printed "Cannot start embedded container" (`mule-module-embedded-impl-bom`, runtime 4.9.12). Run once online; do not change the runtime for this |
| A runtime version that does not exist, such as `app.runtime` 4.9.999 (online) | every suite ends with "Cannot create embedded container" (MUnit 3.4.0 and 3.7.5); the log says "The following artifacts could not be resolved: ...mule-runtime-impl-no-services-bom:pom:4.9.999 (absent)". `munit_run.py` names the artifact on `pom.xml`. The same text can come from a repository that Maven cannot reach, which was not measured: check that the version was released (in the Mule release notes) before you change it; if it was released, the cause is access to the repository |
| `minMuleVersion` higher than the runtime (4.10.0 or 4.9.10 on 4.9.9) | the build passes, but MUnit runs no test: "requires a newest runtime version". `project_check.py` reports it before a run |
| `"configs"` that names a file which does not exist | the build passes, but MUnit runs no test |
| `"configs"` that leaves out a configuration file | that file is not loaded: a `flow-ref` to one of its flows fails ("'flow-ref' is pointing to '...' which does not exist") |

"MUnit runs no test" means the application did not start; it is not a problem of the tests.

## Deployment properties

The `mule-maven-plugin` deploys with a section such as `cloudhub2Deployment` or `runtimeFabricDeployment`. Its `<properties>` become application properties. Put secrets, such as `anypoint.platform.client_secret` or an encryption key, in `<secureProperties>` of the same section instead. MuleSoft documentation: they "instruct CloudHub 2.0 to encrypt the values before storing them", and the same for Runtime Fabric. A `${...}` value that CI fills in is still stored without encryption when it is in `<properties>`. `project_check.py` reports such a key as `deploy-plain-secret`, in `pom.xml` and in other POM files of the project, such as a deployment POM of a CI pipeline.

Write `<javaVersion>17</javaVersion>` and `<releaseChannel>` in a `cloudhub2Deployment` of Mule 4.9 or later. The MuleSoft documentation of the plugin gives Java 8 and `EDGE` as the defaults (not measured), and Mule 4.9 runs on Java 17. `project_check.py` reports a section without `javaVersion` (`deployment-java`).

On CloudHub 2.0, a POM that has `<properties>` or `<secureProperties>` replaces the whole set. MuleSoft documentation: "If either element is present, CloudHub 2.0 deploys the application using only the properties and secure properties defined in the POM. It doesn't merge them with values configured in Runtime Manager" (not measured). Before you add one of these elements to a POM that has neither, ask which properties are set there and put all of them in the POM.

```xml
<runtimeFabricDeployment>
  <properties>
    <anypoint.platform.client_id>${ANYPOINT_CLIENT_ID}</anypoint.platform.client_id>
  </properties>
  <secureProperties>
    <anypoint.platform.client_secret>${ANYPOINT_CLIENT_SECRET}</anypoint.platform.client_secret>
  </secureProperties>
</runtimeFabricDeployment>
```

## mule-artifact.json

```json
{ "minMuleVersion": "4.9.0", "javaSpecificationVersions": ["17"] }
```

- Without `"configs"`, every configuration file in `src/main/mule` is loaded. With it, keep the list complete; `project_check.py` compares it with the files.
- `javaSpecificationVersions` lists the Java versions of the application; Mule 4.9 runs on Java 17, so with `minMuleVersion` 4.9.0 write `["17"]` and no older version. Mule Maven plugin 4.10.3 checks the field against `minMuleVersion`: measured with 4.9.0, the build failed with `["1.8"]` and with `["1.8", "17"]` ("does not support the Java version(s) [1.8] declared in javaSpecificationVersions") and without the field, for which the plugin assumes 8 and 11. `["17"]` with `minMuleVersion` 4.4.0 failed too. Never list a Java version below 17. From `minMuleVersion` 4.9 on, `project_check.py` warns about a missing field, a version below 17 and, for 4.9, any version other than 17 (`artifact`). With plugin 4.3.0, a wrong or missing field passed the tests. The `mule-artifact.json` reference page of the documentation shows `supportedJavaVersions`; plugin 4.10.3 does not read that name (measured: the build failed as without the field), so a project that has only that one needs `javaSpecificationVersions` too.
- `requiredProduct` names the runtime product. MUnit runs the product named in the packaged `mule-artifact.json` unless `runtimeProduct` in the `munit-maven-plugin` configuration sets one (MUnit documentation: `MULE` for the Mule Kernel, `MULE_EE` for the Enterprise Edition). Measured with mule-maven-plugin 4.10.3: without the field, the build wrote `MULE_EE` for an application with an `ee:` element such as `ee:transform`, and `MULE` for one without. With `MULE`, MUnit 3.4.0 and 3.7.5 ran the Mule Kernel (`Product: MULE_CE`), and an application with `batch:job` did not start ("Can't resolve http://www.mulesoft.org/schema/mule/batch/current/mule-batch.xsd"). With `"requiredProduct": "MULE_EE"` it ran. An application with `api-gateway:autodiscovery` and no `ee:` element failed the same way on the Kernel ("Can't resolve http://www.mulesoft.org/schema/mule/api-gateway/current/mule-api-gateway.xsd", MUnit 3.7.5 on Mule 4.9.22), and the field fixed it too. Set the field when such an error appears, or when the project needs coverage: the Kernel measures none and does not report the limits (see `coverage.md` of the `mule-munit` skill).
- `minMuleVersion` also selects the feature flags and the DataWeave language level of the application (MuleSoft documentation: feature flagging, DataWeave versioning behavior). Set it to the earliest version whose behavior the application needs, with the patch at `.0`, and expect changes when you raise it. Measured on Mule 4.9.22, `minMuleVersion` 4.4.0 against 4.9.0: `dw::Runtime::fail("boom") default "fallback"` gave the fallback with 4.4.0 and raised `MULE:EXPRESSION` with 4.9.0. A read error and a division by zero failed, and a failed coercion was caught, with both values. The flag `mule.honour.insecure.tls.configuration` (enabled from 4.5.0, MuleSoft documentation) changes a `tls:trust-store` that has both a `path` and `insecure="true"`, but only on the server side. Measured with HTTP connector 1.11.1: an HTTPS listener with such a trust store required a client certificate with 4.4.0 and did not with 4.9.0, so raising `minMuleVersion` past 4.5 turns off its client certificate check without an error. On an `http:request`, `insecure="true"` skipped the server certificate check with both values, also with a `path` (HTTP connector 1.9.3, 1.10.6 and 1.11.1). Other connectors were not measured. Do not put `path` and `insecure="true"` in one trust store.
- `secureProperties` lists property names whose values the runtime masks: see [secure-properties.md](secure-properties.md).
