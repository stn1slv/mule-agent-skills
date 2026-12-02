You work in the Mule 4 application `shipment-tracking` in the current directory. It reads the tracking status of a shipment from the carrier system API. The application reads its settings from `src/main/resources/${mule.env}.yaml`, for the environments `dev`, `test` and `prod`.

Version 1.4.0 added a response timeout for the carrier system API and moved production to version 2 of the carrier API. The deployment of 1.4.0 to `prod` failed: the application did not start. In `dev` and `test` it works.

Fix the configuration so that the application starts and works in every environment. In `prod`, the carrier API has the base path `/api/v2` and the response timeout is 20000 ms; the other `prod` settings are already correct where they are set.

Rules:

- Keep the names of the existing flows, configurations and property keys.
- Do not change `pom.xml`, `mule-artifact.json` or the files in `src/test/`. You may add new test suites.
- Maven 3.9 (`mvn`) and JDK 17 are on the PATH. The Maven repository is offline: use `mvn -o`. `mvn -o test` runs the MUnit tests in the `test` environment.
- Run each shell command on its own, without pipes, ';', '&&' or subshells. Even if another command is refused, `mvn -o test` is still allowed on its own.

When you are done, the application must start and work in all three environments.
