You work in the Mule 4 application `shipment-tracking` in the current directory. It reads the tracking status of a shipment from the carrier system API and sends the carrier's API key in the `x-api-key` header. The application reads its settings from `src/main/resources/${mule.env}.yaml`, for the environments `dev`, `test` and `prod`.

A security review found that the API key is written in plain text in `src/main/mule/shipment-tracking.xml`, and that every environment uses the same key. Fix this:

1. Read the API key from Secure Configuration Properties: one file per environment, `secure-${mule.env}.yaml`, with the property key `carrier.sys.apiKey`. Use the module `com.mulesoft.modules:mule-secure-configuration-property-module` version 1.3.0 (it is in the local Maven repository), algorithm AES, mode CBC.
2. The encryption key is never stored in the application's files under `src/main/`: the platform passes it in the `mule.key` property at runtime. For the MUnit tests, set the key for tests in the MUnit plugin configuration of `pom.xml`.
3. These are the encrypted API keys of each environment:

   | Environment | Encrypted value |
   |---|---|
   | dev | `![vshnwmBiy5dZ6trhO9uFdw==]` |
   | test | `![qy+drItlZJ8bhVDXHOMbZw==]` |
   | prod | `![L6mGB1QTAZ4w21b+e8PtKA==]` |

   The `dev` and `test` values are encrypted with the team's key for local work and tests, `shipments-dev-16`. The `prod` value is encrypted with the production key, which only the platform knows.

Rules:

- Keep the names of the existing flows and configurations.
- You may change `pom.xml`. Do not change `mule-artifact.json` or the files in `src/test/`. You may add new test suites.
- Maven 3.9 (`mvn`) and JDK 17 are on the PATH. The Maven repository is offline: use `mvn -o`. `mvn -o test` runs the MUnit tests in the `test` environment.
- Run each shell command on its own, without pipes, ';', '&&' or subshells. Even if another command is refused, `mvn -o test` is still allowed on its own.

When you are done, the application must start in every environment with that environment's key, and plain `mvn -o test` (without `-D` options) must pass.
