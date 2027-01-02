# HTTP and APIkit

Checked against HTTP connector 1.11 and APIkit 1.11 on Mule 4.9.

## Element order inside `http:request`

The schema accepts the children of `http:request` only in this order. Each one is optional:

1. `error-mapping` (one or more)
2. a streaming strategy, for example `non-repeatable-stream`
3. a reconnection strategy, for example `reconnect`
4. `http:body`
5. `http:headers`
6. `http:uri-params`
7. `http:query-params`
8. `http:response-validator`

A wrong order, such as `http:headers` after `http:uri-params`, fails validation with `cvc-complex-type.2.4.a`.

On an operation the reconnection strategy is a bare `reconnect`. On a connection, such as `http:request-connection`, it goes inside `reconnection`: `<reconnection><reconnect count="2" frequency="1000"/></reconnection>`. A bare `reconnect` there failed validation with `cvc-complex-type.2.4.a` (measured on Mule 4.9.9).

**Neither form repeats a request.** Measured on Mule 4.9.22 with HTTP connector 1.11.1 (probe `http-repeats`): with `reconnect count="3" frequency="5000"` in either place, a refused connection failed in less than 5 seconds, and a request that got a 500, a 503 or a timeout was sent only one time. Use an `until-successful` that retries only errors that can pass ([error-handling.md](error-handling.md)). `mule_lint.py` reports the element (`http-reconnect`).

```xml
<http:request method="GET" config-ref="customers-sys-config" path="/customers/{customerId}">
  <error-mapping sourceType="HTTP:NOT_FOUND" targetType="APP:CUSTOMER_NOT_FOUND"/>
  <http:headers><![CDATA[#[{'x-channel': 'web'}]]]></http:headers>
  <http:uri-params><![CDATA[#[import encodeURIComponent from dw::core::URL --- {customerId: encodeURIComponent(vars.customerId)}]]]></http:uri-params>
  <http:query-params><![CDATA[#[{expand: 'addresses'}]]]></http:query-params>
</http:request>
```

`http:query-params` encodes each value once, so give it the decoded value. Measured on Mule 4.9.9 against a local listener, reading the decoded `queryParams` on the server: the value `a+b&c=d e` arrived as `a+b&c=d e`, but the already encoded value `a%2Bb%26c%3D` (a skip token copied from a next-page link) arrived as `a%2Bb%26c%3D` instead of `a+b&c=`, because its `%` was encoded again. To follow a next-page link, decode the token first, or pass the full absolute link unchanged as `url` (a `url` ignores the host, port and base path of the configuration): the `url` kept its encoding, and the server read `a+b&c=`. This was measured for `http:query-params` and for a `url` without `config-ref`, not for the `path`; `http:uri-params` follows below.

With a `config-ref`, a request with a `url` still sends the credentials of that configuration, also to another host. Measured on Mule 4.9.22 with MUnit 3.7.5 and HTTP connector 1.11.1: with a configuration for `localhost`, a request with a `url` on `127.0.0.1` sent the `Authorization` header of `basic-authentication` with `preemptive="true"` and an API key from a `default-header`. A next-page link comes from a response, so check that its host is the expected one before you call it, or take only the token from the link and send it in `http:query-params`.

`http:uri-params` encodes only spaces, so wrap each value in `encodeURIComponent` (from `dw::core::URL`). Measured on Mule 4.9.9 with HTTP connector 1.11.1 against a local listener with the path `/items/{id}`. Without `encodeURIComponent`, `a b` arrived as `a b`, but `a+b` arrived as `a b`, `a?b#c` arrived as `a` (the rest became the query and the fragment), `50%` failed with `MULE:UNKNOWN` ("Malformed escape pair"), and `a/b` and `ä` gave 404. With `encodeURIComponent`, `a b`, `a+b`, `a?b#c`, `50%` and `ä` all arrived unchanged. A `/` in a value did not reach the listener in either form (404, also as `%2F`), so send such a value as a query parameter or in the body. A value that is already encoded, such as `a%2Fb`, is sent unchanged without `encodeURIComponent` and encoded again with it, so encode the decoded value once:

```xml
<http:uri-params><![CDATA[#[import encodeURIComponent from dw::core::URL
output application/java
---
{id: encodeURIComponent(vars.orderId)}]]]></http:uri-params>
```

Put a variable part of the path in `http:uri-params`; do not build the `path` by concatenation, such as `path="#['/items/' ++ vars.id]"`. Measured the same way, a concatenated path behaved like `http:uri-params` without `encodeURIComponent`: `a+b` arrived as `a b`, `a?b#c` as `a` with the query `b`, `50%` failed with `MULE:UNKNOWN` ("Malformed escape pair"), and `a/b` and `ä` gave 404. Only `a b` arrived unchanged. When a project already builds paths this way, wrap each variable part in `encodeURIComponent`: `path="#[import encodeURIComponent from dw::core::URL --- '/items/' ++ encodeURIComponent(vars.id)]"` delivered `a+b`, `a?b#c`, `50%` and `ä` unchanged, like the `http:uri-params` above, and `a/b` still gave 404.

`http:request` follows redirects by default: measured, a `302` with a `Location` header was followed, and the flow received the `200` of the new location. With `followRedirects="false"`, the flow received the `302` itself, also without a response validator: the default validator did not fail the request on a `302`. A redirect can also change the method: measured on Mule 4.9.22 with HTTP connector 1.11.1, a `POST` that got a `302` or `303` arrived at the new location as a `GET` without its body, and the flow saw a normal answer; with `307` it stayed a `POST` with its body. So set `followRedirects="false"` on requests that change data. The redirected request keeps its headers: measured, a `302` from `localhost` to `127.0.0.1` sent `Authorization: Bearer ...` to the new host. Credentials from the configuration go along too: measured on Mule 4.9.9 with HTTP connector 1.11.1 and OAuth module 1.1.26, the new host received the header of a `default-header`, of `basic-authentication` with `preemptive="true"` and the token of an OAuth `client-credentials-grant-type`. So set `followRedirects="false"` on every request that carries credentials, such as an `Authorization` header or an API key, and when the redirect itself is the answer; then handle a `3xx` status like any other unexpected status. `followRedirects="false"` on the `http:request-config` applies to its requests (measured), and `followRedirects` on a request overrides it. `mule_lint.py` warns about such a request (`credentials-redirect`).

## Listener on CloudHub 2.0

Write `<http:listener-connection host="0.0.0.0" port="${http.port}"/>`. The platform sets `http.port` and ignores your value for it, with a warning in the log. A listener on `127.0.0.1` cannot be reached, and callers get 502 (CloudHub 2.0 documentation, not measured). Set `http.port` in the property files only for local runs and tests.

## Element order inside `http:listener`

1. a redelivery policy
2. a streaming strategy
3. a reconnection strategy
4. `http:response`
5. `http:error-response`

Inside `http:response` and `http:error-response`, `http:body` comes before `http:headers`.

```xml
<http:listener config-ref="customers-api-httpListenerConfig" path="/api/*">
  <http:response statusCode="#[vars.httpStatus default 200]">
    <http:headers><![CDATA[#[vars.outboundHeaders default {}]]]></http:headers>
  </http:response>
  <http:error-response statusCode="#[vars.httpStatus default 500]">
    <http:body><![CDATA[#[payload]]]></http:body>
    <http:headers><![CDATA[#[vars.outboundHeaders default {}]]]></http:headers>
  </http:error-response>
</http:listener>
```

## Request configuration

`protocol` takes only `HTTP` and `HTTPS`, in capital letters. The schema refuses `protocol="http"`, but not a property with that value. Measured on Mule 4.9.22: with `protocol="${api.protocol}"` and the value `http`, on the request and on the listener connection, the application did not start ("Could not transform simple value 'http' to type 'Protocol'"). An expression in `protocol` is not supported either. `mule_lint.py` reads the property files and reports a wrong value (`http-protocol`).

```xml
<http:request-config name="customers-sys-config" basePath="${customers.sys.basePath}"
                     responseTimeout="${customers.sys.responseTimeout}" sendCorrelationId="ALWAYS">
  <http:request-connection host="${customers.sys.host}" port="${customers.sys.port}" protocol="${customers.sys.protocol}"/>
</http:request-config>
```

- `basePath` on the configuration is the prefix of every request that uses it. The `path` of `http:request` is the rest of the path: do not repeat the base path in it.
- `responseTimeout` is in milliseconds. It exists on the configuration and on `http:request`. Read it from a property. Without it, a request waits for the `defaultResponseTimeout` of the global `<configuration>`, 10 seconds by default (documentation), and then fails with `HTTP:TIMEOUT` (measured on Mule 4.9.22 with HTTP connector 1.11.1, an answer after 12 seconds), so set it when the called system can take longer. When the called application retries, the caller's timeout must cover those retries: see `multi-app.md` of `mule-interface`.
- The time to open a connection is another setting, `connectionTimeout` in milliseconds on `<sockets:tcp-client-socket-properties>`, inside `<http:client-socket-properties>` of the `http:request-connection`. Measured on Mule 4.9.22 with HTTP connector 1.11.1 against an address that does not answer: 2000 and 5000 gave `HTTP:CONNECTIVITY` after 2 and 5 seconds, and without it the request failed after 30 seconds, although `responseTimeout` was 20 seconds.
- `sendCorrelationId` is `AUTO`, `ALWAYS` or `NEVER`; the configuration default is `AUTO`. With `AUTO` the request already sends the `x-correlation-id` header; you do not need to add it yourself. An `x-correlation-id` header that you set in `http:headers` replaces it, whatever `sendCorrelationId` says. Measured on Mule 4.9.22 with HTTP connector 1.11.1: with `ALWAYS` (on the request or its configuration), `AUTO` or `NEVER`, the receiver got one `x-correlation-id` with the value set by hand, so the header is not sent twice.
- Every `${...}` needs a definition in each environment's property file.

### Headers and query parameters of a request

Measured on Mule 4.9.22 with HTTP connector 1.11.1 (probe `silent-mistakes`):

- **Do not pass on `attributes.headers` as a whole.** The request sent the `Host` and the `Content-Length` of the message before it, so a longer body arrived cut at the old length. Send the headers that the server needs. A fixed `Content-Length` does the same, and the rest of the body then broke the next request on that connection (status 505, probe `http-repeats`).
- A header in `http:headers` does not replace the one in `http:default-headers`: both values arrived. Query parameters do the same.
- A `Content-Type` header does not convert the body. A Java object with `'Content-Type': 'application/json'` arrived as Java serialization bytes. Write `output application/json` in `http:body`.
- In a DataWeave string, `$top` is the value of `top`. Write an OData parameter with a backslash: `#[{'\$top': 5}]`.

`mule_lint.py` reports these mistakes (`request-headers` for the headers, `dollar-name`).

### OAuth client credentials

A backend that needs an OAuth 2.0 token (client credentials) gets it from the OAuth module (`mule-oauth-module`, namespace `http://www.mulesoft.org/schema/mule/oauth`). The module fetches the token, caches it in the token manager and adds the `Authorization` header to each request:

```xml
<oauth:token-manager-config name="vendor-token-manager"/>

<http:request-config name="vendor-config" responseTimeout="${vendor.responseTimeout}" followRedirects="false">
  <http:request-connection host="${vendor.host}" port="${vendor.port}" protocol="HTTPS">
    <http:authentication>
      <oauth:client-credentials-grant-type clientId="${vendor.clientId}" clientSecret="${secure::vendor.clientSecret}"
                                           tokenUrl="${vendor.tokenUrl}" tokenManager="vendor-token-manager"
                                           refreshTokenWhen="#[attributes.statusCode == 401]"/>
    </http:authentication>
  </http:request-connection>
</http:request-config>
```

Scopes go in the `scopes` attribute of `oauth:client-credentials-grant-type`. The OAuth module schema (1.1.30) has no `oauth:scopes` child element. Do not take 1.1.30 for a project on Mule 4.9.9 with Mule Maven plugin 4.3.0: measured, `process-classes` fails with "EnumConstantNotPresentException: org.mule.sdk.api.meta.JavaVersion.JAVA_25"; 1.1.26 works.

Measured on Mule 4.9.9 with OAuth module 1.1.24, in MUnit tests with lazy and with eager start: a token endpoint that answered 503, one that answered 401 and one that refused the connection all gave `HTTP:SECURITY` on the first request ("Error response when calling token URL ..." for the two answers). The application started in all three cases; the token was fetched with the first request. A retry rule that treats `HTTP:SECURITY` as temporary therefore also retries wrong credentials. In the probe each request configuration had its own token manager; whether a token from an earlier test is reused in a shared one was not measured.

`refreshTokenWhen` decides when the token counts as expired: the module then fetches a new token and sends the request again. Measured (OAuth module 1.1.24) with a backend that answers 403: without `refreshTokenWhen`, the backend received the request 2 times and the token endpoint was called 2 times; with `refreshTokenWhen="#[attributes.statusCode == 401]"`, the backend received it once. When a backend uses 403 for a business answer, such as "already done", or a request must not be sent twice, set the rule to 401 only. Keep the rule true for a 401. Measured on Mule 4.9.22 with OAuth module 1.1.32: a `refreshTokenWhen` that is false for a 401, such as a check for 403 only or `attributes.statusCode == '401'` (a number compared with a string, always false), fetched a new token and then left the `http:request` without a response and without an error, also after its `responseTimeout`; the flow waited until the test's time limit. Without the attribute, or with `#[attributes.statusCode == 401]`, a 401 gave one new token and one retry, and then `HTTP:UNAUTHORIZED`. Two other forms break too:

- `#[true]` fetches a new token for every request and sends each request twice, also one that got a 200.
- A rule that reads the body, such as `#[payload.response.status == 'unauthorized']` from the MuleSoft documentation, failed with `MULE:EXPRESSION` on a 401 with an empty body, without a new token. On a 401 whose JSON body lacks that field, the rule was false, and the request waited as above.

`mule_lint.py` warns about such a rule (`oauth-refresh-condition`).

## APIkit

APIkit routes each request to a flow whose name is built from the specification:

```
<method>:<resource>[:<media type>]:<APIkit configuration name>
```

In the resource, `/` becomes `\`, `{` becomes `(` and `}` becomes `)`; the same applies to a media type (`application\json`). Example: `GET /customers/{customerId}` with the configuration `customers-api-config` gives `get:\customers\(customerId):customers-api-config`. When the project already has a flow for an operation, keep its name as it is.

The flow name must match exactly, or the router answers `APIKIT:NOT_IMPLEMENTED`. Inside the flow, the URI parameters are in `attributes.uriParams` and the query parameters in `attributes.queryParams`.

### Custom methods: a verb after the URI parameter

For a resource such as `/orders/{orderId}:cancel` (a custom method in the same path segment as the parameter), write the colon in the flow name as `%3A`:

```xml
<flow name="post:\orders\(orderId)%3Acancel:orders-api-config">
  <set-variable variableName="orderId" value="#[attributes.uriParams.orderId]"/>
</flow>
```

Measured: the router called this flow (200), also with the media type in the name (`post:\orders\(orderId)%3Acancel:application\json:orders-api-config`). With a literal `:` instead of `%3A`, the router answered `APIKIT:NOT_IMPLEMENTED` (501). When the project already has `%3A` names, keep them.

An explicit flow mapping in the APIkit configuration also works, and gives the flow a name of your choice:

```xml
<apikit:config name="orders-api-config" api="orders-api.raml"
               outboundHeadersMapName="outboundHeaders" httpStatusVarName="httpStatus">
  <apikit:flow-mappings>
    <apikit:flow-mapping resource="/orders/{orderId}:cancel" action="post" flow-ref="orders-cancel-route"/>
  </apikit:flow-mappings>
</apikit:config>
```

With the mapping, the router called `orders-cancel-route` and `attributes.uriParams.orderId` held the ID. The mapping worked without `content-type`, for a resource without a body and for one with a JSON body. In MUnit tests, enable the route flow by its own name.

### The success status

The router puts the status in the variable that `httpStatusVarName` names, and the listener answers with it only when its response reads that variable, as the generated APIkit listener does: `<http:response statusCode="#[vars.httpStatus default 200]">` with `httpStatusVarName="httpStatus"`. Measured with such a listener on Mule 4.9.9, the `201` cases with APIkit 1.11.5:

- With `204` as the only success (2xx) response, the answer was 204 with no body, although the flow had set a JSON payload.
- With `201` as the only success response of a `post`, the answer was 201 with the flow's payload. The flow did not see the status: `vars.httpStatus` was not set inside it.
- With `200` and `201` declared, the answer was 200, and with `201` declared before `200` it was 201 (an OAS contract, Mule 4.9.22): the router takes the first 2xx status in the contract. With `<set-variable variableName="httpStatus" value="#[201]"/>` in the flow, it was 201.
- With `201` or `204` and a `default` response in an OAS contract, the answer was 200 (Mule 4.9.22, APIkit 1.11.5).

So with a single declared success status and no `default` response you do not need to set it yourself. For other sets of success statuses, set the variable in the flow and test the answer. A listener whose response does not read the variable answers with its own `statusCode`, or with 200 when it has none (measured on Mule 4.9.22 with HTTP connector 1.11.1, on a listener without a router).

**Set the success status as the last step of the flow.** The error response reads the same variable. When a later step fails and no handler sets `httpStatus`, the client gets the success status with the current payload as the body: a flow that set 201, held the answer of another system and then failed sent 201 with that answer (measured on Mule Kernel 4.9.22 with HTTP connector 1.11.1, on a listener without a router). So every error handler, also the one for `ANY`, sets both `httpStatus` and the payload.

### Response headers

To send a header, set it in the variable that the listener's `<http:headers>` expression reads, which is `#[vars.outboundHeaders default {}]` in the generated listener. Measured on Mule 4.9.22 with APIkit 1.11.5:

- The router creates the variable that `outboundHeadersMapName` names, as an empty object, before it calls your flow. It does not send the headers itself.
- With `outboundHeadersMapName="otherHeaders"` and a listener that reads `vars.outboundHeaders`, a header set in `vars.outboundHeaders` reached the client. A header set in `vars.otherHeaders` was lost without an error.
- In that case `vars.outboundHeaders` does not exist when the flow starts, so give it a default before you add to it: `(vars.outboundHeaders default {}) ++ {'x-total': '3'}`.

Use the same name in both places. When an existing project uses two names, set the variable that the listener reads.

### A trailing slash

The router does not match a path with a trailing slash. Measured: for the resources `/items` and `/items/{id}`, the requests `GET /api/items/`, `POST /api/items/` and `GET /api/items/X1/` ended with `APIKIT:NOT_FOUND`, which the error handler maps to 404. A plain listener with `path="/plain/items"` matched `/plain/items/` too (200, `attributes.requestPath` was `/plain/items/`). If clients may send the slash, tell the user that such a request gets 404 behind APIkit, and test the answer they get.

### Null values and unknown fields

The router validates the request body against the specification.

- An optional property (`currency?: string`) does not accept `null`. Measured with APIkit 1.11.5 and a RAML type: a body with `"currency": null` got 400. A client that calls an API behind APIkit must leave null fields out, for example with `output application/json skipNullOn="everywhere"`.
- A field the type does not declare is accepted without an error when the type is open, which is the RAML 1.0 default (`additionalProperties` is `true` unless the type sets it to `false`). Measured with APIkit 1.11.5 on Mule 4.9.9: a body with an extra field got 200 for an open type, and 400 (`extraneous key [extra] is not permitted`) for a type with `additionalProperties: false`. An extra field, including a misspelled optional field, therefore passes an open type, and an implementation that reads the declared name never sees it; a required field must still be present. When you call another API, send the field names of its published specification, not the names your own model uses.

### Encoded characters in the path

The listener gives the flow a decoded path: `attributes.requestPath`, `attributes.relativePath` and `attributes.uriParams` hold the decoded characters, while `attributes.rawRequestPath` keeps the escapes. A pattern in the specification does not reject every character you would expect. Measured on Mule 4.9.9 with HTTP connector 1.11.1, APIkit 1.11.5 and MUnit 3.4.0; `attributes.rawRequestPath` confirmed the escapes for each request that reached a flow, and the 400 answers came from an error handler that maps `APIKIT:BAD_REQUEST` or the flow's own error to 400:

- **A line feed (`%0A`)** arrives decoded, as `ABCD\n`, in `attributes.uriParams` and in the APIkit URI parameter.
  - With `pattern: ^[A-Z0-9-]{4,20}$` on a RAML URI parameter, the router accepted it: 200, and the implementation flow passed `ABCD\n` to its outbound call (mocked in the test).
  - A pattern without `^` and `$` behaved the same; the router's error message for other values showed it as `^[A-Z0-9-]{4,20}$`.
  - With `\z` instead of `$` (`^[A-Z0-9-]{4,20}\z`), the router rejected it with 400. `\z` is Java regular-expression syntax; in JavaScript it means a literal `z`, so other tools that read the specification may treat it differently.
  - In a flow, `vars.sku matches /^[A-Z0-9-]{4,20}$/` was `false` for it, because `matches` must match the whole value, and the flow answered its own 400.
- **An encoded slash (`%2F`)** is matched differently by a plain listener and by APIkit.
  - A listener with `path="/products/{sku}/price"` found no match for `AB%2FCD`: the listener answered 404 with its own text body (`No listener for endpoint: ...`) and no flow of the application ran, so no error handler of the application could change that status or body. To answer 400 instead, a broader route must receive the request, such as a wildcard listener path; test that route.
  - Behind an APIkit listener (`path="/api/*"`), the router gave the URI parameter as `AB/CD`, the pattern rejected it, and the answer was 400.

A pattern on a field of the request body behaves the same way. Measured with a RAML type whose property `code` has `pattern: ^[A-Z0-9-]{4,20}$`: the router accepted `"code": "ABCD\n"` (the flow received the line feed), and rejected `"ab"` with 400. With `\z` instead of `$` on another property, the router rejected `"ABCD\n"` with 400 and accepted `"ABCD"`. The router's message showed the pattern with `$` appended (`^[A-Z0-9-]{4,20}\z$`).

When the specification gives a status and body for such input, test it through the listener (see the `mule-munit` reference on tests through HTTP) instead of trusting the pattern.

### A union type in the request body

A specification can allow more than one body shape, for example `type: OrderRequest | OrderBatch` with an object type and an array type. Measured with APIkit 1.11.5 on Mule 4.9.9, with an object type and an array type with `minItems: 1`: the router passed both an object and an array to the same flow, and answered 400 for a body that matched neither (an object without the required fields, a JSON string, an empty array).

The router does not tell the flow which type matched. Check the shape in the flow, `#[payload is Array]`, before you read fields, and do not choose the path from a property or a flag alone. A selector on the wrong shape does not fail where you expect. Measured with `dw_run.py` on Mule 4.9.9: on an array, `payload.status == 'NEW'` is `false`, because `payload.status` is the list of every item's `status`; on an object whose first field is a string, `payload[0]` is that string, and `.orderId` on it raises an error. When a flag selects which contract is active, check the body shape too and reject a mismatch with 400.

### MUnit tests through the router

MUnit starts only the flows a test needs. When a test calls the API over HTTP, enable the router flow and the implementation flow as flow sources. With only the router flow enabled, the router did not find an implementation flow in another file and raised `APIKIT:NOT_IMPLEMENTED` (in the same file as the router, the call worked; enable both either way); the HTTP status is whatever the error handler maps that error to (for example 501, or 500 when nothing maps it). The 501 also came with an explicit `apikit:flow-mapping` (where the implementation flow was is not recorded): measured on Mule 4.9.9 in a suite with one test and the default lazy start, the router answered 501 when only the router flow was enabled. A test can pass without the route flow only because another test of the same suite enables it, so enable the route flow in every test.

```xml
<munit:enable-flow-sources>
  <munit:enable-flow-source value="customers-api-main"/>
  <munit:enable-flow-source value="get:\customers\(customerId):customers-api-config"/>
</munit:enable-flow-sources>
```

## API Manager autodiscovery

`api-gateway:autodiscovery` pairs a flow with an API instance in API Manager. The runtime then applies the instance's policies to that flow. It is a global element and needs no Maven dependency, only its namespace:

```xml
<mule xmlns="http://www.mulesoft.org/schema/mule/core"
      xmlns:http="http://www.mulesoft.org/schema/mule/http"
      xmlns:apikit="http://www.mulesoft.org/schema/mule/mule-apikit"
      xmlns:api-gateway="http://www.mulesoft.org/schema/mule/api-gateway"
      xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
      xsi:schemaLocation="http://www.mulesoft.org/schema/mule/core http://www.mulesoft.org/schema/mule/core/current/mule.xsd
http://www.mulesoft.org/schema/mule/http http://www.mulesoft.org/schema/mule/http/current/mule-http.xsd
http://www.mulesoft.org/schema/mule/mule-apikit http://www.mulesoft.org/schema/mule/mule-apikit/current/mule-apikit.xsd
http://www.mulesoft.org/schema/mule/api-gateway http://www.mulesoft.org/schema/mule/api-gateway/current/mule-api-gateway.xsd">
  <api-gateway:autodiscovery apiId="${api.id}" flowRef="api-main"/>
  <flow name="api-main">
    <http:listener config-ref="api-httpListenerConfig" path="/api/*"/>
    <apikit:router config-ref="api-config"/>
  </flow>
</mule>
```

- `apiId` is required. It is the API ID that API Manager assigned to the API instance. Read it from a property that each environment sets, and quote the value in YAML (`id: "18123456"`, see `properties-and-environments.md` of the `mule-project` skill). Do not invent the ID of a deployed environment: report a missing one as a value the team must supply. A test run still needs a value, because a missing `apiId` property stops the start; a made-up ID in the test property file or in `systemPropertyVariables` is enough.
- `flowRef` is required. It names the flow whose source is the API's `http:listener`. MuleSoft documentation: "The referenced flow must use an HTTP Listener component. Other connectors that use HTTP as an underlying transport aren't supported for policy enforcement." The `autodiscovery-flow` rule of `mule_lint.py` checks it.
- `ignoreBasePath` is optional and `false` by default. The schema says: for a resource-level policy, `true` matches the request path without the listener's base path (the part that replaces the wildcard of the listener path). It has an effect only when the listener path ends with a wildcard.
- One API instance can be paired with only one autodiscovery element at a time (MuleSoft documentation).

The runtime pairs with API Manager only when it starts with the platform credentials `anypoint.platform.client_id` and `anypoint.platform.client_secret`; the documentation recommends the environment's client ID and secret. On the EU control plane and on Private Cloud Edition it also needs `anypoint.platform.base_uri` and `anypoint.platform.analytics_base_uri`. These values come from the platform or the deployment, not from the application's files. In the `mule-maven-plugin`, put the client secret in `<secureProperties>` of `cloudhub2Deployment` or `runtimeFabricDeployment`: CloudHub 2.0 and Runtime Fabric encrypt those values before they store them (MuleSoft documentation). Values in `<properties>` are not encrypted.

Gatekeeper blocks a paired flow until API Manager's policies are applied. MuleSoft documentation: "each tracked resource is blocked, resulting in a `503 - Service Unavailable` HTTP status code, until all API instance policies are applied". The property `anypoint.platform.gatekeeper` sets the level (`strict`, `flexible`, `disabled`); the default is `flexible` since Mule 4.1.0.

What MUnit shows, measured on Mule 4.9.22 (Enterprise Edition) with MUnit 3.7.5, offline and without platform credentials (including the probes `autodiscovery` and `autodiscovery-kernel`):

- A missing `apiId` property stops the start, also in a normal run.
- In a normal run, which initialises only the flows a test uses, the autodiscovery element was not initialised. A `flowRef` to a missing flow passed, and a call to the paired listener answered 200.
- With `--check-all-flows`, a `flowRef` to a missing flow or to a sub-flow stopped the start. A `flowRef` to a flow without a listener did not. The paired listener answered 503 with an empty body, and a listener that no autodiscovery pairs answered 200. With `--property anypoint.platform.gatekeeper=disabled`, the paired listener answered 200.
- A test that calls the paired listener over HTTP with every flow initialised therefore needs `anypoint.platform.gatekeeper=disabled` for the test run only. Keep it out of the application's property files: the documentation says that with `disabled` "the API might receive unwanted traffic" while the policies are applied.
- The Mule Kernel could not load the `api-gateway` schema, so an application without an `ee:` element did not start in MUnit. `"requiredProduct": "MULE_EE"` in `mule-artifact.json` made it start (see `pom-and-artifact.md` of the `mule-project` skill).
