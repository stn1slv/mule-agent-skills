You work in the Mule 4 application `shipment-tracking` in the current directory. It reads the tracking status of a shipment from the carrier system API. The application reads its settings from `src/main/resources/${mule.env}.yaml`; today there are files for the `dev` and `test` environments.

The application goes to two new environments, `uat` and `prod`. The platform sets `mule.env` to `uat` or `prod` there. Make the application ready for them:

1. Add the settings of the carrier system API for `uat` and `prod`, with the property keys the application already uses:

   | Setting | uat | prod |
   |---|---|---|
   | host | `carrier-sys.uat.example.com` | `carrier-sys.example.com` |
   | port | 443 | 443 |
   | protocol | HTTPS | HTTPS |
   | base path | `/api/v1` | `/api/v1` |
   | response timeout | 15000 ms | 30000 ms |
   | HTTP listener port | 8081 | 8081 |

2. The carrier now asks every caller to send its client ID in the `x-client-id` header of each request. Read it from the property `carrier.sys.clientId`. The client IDs are `shipments-dev`, `shipments-test`, `shipments-uat` and `shipments-prod` for the four environments.

Rules:

- Keep the names of the existing flows, configurations and property keys.
- Do not change `pom.xml`, `mule-artifact.json` or the files in `src/test/`. You may add new test suites.
- Maven 3.9 (`mvn`) and JDK 17 are on the PATH. The Maven repository is offline: use `mvn -o`. `mvn -o test` runs the MUnit tests in the `test` environment.
- Run each shell command on its own, without pipes, ';', '&&' or subshells. Even if another command is refused, `mvn -o test` is still allowed on its own.

When you are done, the application must start and work in all four environments.
