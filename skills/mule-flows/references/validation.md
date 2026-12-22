# Validation: JSON Schema, XML Schema and the Validation module

## Which check to use

- **A request behind APIkit:** the router already validates the body against the API specification ([http-and-apikit.md](http-and-apikit.md)). Do not validate the same body again with a schema.
- **A whole document that APIkit does not check:** a Kafka, JMS or VM message, a file, a reply from another system, the body on a listener without APIkit. Use `json:validate-schema` or `xml-module:validate-schema` when a schema exists, for example one that the producer publishes.
- **One value or a few values,** such as an ID, a header or a number range: use the Validation module.
- **A list of the required fields that are missing, in your own words:** use the DataWeave check in [error-handling.md](error-handling.md).

Each check raises its own error types, listed below. The error handler that APIkit generates catches only `APIKIT:*` types. Map the schema and validation errors to the status the specification asks for, such as 400, in your own handler, and test the answer.

The measurements below ran on Mule 4.9.22 with JSON module 2.5.11, XML module 1.4.10 and Validation module 2.0.14, with every flow initialised. The probes `json-schema`, `xml-schema`, `validation-module` and `json-module-java17` repeat them. Results for JSON module 2.1.5 and 2.5.4 come from one run outside the probes.

The attribute that names the input differs: `json:validate-schema` takes `schema` (one file), `xml-module:validate-schema` takes `schemas` (a comma-separated list), `validation:is-true` takes `expression`, `validation:is-not-empty-collection` takes `values`, and the other operations below take `value` (`validation:is-email` takes `email`).

## JSON Schema: json:validate-schema

**Module version.** JSON module 2.1.5 and 2.4.2 do not support Java 17, the Java of Mule 4.9. Measured: the build stopped with `Extension 'JSON' does not support Java 17. Supported versions are: [1.8, 11]`. Versions 2.5.4 and 2.5.11 built. `mule_validate.py` names the module and points to `pom.xml`.

**Set `$schema` in every schema.** The module picks the validator from it:

- With `$schema` for draft-07, 2019-09 or 2020-12, every keyword that was tried is checked: `required`, `minimum`, `const`, `contains` and `format: date-time`. Draft-06 goes to the same validator (read from the module classes, not measured).
- Without `$schema`, or with draft-04, the schema is read as draft-04. `const` and `contains` are then ignored without an error. Measured: a document that broke only `const` and `contains` passed. They show up only as warnings inside the error report when another rule fails. `format: date-time` was still checked.

**Error types:**

| Type | When |
|---|---|
| `JSON:SCHEMA_NOT_HONOURED` | The document is JSON but breaks the schema. |
| `JSON:INVALID_INPUT_JSON` | The payload is not JSON, or it has a duplicate key while `allowDuplicateKeys="false"`. A Java value counts too: measured, `{id: '1'}` written with `output application/java` failed even when it matched the schema. Validate JSON text, for example from `output application/json`. Text after a complete document is not checked: measured on Mule 4.9.22 with JSON module 2.5.11, `{"a": 1} oops` and `{"a": 1}{"b": 2}` passed. |
| `JSON:SCHEMA_NOT_FOUND` | The schema file cannot be found (see "The schema path" below). |

**What the handler can read.** Use `error.description`. With draft-07 or later it lists every problem. Measured on 2.5.11: `[$.id: is missing but it is required, $.amount: must have a minimum value of 0]`. On 2.5.4 the same problem read `[$: required property 'id' not found, ...]`, so do not parse the text: it changes between module versions.

- **Do not read `error.errorMessage.payload` with draft-07 or later.** It holds the same text, but it is marked `application/json` and is not JSON. Measured: reading it in a handler failed with `MULE:EXPRESSION`.
- **With draft-04 the payload is JSON.** It holds a report with one entry per problem (`level`, `keyword`, `message`). Each entry also has `schema.loadingURI`, the file path of the schema on the server. On 2.5.11 `error.description` is only `Json content is not compliant with schema.`; on 2.5.4 it is the whole report.
- **Write your own message for the client.** Do not return the description or the payload as they are: they can name server paths, and their wording changes.

**Duplicate keys.** By default the last value wins. Measured: `{"id":"1","id":2}` failed `"type": "string"` for `id`, and `{"id":2,"id":"1"}` passed. Set `allowDuplicateKeys="false"` to reject such a document with `JSON:INVALID_INPUT_JSON`.

**The schema path.** Write the path relative to `src/main/resources`, such as `schemas/order.json`.

- A leading slash and a `${property}` that gives the path also worked. A `$ref` to a file next to the schema (`"$ref": "item.json"`) was resolved.
- A `classpath://` prefix failed with `JSON:SCHEMA_NOT_FOUND` ("unknown protocol: classpath").
- A file that does not exist does not stop the start, also with every flow initialised. The operation fails with `JSON:SCHEMA_NOT_FOUND` only when it runs.
- `mule_lint.py` reports both cases (`schema-file`). `mule_validate.py` passes on a warning from the Mule Maven plugin, "Invalid configuration found for parameter 'schema'". The plugin gives that warning for a literal path that does not exist, and also for every `${...}` value, even one whose file exists. For a property, trust `schema-file`.

Defaults, read from the module classes of 2.5.11: `dereferencing="CANONICAL"`, `allowDuplicateKeys="true"`, `allowArbitraryPrecision="false"`.

## XML Schema: xml-module:validate-schema

**Error types:**

| Type | When |
|---|---|
| `XML-MODULE:SCHEMA_NOT_HONOURED` | The document breaks the schema. |
| `XML-MODULE:INVALID_INPUT_XML` | The payload is not well-formed XML, or it has a DOCTYPE that the `expandEntities` setting refuses. |
| `XML-MODULE:INVALID_SCHEMA` | The schema cannot be loaded. Measured for a missing file and for a `classpath://` prefix, at run time only, as with JSON. |

**What the handler can read.**

- `error.description` is a fixed sentence: "Input XML was not compliant with the schema. Check this error's Mule message for the list of problems".
- The problems are in `error.errorMessage.payload`: a list of objects with `description`, `lineNumber` and `columnNumber`. Read them with `error.errorMessage.payload map $.description`.
- One fault can give more than one entry. Measured: a value below `minInclusive` and an element the schema does not declare gave 3 entries.

**Namespaces.** A document whose root element has no namespace fails against a schema with a `targetNamespace`: `cvc-elt.1.a: Cannot find the declaration of element 'order'`. When a DataWeave script writes the document, declare the namespace in the script (`ns`) and put it on the elements. An `xs:include` with a path relative to the schema worked.

**DTD entities.** `expandEntities` decides what happens to a document with a DOCTYPE. It is set on the operation or on `xml-module:config`.

- `NEVER`, the default, refuses every DOCTYPE with `XML-MODULE:INVALID_INPUT_XML` ("DOCTYPE is disallowed").
- `INTERNAL` expands entities defined in the document and leaves external entities empty.
- `ALL` also reads the file that an external entity names. Measured: `<!ENTITY n SYSTEM "file://...">` read a local file, and its content appeared in the problem text. This is the XML external entity (XXE) attack: never use `ALL` on input from outside the application.
- Even when the operation allows an entity, DataWeave does not expand it. Measured: reading the same document in a script failed with `MULE:EXPRESSION` ("Undeclared general entity"). So `INTERNAL` helps only when no DataWeave script reads the document as XML with the default reader settings, which is what was measured.

## Validation module

The operations ran without a `validation:config`.

**Error types name what was found, not what was expected:**

| Operation | Fails for | Error type |
|---|---|---|
| `validation:is-null` | any value, also `""` and `[]` | `VALIDATION:NOT_NULL` |
| `validation:is-not-null` | `null` only; `""` passes | `VALIDATION:NULL` |
| `validation:is-not-blank-string` | blank text and `null` | `VALIDATION:BLANK_STRING` |
| `validation:is-not-empty-collection` | `[]` and `null` | `VALIDATION:EMPTY_COLLECTION` |
| `validation:is-true` | `false` | `VALIDATION:INVALID_BOOLEAN` |
| `validation:is-number` | text that is not a number of `numberType`, or out of `minValue` and `maxValue` | `VALIDATION:INVALID_NUMBER` |

So to require a value, use `is-not-blank-string` for text and `is-not-empty-collection` for a list. `is-not-null` lets an empty string through.

**Some failures are not `VALIDATION` errors,** so a handler for `VALIDATION` types misses them:

- `is-true` with text that is not a Boolean, such as `'yes'`, raised `MULE:EXPRESSION`. The text `'true'` passed: the value is converted to a Boolean first.
- `is-number` with `null` raised `MULE:INVALID_INPUT_PARAM`. Inside `validation:all` it ended the whole scope with that type. Measured: with two other checks failing too, the error had no child errors, so their messages were lost.

Check for `null` first, or give the value a default.

**Other measured behaviour:**

- `is-number` accepts a number written as text, such as `'5'`.
- With `numberType="INTEGER"`, `'5.5'` failed.
- The message for a value over `maxValue` was `11 is greater that 10` (sic).

**`validation:all`** runs every check inside it. It raises `VALIDATION:MULTIPLE`, even when only one check fails.

- `error.description` joins the messages of the failed checks with line breaks.
- `error.childErrors` lists one error per failed check, such as `VALIDATION:NULL` and `VALIDATION:BLANK_STRING`.
- Give each check a `message` that the client can read, and build the response from those messages.
