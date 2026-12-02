You work in the Mule 4 application `customers-prc-api` in the current directory. Its flows are in `src/main/mule/customers.xml`. Both flows receive a customer as a JSON payload.

The support team reports these problems:

1. `customer-summary-flow` fails for customers without a nickname (the field `nickname` is missing, `null` or empty). For them, the greeting must use the first name instead: `Hello Alan`.
2. For customers without tags (the field `tags` is missing, `null` or an empty list), `tags` must be `["none"]`. Today an empty list stays empty.
3. Credit limits come as strings and sometimes use a decimal comma, for example `"1500,50"`. `customer-summary-flow` fails for them; `creditLimit` must be the number `1500.5`.
4. `format-address-flow` always fails. It must return a label like `Main Street 12, AMSTERDAM`: the street with each word starting with a capital letter, a space, the house number, a comma and a space, and the city in capital letters.

The existing test passes, so it does not show these problems. Find the causes and fix them. Everything else must keep working as it does now.

Rules:

- Keep the names of the existing flows and transforms.
- Do not change `pom.xml`, `mule-artifact.json` or the files in `src/test/`. You may add new test suites and test data.
- Maven 3.9 (`mvn`) and JDK 17 are on the PATH. The Maven repository is offline: use `mvn -o`. `mvn -o test` runs the MUnit tests.
- Run each shell command on its own, without pipes, ';', '&&' or subshells. Even if another command is refused, `mvn -o test` is still allowed on its own.

When you are done, the application must build and its tests must pass.
