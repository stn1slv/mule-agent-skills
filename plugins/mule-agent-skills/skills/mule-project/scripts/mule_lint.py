"""Check a Mule 4 application without Maven and print the findings as JSON.

Usage:
    python3 mule_lint.py [--project DIR]

Fast checks on the files of the project, for problems that are easy to make and
cheap to find before Maven runs:

- ``xml``: a configuration file in src/main/mule is not well-formed XML or uses
  an undeclared namespace prefix. Error: Mule cannot load such a file.
  A test suite in src/test/munit is read too, only for this rule, ``schema``,
  ``event-before-spy`` and ``mock-target``: a suite that cannot be read does
  not change "complete".
- ``schema``: an attribute, an element name or an order of elements that the
  schema of Mule, of a connector or of MUnit does not allow, from a table of
  common mistakes: ``responseTimeoutUnit`` on an ``http:request``,
  ``mediaType`` on ``set-payload``, ``kafka:consumer-connection``,
  ``http:headers`` before ``http:body``, an ``error-handler`` that is not the
  last element or stands in a ``sub-flow``, ``typeId`` together with
  ``cause`` on ``munit-tools:error``, and others. Error: the build or
  the test run stops (each one measured on Mule 4.9.22 with HTTP connector
  1.11.1, Kafka connector 4.12.2 and MUnit 3.7.5). It is not a check against
  the whole schema: mule_validate.py does that for the application, and
  munit_run.py for the suites.
- ``config-ref``: a literal config-ref names no global element in the project's
  configuration files, including the files they import from the project or
  from a dependency jar in the local Maven repository (files from a jar only
  supply names; they are not checked themselves). Warning: the target can come
  from an imported file that this check cannot read; when there is such a file,
  one warning lists every missing name instead of one per reference.
  mule_validate.py checks the same thing with certainty after a clean Maven
  build.
  An expression, ``config-ref="#[...]"``, is an error: Mule takes it as a name
  and does not start (measured on Mule 4.9.22).
- ``flow-ref``: a literal name in a ``flow-ref`` of the application names no
  flow or sub-flow in the project's configuration files or the files they
  import. Error: the build stops, also for a name in another case, with a space
  around it or with text before an expression (measured with mule-maven-plugin
  4.10.3). The build accepts another global element, such as an
  ``error-handler``, but then the application does not start or the call fails
  (measured on Mule Kernel 4.9.22). A placeholder or an expression is not
  judged, and nothing is reported when an imported file cannot be read. One
  warning for all names, when a plugin of the POM or of a parent writes files
  into ``src/main/mule``, or a parent is missing from the local repository: the
  flows can come from there when the build runs.
- ``property``: a ``${key}`` placeholder in a configuration file, or a fixed key
  in ``p('key')`` that has no ``default`` and no comparison with null, is not defined
  in any property file that the configuration loads, in a global-property or
  as a built-in property. Every file that matches a file name with a
  placeholder counts (``${mule.env}.yaml`` matches every .yaml, .yml or
  .properties file in that place).
  Property files and global-property elements from imported files of
  dependency jars, and property files that a jar holds, count too.
  Warning: deployment properties can supply a key. One warning per key; when
  an imported file cannot be read, one warning lists every missing key. Keys
  that a deployment section of pom.xml sets (the properties or
  secureProperties of runtimeFabricDeployment, cloudhub2Deployment and the
  like) are one warning that names them: a test or local run needs a value
  from another source.
  A property file that matches nothing is a warning and stops the key check:
  unless the runtime supplies it, the application does not start (measured
  on Mule 4.9.22). The message names a parent POM missing from the local
  repository, whose dependencies were then not read.
  Also a warning: a global-property that one file sets to two values; the last
  one wins (measured on Mule 4.9.22).
- ``autodiscovery-flow``: the ``flowRef`` of an ``api-gateway:autodiscovery``
  names no flow, a sub-flow, or a flow without an ``http:listener`` source.
  Error: API Manager enforces policies only on a flow with an HTTP Listener
  (MuleSoft documentation). A flow without a listener starts without an error,
  and a missing flow or a sub-flow stops the start only when every flow is
  initialised (measured on Mule 4.9.22), so MUnit does not show either by
  default. A
  placeholder or an expression is not judged, nor a missing flow when an
  imported file cannot be read.
- ``dw-module``: a DataWeave script imports a module that is neither in the
  DataWeave 2.9 standard library (or ``Mule``, the runtime's short name for
  ``dw::Mule``) nor a .dwl file in src/main/resources, nor
  in the jar of a dependency (also one from a parent POM) in the local Maven
  repository. Warning: a dependency that is not there can supply the module. One warning per module, at its
  first use, an import or a full path such as
  ``dw::core::Strings::capitalize(...)``; when a parent POM is missing from the local repository, one
  warning lists the modules and names that parent. An imported module name with a hyphen is an error: DataWeave
  cannot parse it. Inline DataWeave is the text of
  the ee: elements, ``#[...]`` expressions, and the attributes that Mule reads
  as an expression without ``#[ ]``: ``when expression``, ``foreach
  collection`` and ``parallel-foreach collection``. The other rules for
  DataWeave read the same texts. The module list is the one of
  DataWeave 2.9, the version in Mule 4.9: on an older Mule 4 runtime a module
  added after its DataWeave version is not reported.

- ``unreachable-handler``: an on-error-propagate or on-error-continue that can
  never run, because an earlier handler of the same error-handler has no
  ``when`` condition and takes every error (``type="ANY"`` or no type) or every
  type of this one. Error: the handler is dead code, and the error goes to the
  earlier handler instead. A type without a namespace is a ``MULE:`` type, and
  the measured parents count: ``HTTP:UNAUTHORIZED`` and ``HTTP:FORBIDDEN`` are
  under ``HTTP:CLIENT_SECURITY``, ``MULE:CLIENT_SECURITY`` and
  ``MULE:SECURITY``; ``HTTP:CONNECTIVITY`` is under ``MULE:CONNECTIVITY``
  (Mule 4.9.9, HTTP connector 1.11.1); ``MULE:RETRY_EXHAUSTED`` is under
  ``MULE:CONNECTIVITY``, ``MULE:COMPOSITE_ROUTING`` under ``MULE:ROUTING`` and
  ``MULE:DUPLICATE_MESSAGE`` under ``MULE:VALIDATION`` (Mule 4.9.22). Other
  parents, a type with ``*`` or a property placeholder, and an ``on-error
  ref`` are not judged.

- ``concat-default``: ``a ++ b default c`` without parentheses, where ``b``
  is not a literal. Warning: ``++`` and ``default`` group from left to right,
  so ``default`` replaces the whole concatenation and the text before ``++``
  is lost when ``b`` is null (measured on Mule 4.9.22: ``"a" ++ null default
  "d"`` is ``"d"``). A ``++`` inside parentheses, a call argument or another
  operand is not judged.

- ``status-code-text``: ``attributes.statusCode`` (also through ``message.``
  or ``error.errorMessage.``, or as ``attributes['statusCode']``) compared with ``==`` or ``!=`` to a string, such
  as ``attributes.statusCode == '401'``, or searched in a list of only strings
  (``['401', '403'] contains attributes.statusCode``). Error: the status code is a Number,
  and a Number never equals a string (measured on Mule 4.9.9), so the
  condition is always false (``!=``: always true). ``~=``, ``as String`` and
  other paths, such as ``payload.statusCode``, are not reported.

- ``infix-precedence``: ``contains``, ``startsWith``, ``endsWith``,
  ``matches`` or ``mod`` written between two operands, with an ``and``, ``or``
  or ``not`` beside it that is not inside parentheses, such as
  ``payload.tags contains "a" and vars.ok``, ``payload.tags contains("a") and
  vars.ok`` or ``vars.ok and vars.t matches /a/``; for ``mod`` also a comparison or a calculation, such as ``vars.n mod
  2 == 0``. Error: the call takes all of it as its operand, so the expression
  fails or gives a wrong value (measured on Mule 4.9.9 and 4.9.22).
  Also ``not`` before an ``and`` or ``or`` at the same level: ``not a and b``
  is ``not (a and b)``, while ``!a and b`` negates only ``a`` (4.9.22).
  Also a comparison after ``contains``, ``startsWith``, ``endsWith``,
  ``matches``, ``joinBy``, ``splitBy``, ``find``, ``scan`` or ``replace ...
  with`` between two operands, such as ``vars.l joinBy "," == "a,b"``.
  Also ``default`` with a literal and an operator after it: ``vars.n default
  0 > 1`` is ``vars.n default (0 > 1)``. A fallback that is a calculation of
  its own, such as ``default 60 * 1000``, and one that is no literal, such as
  ``default vars.a == 1``, are not reported.

- ``error-mapping-any``: an ``error-mapping`` without ``sourceType`` (or with
  an empty one). Warning: the mapping then takes every error of the operation
  (the schema default is ``ANY``), so connectivity and timeout errors also
  become the target type (measured on Mule 4.9.9). Mapping every error can be
  intended: ``sourceType="ANY"`` says so and is not reported. A mapping on a
  ``validation:`` operation is not reported: it makes no connection.

- ``error-mapping-lost``: an ``http:request`` with several ``error-mapping``
  elements, the last one with ``sourceType="ANY"`` or without ``sourceType``.
  Error: the last mapping then takes every real error, also those mapped
  before it, while an error that MUnit mocks gets the specific type (measured
  on Mule 4.9.22 with HTTP connectors 1.11.1 and 1.12.4). The same
  mappings on a database, file, Object Store or Web Service Consumer operation
  worked, and are not reported.

- ``error-type-case``: an error identifier with lower-case letters. Mule
  keeps error types in upper case: it changes a namespace and an
  ``error-mapping`` target to upper case, but not the identifier of a
  ``raise-error``. Error for a ``raise-error``: ``type="APP:lower_id"`` stops
  the start with "Could not find error". Warning for an on-error-propagate or
  on-error-continue type: a handler for ``APP:upper`` started but never took
  ``APP:UPPER`` (measured on Mule 4.9.22).

- ``error-namespace``: a ``raise-error`` type or an ``error-mapping`` target
  in a namespace that ``errors.custom-namespace`` of the team's
  mule-conventions.yaml does not name (one namespace or a list, in any case).
  Warning, and only when the team file sets the key: the default ``APP`` names
  the namespace for new types, and applications often use several namespaces
  on purpose. ``MULE:`` types are not reported.

- ``credentials-redirect``: an ``http:request`` that carries credentials and
  follows redirects. Credentials are a header in its ``http:headers`` whose
  name or value names them (Authorization, an API key, a client secret, a
  Bearer value), or an ``http:authentication`` or such a default-header in its
  ``http:request-config``. Warning: a redirect to another host receives the
  same credentials (measured on Mule 4.9.9). ``followRedirects="false"`` on the
  request, or on its configuration when the request does not set it, is not
  reported; neither is a value with a placeholder or an expression. Headers
  taken from a variable (``#[vars.name]``) count when the project sets that
  variable, with ``set-variable`` or ``ee:set-variable``, to a map that names
  credentials; headers built in other ways are not seen. A ``config-ref`` that
  is one placeholder, such as ``${target.config}``, counts as every
  configuration that the project's property files set that key to. Requests
  that send credentials only through the same ``config-ref`` and do not set
  ``followRedirects`` themselves share one finding, at the first of them.

- ``parallel-unbounded``: a ``parallel-foreach`` without ``maxConcurrency``
  whose body calls a connector operation (an element with ``config-ref``, not
  one of the validation, Object Store or JSON logger modules) or a flow.
  Warning: it starts every item at once (measured on Mule 4.9.9), so a large
  collection opens as many calls at the same time.

- ``retry-unfiltered``: an ``until-successful`` that holds an
  ``http:request`` and no ``try`` with an ``on-error-continue`` or a shared
  handler. Warning: it retries every error, also a 4xx
  that a retry cannot fix, and ends with ``MULE:RETRY_EXHAUSTED`` (measured on
  Mule 4.9.9). A request with its own ``http:response-validator`` is not
  judged. The message adds the duplicate risk of a POST or PATCH.

- ``variable-name-space``: a ``set-variable`` or ``ee:set-variable`` whose
  ``variableName`` has a space inside, such as ``"Set flag"``. Warning: only
  ``vars."Set flag"`` reads it, and ``vars.flag`` stays null (measured on Mule
  4.9.22). Spaces at the start and the end are removed, so they are not
  reported.

- ``retry-catch-all``: an ``on-error-continue`` without ``when`` (or with
  ``#[true]``) whose type is missing or ``ANY``, in a ``try`` inside an
  ``until-successful``, also in a shared ``error-handler``, that does not raise
  an error again. Warning: the ``try`` then ends without an
  error, so the scope never retries (measured on Mule 4.9.22: the body ran
  once).

- ``expression-brackets``: an attribute whose whole value looks like an
  expression, such as ``correlationId="vars.trackingId"``, but has no
  ``#[ ]``. Warning: Mule takes it as plain text (measured on Mule 4.9.22).
  ``foreach collection``, ``parallel-foreach collection`` and ``when
  expression``, which Mule reads as expressions anyway, are not reported,
  nor attributes that hold names, such as ``doc:name`` or ``variableName``;
  a queue, a topic or a key only for ``vars.`` and ``attributes.``. Also
  ``payload[0].id``, ``vars['id']``, ``vars.a default 1`` and the text of an
  ``http:body`` or a similar element.
  Also an attribute, or the text of an ``http:body``, with a ``#[...]`` inside
  a longer text. The ``message`` of a logger and the ``content`` of a
  parse-template are templates and are not reported, nor MUnit elements.

- ``oauth-refresh-condition``: a ``refreshTokenWhen`` of an OAuth grant
  that is always true, reads the body (``payload``), or does not compare
  ``attributes.statusCode`` with the number 401. Warning. Measured on Mule
  4.9.22 with OAuth module 1.1.32: ``true`` sends every request twice with a
  new token; a check of the body fails with ``MULE:EXPRESSION`` on a 401 with
  an empty body; a rule that is false for a 401 leaves the request without a
  response and without an error. A property placeholder is not judged.

- ``sql-from-values``: a ``db:sql`` whose text carries values: an
  interpolation ``$(...)`` inside SQL quotes or in the place of a value (after
  a comparison, ``LIKE`` or ``BETWEEN``, or in the list of ``IN`` or
  ``VALUES``), ``++`` in the SQL expression with more than fixed texts and
  properties, a whole statement that is only
  ``#[payload]`` or a variable, or an ``#[...]`` inside plain SQL text.
  Warning: the Database Connector documentation says to pass values as input
  parameters. Another interpolation, such as the name of a table, names of
  parameters, a value ``as Number`` or a property, is not reported.

- ``cron-time-zone``: a ``cron`` ``timeZone`` (also one that a property
  file gives) that Java does not know, such as ``CEST`` or ``EDT``, an
  offset with ``UTC`` (``UTC+2``) or a region ID with a typing mistake or
  another case (``Europe/Amstredam``), or that
  Java reads in another way than many people expect: ``EST``, ``MST`` and
  ``HST`` are fixed offsets without daylight saving time, ``IST`` is India and
  ``BST`` is Bangladesh. Warning: Mule 4.9.22 passes the value to
  ``java.util.TimeZone`` and, for an unknown ID, logs a warning and runs in
  GMT (read from the runtime; the Java values measured with JDK 17).

- ``logger-secret``: a core ``logger`` whose message reads a ``secure::``
  property (``${secure::...}`` or ``p('secure::...')``). Warning: the log
  gets the value in clear text. Also a variable that the same flow set from
  such a property. A check whether the value is set, such as
  ``p('secure::key') != null``, and its length are not reported.

- ``logger-attributes``: a core ``logger`` at INFO or above (the default
  level) without a message, or whose message is only ``#[message]``,
  ``#[attributes]``, ``#[attributes.headers]`` or
  ``#[attributes.queryParams]``, or that writes the attributes, the headers or
  the query parameters as a whole inside a longer expression. Warning: measured on Mule 4.9.22, the text of
  HTTP attributes shows API key headers, cookies and query parameters, and the
  headers written as JSON show every value. DEBUG and TRACE loggers are not
  reported.

- ``schema-file``: the ``schema`` of a ``json:validate-schema`` or a file in
  the ``schemas`` of an ``xml-module:validate-schema`` (also one that a
  property file gives) that starts with ``classpath:`` or is not in
  src/main/resources or a dependency jar. Warning: the application starts,
  also with every flow initialised, and the operation raises
  ``JSON:SCHEMA_NOT_FOUND`` or ``XML-MODULE:INVALID_SCHEMA`` when it runs
  (measured on Mule 4.9.22 with JSON module 2.5.11 and XML module 1.4.10). Not
  reported (except a ``classpath:`` prefix) when the POM or a parent declares
  an API specification archive, whose files the check does not read, or a
  parent POM is not in the local repository.

- ``cache-invalidate-strategy``: an ``ee:invalidate-cache`` or
  ``ee:invalidate-key`` whose ``cachingStrategy-ref`` no ``ee:cache`` of the
  project uses. Warning: it removes nothing from the cache that the flows read
  (measured on Mule 4.9.22). Not judged when an imported file cannot be read.

- ``scheduler-overlap``: a ``scheduler`` without
  ``disallowConcurrentExecution="true"``. Warning: a new run starts while the
  previous one still runs (measured on Mule 4.9.22: runs of 600 ms every
  100 ms overlapped; with the attribute they did not). A placeholder value is
  not reported.

- ``transform-variable``: a script of an ``ee:transform`` reads a variable
  (``vars.name``, ``vars."name"`` or ``vars["name"]``) that another
  ``ee:set-variable`` of the same transform sets. Warning: every script of one
  transform reads the event as it was before the transform, so it gets null
  when the variable did not exist, or its old value (measured on Mule 4.9.22).
  A script that reads its own variable is not reported, nor a read that gets
  the same value either way: the other script sets ``null`` (read, then
  clear), or it is ``vars.name default <literal>`` and the read uses the same
  default. Scripts loaded with ``resource=`` are read from src/main/resources.

- ``error-field``: ``error.muleMessage`` or ``error.errors`` in DataWeave, also
  on an error of ``childErrors`` or ``suppressedErrors``. They are internal
  fields, null on Java 17, the Java of Mule 4.9 (MuleSoft documentation;
  measured on Mule 4.9.22). Use ``error.errorMessage`` and
  ``error.childErrors``. Error when mule-artifact.json allows only Java 17 or
  later (minMuleVersion 4.9 or later, or only such javaSpecificationVersions),
  otherwise a warning: on an older Java the fields still work. A script
  with its own parameter or variable named ``error`` is not judged.

- ``date-pattern``: the ``format`` of a DataWeave coercion to or from a String
  or a date type (``as String {format: ...}``), whose letters do not
  mean what they seem to: ``Y`` (week-based year) without ``w``, ``h`` (1 to
  12) without ``a``, ``D`` (day of the year) next to ``M``, ``m`` (minute) in
  the place of the month, such as ``yyyy-mm-dd``, ``M`` (month) in the place
  of the minute, such as ``HH:MM:ss``, or an unquoted ``T``. A pattern with
  ``#`` or ``0`` is a number format and is skipped.
  Warning: measured on Mule 4.9.22, ``YYYY`` gave 2025 for 2024-12-30 and 31
  (the week-based year also depends on the locale), and an unquoted ``T`` failed with "Unknown pattern letter: T" where
  the pattern was used.

- ``kafka-producer-ack``: a Kafka producer connection whose ``producerAck``
  (``NONE`` when it is missing) is weaker than ``messaging.kafka-producer-ack``
  of the team's conventions (``ALL`` by default; ``NONE`` turns the check
  off). Warning: with ``NONE``, ``kafka:publish`` returns before the broker
  stores the record, and a rejected record is lost without an error (measured
  with Kafka connector 4.12.2). A placeholder value is not reported.

- ``http-timeout``: an ``http:request`` without a ``responseTimeout`` on the
  request, its ``http:request-config`` or the global ``defaultResponseTimeout``;
  with ``resilience.http-timeout: from-properties`` (the default) also one
  whose timeout is not a ``${...}`` property. Warning: without a timeout the
  request fails with ``HTTP:TIMEOUT`` after 10 seconds (measured on Mule
  4.9.22). ``resilience.http-timeout: default`` turns the check off. A request
  whose configuration is not in the project is not judged.

- ``kafka-poll-timeout``: an ``http:request`` in the flow of a Kafka listener,
  or in a flow it calls with ``flow-ref``, whose ``responseTimeout`` (on the
  request or its configuration, ``${...}`` read from the property files) is
  longer than the consumer's ``maximumPollingInterval`` (default 60 seconds).
  Warning: when one poll's records take longer, the consumer is removed from
  the group and the record comes again (measured with Kafka connector
  4.12.2). A request with the default timeout is not judged.

- ``kafka-attribute``: a ``bootstrapServers`` or ``topicPatterns`` attribute on
  a Kafka connection. Error: Mule reads a fixed or ``${...}`` value as the
  name of another element and refuses a ``#[...]`` value, so the application
  does not start (measured on Mule 4.9.9 with connector 4.12.2), although the
  schema accepts both. The child elements
  ``kafka:bootstrap-servers`` and ``kafka:topic-patterns`` work.

- ``kafka-serializer``: a ``kafka:additional-property`` sets ``key.deserializer``,
  ``key.serializer`` or ``value.serializer`` to a class of the Kafka client.
  Error: the connector passes streams, which these classes do not take. A
  listener then receives no record, ``kafka:consume`` and ``kafka:publish``
  fail, and a mocked test does not show it (measured on Mule 4.9.22 with
  connector 4.12.2). ``value.deserializer`` did no harm there.

- ``kafka-value-once``: a ``kafka:publish`` inside an ``until-successful`` reads
  its headers from a variable set before the scope to a map with ``as Binary``
  values, or its key from a variable that holds ``attributes.key`` as it came.
  Warning: the first attempt reads the value, and the next one sends it empty,
  without an error (measured as above).

- ``store-default-null``: an ``os:default-value`` that is ``#[null]``. Warning:
  the Object Store takes it as no default, so ``os:retrieve`` raises
  ``OS:KEY_NOT_FOUND`` for a key that is not there (measured on Mule 4.9.22).

- ``http-protocol``: ``protocol="${...}"`` on an ``http:request-connection`` or
  ``http:listener-connection``, and a property file sets the key to something
  else than ``HTTP`` or ``HTTPS``, such as ``http``. Error: the application
  does not start (measured on Mule 4.9.22). The schema refuses a fixed value.

- ``wsc-address``: the ``address`` of a ``wsc:connection`` starts with
  ``HTTP://`` or another scheme that is not in small letters, also from a
  property file. Error: every call fails with ``MULE:UNKNOWN`` (measured on
  Mule 4.9.22 with connector 2.2.6).

- ``json-text``: an ``http:body``, ``kafka:message``, ``file:content``,
  ``vm:content`` or ``set-payload`` that is only ``write(...,
  "application/json")``, also in brackets, as ``payload write "json"`` or with a
  charset, without an ``output`` directive or with ``output
  application/json``; an ``ee:set-payload`` only with that directive. Error,
  and a warning for ``set-payload``: Mule writes the text as JSON once more, so
  the receiver gets a JSON string in quotes instead of the object (measured on
  Mule 4.9.22).

- ``event-before-spy``: a ``munit:set-event`` with a payload or attributes
  stands before a ``munit-tools:spy`` of the same test, with no step that uses
  the event in between. Warning: the spy sets the payload and the attributes to
  null, and only the variables stay (measured on Mule 4.9.9 with MUnit 3.4.0
  and on Mule 4.9.22 with MUnit 3.7.5).

- ``mock-target``: a ``munit-tools:mock-when`` returns a payload and no
  variables, but every processor that it matches has a ``target``. Warning: the
  variable is not set, and the payload that the processor leaves alone is
  replaced (measured with the same versions for ``http:request`` and
  ``flow-ref``). A matcher with an expression or a placeholder is not judged;
  one text in an expression, such as ``#['Get order']``, counts as the text.
- ``conventions-invalid``: the team's mule-conventions.yaml cannot be read or has
  a wrong setting. Warning: none of its settings counts then, so the rules that
  follow them use the defaults, and ``error-namespace`` does not run.
- ``variable-unknown``: DataWeave reads a variable that nothing in the project
  sets, and the project sets one whose name differs in one letter (two in a
  name of eight letters or more). Warning: the value is null, without an error.
  Upper and lower case make no difference (measured on Mule 4.9.22). A name
  that differs only in digits is not reported. Not judged when a variable name
  is an expression, an imported file cannot be read or a ``flow-ref`` calls a
  flow that is not in the project.
- ``attributes-lost``: a flow reads a field that only the attributes of an
  ``http:listener`` have, such as ``attributes.uriParams``, ``queryParams`` or
  ``method``, after an operation without a ``target`` that puts its own
  attributes, or none, in their place: ``http:request``, the ``db:``
  operations, ``file:read`` and ``file:list``, ``os:retrieve`` and
  ``os:contains``, ``vm:consume`` and ``vm:publish-consume``,
  ``parallel-foreach`` and ``scatter-gather``. Warning: the value is null
  (measured on Mule 4.9.22, also after a ``try`` or an ``until-successful``;
  after a ``foreach`` the old attributes are back). Followed through
  ``flow-ref``, ``try``, ``until-successful`` and ``choice``; not judged when
  only one branch replaces them, after an operation of another connector or
  ``ee:set-attributes``, and in a script loaded with ``resource=``.
- ``uri-param``: the ``path`` of an ``http:request`` has a ``{name}`` that its
  ``http:uri-params`` do not give. Error: no request is sent, "Illegal character
  in path" (measured on Mule 4.9.22; ``customerid`` does not fill
  ``{customerId}``). Not judged when the path is an expression or
  ``http:uri-params`` is not one map with fixed keys.
- ``password-literal``: a ``password``, ``passphrase``, ``clientSecret``,
  ``token`` or a similar attribute of a global element, such as a connection, a
  key store or an authentication, holds a fixed text. Warning: the secret is in
  the repository and in the built application. Not reported: a ``${...}``, an
  expression, a database in memory (``:mem`` in its ``url``) and the
  password of a trust store. The message does not show the value.
- ``cron-fields``: a ``cron`` ``expression`` (also one that a property file or a
  ``global-property`` gives) with fewer than six fields, such as the five of
  Unix, or without a ``?`` in exactly one of the two day fields. Error: the
  application does not start (measured on Mule 4.9.22 and its Quartz 2.3.2).
- ``listener-error-body``: an ``http:listener`` without an ``http:body`` in an
  ``http:error-response``, in a flow that calls a connector or the APIkit
  router. Warning: the client gets the description of the error, which can hold
  internal details (measured on Mule 4.9.22). One finding per file. Not
  reported when the flow, its shared handler or the default handler has an
  ``on-error-continue`` that takes every error, when that handler is not in the
  project, and in a flow without such a call, such as a health check.
  Also an ``http:body`` of a listener, or the last payload of a flow with a
  listener, that is the whole error object in JSON, XML or YAML.
- ``property-type``: ``p('key')`` compared with ``==`` or ``!=`` to a number or
  to ``true`` or ``false``, without ``as``. Error: a property is a text, so the
  answer is always the same (measured on Mule 4.9.22). ``>`` and ``<`` convert
  the text and ``~=`` too, so they are not reported.
- ``sql-parameter``: a ``:name`` in the ``db:sql`` of a ``db:select``,
  ``insert``, ``update`` or ``delete``. Error when ``db:input-parameters`` do
  not give it, in the same upper and lower case: every call fails with
  ``MULE:UNKNOWN`` (measured with Database connector 1.16.6). Warning when a
  given name stands inside SQL quotes, where it is plain text, and for
  ``IN (:ids)`` with a list or a joined text (measured on H2). Comments,
  ``::type`` casts and texts such as ``'HH24:MI:SS'`` are not read. Not judged:
  an SQL text or parameters from an expression that is not one map with fixed
  keys.
- ``vm-queue``: a VM listener or operation names a queue that the
  ``vm:queues`` of its ``vm:config`` in the project do not have. Error: every
  call fails, "queue ... is not defined" (measured on Mule 4.9.22). Not judged
  when a name has a placeholder or an expression, or when the ``vm:config`` is
  not in the project, as in a Mule domain.

- ``time-unit``: a number that is probably meant in another unit, without a
  unit beside it. A ``vm:consume`` or ``vm:publish-consume`` with a ``timeout``
  of 500 or more that looks like milliseconds (1000, 30000, 500), while the
  default is seconds; and a ``fixed-frequency`` below 100, such as 60 or 5, while
  the default is milliseconds. Warning.

- ``records-lost``: a field of the payload, such as ``payload.id``,
  ``payload[0].id`` or ``payload map $.id``, is read after a
  ``parallel-foreach`` or a ``scatter-gather`` without a ``target``. Warning:
  the payload is then the messages of the items or routes, so the value is null
  (measured on Mule 4.9.22). Followed like ``attributes-lost``, until an element
  sets the payload.

- ``variable-lost``: a variable that only a ``parallel-foreach``, an ``async`` or
  a ``scatter-gather`` with a ``target`` sets, or that such a scope counts up
  (``vars.n + 1``), is read after the scope in the same flow; or one that only a
  flow sets which every ``flow-ref`` calls with a ``target``. Warning: the
  variable keeps the value from before, or null (measured on Mule 4.9.22).
- ``mock-literal``: a ``munit-tools:payload``, ``attributes`` or ``variable`` in
  a ``then-return`` whose ``value`` is plain text. Error: MUnit looks for a
  global element with that name, so the suite does not start (measured with
  MUnit 3.7.5 on Mule 4.9.22; ``munit:set-event`` takes plain text).
- ``nested-placeholder``: ``${host.${env}}``. Error: Mule does not resolve a
  placeholder inside a placeholder, so the application does not start (measured
  on Mule 4.9.22).

- ``selector-hyphen``: a field with a hyphen without quotes after ``vars``,
  ``payload``, ``attributes``, ``message`` or ``error``, such as
  ``vars.order-id``. Error: DataWeave subtracts ``id``, and the script does not
  compile (measured on Mule 4.9.22). Not reported when the script can define the
  second name: a variable, a parameter, a pattern or an import.

- ``duplicate-check``: an ``idempotent-message-validator`` without
  ``idExpression`` inside a ``foreach`` or ``parallel-foreach``, where all items
  have the same correlation ID, so every item after the first is refused; or in
  a flow that starts with an HTTP, file, SFTP, FTP or email listener or a
  scheduler, where a repeated message has a new one (measured on Mule 4.9.22
  for HTTP without an ``X-Correlation-ID`` header). Also a validator inside an
  ``until-successful`` with a step behind it that can fail: the second attempt
  is refused. Warning. A flow of a message broker and a sub-flow are not judged.
- ``target-value``: a ``targetValue`` that reads ``vars`` or ``correlationId``, or
  a ``target`` that starts with ``vars.`` or ``#[``. Error: ``targetValue`` knows
  only the result, so the operation runs and the flow then fails with
  ``MULE:EXPRESSION``; the value of such a ``target`` is not in the variable that
  is meant (measured on Mule 4.9.22). MUnit elements are not judged.

- ``http-reconnect``: a ``reconnect`` or ``reconnect-forever`` of an
  ``http:request`` or of its ``http:request-connection``. Warning: it repeats no
  request, also after a refused connection (measured on Mule 4.9.22 with HTTP
  connector 1.11.1).

- ``request-headers``: the ``http:headers`` of an ``http:request`` are exactly
  ``attributes.headers`` or hold a literal ``Content-Length``, so a longer body
  is cut; or they set a header that ``http:default-headers`` of its
  configuration sets too, so both are sent. Warning (measured on Mule 4.9.22
  with HTTP connector 1.11.1). Only a map with fixed keys is read.

- ``db-pool``: a ``db:select`` in a ``foreach`` or ``parallel-foreach``, on a
  ``db:config`` with a ``db:pooling-profile``, whose rows are read only with
  ``[0]`` or ``isEmpty(...)``. Warning: each round keeps a connection, and when
  the pool is empty the select fails with ``DB:CONNECTIVITY`` (measured on Mule
  4.9.22 with Database connector 1.16.6). Not judged inside a transaction, when
  another expression reads the rows, or when a processor can take the payload.

- ``dollar-name``: ``$top``, ``$filter`` or another OData name at the start of a
  DataWeave string or of a query parameter in one, without a backslash, and
  nothing in the script defines the name. Error: the script fails (measured on
  Mule 4.9.22).
- ``foreach-collection``: the ``collection`` of a ``foreach`` has a ``map`` or a
  ``pluck`` whose lambda converts a value of the item with ``as``, or calls
  ``fail``; or it reads repeated elements of an XML payload (``.*name``) without
  an ``output`` directive. Warning: the error comes while the loop asks for the
  next item, outside of what an error handler watches, so no handler of the flow
  runs and nothing is logged (measured on Mule 4.9.22). Not reported: a
  conversion in ``filter`` or ``flatMap``, whose error reached the handler, one
  behind an ``if``, rows of the Database connector, a loop whose error an outer
  scope or the caller of the flow gets, and XML only when an earlier step or an
  attribute read shows it.
- ``mock-scope``: a ``mock-when`` in a test takes more or fewer calls than it
  says: of ``flow-ref`` without attributes, while ``munit:execution`` starts the
  flow with a ``flow-ref``; with attributes, before one of the same processor
  without attributes in the same ``munit:behavior``; or in ``munit:before-suite``.
  Warning (measured with MUnit 3.7.5 on Mule 4.9.22; a spy is not judged).

- ``test-variable``: a ``set-variable`` in ``munit:before-suite``, or in
  ``munit:behavior`` before a ``munit:set-event`` without
  ``cloneOriginalEvent="true"``, when nothing in between reads the variable;
  the first form only when a test or a flow reads it.
  Warning: the flow under test does not get it (measured with MUnit 3.7.5).

- ``assert-never-fails``: an ``assert-that`` of ``#[payload]`` with ``not(...)``
  around ``containsString``, ``hasItem``, ``hasSize`` or ``hasKey`` (the last
  three also for ``#[payload.name]``), while the last step that sets the payload
  says that it is JSON. Warning: it always passes (measured with MUnit 3.7.5).
  A Java payload, and one from a connector without ``outputMimeType``, are not
  judged.

- ``default-hash``: ``HMACWith`` or ``HMACBinary`` with two arguments, or
  ``hashWith`` with one. Warning: ``dw::Crypto`` then uses SHA-1 (measured on
  Mule 4.9.22).

Output: {"check", "status", "complete", "findings"}. Each finding has the fields
of the other check scripts plus ``rule``, the name of the check that found it.
The first finding of a rule with a reference page ends with the page to read. status is "errors" when a
finding has severity error, otherwise "clean"; warnings do not change it.
"complete" is false when a file could not be analysed; the findings say which.

"clean" means only that these rules found nothing. The DataWeave reader is a
light scanner, not a parser, so the MUnit run remains the certain check for
imports and properties. Known limits: a template is read only in a logger
message (other attributes count only when they start with ``#[`` or Mule reads
them as an expression anyway); attribute values reach the scanner with line breaks turned into spaces, so a ``//``
comment in a multi-line attribute hides the rest of it; a regex literal is
recognised only after an operator, a keyword or a function that takes one.

Exit codes: 0 clean (warnings allowed), 1 errors, 2 usage error.
"""

from __future__ import annotations

import os  # isort: skip
import sys  # isort: skip

# python3 -I or -P leaves the script's own folder off sys.path, and the scripts import each other from it.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _python_check  # noqa: F401  # isort: skip  # before the other imports: a clear message on Python < 3.9

import argparse
import contextlib
import difflib
import functools
import json
import re
import tempfile
import zipfile
import zoneinfo
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import conventions
from mule_config import (
    ANY_TYPES,
    CHECK,
    CORE,
    KAFKA_REFERENCE_ATTRIBUTES,
    NAME,
    PLACEHOLDER,
    VARIABLE_READ,
    ConfigFile,
    Finding,
    Library,
    Suite,
    keys_or_error,
    mask,
    matching_files,
    parse_or_finding,
    path_in,
    property_values,
    read_imports,
    read_suites,
)
from mule_rules import (
    PROPERTY_CALL,
    check_cron_fields,
    check_default_hashes,
    check_dollar_names,
    check_dynamic_config_refs,
    check_error_objects,
    check_error_responses,
    check_foreach_collections,
    check_http_reconnects,
    check_hyphen_selectors,
    check_idempotent_validators,
    check_literal_secrets,
    check_logged_variables,
    check_lost_attributes,
    check_lost_records,
    check_lost_variables,
    check_mixed_expressions,
    check_mock_literals,
    check_mock_scopes,
    check_negated_matchers,
    check_nested_placeholders,
    check_open_selects,
    check_property_types,
    check_repeated_globals,
    check_request_headers,
    check_schedulers,
    check_sql_parameters,
    check_swallowed_retries,
    check_targets,
    check_test_variables,
    check_unfiltered_retries,
    check_unknown_variables,
    check_uri_params,
    check_vm_queues,
    defines,
    edits,
    logs_attributes,
    logs_secret,
)
from project_files import (
    BUILT_IN_PROPERTIES,
    build_writes,
    dependency_jars,
    dependency_modules,
    deployment_properties,
    local_file,
    local_repository,
    missing_parent,
    pom_chain,
)

VALIDATION = "http://www.mulesoft.org/schema/mule/validation"
# Dependency classifiers of an API specification, fragment or Exchange asset: an archive, not a jar, whose files
# this check does not read.
SPEC_CLASSIFIERS = {"raml", "raml-fragment", "oas", "oas3", "json-schema", "evented-api", "wsdl", "xsd", "asyncapi"}
# Modules of the DataWeave 2.9 standard library (Mule 4.9), from the DataWeave reference.
DATAWEAVE_MODULES = frozenset(
    {
        "dw::Core",
        "dw::Crypto",
        "dw::Mule",
        "dw::Runtime",
        "dw::System",
        "dw::core::Arrays",
        "dw::core::Binaries",
        "dw::core::Dates",
        "dw::core::Numbers",
        "dw::core::Objects",
        "dw::core::Periods",
        "dw::core::Strings",
        "dw::core::Types",
        "dw::core::URL",
        "dw::extension::DataFormat",
        "dw::module::Mime",
        "dw::module::Multipart",
        "dw::util::Coercions",
        "dw::util::Diff",
        "dw::util::Math",
        "dw::util::Timer",
        "dw::util::Tree",
        "dw::util::Values",
        "dw::xml::Dtd",
        # The Mule runtime also takes the short name: "import p, causedBy from Mule" ran on Mule 4.9.22.
        "Mule",
    }
)
# An import clause in a DataWeave header, matched after strings and comments are blanked; it can span lines.
# The look-behind skips selectors of a field named import, such as payload.import or payload.@import.
IMPORT = re.compile(
    rf"(?<![\w:!$.@*?^#&])import\s+(?:(?:\*|{NAME}(?:\s+as\s+{NAME})?(?:\s*,\s*{NAME}(?:\s+as\s+{NAME})?)*)\s+from\s+)?"
    rf"(?P<module>(?:\w+!)?{NAME}(?:::{NAME})*(?:-[A-Za-z0-9_:-]*)?)"
)
KNOWN_NAMES_LIMIT = 20


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def check_lost_events(suites: list[Suite]) -> list[Finding]:
    """A munit:set-event before a spy: the flow under test gets neither its payload nor its attributes."""
    return [
        Finding(
            CHECK,
            "warning",
            f"Test '{test}': the munit-tools:spy on line {spy} sets the payload and the attributes of this "
            "munit:set-event to null; only its variables stay. Put munit:set-event in munit:execution, right before "
            "the flow-ref.",
            suite.path,
            line,
            rule="event-before-spy",
            subject=test,
        )
        for suite in suites
        for test, line, spy in suite.lost_events
    ]


def may_match(candidate: dict[str, str], attributes: dict[str, str]) -> bool:
    """Every attribute equals the processor's, or the processor's value is set at runtime (${...} or #[...])."""
    return all(
        candidate.get(key) == value or "${" in candidate.get(key, "") or "#[" in candidate.get(key, "")
        for key, value in attributes.items()
    )


def _of_module(uri: str, prefix: str) -> bool:
    """Whether a namespace is the one of a prefix, such as http: or ee:. No prefix, or mule:, is the core."""
    if prefix in ("", "mule"):
        return uri == CORE
    return uri.startswith("http://www.mulesoft.org/schema/mule/") and uri.split("/")[5] == prefix


def check_mock_targets(suites: list[Suite], elements: list[tuple[str, dict[str, str]]]) -> list[Finding]:
    """A mock that returns only a payload for a processor that writes its result to a variable (target)."""
    by_name: dict[str, list[dict[str, str]]] = {}
    for local, attributes in [*elements, *(element for suite in suites for element in suite.elements)]:
        by_name.setdefault(local, []).append(attributes)
    findings = []
    for suite in suites:
        for mock in suite.mocks:
            prefix, _, local = mock.processor.rpartition(":")
            candidates = [c for c in by_name.get(local, []) if _of_module(c["xmlns"], prefix)]
            # Every processor that may match must have a target, and one must match for certain.
            targets = sorted({c.get("target", "") for c in candidates if may_match(c, mock.attributes)})
            certain = any(mock.attributes.items() <= c.items() for c in candidates)
            if not certain or "" in targets:
                continue
            shown = ", ".join(f'{key}="{value}"' for key, value in mock.attributes.items())
            named = " or ".join(f'target="{target}"' for target in targets)
            findings.append(
                Finding(
                    CHECK,
                    "warning",
                    f"The mock of {mock.processor}{f' with {shown}' if shown else ''} returns a payload, but the "
                    f"processor has {named}: the variable is not set, and the "
                    "payload that the processor leaves alone is replaced. Return the variable instead: "
                    f'<munit-tools:variables><munit-tools:variable key="{targets[0]}" value="#[...]"/>'
                    f"</munit-tools:variables>.",
                    suite.path,
                    mock.line,
                    rule="mock-target",
                    subject=f"{mock.processor} {shown}",
                )
            )
    return findings


def check_mocks_and_events(project: Path) -> list[Finding]:
    """The rules event-before-spy, mock-target, mock-scope and test-variable, for munit_run.py."""
    configs, _ = application_configs(project)
    elements = [element for config in configs for element in config.elements]
    application = [config for config in configs if not config.path.startswith("src/test/")]
    suites, _ = read_suites(project)
    found = check_lost_events(suites) + check_mock_targets(suites, elements)
    return found + check_mock_scopes(suites) + check_test_variables(suites, application)


def _schema_findings(file: str, problems: list[tuple[str, str, int]]) -> list[Finding]:
    return [
        Finding(CHECK, "error", message, file, line, rule="schema", subject=subject)
        for subject, message, line in problems
    ]


def _known(names: dict[str, str], uri: str) -> str:
    known = sorted(name for name, owner in names.items() if owner == uri)
    listed = ", ".join(known[:KNOWN_NAMES_LIMIT]) + (", ..." if len(known) > KNOWN_NAMES_LIMIT else "")
    return f"; global elements in the same namespace: {listed}" if known else ""


def check_config_refs(configs: list[ConfigFile], unreadable: list[str]) -> list[Finding]:
    names: dict[str, str] = {}
    for config in configs:
        for name, uri in config.globals.items():
            names.setdefault(name, uri)
    missing: list[tuple[str, str, str, int]] = []  # (target, uri, file, line) in the project's own files
    for config in configs:
        if "!/" in config.path:
            continue  # a file from a dependency jar only supplies names
        for target, uri, line in config.references:
            if "${" in target or "#[" in target or target in names:
                continue
            missing.append((target, uri, config.path, line))
    if missing and unreadable:
        # The names may come from the imported files that could not be read: one finding, not one per reference.
        targets = sorted({target for target, *_ in missing})
        message = (
            f"{_count(targets, 'config-ref target does', 'config-ref targets do')} not name a global element in "
            f"the project files or in the dependency jars: {_listed(targets)}. They can come from "
            f"{_count(unreadable, 'imported file', 'imported files')} that could be read neither from the project "
            f"nor from a dependency jar in the local Maven repository ({_listed(unreadable)}); mule_validate.py "
            "checks this with certainty."
        )
        _, _, file, line = missing[0]
        keys: list[tuple[str, str, int | None]] = [(path, target, at) for target, _, path, at in missing]
        return [Finding(CHECK, "warning", message, file, line, rule="config-ref", keys=keys)]
    return [
        Finding(
            CHECK,
            "warning",
            f"config-ref '{target}' does not name a global element in the project files{_known(names, uri)}.",
            file,
            line,
            rule="config-ref",
            subject=target,
        )
        for target, uri, file, line in missing
    ]


def check_flow_refs(configs: list[ConfigFile], project: Path, unreadable: list[str]) -> list[Finding]:
    """A flow-ref to a name that nothing defines. configs include the files imported from dependency jars."""
    if unreadable:
        return []  # the flow can come from one of these files
    names = {name for config in configs for name in config.globals}
    flows = sorted({name for config in configs for name in config.flows})
    findings = []
    unknown: list[tuple[str, str, int]] = []  # (file, name, line) per flow-ref to a name that no file defines
    for config in configs:
        if "!/" in config.path:
            continue  # a file from a dependency jar only supplies names
        for target, line in config.flow_references:
            if "${" in target or target.startswith("#[") or target in flows:
                continue
            if target in names:
                message = (
                    f"flow-ref '{target}' names a global element that is not a flow or sub-flow. The build accepts "
                    "it, but with an error-handler the application does not start, and with an object the call fails "
                    "with MULE:UNKNOWN (measured on Mule Kernel 4.9.22)."
                )
                findings.append(Finding(CHECK, "error", message, config.path, line, rule="flow-ref", subject=target))
                continue
            unknown.append((config.path, target, line))
    parent = missing_parent(project) if unknown else None
    if unknown and (parent or build_writes(project, "mule")):
        missing = sorted({target for _, target, _ in unknown})
        why = (
            f"The parent POM {parent} is not in the local Maven repository, and it can supply them."
            if parent
            else "A plugin of the POM or of a parent POM writes files into src/main/mule when the build runs, and they "
            "can come from there (measured with mule-maven-plugin 4.10.3: the build then accepts the name)."
        )
        message = (
            f"{_count(missing, 'flow-ref target names', 'flow-ref targets name')} no flow or sub-flow in the project "
            f"files: {_listed(missing)}. {why} mule_validate.py gives the certain answer."
        )
        file, _, first = unknown[0]
        findings.append(Finding(CHECK, "warning", message, file, first, rule="flow-ref", keys=[*unknown]))
    else:
        for file, target, line in unknown:
            similar = ", ".join(f"'{name}'" for name in difflib.get_close_matches(target, flows))
            message = (
                f"flow-ref '{target}' names no flow or sub-flow in the project files, so the build stops "
                "(measured with mule-maven-plugin 4.10.3)." + (f" Similar names: {similar}." if similar else "")
            )
            findings.append(Finding(CHECK, "error", message, file, line, rule="flow-ref", subject=target))
    return findings


def _count(items: list[str], one: str, many: str) -> str:
    return f"1 {one}" if len(items) == 1 else f"{len(items)} {many}"


def _names_only(names: list[str], line: int) -> list[tuple[str, str, int | None]]:
    """The keys of a finding that shows only the first place of each name: that place can move to another file."""
    return [("", name, line) for name in names]


def _listed(names: list[str], limit: int = 10) -> str:
    return ", ".join(names[:limit]) + (f" and {len(names) - limit} more" if len(names) > limit else "")


# What shows that the key may be missing: a default, a comparison with null, a test for empty.
_MAY_BE_MISSING = re.compile(r"\s*\)*\s*(?:default\b|(?:==|!=)\s*null\b)")
_NULL_BEFORE = re.compile(r"(?:null\s*(?:==|!=)|\bis(?:Empty|Blank)\s*\()\s*$")


def _property_calls(sources: list[tuple[str, str, int]]) -> list[tuple[str, str, int]]:
    """(key, file, line) of each property that DataWeave needs: p('key') gives null for a key that nothing sets."""
    found = []
    for file, text, first in sources:
        calls = list(PROPERTY_CALL.finditer(text)) if "p" in text and "(" in text else []
        masked = mask(text) if calls else ""
        if not calls or defines("p", masked):
            continue
        for call in calls:
            if masked[call.start()] == " " or _MAY_BE_MISSING.match(masked, call.end()):
                continue
            if not _NULL_BEFORE.search(_tail(masked, call.start())):
                found.append((call.group("key"), file, first + text.count("\n", 0, call.start())))
    return found


def check_properties(
    configs: list[ConfigFile],
    project: Path,
    library: Library | None = None,
    library_configs: list[ConfigFile] | None = None,
    unreadable: list[str] | None = None,
) -> tuple[list[Finding], bool]:
    """Report placeholders that no loaded source defines; return (findings, whether every source was read).

    library holds the property files of the dependency jars; library_configs are files imported from those jars,
    whose property files and global properties count too.
    """
    resources = project / "src" / "main" / "resources"
    test_resources = project / "src" / "test" / "resources"  # where a test-only property file may live
    plain: set[str] = set(BUILT_IN_PROPERTIES)
    secure: set[str] = set()
    problems: list[Finding] = []
    unreadable = list(unreadable or [])
    for config in configs + (library_configs or []):
        plain |= config.global_properties
        from_jar = "!/" in config.path
        for names, target in ((config.property_files, plain), (config.secure_files, secure)):
            for name in names:
                files = matching_files(resources, name)
                if files is not None:
                    files += matching_files(test_resources, name) or []
                if files == [] and library is not None:
                    library.entries()  # copies the property files of the dependency jars
                    files = matching_files(library.path, name)
                if not files and from_jar:
                    unreadable.append(f"{name} (named in {config.path})")  # like an import that cannot be read
                    continue
                if not files:
                    if files is None:
                        where = "uses a placeholder that cannot be matched in src/main/resources or src/test/resources"
                    else:
                        where = (
                            "matches no file in src/main/resources, src/test/resources or a dependency jar in the "
                            "local Maven repository"
                        )
                        parent = missing_parent(project)
                        if parent:
                            where += f" (the parent POM {parent} is not there, so its dependencies were not read)"
                    if files is not None:
                        where += ", so property keys were not checked. Unless the runtime supplies the file, the "
                        where += "application does not start"
                    else:
                        where += ", so property keys were not checked"
                    message = f"Property file '{name}' {where}."
                    subject = f"file {name}"
                    problems.append(Finding(CHECK, "warning", message, config.path, rule="property", subject=subject))
                    continue
                for path in files:
                    keys = keys_or_error(path)
                    shown = None
                    if library is not None and path.resolve().is_relative_to(library.path):
                        shown = f"{path.resolve().relative_to(library.path).as_posix()} in a dependency jar"
                    in_jar = shown is not None
                    if isinstance(keys, str) and (from_jar or in_jar):
                        unreadable.append(shown or name)  # a library file: like an import that cannot be read
                    elif isinstance(keys, str):
                        message = (
                            f"Property file '{path_in(project, path)}' could not be read ({keys}), so property keys "
                            "were not checked."
                        )
                        problem = Finding(
                            CHECK,
                            "warning",
                            message,
                            config.path,
                            rule="property",
                            subject=f"file {path_in(project, path)}",
                        )
                        problem.unreadable = path_in(project, path)
                        problems.append(problem)
                    else:
                        target |= keys
    if problems:
        return problems, False
    first: dict[str, tuple[str, int]] = {}
    count: dict[str, int] = {}
    placeholders = [(key, config.path, line) for config in configs for key, line in config.placeholders]
    starts = {key for key, *_ in placeholders}  # without these the application does not start
    for key, file, line in placeholders + _property_calls(_dataweave_sources(configs, project)):
        prefix, separator, rest = key.partition("::")
        if separator and prefix != "secure":
            continue  # another properties provider, such as file::
        if (rest in secure) if separator else (key in plain):
            continue
        first.setdefault(key, (file, line))
        count[key] = count.get(key, 0) + 1
    unreadable = list(dict.fromkeys(unreadable))
    deployed = deployment_properties(project)
    by_deployment = sorted(key for key in first if key in deployed)  # a secure:: key is never a deployment key
    found: list[Finding] = []
    if by_deployment:
        file, line = min(first[key] for key in by_deployment)
        sections = sorted({deployed[key] for key in by_deployment})
        other = ", or from an imported file that could not be read" if unreadable else ""
        message = (
            f"{_count(by_deployment, 'property is', 'properties are')} not defined in a property file, a "
            f"global-property or a built-in property, but set by the deployment in pom.xml ({', '.join(sections)}): "
            f"{_listed(by_deployment)}. A deployed application gets "
            f"{'it' if len(by_deployment) == 1 else 'them'}. An MUnit or a local run that loads an element "
            "using such a property does not start without a value (measured on Mule 4.9.22); the value can come "
            f"from a test property file or systemPropertyVariables of the MUnit plugin{other}."
        )
        places = _names_only(by_deployment, line)
        found.append(Finding(CHECK, "warning", message, file, line, rule="property", keys=places))
        for key in by_deployment:
            del first[key]
    if first and unreadable:
        # The keys may come from the imported files that could not be read: one finding, not one per key.
        undefined = sorted(first)
        file, line = min(first.values())
        message = (
            f"{_count(undefined, 'property is', 'properties are')} not defined in a property file, a "
            f"global-property or a built-in property: {_listed(undefined)}. They can come from "
            f"{_count(unreadable, 'imported file', 'imported files')} that could be read neither from the project "
            f"nor from a dependency jar in the local Maven repository ({_listed(unreadable)}), or from the "
            "deployment."
        )
        places = _names_only(undefined, line)
        return [*found, Finding(CHECK, "warning", message, file, line, rule="property", keys=places)], True
    findings = found
    for key, (file, line) in sorted(first.items(), key=lambda item: item[1]):
        source = "a secure properties file" if key.startswith("secure::") else "a property file, a global-property"
        uses = f" (used {count[key]} times)" if count[key] > 1 else ""
        message = (
            f"Property '{key}'{uses} is not defined in {source} or a built-in property; "
            "it must come from the deployment."
        )
        if key not in starts:
            message += f" Without it p('{key}') is null, and the application starts (measured on Mule 4.9.22)."
        places = _names_only([key], line)
        findings.append(Finding(CHECK, "warning", message, file, line, rule="property", keys=places))
    return findings, True


def _header_end(masked: str) -> int:
    """Return where the header separator "---" starts, ignoring the separators of nested do blocks; -1 if none."""
    depth = 0
    for index, char in enumerate(masked):
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(depth - 1, 0)
        elif depth == 0 and masked.startswith("---", index):
            return index
    return -1


_MODULE_PATH = re.compile(r"(?<![\w.$:])(?P<module>dw(?:::\w+)+)::\w+(?!\w*::)")


def _imports(script: str, *, module_file: bool) -> list[tuple[str, int]]:
    """Return (module, line offset) for each import in the header of a DataWeave script.

    The header ends at the first "---" outside strings, regex literals, comments and nested blocks. A .dwl
    file without one is a module and is all header; an inline expression without one has no header.
    """
    masked = mask(script)
    end = _header_end(masked)
    if end < 0 and not module_file:
        return []
    header = masked if end < 0 else masked[:end]
    return [(match.group("module"), header.count("\n", 0, match.start())) for match in IMPORT.finditer(header)]


def check_dataweave_modules(configs: list[ConfigFile], project: Path) -> tuple[list[Finding], bool]:
    """Report imports of unknown modules; return (findings, whether every .dwl file could be read)."""
    resources = project / "src" / "main" / "resources"
    scripts = sorted(resources.rglob("*.dwl")) if resources.is_dir() else []
    local = {"::".join(path.relative_to(resources).with_suffix("").parts) for path in scripts}
    sources = [(c.path, text, line, False) for c in configs for text, line in c.scripts]
    findings = []
    for path in scripts:
        text = _read_text(path)
        if text is None:
            message = "File not analysed: it could not be read as UTF-8 text, so its imports were not checked."
            name = path_in(project, path)
            findings.append(Finding(CHECK, "warning", message, name, rule="dw-module", unreadable=name))
        else:
            sources.append((path_in(project, path), text, 1, True))
    read_all = not findings
    unknown: dict[str, tuple[str, int]] = {}
    hyphens: dict[str, tuple[str, int]] = {}
    uses: dict[str, int] = {}
    called: set[str] = set()  # modules in a full path to a function
    for file, text, first, module_file in sources:
        for module, offset in _imports(text, module_file=module_file):
            if "!" in module:
                continue  # a loader, such as java!, jsonschema!, avroschema! or xmlschema!
            if "-" in module:
                hyphens.setdefault(module, (file, first + offset))
                continue
            if module in DATAWEAVE_MODULES or module in local:
                continue
            unknown.setdefault(module, (file, first + offset))
            uses[module] = uses.get(module, 0) + 1
        code = mask(text) if "dw::" in text else ""
        for match in _MODULE_PATH.finditer(code):  # dw::core::Strings::capitalize(...) without an import
            module = match.group("module")
            if re.search(r"\b(?:import|from)\s+$", code[: match.start()]):
                continue  # the import itself names a module, not a function
            if module not in DATAWEAVE_MODULES and module not in local:
                called.add(module)
                unknown.setdefault(module, (file, first + text.count("\n", 0, match.start())))
                uses[module] = uses.get(module, 0) + 1
    supplied = dependency_modules(project) if unknown else set()
    missing = [(m, where) for m, where in sorted(unknown.items(), key=lambda item: item[1]) if m not in supplied]
    parent = missing_parent(project) if missing else None
    if parent:  # the dependencies that the parent declares are not known: one finding names the reason
        names = ", ".join(f"'{module}'" for module, _ in missing[:10])
        more = f" and {len(missing) - 10} more" if len(missing) > 10 else ""
        file, line = missing[0][1]
        one = len(missing) == 1
        message = (
            f"DataWeave module{'' if one else 's'} {names}{more} {'is' if one else 'are'} not in the DataWeave 2.9 "
            "standard library, in src/main/resources or in a dependency jar in the local Maven repository. The "
            f"parent POM {parent} is not in the local repository either, so the dependencies it declares were not "
            "read. Build or download the parent (for example mvn validate with access to its repository) and run "
            f"the check again; unless a dependency supplies {'it' if one else 'these modules'}, the scripts that "
            f"import {'it' if one else 'them'} fail when they run."
        )
        keys = _names_only([module for module, _ in missing], line)
        findings.append(Finding(CHECK, "warning", message, file, line, rule="dw-module", keys=keys))
        missing = []
    for module, (file, line) in missing:
        verb = "used" if module in called else "imported"
        count = f" ({verb} {uses[module]} times)" if uses[module] > 1 else ""
        message = (
            f"DataWeave module '{module}'{count} is not in the DataWeave 2.9 standard library or in "
            "src/main/resources; unless a dependency supplies it, the scripts that use it fail when they run."
        )
        keys = _names_only([module], line)
        findings.append(Finding(CHECK, "warning", message, file, line, rule="dw-module", keys=keys))
    for module, (file, line) in sorted(hyphens.items(), key=lambda item: item[1]):
        message = (
            f"DataWeave module name '{module}' contains a hyphen, so the script that imports it does not compile "
            '(Mule reports "Invalid input" at the hyphen). Rename the folders and the .dwl file of the module, and '
            "the import, with letters, digits and underscores only. A hyphen is allowed in a script loaded with "
            "resource=, not in an imported module."
        )
        keys = _names_only([module], line)
        findings.append(Finding(CHECK, "error", message, file, line, rule="dw-module", keys=keys))
    return findings, read_all


def _selector(name: str) -> str:
    """The pattern of a selector for a field: .name, ?.name, .'name' or ['name']."""
    return rf"""\??(?:\.(?:{name}\b|'{name}'|"{name}")|\[\s*(?:'{name}'|"{name}")\s*\])"""


# The HTTP status code of the message attributes, a Number. Not a longer path such as payload.attributes.statusCode.
_STATUS_CODE = "attributes" + _selector("statusCode")
_STATUS_PATH = (
    rf"(?<![\w.?$])(?:(?:message|error{_selector('errorMessage')}){_selector('attributes')}|attributes)"
    + _selector("statusCode")
)
_TEXT = r"(?P<q>[\"'])[^\"'\n]*(?P=q)"
STATUS_TEXT = (
    re.compile(rf"(?P<path>{_STATUS_PATH})(?:\s+default\s+\d+)?\s*\)?\s*(?P<op>==|!=)\s*{_TEXT}(?!\s*as\b)"),
    re.compile(
        rf"(?<![.@*&#^]){_TEXT}\s*(?P<op>==|!=)\s*(?P<open>\()?\s*(?P<path>{_STATUS_PATH})"
        r"(?(open)(?:\s+default\s+\d+)?\s*\))(?!\s*(?:as\b|default\b|\.))"
    ),
    # A list of only strings that contains it, such as ['401', '403'] contains attributes.statusCode
    re.compile(
        rf"(?<![\w)\]\"'])\[\s*{_TEXT}(?:\s*,\s*(?:'[^'\n]*'|\"[^\"\n]*\"))*"
        rf"\s*\]\s*(?P<op>contains)\s*(?P<open>\()?\s*(?P<path>{_STATUS_PATH})"
        r"(?(open)(?:\s+default\s+\d+)?\s*\))(?!\s*(?:as\b|default\b|\.))"
    ),
)
# A call around the path, such as toString(attributes.statusCode): its result is compared, not the status code.
_CALLED = re.compile(r"(?!(?:and|or|not|if|else)\b)\b[A-Za-z_]\w*\s*\(\s*$")


def _dataweave_sources(configs: list[ConfigFile], project: Path) -> list[tuple[str, str, int]]:
    """(file, DataWeave text, its first line) for each script of the configuration files and each .dwl file."""
    resources = project / "src" / "main" / "resources"
    sources = [(c.path, text, line) for c in configs for text, line in c.scripts]
    for path in sorted(resources.rglob("*.dwl")) if resources.is_dir() else []:
        text = _read_text(path)
        if text is not None:  # check_dataweave_modules reports a file it cannot read
            sources.append((path_in(project, path), text, 1))
    return sources


def check_status_code_text(configs: list[ConfigFile], project: Path) -> list[Finding]:
    """A status code of the message attributes, a Number, compared with == or != to a string."""
    findings = []
    for file, text, first in _dataweave_sources(configs, project):
        masked = mask(text)
        for pattern in STATUS_TEXT:
            for match in pattern.finditer(text):
                start, quote = match.start("path"), match.start("q")
                if masked[start] == " " or masked[quote] != " ":
                    continue  # the path is inside a string or comment, or the quote does not start a string
                before = masked[max(0, start - 60) : start]
                if match.group("op") != "contains" and quote > start and _CALLED.search(before):
                    continue
                outcome = "always true" if match.group("op") == "!=" else "always false"
                message = (
                    f"'{match.group(0).strip()}' compares the HTTP status code, a Number, with a string, so it is "
                    f'{outcome} (measured on Mule 4.9.9: 401 == "401" is false). Compare with a number, such as '
                    "attributes.statusCode == 401."
                )
                line = first + text.count("\n", 0, match.start())
                findings.append(Finding(CHECK, "error", message, file, line, rule="status-code-text"))
    return findings


# Fields of the error object that are internal on Java 17: null there (measured on Mule 4.9.22).
# Also on an error in childErrors or suppressedErrors, such as error.suppressedErrors[0].muleMessage, and through a
# multi-value selector such as error.childErrors.muleMessage.
ERROR_FIELD = re.compile(
    rf"(?<![\w.$?])error(?:(?:{_selector('childErrors')}|{_selector('suppressedErrors')})(?:\s*\[[^\]\n]*\])?\s*)?"
    r"\??(?:\.|\.[\"']|\[\s*[\"'])(?P<field>muleMessage|errors)\b"
)
# A parameter or a variable of the script with the name error: error.errors is then a field of its value.
_OWN_ERROR = re.compile(r"\bvar\s+error\b|\([^()]*\berror\b[^()]*\)\s*(?::\s*\w+\s*)?(?:->|=(?!=))")
ERROR_FIELD_FIX = {"muleMessage": "errorMessage", "errors": "childErrors"}


def runs_only_on_java17(project: Path) -> bool:
    """True when mule-artifact.json allows only Java 17 or later: minMuleVersion 4.9 or later (Mule 4.9 runs on
    Java 17 and later), or javaSpecificationVersions without an older version."""
    try:
        artifact = json.loads((project / "mule-artifact.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(artifact, dict):
        return False
    version = re.match(r"(\d+)\.(\d+)", str(artifact.get("minMuleVersion", "")))
    if version and (int(version.group(1)), int(version.group(2))) >= (4, 9):
        return True
    javas = artifact.get("javaSpecificationVersions") or artifact.get("supportedJavaVersions")
    return (
        isinstance(javas, list)
        and bool(javas)
        and all(re.fullmatch(r"\d+", str(java)) and int(java) >= 17 for java in javas)
    )


def check_error_fields(configs: list[ConfigFile], project: Path) -> list[Finding]:
    """error.muleMessage or error.errors, internal fields of the error object that are null on Java 17: an error
    when the application runs only on Java 17 or later, a warning when it may still run on an older Java."""
    severity = "error" if runs_only_on_java17(project) else "warning"
    findings = []
    for file, text, first in _dataweave_sources(configs, project):
        masked = mask(text)
        if _OWN_ERROR.search(masked):
            continue
        for match in ERROR_FIELD.finditer(text):
            if masked[match.start()] == " ":
                continue  # inside a string or a comment
            field, fix = match.group("field"), ERROR_FIELD_FIX[match.group("field")]
            message = (
                f"error.{field} is an internal field of the error object, so it is null on Java 17, the Java of "
                f"Mule 4.9 (MuleSoft documentation on Java support: use error.{fix}). Measured on Mule 4.9.22 with "
                "an HTTP 404: error.muleMessage.attributes.statusCode was null and "
                "error.errorMessage.attributes.statusCode was 404; error.errors was null and error.childErrors an "
                f"empty list. Write error.{fix}."
            )
            line = first + text.count("\n", 0, match.start())
            findings.append(Finding(CHECK, severity, message, file, line, rule="error-field"))
    return findings


# The format property of a coercion to or from a date or a String, such as as String {format: "yyyy-MM-dd"}. A key
# named format in any other object, such as {format: "HTML"}, is not one. The pattern may hold quoted letters.
DATE_FORMAT = re.compile(
    r"\b(?:String|Date|DateTime|LocalDateTime|Time|LocalTime)\s*\{[^{}]*?\bformat\s*:\s*"
    r"(?:\"(?P<double>[^\"\n]*)\"|'(?P<single>(?:[^'\\\n]|\\.)*)')"
)


# An M where the minute belongs: between the hour and the second, or right after the hour.
_MONTH_AS_MINUTE = re.compile(r"[HhKk][^A-Za-z]*M+[^A-Za-z]*s|[HhKk]:?M+(?![A-Za-z]|[^A-Za-z]*[yud])")


def _minute_as_month(letters: str) -> bool:
    """Whether a date without a month has an m that stands neither after the hour nor before the second."""
    if "M" in letters or "L" in letters or not re.search(r"[yud]", letters):
        return False
    runs = [match.group(0)[0] for match in re.finditer(r"([A-Za-z])\1*", letters)]
    return any(
        letter == "m" and (before not in "HhKk" or not before) and after != "s"
        for before, letter, after in zip(["", *runs], runs, [*runs[1:], ""])
    )


def _date_pattern_problems(pattern: str) -> list[str]:
    """The problems of the letters of a java.time pattern that do not do what they seem to."""
    letters = re.sub(r"'[^']*'", "", pattern)  # text in single quotes is literal
    if not re.search(r"[yYMdDHhmsSa]", letters) or "#" in letters or "0" in letters:
        return []  # not a date pattern, such as a number format with a unit
    problems = []
    if "T" in letters:
        problems.append(
            'an unquoted T fails with "Unknown pattern letter: T" wherever the pattern is used: in a coercion '
            "to String, in reading a String, and in writing a value that carries the pattern (comparing such a "
            "value worked); write 'T'",
        )
    if "Y" in letters and "w" not in letters:
        problems.append("Y is the week-based year: 2024-12-30 and 2024-12-31 became 2025 (measured); write y")
    if "h" in letters and "a" not in letters:
        problems.append("h is the hour from 1 to 12 without AM or PM: 15:04 became 03:04; write H")
    if "D" in letters and "M" in letters:
        problems.append("D is the day of the year: 2024-12-30 gave 365 (measured); write d")
    if _minute_as_month(letters):
        problems.append(
            "m is the minute, not the month: 30 December 2024 at 15:04 became 30/04/2024 with dd/mm/yyyy, and a Date "
            "without a time fails; write M"
        )
    if _MONTH_AS_MINUTE.search(letters):
        problems.append("M is the month, not the minute: 15:04:05 on 30 December became 15:12:05; write m")
    return problems


def check_date_patterns(configs: list[ConfigFile], project: Path) -> list[Finding]:
    """A date format in DataWeave whose letters do not mean what they seem to: Y, h, D, m, M, or an unquoted T."""
    findings = []
    for file, text, first in _dataweave_sources(configs, project):
        masked = mask(text)
        for match in DATE_FORMAT.finditer(text):
            if masked[match.start()] == " ":
                continue  # the word format is inside a string or a comment
            pattern = match.group("double") if match.group("double") is not None else match.group("single")
            problems = _date_pattern_problems(pattern)
            if not problems:
                continue
            message = (
                f'The date format "{pattern}": '
                + "; ".join(problems)
                + " (DataWeave uses the letters of java.time; measured on Mule 4.9.22)."
            )
            line = first + text.count("\n", 0, match.start())
            findings.append(Finding(CHECK, "warning", message, file, line, rule="date-pattern"))
    return findings


# Infix calls that take everything up to the end of the expression as their right operand, "and" and "or" too.
_INFIX = re.compile(r"(?<![\w.$])(?P<name>contains|startsWith|endsWith|matches)(?=[\s(])")
# What can end the left operand of an infix call: a name, a number, a closing bracket or a string or regex.
_OPERAND_END = re.compile(r"[\w$)\]}\"'`/]")
_NOT_OPERANDS = frozenset(
    {"and", "or", "not", "if", "else", "do", "var", "fun", "case", "match", "unless", "otherwise"}
)
_ENDS = re.compile(r",|;|->|---|(?<![.$#@*&])\b(?:else|var|fun|case|type|ns|import|output|using)\b")
_LOGICAL = re.compile(r"\b(?P<op>and|or)\b(?!\s*:)")
# After the name of an infix call: a key (contains: ...) or a comparison (matches > 0) means a field or a variable.
_NOT_INFIX_AFTER = re.compile(r"\s*(?:!=|~=|[<>=:])")


_Call = tuple[int, str, str, int]  # position of the call, its name, the operator beside it and its position


def _tail(text: str, end: int) -> str:
    """The last characters before a position, without the spaces at their end: enough for one word and its neighbour.
    A slice from the start of the text would make the time quadratic in a long script."""
    while end > 0 and text[end - 1].isspace():
        end -= 1
    return text[max(0, end - 40) : end]


def _has_two_arguments(masked: str, index: int) -> bool:
    """Whether brackets with more than one argument stand here, as in the prefix call contains(a, b)."""
    while index < len(masked) and masked[index].isspace():
        index += 1
    if not masked.startswith("(", index):
        return False
    depth = 0
    for position in range(index, len(masked)):
        char = masked[position]
        depth += (char in "([{") - (char in ")]}")
        if depth == 0 or (char == "," and depth == 1):
            return depth > 0
    return False


def _is_infix(text: str, masked: str, with_strings: str, match: re.Match[str]) -> bool:
    """Whether a name is an infix call: an operand ends before it, and it is no key and no operand itself."""
    before = _tail(with_strings, match.start())
    previous = re.search(r"(\w+)$", before)
    if not before or not _OPERAND_END.match(before[-1]) or (previous and previous.group(1) in _NOT_OPERANDS):
        return False  # a prefix call such as contains(a, b), or the start of an expression
    if _has_two_arguments(masked, match.end()):
        return False  # a prefix call after a bracket, such as if (a) contains(b, c)
    return not _NOT_INFIX_AFTER.match(text, match.end())  # with_strings has no regex literal, such as matches /a/ == b


def _same_level(masked: str, start: int) -> Iterator[int]:
    """The positions from start on at its nesting level, up to the end of the expression."""
    depth = 0
    for index in range(start, len(masked)):
        char = masked[index]
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
            if depth < 0:
                return
        elif depth == 0:
            if _ENDS.match(masked, index):
                return
            yield index


def _in_name(masked: str, index: int) -> bool:
    """Whether the character before a position makes it part of a name or a selector."""
    return index > 0 and (masked[index - 1].isalnum() or masked[index - 1] in "_$.#@*&")


def _infix_logical(text: str) -> list[_Call]:
    """Each infix call whose right operand runs into an "and" or "or"."""
    masked, with_strings = mask(text), mask(text, keep_strings=True)
    found = []
    for match in _INFIX.finditer(masked):
        if not _is_infix(text, masked, with_strings, match):
            continue
        for index in _same_level(masked, match.end()):
            logical = _LOGICAL.match(masked, index)
            if logical and not _in_name(masked, index):
                if text[match.end() : index].strip():  # a right operand stands before the and / or
                    found.append((match.start(), match.group("name"), logical.group("op"), index))
                break
    return found


# A "not" as an operator: not a key (not: ...), a selector (.not) or part of a longer name.
_NOT = re.compile(r"(?<![\w.$@#])not\b(?!\s*:)")
_WORD = re.compile(r"[A-Za-z_]\w*")
# A name after one of these is an operand or a type, not an infix call.
_BEFORE_OPERAND = _NOT_OPERANDS | {"as", "is", "default"}


def _starts_call(masked: str, with_strings: str, index: int) -> bool:
    """Whether ++, --, a default, a match or the name of an infix function stands here: it takes what is before it at
    the same level as its left operand, so an operator after it belongs to its right side."""
    if masked.startswith(("++", "--"), index):
        return True
    word = _WORD.match(masked, index)
    if not word or _in_name(masked, index):
        return False
    if word.group(0) in ("default", "match", "update"):
        return True
    before = _tail(with_strings, index)
    previous = re.search(r"\w+$", before)
    operand = bool(before) and _OPERAND_END.match(before[-1]) and not (previous and previous[0] in _BEFORE_OPERAND)
    return bool(operand) and word.group(0) not in _BEFORE_OPERAND


# Infix calls whose right operand is a value, so a comparison at the same level is not meant for it. Not filter, map or
# another call that takes a lambda: payload.lines filter $.qty == 1 is right.
_VALUE_CALL = re.compile(
    r"(?<![\w.$@#])(?P<name>contains|startsWith|endsWith|matches|joinBy|splitBy|find|scan|with)(?=[\s(])"
)
_COMPARISON = re.compile(r"==|!=|~=|<=|>=|<(?!<)|(?<![->])>(?!>)")
_TYPE_PARAMETERS = re.compile(r"(?<=\w)<(?=[A-Z{(])")  # such as Array<String>, not a comparison


def _infix_comparison(text: str) -> list[_Call]:
    """Each infix call whose right operand runs into a comparison."""
    masked, with_strings = mask(text), mask(text, keep_strings=True)
    found = []
    for match in _VALUE_CALL.finditer(masked):
        if not _is_infix(text, masked, with_strings, match):
            continue
        operand = match.end()
        while operand < len(text) and text[operand].isspace():
            operand += 1
        for index in _same_level(masked, operand):
            if _TYPE_PARAMETERS.match(masked, index):
                break
            comparison = _COMPARISON.match(masked, index) if index > operand else None
            if comparison:
                found.append((match.start(), match.group("name"), comparison.group(0), index))
            if comparison or (_LOGICAL.match(masked, index) and not _in_name(masked, index)):
                break
            if index > operand and _starts_call(masked, with_strings, index):
                break
    return found


def _negations(text: str) -> list[_Call]:
    """Each "not" whose operand runs into an "and" or "or"."""
    masked, with_strings = mask(text), mask(text, keep_strings=True)
    found = []
    for match in _NOT.finditer(masked):
        operand = match.end()
        while operand < len(text) and text[operand].isspace():
            operand += 1
        for index in _same_level(masked, operand):
            logical = _LOGICAL.match(masked, index)
            if logical and not _in_name(masked, index):
                found.append((match.start(), "not", logical.group("op"), index))
                break
            if index > operand and _starts_call(masked, with_strings, index):
                break
    return found


# Where the left operand of an infix call starts, scanning backwards at one nesting level.
_LEFT_STOPS = re.compile(
    r"(?:,|;|->|---|(?<![=!<>~])=(?!=)|(?<!:):(?!:)|(?<![\w.$@#])(?:if|else|var|fun|do|case|match|unless|otherwise|default))$"
)
_CONDITION = re.compile(r"(?<![\w.$@#])(?:if|unless)\s*$")
_LEFT_LOGICAL = re.compile(r"(?<![\w.$@#])(?:and|or|not)$")
_MOD = re.compile(r"(?<![\w.$@#:])mod\b(?!\s*[:.])")
_BEFORE_MOD = re.compile(r"(?:(?<![+-])[+-]|==|!=|<=|>=|<|(?<!-)>)$")
_AFTER_MOD = re.compile(r"==|!=|~=|<=|>=|<|>|(?<!\+)\+(?!\+)|(?<!\.)\*|/|-(?![->])")


def _is_binary(masked: str, position: int) -> bool:
    """Whether the + or - at a position calculates with two operands: it is no sign, no part of ++, -- or 1e-5."""
    operand = _tail(masked, position)
    word = re.search(r"([\w.]+)$", operand)
    if not operand or not _OPERAND_END.match(operand[-1]) or masked[position + 1 : position + 2] in ("+", "-"):
        return False
    beside = not masked[position - 1].isspace()
    if word and (word.group(1) in _NOT_OPERANDS or (beside and re.fullmatch(r"[\d.]+[eE]", word.group(1)))):
        return False
    return not (operand[-1] == ")" and _CONDITION.search(_tail(masked, _group_start(masked, position))))


def _group_start(masked: str, position: int) -> int:
    """The position of the bracket that the last closing bracket before a position closes, or 0."""
    depth = 0
    for index in range(position - 1, -1, -1):
        depth += (masked[index] in ")]}") - (masked[index] in "([{")
        if depth == 0 and masked[index] in "([{":
            return index
    return 0


def _left_operator(masked: str, position: int, calculation: bool) -> tuple[str, int] | None:
    """The "and", "or" or "not" at the same level before an infix call: DataWeave takes it into the left operand. For
    mod also a "+", a "-" or a comparison (calculation)."""
    depth, index = 0, position - 1
    while index >= 0:
        char = masked[index]
        if char in ")]}":
            depth += 1
        elif char in "([{":
            depth -= 1
            if depth < 0:
                return None
        elif depth == 0 and not char.isspace():
            before, after = masked[max(0, index - 12) : index + 1], masked[index + 1 : index + 2]
            if char.isalpha() and (after.isalnum() or after in ("_", "$", ":")):
                index -= 1
                continue  # inside a longer name, or a key
            if logical := _LEFT_LOGICAL.search(before):
                return logical.group(0), logical.start() + max(0, index - 12)
            operator = _BEFORE_MOD.search(before) if calculation and after != ">" else None
            if operator and (char not in "+-" or _is_binary(masked, index)):
                return operator.group(0), operator.start() + max(0, index - 12)
            if _LEFT_STOPS.search(before) and not (char in "=:" and after == char):
                return None
        index -= 1
    return None


def _mod_right(text: str) -> list[_Call]:
    """Each infix mod whose right operand runs into a comparison, a calculation, an "and" or an "or"."""
    masked, with_strings = mask(text), mask(text, keep_strings=True)
    found = []
    for match in _MOD.finditer(masked):
        if not _is_infix(text, masked, with_strings, match):
            continue
        for index in _same_level(masked, match.end()):
            named = _in_name(masked, index)
            operator = _AFTER_MOD.match(masked, index) or (None if named else _LOGICAL.match(masked, index))
            if operator and masked[match.end() : index].strip():
                found.append((match.start(), "mod", operator.group(0), index))
                break
    return found


def _infix_left(text: str) -> list[_Call]:
    """Each infix call whose left operand takes the operator before it."""
    masked, with_strings = mask(text), mask(text, keep_strings=True)
    found = []
    for match in sorted([*_INFIX.finditer(masked), *_MOD.finditer(masked)], key=lambda m: m.start()):
        if not _is_infix(text, masked, with_strings, match):
            continue
        name = match.group(0).strip()
        operator = _left_operator(masked, match.start(), name == "mod")
        if operator:
            found.append((match.start(), name, *operator))
    return found


# The guard of a "case", up to a call in it.
_GUARD = re.compile(
    r"(?<![\w.$@#])case\b(?!\s*:)(?:(?!->|---).)*(?<![\w.$@#])if\b(?!\s*:)(?P<condition>(?:(?!->|---).)*)$", re.DOTALL
)


def _parentheses(masked: str, position: int, form: str, first: bool) -> str:
    """The form with parentheses that the message shows for a call at this position. DataWeave ends the guard of a
    "case" after a parenthesis that starts it: the form starts with one when the call is first in the condition."""
    guard = _GUARD.search(masked[max(0, position - 400) : position])
    condition = guard.group("condition").strip() if guard else ""
    inside = sum(char in "([{" for char in condition) > sum(char in ")]}" for char in condition)
    if guard and not inside and (first or condition.startswith("(")):
        return f"({form}), here with the outer parentheses too: the guard of a case needs them"
    return form


def check_infix_precedence(configs: list[ConfigFile], project: Path) -> list[Finding]:
    """An infix call such as contains or mod, without parentheses, whose operands take an operator beside the call, and
    a "not" or a "default" that takes the operator after its operand."""
    findings = []
    for file, text, first in _dataweave_sources(configs, project):
        comparisons = _infix_comparison(text)
        compared = {position for position, *_ in comparisons}
        logical = [call for call in _infix_logical(text) if call[0] not in compared]  # the comparison comes first
        right = [*comparisons, *logical, *_mod_right(text)]
        left = _infix_left(text)
        masked = mask(text) if left or right else ""
        reported = {position for position, *_ in right} | {operator for *_, operator in right}
        for position, name, op, operator in left:
            if position in reported or operator in reported:
                continue  # one finding for a call, and one for an operator between two calls
            call = f"not (a {name} b)" if op == "not" else f"a {op} (b {name} c)"
            message = (
                f"'{op} ... {name}': in DataWeave the left operand of {name} starts at the beginning of the "
                f"expression, so it takes the '{op}' too. Measured on Mule 4.9.22: 'true and \"abc\" matches /a.*/' "
                "fails (\"Cannot coerce String (abc) to Boolean\"), and '1 + 7 mod 4' is 0. Put parentheses around the "
                f"call: {_parentheses(masked, position, call, first=False)}."
            )
            line = first + text.count("\n", 0, position)
            findings.append(Finding(CHECK, "error", message, file, line, rule="infix-precedence"))
        second = {position for position, *_ in left}
        for position, name, op, _ in right:
            if position in compared:
                measured = (
                    'Measured on Mule 4.9.22, without an error: \'["a"] contains "a" == true\' is false, \'"a,b" '
                    'splitBy "," == ["a", "b"]\' is ["a,b"], and \'["a", "b"] joinBy "," == "a,b"\' is "afalseb"; '
                    "with matches it fails"
                )
            elif name == "mod":
                measured = (
                    "Measured on Mule 4.9.22: '7 mod 2 == 1' fails (\"You called the function 'mod' with these "
                    "arguments\"), and '7 mod 4 + 1' is 2"
                )
            else:
                measured = (
                    'Measured on Mule 4.9.9: \'["a"] contains "a" and false\' fails ("Cannot coerce String (a) to '
                    'Boolean"), and with a Boolean operand the result is wrong without an error'
                )
            shown = "replace ... with" if name == "with" else name
            call, after = ("a replace b with c", "d") if name == "with" else (f"a {name} b", "c")
            form = _parentheses(masked, position, f"({call}) {op} {after}", first=position not in second)
            message = (
                f"'{shown} ... {op}': in DataWeave the right operand of {name} runs to the end of the expression, "
                f"so it takes the '{op}' and what follows. {measured}. Put parentheses around the call: "
                f"{form}."
            )
            line = first + text.count("\n", 0, position)
            findings.append(Finding(CHECK, "error", message, file, line, rule="infix-precedence"))
        taken = reported | {operator for *_, operator in left}
        for position, _, op, operator in _negations(text):
            if operator in taken:
                continue  # the infix call beside it was reported
            message = (
                f"'not ... {op}': in DataWeave not takes everything up to the end of the expression, so this is "
                f"not (a {op} b). Measured on Mule 4.9.22: 'not true and false' is true, and '!true and false' is "
                f"false. Write !(a) {op} b, or not (a {op} b) when that is what you mean."
            )
            line = first + text.count("\n", 0, position)
            findings.append(Finding(CHECK, "error", message, file, line, rule="infix-precedence"))
        for position, literal, op, operator in _default_operators(text):
            if operator in taken:
                continue
            message = (
                f"'default {literal} {op}': in DataWeave default takes everything on its right, so the '{op}' and what "
                "follows belong to the fallback. Measured on Mule 4.9.22 with x = 5, without an error: 'x default 0 > "
                "1' and 'x default 0 + 1' are 5, not true and 6. Put parentheses around the default: "
                f"(a default {literal}) {op} b."
            )
            line = first + text.count("\n", 0, position)
            findings.append(Finding(CHECK, "error", message, file, line, rule="infix-precedence"))
    return findings


# "default" as an operator: not a key (default: ...), a selector (.default) or part of a longer name.
_DEFAULT = re.compile(r"(?<![\w.$@#])default\b(?!\s*:)")
# Where an operand chain of ++ and default starts, scanning backwards at one nesting level.
_CHAIN_STOPS = re.compile(
    r"(?:,|;|->|---|==|!=|<=|>=|=|(?<!:):(?!:)|<|>"
    r"|\b(?:if|else|and|or|not|var|fun|do|case|match|unless|otherwise|default)\b)$"
)
_LITERAL = re.compile(r"""\s*(?:"[^"]*"|'[^']*'|-?\d+(?:\.\d+)?|true|false|null)\s*$""")


def _bracketed(masked: str) -> bool:
    """The operand is one object or array literal, such as {k: 1} or [1, 2]."""
    text = masked.strip()
    if not text or text[0] not in "{[":
        return False
    depth = 0
    for index, char in enumerate(text):
        depth += char in "([{"
        depth -= char in ")]}"
        if depth == 0:
            return index == len(text) - 1
    return False


# The literal after a default, and the operator after it: the default takes both. With a coercion, such as
# default "0" as Number > 5, too.
_DEFAULT_LITERAL = re.compile(
    r"""\s*(?:"[^"]*"|'[^']*'|-?\d+(?:\.\d+)?\b|(?:true|false|null)\b|\[\s*\]|\{\s*\})(?:\s+as\s+\w+(?:\s*\{[^{}]*\})?)?"""
)
_AFTER_DEFAULT = re.compile(r"\s*(?P<op>==|!=|~=|<=|>=|<(?!<)|>(?!>)|(?:and|or)\b(?!\s*:)|\+(?!\+)|-(?![->])|\*|/)")
_NUMBER = re.compile(r"\s*-?\d")


def _default_operators(text: str) -> list[_Call]:
    """Each default with a literal that takes the operator after it, such as a default 0 > 1. Only what cannot be meant
    as the fallback: a default 60 * 1000, a default 1 * 60 * 1000 and a default 1 + sizeOf(b) are not reported, nor a
    default b == c."""
    masked, with_strings = mask(text), mask(text, keep_strings=True)
    found = []
    for match in _DEFAULT.finditer(masked):
        literal = _DEFAULT_LITERAL.match(with_strings, match.end())
        operator = _AFTER_DEFAULT.match(with_strings, literal.end()) if literal else None
        if not literal or not operator:
            continue
        op, value = operator.group("op"), literal.group(0).strip()
        number = _NUMBER.match(with_strings, operator.end())
        if (op in "+-" and value != "0" and not number) or (
            op in "*/" and (value not in ("0", "1") or (value == "1" and number))
        ):
            continue
        found.append((match.start(), value, op, operator.start("op")))
    return found


def _concat_defaults(text: str) -> list[tuple[int, str]]:
    """(position, operand) for each "a ++ b default c" whose ++ stands at the same level as the default."""
    masked, with_strings = mask(text), mask(text, keep_strings=True)
    found = []
    for match in _DEFAULT.finditer(masked):
        depth, index, plus = 0, match.start() - 1, -1
        while index >= 0:
            char = masked[index]
            if char in ")]}":
                depth += 1
            elif char in "([{":
                depth -= 1
                if depth < 0:
                    break
            elif depth == 0:
                if index > 0 and masked.startswith("++", index - 1):
                    plus = index + 1  # the last ++ before the default
                    break
                stop = _CHAIN_STOPS.search(masked[max(0, index - 12) : index + 1])
                after = masked[index + 1 : index + 2]
                if stop and stop.group(0) == ":" and after == ":":
                    stop = None  # a module path such as dw::core::Strings
                if stop and not (stop.group(0)[-1].isalpha() and (after.isalnum() or after in "_$")):
                    break  # a keyword counts only as a whole word
            index -= 1
        if plus < 0:
            continue
        operand = with_strings[plus : match.start()]
        if not operand.strip() or _LITERAL.fullmatch(operand) or _bracketed(masked[plus : match.start()]):
            continue  # a literal is never null: the default only guards errors there
        found.append((match.start(), " ".join(operand.split())))
    return found


def check_concat_default(configs: list[ConfigFile], project: Path) -> list[Finding]:
    """'"text" ++ x default y' without parentheses: the default takes the whole concatenation."""
    findings = []
    for file, text, first in _dataweave_sources(configs, project):
        for position, operand in _concat_defaults(text):
            shown = operand if len(operand) <= 60 else operand[:57] + "..."
            message = (
                f"'... ++ {shown} default ...': ++ and default group from left to right, so the default replaces "
                "the whole concatenation, and the text before ++ is lost when the operand is null. Measured on "
                'Mule 4.9.22: "a" ++ null default "d" is "d", not "ad". Write a ++ (b default c), or '
                "(a ++ b) default c when that is what you mean."
            )
            line = first + text.count("\n", 0, position)
            findings.append(Finding(CHECK, "warning", message, file, line, rule="concat-default"))
    return findings


# Parent error types, measured on Mule 4.9.9 with HTTP connector 1.11.1 (error.errorType.parentErrorType, and a
# handler for the parent placed first took the child). Every other HTTP: type measured has MULE:ANY as its parent.
# The last three were measured in the same way on Mule 4.9.22 (probe duplicates-and-loops).
ERROR_PARENTS = {
    "HTTP:UNAUTHORIZED": "HTTP:CLIENT_SECURITY",
    "HTTP:FORBIDDEN": "HTTP:CLIENT_SECURITY",
    "HTTP:CLIENT_SECURITY": "MULE:CLIENT_SECURITY",
    "MULE:CLIENT_SECURITY": "MULE:SECURITY",
    "HTTP:CONNECTIVITY": "MULE:CONNECTIVITY",
    "MULE:RETRY_EXHAUSTED": "MULE:CONNECTIVITY",
    "MULE:COMPOSITE_ROUTING": "MULE:ROUTING",
    "MULE:DUPLICATE_MESSAGE": "MULE:VALIDATION",
}


def _qualified(error_type: str) -> str:
    """A type without a namespace is a MULE: type (measured: CONNECTIVITY took HTTP:CONNECTIVITY)."""
    return error_type if ":" in error_type else f"MULE:{error_type}"


def _covering(error_type: str, covered: set[str]) -> str | None:
    """The type in covered that takes error_type: the type itself or one of its measured parents."""
    current: str | None = _qualified(error_type)
    while current is not None:
        if current in covered:
            return current
        current = ERROR_PARENTS.get(current)
    return None


def check_error_handlers(configs: list[ConfigFile]) -> list[Finding]:
    """Handlers that can never run because an earlier handler without a condition takes all of their errors."""
    findings = []
    for config in configs:
        for handlers in config.error_handlers:
            covered: set[str] = set()  # exact types of earlier handlers without a when condition
            catch_all: tuple[str, int, bool] | None = None  # earlier handler for every error: name, line, untyped
            for local, type_, conditional, line in handlers:
                types = {t.strip() for t in (type_ or "").split(",") if t.strip()}
                judged = local != "on-error" and not any("*" in t or "${" in t or "#[" in t for t in types)
                if judged and catch_all is not None:
                    reason = f"the {catch_all[0]} on line {catch_all[1]} has no condition and takes every error"
                    if catch_all[2]:
                        reason += " (Mule also stops the build: every handler but the last needs a type or a when)"
                elif judged and types and all(_covering(t, covered) for t in types):
                    takers = {t: _covering(t, covered) for t in sorted(types)}
                    reason = "earlier handlers without a condition already take " + ", ".join(
                        t if _qualified(t) == taker else f"{t} (through its parent {taker})"
                        for t, taker in takers.items()
                    )
                else:
                    reason = ""
                if reason:
                    findings.append(
                        Finding(
                            CHECK,
                            "error",
                            f"This {local} never runs: {reason}. A handler runs only for the first match from the "
                            "top. Move it above, give the earlier handler a when condition, or remove it.",
                            config.path,
                            line,
                            rule="unreachable-handler",
                            subject=f"{local} {type_ or ''}",
                        )
                    )
                if not judged or conditional:
                    continue
                if not types or types & ANY_TYPES:
                    catch_all = catch_all or (local, line, not types)
                covered |= {_qualified(t) for t in types}
    return findings


def check_error_mappings(configs: list[ConfigFile]) -> list[Finding]:
    """An error-mapping without sourceType, which maps every error of the operation, and one of an http:request that
    a last mapping for every error replaces."""
    findings = []
    for config in configs:
        replaced = {}  # line of the last mapping -> the mappings before it
        for mappings in config.request_mappings.values():
            last, line = mappings[-1]
            if len(mappings) > 1 and last.get("sourceType", "").strip().upper() in ("", "ANY", "MULE:ANY"):
                replaced[line] = mappings[:-1]
                sources = " and ".join(
                    attributes.get("sourceType", "").strip() or "ANY" for attributes, _ in mappings[:-1]
                )
                every = last.get("targetType") or "its target type"
                message = (
                    f"On an http:request, this last error-mapping takes every real error, also {sources}: they arrive "
                    f"as {every}, not as the type mapped before (measured on Mule 4.9.22 with HTTP connectors 1.11.1 "
                    "and 1.12.4). An error that MUnit mocks gets the specific type, so the tests pass. Remove this "
                    "mapping and map each type you need, such as HTTP:CONNECTIVITY and HTTP:TIMEOUT, or put the "
                    "request in a try whose on-error-propagate handlers, the specific type first, raise your errors."
                )
                findings.append(Finding(CHECK, "error", message, config.path, line, rule="error-mapping-lost"))
        for source, target, line, operation in config.error_mappings:
            if (source is not None and source.strip()) or line in replaced:
                continue
            if operation == VALIDATION:
                continue  # a validation operation makes no connection, so no connectivity or timeout error
            mapped = target or "its target type"
            message = (
                f"This error-mapping has no sourceType, so every error of the operation becomes {mapped}, "
                "including connectivity and timeout errors (measured on Mule 4.9.9: mocked HTTP:CONNECTIVITY and "
                "HTTP:TIMEOUT both arrived as the target type). Set sourceType to the error you mean, such as "
                'HTTP:NOT_FOUND, or write sourceType="ANY" when every error should be mapped.'
            )
            findings.append(Finding(CHECK, "warning", message, config.path, line, rule="error-mapping-any"))
    return findings


def check_json_texts(configs: list[ConfigFile]) -> list[Finding]:
    """A value to send that is only write(..., "application/json"), so the receiver gets a JSON string."""
    findings = []
    for config in configs:
        for element, output, line in config.json_texts:
            sent = not element.endswith("set-payload")
            named = "no output directive" if output == "no output" else f"{output!r}"
            message = (
                f"{element} holds only write(..., 'application/json') and {named}. Mule writes that text "
                'as JSON once more: a JSON string in quotes is sent, such as "{\\"id\\": 1}", not the object (measured '
                f"on Mule 4.9.22){'' if sent else ', also in the response of an http:listener'}. A test that mocks the "
                "receiver does not show it. Give the value itself: #[output application/json --- payload]."
            )
            findings.append(
                Finding(
                    CHECK, "error" if sent else "warning", message, config.path, line, rule="json-text", subject=element
                )
            )
    return findings


def check_http_protocols(configs: list[ConfigFile], values: dict[str, set[str]]) -> list[Finding]:
    """A protocol property whose value the HTTP connector does not take. The schema refuses such a fixed value."""
    findings = []
    for config in configs:
        for element, key, line in config.http_protocols:
            for value in sorted(values.get(key, set())):
                if value in ("HTTP", "HTTPS") or "${" in value or value.startswith("!["):
                    continue
                right = value.strip().upper()
                fix = f"Write {right}" if right in ("HTTP", "HTTPS") else "Use HTTP or HTTPS"
                message = (
                    f"protocol on http:{element} reads ${{{key}}}, which the project sets to {value!r}. The "
                    "connector takes only HTTP and HTTPS, in capital letters, so the application does not start "
                    f"(\"Could not transform simple value '{value}' to type 'Protocol'\", measured on Mule 4.9.22). "
                    f"MUnit shows it only when it starts this configuration. {fix} there."
                )
                findings.append(
                    Finding(CHECK, "error", message, config.path, line, rule="http-protocol", subject=f"{key} {value}")
                )
    return findings


def check_soap_addresses(configs: list[ConfigFile], values: dict[str, set[str]]) -> list[Finding]:
    """An address of the Web Service Consumer whose scheme is not in small letters."""
    findings = []
    for config in configs:
        for address, line in config.soap_addresses:
            first = PLACEHOLDER.match(address)
            starts = sorted(values.get(first.group(1), set())) if first else [""]
            rest = address[first.end() :] if first else address
            schemes = {m.group(1) for start in starts if (m := re.match(r"(https?)://", start + rest, re.IGNORECASE))}
            for scheme in sorted(s for s in schemes if s != s.lower()):
                source = f" (from ${{{first.group(1)}}})" if first else ""
                message = (
                    f"The address of this wsc:connection starts with {scheme}://{source}. With capital letters in the "
                    "scheme every wsc:consume fails with MULE:UNKNOWN, and nothing is sent (measured on Mule 4.9.22 "
                    f"with connector 2.2.6). A mocked test does not show it. Write {scheme.lower()}://; protocol of an "
                    "HTTP connection needs capital letters, so do not use one property for both."
                )
                findings.append(
                    Finding(CHECK, "error", message, config.path, line, rule="wsc-address", subject=address)
                )
    return findings


def check_null_defaults(configs: list[ConfigFile]) -> list[Finding]:
    """An os:default-value that is null, which the Object Store takes as no default at all."""
    message = (
        "This os:default-value is null, and the Object Store takes that as no default: os:retrieve raises "
        "OS:KEY_NOT_FOUND for a key that is not there, such as on the first run (measured on Mule 4.9.22 with "
        "connector 1.3.4). Give a value that is not null and test for it, such as #[''] with isEmpty(vars.x), or "
        "handle OS:KEY_NOT_FOUND."
    )
    return [
        Finding(CHECK, "warning", message, config.path, line, rule="store-default-null")
        for config in configs
        for line in config.null_defaults
    ]


def check_team_file(project: Path) -> list[Finding]:
    """A team file that cannot be read: the rules that follow its settings then use the defaults or stay silent."""
    problem = conventions.team_file_problem(project)
    return [Finding(CHECK, "warning", *problem, rule="conventions-invalid")] if problem else []


def team_error_namespaces(project: Path) -> set[str] | None:
    """errors.custom-namespace in upper case, only when the team's conventions file sets it."""
    try:
        result = conventions.effective(project)
    except conventions.ConventionsError:
        return None  # check_team_file reports it
    if "errors.custom-namespace" not in result["team_keys"]:
        return None  # the default APP is the namespace for new types, not a rule for the existing ones
    value = result["conventions"]["errors"]["custom-namespace"]
    return {name.upper() for name in ([value] if isinstance(value, str) else value)}


def _fixed_type(error_type: str | None) -> tuple[str, str] | None:
    """(namespace, identifier) of a written error type; None for a placeholder or an expression."""
    text = (error_type or "").strip()
    if not text or "${" in text or "#[" in text:
        return None
    namespace, _, identifier = text.rpartition(":")
    return namespace, identifier


def check_error_types(configs: list[ConfigFile], namespaces: set[str] | None) -> list[Finding]:
    """An error type whose identifier has lower-case letters, and a custom type outside the team's namespaces."""
    findings = []
    for config in configs:
        if "!/" in config.path:
            continue  # a file from a dependency jar
        defined: list[tuple[str, str | None, int]] = [("raise-error", t, line) for t, line in config.raised_errors]
        defined += [("error-mapping", target, line) for _, target, line, _ in config.error_mappings]
        for element, type_, line in defined:
            parts = _fixed_type(type_)
            if parts is None:
                continue
            namespace, identifier = parts
            if element == "raise-error" and identifier != identifier.upper():
                fixed = f"{namespace.upper()}:{identifier.upper()}" if namespace else identifier.upper()
                message = (
                    f'raise-error type="{type_}": Mule stops the start with "Could not find error \'{type_}\'" '
                    "(measured on Mule 4.9.22). It keeps error types in upper case: an error-mapping target or a "
                    f"namespace in lower case is changed to upper case, a raise-error identifier is not. Write "
                    f"{fixed}, and the same in the handlers that name it."
                )
                findings.append(Finding(CHECK, "error", message, config.path, line, rule="error-type-case"))
            if namespaces is None or not namespace or namespace.upper() == "MULE" or namespace.upper() in namespaces:
                continue
            allowed = ", ".join(sorted(namespaces))
            message = (
                f"This {element} defines the error type {namespace.upper()}:{identifier.upper()}, but the team's "
                f"conventions name {allowed} for the application's own error types (errors.custom-namespace). "
                "Move the type to one of them, also in the handlers and tests that name it, or add "
                f"{namespace.upper()} to errors.custom-namespace in mule-conventions.yaml."
            )
            subject = f"{element} {type_}"
            findings.append(
                Finding(CHECK, "warning", message, config.path, line, rule="error-namespace", subject=subject)
            )
        for handlers in config.error_handlers:
            for local, type_, _, line in handlers:
                # The commas of an expression separate no types.
                for listed in (type_ or "").split(",") if "#[" not in (type_ or "") else []:
                    parts = _fixed_type(listed)
                    if parts is None or parts[1] == parts[1].upper():
                        continue
                    fixed = f"{parts[0].upper()}:{parts[1].upper()}" if parts[0] else parts[1].upper()
                    message = (
                        f"This {local} names {listed.strip()}, which never matches: Mule keeps error types in upper "
                        f"case, and a handler for APP:upper did not take APP:UPPER (measured on Mule 4.9.22). "
                        f"Write {fixed}."
                    )
                    findings.append(Finding(CHECK, "warning", message, config.path, line, rule="error-type-case"))
    return findings


def check_bare_expressions(configs: list[ConfigFile]) -> list[Finding]:
    """An attribute whose value looks like an expression, such as vars.id, but has no #[ ], so it is plain text."""
    findings = []
    for config in configs:
        if "!/" in config.path:
            continue  # a file from a dependency jar
        for element, attribute, value, line in config.bare_expressions:
            shown = f'{element} {attribute}="{value}"' if attribute else f"The text {value} of {element}"
            fix = f'{attribute}="#[{value}]"' if attribute else f"#[{value}]"
            message = (
                f'{shown} has no #[ ], so Mule takes it as the text "{value}", not as the '
                'value it names (measured on Mule 4.9.22: correlationId="vars.myId" sent the text vars.myId). '
                f"Write {fix}."
            )
            findings.append(Finding(CHECK, "warning", message, config.path, line, rule="expression-brackets"))
    return findings


# A check of the status code for 401 with a number, such as attributes.statusCode == 401 or [401, 403] contains ...
_STATUS_401 = re.compile(rf"attributes(?:\s*\.\s*statusCode|{_selector('statusCode')})")
_NUMBER_401 = re.compile(r"(?<![\w'\"])401(?![\w'\"])")


def check_refresh_rules(configs: list[ConfigFile]) -> list[Finding]:
    """A refreshTokenWhen of an OAuth grant that is always true, reads the body, or is not true for a 401."""
    findings = []
    for config in configs:
        if "!/" in config.path:
            continue  # a file from a dependency jar
        for rule, line in config.refresh_rules:
            text = rule.strip()
            if not text or "${" in text:
                continue  # a property: its value is not judged
            expression = text[2:-1] if text.startswith("#[") and text.endswith("]") else text
            masked, with_strings = mask(expression), mask(expression, keep_strings=True)
            if masked.strip() == "true":
                problem = (
                    "is always true, so the module fetches a new token for every request and sends each request "
                    "twice, also one that got a 200"
                )
            elif re.search(r"\bpayload\b", masked):
                problem = (
                    "reads the body: on a 401 with an empty body it failed with MULE:EXPRESSION, and on a 401 whose "
                    "body does not match it is false, and then the request got no response and no error"
                )
            elif not (
                any(masked[match.start()] != " " for match in _STATUS_401.finditer(with_strings))
                and _NUMBER_401.search(masked)
            ):
                problem = (
                    "is not true for a 401 (it needs attributes.statusCode compared with the number 401). Then the "
                    "module fetched a new token and left the http:request without a response and without an error, "
                    "also after its responseTimeout"
                )
            else:
                continue
            message = (
                f'refreshTokenWhen="{text}" {problem} (measured on Mule 4.9.22 with OAuth module 1.1.32). Leave '
                "the attribute out, so that a 401 or 403 refreshes the token, or write "
                'refreshTokenWhen="#[attributes.statusCode == 401]".'
            )
            findings.append(Finding(CHECK, "warning", message, config.path, line, rule="oauth-refresh-condition"))
    return findings


# DataWeave string literals: in single quotes (group 1) or double quotes (group 2).
_DW_STRING = re.compile(r"'((?:\\.|[^'\\])*)'|\"((?:\\.|[^\"\\])*)\"", re.DOTALL)


# SQL text after which a value stands: a comparison, LIKE, BETWEEN, or a place in the list of IN or VALUES. Not in the
# query of IN (SELECT ...), whose table or columns can be a name.
_SQL_VALUE_PLACE = re.compile(
    r"(?:[=<>]|\bLIKE|\bBETWEEN|\b(?:IN|VALUES)\s*\((?!\s*(?:SELECT|WITH)\b)(?:[^()]|\([^()]*\))*)\s*\Z",
    re.IGNORECASE | re.DOTALL,
)
# Interpolated code that gives no value of a caller: names of parameters (':p$(i)' or '?'), a number, a property.
_NO_SQL_VALUE = re.compile(
    r"""["'][:?]|placeholder|\bas\s+Number\b(?:\s*\{[^{}]*\})?(?:\s+default\s+-?\d+)?\s*\Z"""
    r"""|\A\s*(?:Mule::)?p\(\s*(?:'[^']*'|"[^"]*")\s*\)\s*\Z""",
    re.IGNORECASE,
)


def _interpolations(expression: str) -> Iterator[tuple[bool, str, str, str]]:
    """Each $(...) in a string of the expression that builds SQL: whether it stands inside an SQL quote (\\' in a
    DataWeave string in single quotes, ' in one in double quotes), the SQL text before it (at most 500 characters,
    without the content of quotes and of other interpolations), its code, and the text after it."""
    index = 0
    while index < len(expression):
        opening = expression[index]
        index += 1
        if opening not in "'\"":
            continue
        quote, quoted, before = "\\'" if opening == "'" else "'", False, ""
        while index < len(expression) and not expression.startswith(opening, index):
            if expression.startswith("$(", index):
                start = index + 2
                index = _end_of_code(expression, start)
                yield quoted, before[-500:], expression[start:index], expression[index + 1 : index + 2]
                before += "" if quoted else "0"
                index += 1
            elif expression.startswith(quote, index):
                quoted, index, before = not quoted, index + len(quote), before + "'"
            else:
                step = 2 if expression[index] == "\\" else 1
                before += "" if quoted else expression[index : index + step].replace("\\n", " ")
                index += step
        index += 1


def _end_of_code(expression: str, index: int) -> int:
    """The position of the bracket that closes an interpolation whose code starts at index."""
    depth = 1
    while index < len(expression):
        string = _DW_STRING.match(expression, index)
        if string:
            index = string.end()
            continue
        depth += {"(": 1, ")": -1}.get(expression[index], 0)
        if depth == 0:
            return index
        index += 1
    return index


def _interpolated_value(expression: str) -> str:
    """How the expression puts a value into the SQL text with $(...), or an empty text."""
    for quoted, before, code, after in _interpolations(expression):
        if quoted:
            return "puts a value into the SQL text inside quotes with $(...)"
        name = after == "." or after == "_" or after.isalnum()  # a part of a name, such as $(vars.schema).orders
        if not name and _SQL_VALUE_PLACE.search(before) and not _NO_SQL_VALUE.search(code):
            return "puts a value into the SQL text with $(...)"
    return ""


def _only_literals(expression: str) -> bool:
    """Whether an SQL text is put together only from texts of the expression itself and properties."""
    masked = mask(expression)
    rest = PROPERTY_CALL.sub(
        "", mask(expression[masked.rfind("---") + 3 if "---" in masked else 0 :], keep_strings=True)
    )
    code = mask(rest)
    while True:  # a condition chooses between two such texts, and does not reach the SQL text
        found = re.search(r"\bif\s*\(", code)
        if not found:
            break
        code = code[: found.start()] + code[_end_of_code(code, found.end()) + 1 :]
    return not re.sub(r"\+\+|\belse\b|[\s()]", "", code)


_WHOLE_VALUE = re.compile(r"#\[\s*(?:payload|vars\.[A-Za-z_][\w.]*)\s*\]")


def check_sql_texts(configs: list[ConfigFile]) -> list[Finding]:
    """SQL text of a db operation that carries values instead of input parameters."""
    findings = []
    for config in configs:
        if "!/" in config.path:
            continue  # a file from a dependency jar
        for body, line in config.sql_texts:
            text = body.strip()
            if _WHOLE_VALUE.fullmatch(text):
                problem = "is only a value, so the whole statement is built somewhere else from data"
            elif text.startswith("#[") and text.endswith("]"):
                expression = text[2:-1]
                problem = _interpolated_value(expression)
                if not problem and "++" in mask(expression) and not _only_literals(expression):
                    problem = "is built with ++"
                if not problem:
                    continue  # another interpolation, such as the name of a table, is a dynamic query
            elif "#[" in text:
                problem = "has an expression inside the SQL text"
            else:
                continue
            message = (
                f"This db:sql {problem}. Values in the SQL text allow SQL injection and break on a quote character; "
                "the Database Connector documentation says to pass them as input parameters. Write :name in the SQL "
                "and give the value in db:input-parameters, such as #[{name: vars.name}]."
            )
            findings.append(Finding(CHECK, "warning", message, config.path, line, rule="sql-from-values"))
    return findings


# The short time zone IDs that Java knows (TimeZone.getAvailableIDs of JDK 17.0.21, IDs of 2 to 5 letters).
JAVA_SHORT_ZONES = frozenset(
    {
        "CET",
        "Cuba",
        "EET",
        "Egypt",
        "Eire",
        "GB",
        "GMT",
        "Iran",
        "Japan",
        "Libya",
        "MET",
        "NZ",
        "PRC",
        "ROK",
        "UCT",
        "UTC",
        "WET",
        "Zulu",
        "EST",
        "HST",
        "MST",
        "ACT",
        "AET",
        "AGT",
        "ART",
        "AST",
        "BET",
        "BST",
        "CAT",
        "CNT",
        "CST",
        "CTT",
        "EAT",
        "ECT",
        "IET",
        "IST",
        "JST",
        "MIT",
        "NET",
        "NST",
        "PLT",
        "PNT",
        "PRT",
        "PST",
        "SST",
        "VST",
    }
)
# Short IDs that Java reads in another way than many people expect (measured with JDK 17.0.21).
MISREAD_ZONES = {
    "EST": "a fixed UTC-05:00 without daylight saving time",
    "MST": "a fixed UTC-07:00 without daylight saving time",
    "HST": "a fixed UTC-10:00 without daylight saving time",
    "IST": "India, UTC+05:30",
    "BST": "Bangladesh, UTC+06:00, not British Summer Time",
}


# Java 17 knows this name of 2022 (measured with 17.0.21), and older time zone data has only the similar Europe/Kiev.
RENAMED_ZONE = "Europe/Kyiv"


@functools.cache
def _zones() -> frozenset[str]:
    """The region IDs of this computer; empty where Python has no time zone data, as on some Windows computers."""
    return frozenset(zoneinfo.available_timezones())


def _unknown_zone(zone: str) -> str:
    """Why Java reads this ID as GMT, for the message; empty when it knows the ID or this check cannot tell."""
    offset = re.fullmatch(r"(?:UTC?|Z)?([+-]?\d{1,2})(?::?(\d{2}))?", zone)
    if offset:
        hours, minutes = int(offset.group(1)), offset.group(2) or "00"
        return f" (an offset is written GMT{hours:+d}{'' if minutes == '00' else ':' + minutes})" if hours else ""
    if "/" not in zone or zone in _zones() or zone == RENAMED_ZONE or zone.startswith("SystemV/"):
        return ""
    # A name that is not similar to a known one can be newer than the time zone data of this computer.
    similar = min(((edits(zone.lower(), known.lower()), known) for known in _zones()), default=(9, ""))
    return f" (it knows {similar[1]})" if similar[0] <= 2 else ""


def check_cron_zones(configs: list[ConfigFile], values: dict[str, set[str]]) -> list[Finding]:
    """A cron timeZone that Java does not know (the scheduler then runs in GMT) or reads in another way."""
    findings = []
    for config in configs:
        if "!/" in config.path:
            continue  # a file from a dependency jar
        for zone, line in config.cron_zones:
            key = PLACEHOLDER.fullmatch(zone)
            candidates = sorted(values.get(key.group(1), set())) if key else [zone]
            for candidate in candidates:
                shown = f"{zone} ({candidate})" if key else zone
                if candidate in MISREAD_ZONES:
                    problem = f"is {MISREAD_ZONES[candidate]}"
                elif re.fullmatch(r"[A-Za-z]{2,5}", candidate) and candidate not in JAVA_SHORT_ZONES:
                    problem = (
                        "is not a time zone that Java knows, so the scheduler runs in GMT; Mule only logs "
                        '"Configured timezone ... is invalid"'
                    )
                elif _unknown_zone(candidate):
                    problem = (
                        f"is not a time zone that Java knows{_unknown_zone(candidate)}, so the scheduler runs in GMT; "
                        'Mule only logs "Configured timezone ... is invalid"'
                    )
                else:
                    continue
                message = (
                    f"The cron timeZone {shown} {problem} (Mule 4.9.22 passes it to java.util.TimeZone; read from "
                    "the runtime and measured with JDK 17). Use a region ID such as Europe/Amsterdam or "
                    "America/New_York, or UTC."
                )
                findings.append(Finding(CHECK, "warning", message, config.path, line, rule="cron-time-zone"))
    return findings


def _has_spec_dependency(project: Path) -> bool:
    """Whether the POM or a local parent declares a dependency with an API specification classifier."""
    for root in pom_chain(project / "pom.xml", local_repository(project)):
        ns = root.tag[: root.tag.index("}") + 1] if root.tag.startswith("{") else ""
        for dependency in root.iter(f"{ns}dependency"):
            if (dependency.findtext(f"{ns}classifier") or "").strip().lower() in SPEC_CLASSIFIERS:
                return True
    return False


def check_schema_files(configs: list[ConfigFile], project: Path, values: dict[str, set[str]]) -> list[Finding]:
    """A validate-schema operation that names a schema file the application does not hold."""
    resources = project / "src" / "main" / "resources"
    entries: set[str] | None = None  # entry names of the dependency jars, read once when needed
    # A specification archive (in the POM or a parent) or a parent POM that is not local can hold the schema, so
    # a file that is not found is reported only when neither is the case. A classpath: prefix is always reported.
    unknown_source = missing_parent(project) is not None or _has_spec_dependency(project)
    findings = []
    for config in configs:
        if "!/" in config.path:
            continue  # a file from a dependency jar
        for element, value, line in config.schema_files:
            if value.startswith("#["):
                continue
            key = PLACEHOLDER.fullmatch(value)
            candidates = sorted(values.get(key.group(1), set())) if key else [value]
            error = "JSON:SCHEMA_NOT_FOUND" if element.startswith("json:") else "XML-MODULE:INVALID_SCHEMA"
            for candidate in candidates:
                shown = f"{value} ({candidate})" if key else value
                names = [n.strip() for n in candidate.split(",")] if element.startswith("xml-module:") else [candidate]
                for name in names:
                    name = name.replace("\\", "/")  # a Windows separator: looked up as "/" (not measured for schemas)
                    if not name or "${" in name or re.match(r"(?:https?|file):", name, re.IGNORECASE):
                        continue
                    if name.lower().startswith("classpath:"):
                        problem = (
                            "starts with classpath:, which the module does not read as a class path: measured, "
                            f"the operation raised {error}. Write the path relative to src/main/resources, such as "
                            f"{name.split(':', 1)[1].lstrip('/')}"
                        )
                    else:
                        relative = name.lstrip("/")
                        if (resources / relative).is_file():
                            continue
                        if entries is None:
                            entries = set()
                            for jar in dependency_jars(project):
                                with contextlib.suppress(OSError, zipfile.BadZipFile), zipfile.ZipFile(jar) as archive:
                                    entries.update(archive.namelist())
                        if relative in entries or unknown_source:
                            continue  # in a dependency jar, or perhaps in an API specification archive
                        problem = (
                            "is not in src/main/resources or in a dependency jar. The application "
                            f"still starts, also with every flow initialised; the operation raises {error} when it "
                            "runs (measured)"
                        )
                    label = f"{shown}, file {name}," if name != candidate else shown
                    message = f"The {element} schema {label} {problem}."
                    findings.append(Finding(CHECK, "warning", message, config.path, line, rule="schema-file"))
    return findings


# A logger message that writes the whole message, its attributes or its HTTP headers.
WHOLE_LOGGED = re.compile(r"#\[\s*(?:message|attributes|attributes\.headers|attributes\.queryParams)\s*\]")
QUIET_LEVELS = {"DEBUG", "TRACE"}


def check_loggers(configs: list[ConfigFile]) -> list[Finding]:
    """Core loggers that write secrets, or whole attributes or messages at INFO and above."""
    findings = []
    for config in configs:
        if "!/" in config.path:
            continue  # a file from a dependency jar
        for message, level, line in config.loggers:
            if message is not None and logs_secret(message):
                text = (
                    "This logger writes a secure property: the log gets its value in clear text. Log that the value "
                    "is set, never the value."
                )
                findings.append(Finding(CHECK, "warning", text, config.path, line, rule="logger-secret"))
            if level in QUIET_LEVELS:
                continue
            if message is None or WHOLE_LOGGED.fullmatch(message.strip()) or logs_attributes(message):
                what = (
                    "has no message, so it writes the whole message" if message is None else f"writes {message.strip()}"
                )
                text = (
                    f"This {level} logger {what}. Measured on Mule 4.9.22 with HTTP connector 1.11.1: the text of "
                    "HTTP attributes masks Authorization, Proxy-Authorization and client_secret, but shows other API "
                    "key headers, cookies and query parameters, and the headers written as JSON show every value. Log "
                    "the fields you need."
                )
                findings.append(
                    Finding(CHECK, "warning", text, config.path, line, rule="logger-attributes", subject=what)
                )
    return findings


def check_cache_invalidations(configs: list[ConfigFile], external: list[str]) -> list[Finding]:
    """An ee:invalidate-cache or ee:invalidate-key whose caching strategy no ee:cache of the project uses."""
    if external:
        return []  # a file this check cannot read can hold the cache scope
    used = {name for config in configs for name in config.cache_strategies}
    if any("${" in name for name in used):
        return []  # a cache scope whose strategy comes from a property can use any of them
    findings = []
    for config in configs:
        if "!/" in config.path:
            continue  # a file from a dependency jar
        for element, strategy, line in config.cache_invalidations:
            if strategy in used or "${" in strategy:
                continue
            message = (
                f'{element} names the caching strategy "{strategy}", which no ee:cache uses, so it removes nothing '
                "from the cache that the flows read (measured on Mule 4.9.22: invalidating another strategy left "
                "the entry). Name the strategy of the ee:cache whose entries must go."
            )
            findings.append(Finding(CHECK, "warning", message, config.path, line, rule="cache-invalidate-strategy"))
    return findings


def check_variable_names(configs: list[ConfigFile]) -> list[Finding]:
    """A set-variable whose variableName has a space inside, so vars.name never finds it."""
    findings = []
    for config in configs:
        if "!/" in config.path:
            continue  # a file from a dependency jar
        for element, name, line in config.spaced_variables:
            words = name.split()
            message = (
                f'{element} variableName="{name}" has a space inside the name. Only vars."{name.strip()}" reads it, '
                f"and vars.{words[-1]} stays null (measured on Mule 4.9.22; spaces at the start and the end are "
                "removed). Remove the space, or read the variable with the same name."
            )
            findings.append(Finding(CHECK, "warning", message, config.path, line, rule="variable-name-space"))
    return findings


def check_concurrency(configs: list[ConfigFile]) -> list[Finding]:
    """A parallel-foreach without maxConcurrency that calls out, and a scheduler whose runs can overlap."""
    findings = []
    for config in configs:
        for line in config.unbounded_parallel:
            message = (
                "This parallel-foreach has no maxConcurrency, so it starts every item at once (measured on Mule "
                "4.9.9: three items of 400 ms ended together in about 415 ms), and a large collection opens as many "
                "calls at the same time. Set maxConcurrency to what the called system can take."
            )
            findings.append(Finding(CHECK, "warning", message, config.path, line, rule="parallel-unbounded"))
        for line in config.overlapping_schedulers:
            message = (
                'This scheduler has no disallowConcurrentExecution="true", so a new run starts while the previous '
                "one still runs (measured on Mule 4.9.22: runs of 600 ms every 100 ms overlapped). Set it unless "
                "runs may overlap."
            )
            findings.append(Finding(CHECK, "warning", message, config.path, line, rule="scheduler-overlap"))
    return findings


def check_autodiscovery(configs: list[ConfigFile], unreadable: list[str]) -> list[Finding]:
    """An api-gateway:autodiscovery whose flowRef names no flow, or a flow without an http:listener source.

    configs include the files imported from dependency jars, which can hold the flow; a flowRef that names no
    flow is not reported when an imported file could not be read.
    """
    flows: dict[str, tuple[str, bool]] = {}
    for config in configs:
        for name, flow in config.flows.items():
            flows.setdefault(name, flow)
    findings = []
    for config in configs:
        if "!/" in config.path:
            continue  # a file from a dependency jar only supplies flows
        for target, line in config.autodiscoveries:
            if not target or "${" in target or "#[" in target:
                continue
            if target not in flows and unreadable:
                continue
            if target not in flows or flows[target][0] == "sub-flow":
                named = "no flow in the project files" if target not in flows else "a sub-flow"
                message = (
                    f"flowRef '{target}' names {named}. With every flow initialised, as in a deployment, the "
                    "application does not start (measured on Mule 4.9.22); an MUnit run without --check-all-flows "
                    "passes. Name the flow whose source is the API's http:listener."
                )
            elif not flows[target][1]:
                message = (
                    f"flowRef '{target}' names a flow without an http:listener source. API Manager enforces policies "
                    "only on a flow with an HTTP Listener (MuleSoft documentation), and the application starts "
                    "without an error (measured on Mule 4.9.22). Name the flow whose source is the API's "
                    "http:listener."
                )
            else:
                continue
            findings.append(Finding(CHECK, "error", message, config.path, line, rule="autodiscovery-flow"))
    return findings


# Milliseconds per unit of java.util.concurrent.TimeUnit, the unit of maximumPollingInterval.
TIME_UNITS = {
    "NANOSECONDS": 1e-6,
    "MICROSECONDS": 1e-3,
    "MILLISECONDS": 1,
    "SECONDS": 1000,
    "MINUTES": 60_000,
    "HOURS": 3_600_000,
    "DAYS": 86_400_000,
}


def _numbers(value: str | None, values: dict[str, set[str]]) -> list[float]:
    """The numbers a value can be: itself, or each value the property files give a ${key}; [] when unknown."""
    if value is None:
        return []
    text = value.strip()
    match = re.fullmatch(r"\$\{([^}]+)\}", text)
    candidates = values.get(match.group(1), set()) if match else {text}
    return [float(c) for c in candidates if re.fullmatch(r"\d+(?:\.\d+)?", c.strip())]


def _request_timeouts(
    config_ref: str | None,
    timeout: str | None,
    known: dict[str, str | None],
    default: str | None,
    values: dict[str, set[str]],
) -> list[str | None] | None:
    """The responseTimeout that applies to an http:request for each configuration it can use; None when its
    configuration is not in the project (a library's, or a ${...} that no property file resolves)."""
    if config_ref is None:
        return [timeout or default]  # a request with a url and no configuration
    whole = re.fullmatch(r"\$\{([^}]+)\}", config_ref.strip())
    names = sorted(values.get(whole.group(1).strip(), set())) if whole else [config_ref]
    if not names or any(name not in known for name in names):
        return None
    return [timeout or known[name] or default for name in names]


def check_kafka_poll_timeouts(configs: list[ConfigFile], values: dict[str, set[str]]) -> list[Finding]:
    """An http:request reached from a Kafka listener's flow whose responseTimeout is longer than the consumer's
    maximumPollingInterval: one slow record then removes the consumer from the group. Calls inside async do not
    hold the listener and are left out. Values from property files are compared across environments: the longest
    timeout against the shortest interval."""
    consumers: dict[str, tuple[str | None, str | None]] = {}
    known: dict[str, str | None] = {}
    default = None
    requests: dict[str, list[tuple[str, tuple[str | None, str | None, int, bool]]]] = {}
    calls: dict[str, list[tuple[str, bool]]] = {}
    for config in configs:
        consumers.update(config.kafka_consumers)
        default = default or config.default_response_timeout
        for name in config.request_configs:
            known[name] = config.request_timeouts.get(name)
        for name, found in config.flow_requests.items():
            requests.setdefault(name, []).extend((config.path, request) for request in found)
        for name, called in config.flow_calls.items():
            calls.setdefault(name, []).extend(called)
    findings = []
    for config in configs:
        if "!/" in config.path:
            continue  # a file from a dependency jar only supplies configurations
        for flow, config_ref, interval, unit, line in config.kafka_sources:
            if interval is None and config_ref not in consumers:
                continue  # the consumer configuration is not in the project: its interval is unknown
            connection = consumers.get(config_ref, (None, None))
            # The interval and its unit come together, from the listener or from the connection.
            chosen, chosen_unit = (interval, unit) if interval is not None else connection
            interval_values = _numbers(chosen or "60", values)
            scale = TIME_UNITS.get((chosen_unit or "SECONDS").strip().upper())
            if not interval_values or scale is None:
                continue
            limit = min(interval_values) * scale
            seen, pending, reached = set(), [flow], []
            while pending:  # the flow and every flow it calls outside async, by name
                name = pending.pop()
                if name in seen or "#[" in name:
                    continue
                seen.add(name)
                reached += [(file, request) for file, request in requests.get(name, []) if not request[3]]
                pending += [called for called, inside_async in calls.get(name, []) if not inside_async]
            for file, (request_config, timeout, request_line, _) in reached:
                options = _request_timeouts(request_config, timeout, known, default, values) or []
                waits = [n for value in options for n in _numbers(value, values)]
                if not waits or max(waits) <= limit:
                    continue
                message = (
                    f"This http:request, reached from the Kafka listener of flow '{flow}' ({config.path}:{line}), "
                    f"can wait {max(waits) / 1000:g} s (responseTimeout), longer than the consumer's "
                    f"maximumPollingInterval of {limit / 1000:g} s. When the records of one poll take longer, the "
                    "consumer is removed from the group, the commit fails and the record comes again (measured with "
                    "Kafka connector 4.12.2). Lower the timeout or raise maximumPollingInterval, and make the "
                    "processing safe to repeat."
                )
                findings.append(
                    Finding(CHECK, "warning", message, file, request_line, rule="kafka-poll-timeout", subject=flow)
                )
    return findings


def check_redirects(configs: list[ConfigFile], values: dict[str, set[str]] | None = None) -> list[Finding]:
    """An http:request that carries credentials and follows redirects, so a redirect sends them to another host.

    values holds what the property files set each key to: a config-ref="${key}" can name each of them.
    Requests that only take over the credentials and the redirect setting of one configuration share one finding,
    at the first of them, because one change on the configuration fixes them all.
    """
    request_configs = {name: value for config in configs for name, value in config.request_configs.items()}
    credential_variables = {name for config in configs for name in config.credential_variables}
    findings = []
    shared: dict[str, tuple[Finding, dict[str, list[int]]]] = {}  # config-ref: its finding, its other requests
    for config in configs:
        for reference, follow, inline, line, variable in config.requests:
            whole = PLACEHOLDER.fullmatch((reference or "").strip())
            names = sorted((values or {}).get(whole.group(1).strip(), set())) if whole else []
            from_variable = variable in credential_variables
            leaking: list[str] = []  # configurations through which the request sends credentials
            defaults = []  # whether each of them follows redirects only by default
            for name in names or [reference or ""]:  # an unknown name counts like a literal unknown config-ref
                from_config, config_follow, _ = request_configs.get(name, (False, None, 0))
                if not (inline or from_variable or from_config):
                    continue
                effective = follow if follow is not None else config_follow
                dynamic = effective is not None and ("${" in effective or "#[" in effective)
                if dynamic or (effective is not None and effective.strip().lower() == "false"):
                    continue
                if from_config:
                    leaking.append(name)
                defaults.append(effective is None)
            if not defaults:
                continue
            by_config = bool(reference) and follow is None and not (inline or from_variable)
            if by_config and reference in shared:
                shared[reference][1].setdefault(config.path, []).append(line)
                shared[reference][0].keys.append((config.path, reference, line))
                continue
            if inline:
                source = "its headers"
            elif from_variable:
                source = f"the variable {variable} in its headers"
            elif whole and reference not in leaking:
                source = f"its configuration {reference}, which the property files set to {', '.join(leaking)}"
            else:
                source = f"its configuration {reference}"
            how = " (the default)" if all(defaults) else ""
            message = (
                f"This http:request sends credentials from {source} and follows redirects{how}, so a "
                "redirect to another host receives them too (measured on Mule 4.9.9 with HTTP connector 1.11.1: a 302 "
                "to another host got the Authorization header of an inline header, a default-header, preemptive "
                'basic authentication and an OAuth client-credentials token). Set followRedirects="false" on the '
                "request or on its http:request-config, and handle a 3xx status like any other unexpected status."
            )
            subject = source if inline or from_variable else reference or ""
            finding = Finding(
                CHECK, "warning", message, config.path, line, rule="credentials-redirect", subject=subject
            )
            findings.append(finding)
            if by_config:
                shared[reference] = (finding, {})
    for reference, (finding, others) in shared.items():
        if others:
            # Every place is named: a request that the current task added may not be the first one.
            places = "; ".join(f"{path}:{', '.join(map(str, lines))}" for path, lines in others.items())
            target = "every configuration it can name" if "${" in reference else "the configuration"
            finding.message += (
                f" {sum(map(len, others.values()))} more http:request element(s) with config-ref {reference} do the "
                f'same ({places}). Setting followRedirects="false" on {target} covers them all.'
            )
    return findings


# Whose setting a finding quotes.
TEAM_CONVENTIONS = "the team's conventions"
OUR_DEFAULTS = "the default conventions of this plugin"

# producerAck values from the weakest to the strongest; a connection without the attribute uses NONE.
PRODUCER_ACKS = ("NONE", "LEADER_ONLY", "ALL")


def _convention(project: Path, section: str, key: str, default: str) -> tuple[str, str]:
    """(value, whose it is) of one setting of the conventions: the team's, or the plugin's default."""
    try:
        result = conventions.effective(project)
    except conventions.ConventionsError:
        return default, OUR_DEFAULTS  # check_team_file reports it
    source = TEAM_CONVENTIONS if f"{section}.{key}" in result["team_keys"] else OUR_DEFAULTS
    return result["conventions"].get(section, {}).get(key) or default, source


def http_timeout_setting(project: Path) -> tuple[str, str]:
    """resilience.http-timeout, from-properties (the default), literal or default, and whose setting it is."""
    return _convention(project, "resilience", "http-timeout", "from-properties")


def check_http_timeouts(
    configs: list[ConfigFile], convention: tuple[str, str], values: dict[str, set[str]]
) -> list[Finding]:
    """An http:request without a responseTimeout, or with a literal one when the team reads it from properties."""
    setting, source = convention
    if setting == "default":
        return []
    known: dict[str, str | None] = {}  # every http:request-config of the project and its responseTimeout
    default = None
    for config in configs:
        default = default or config.default_response_timeout
        for name in config.request_configs:
            known[name] = config.request_timeouts.get(name)
    findings = []
    for config in configs:
        if "!/" in config.path:
            continue  # a file from a dependency jar only supplies configurations
        for requests in config.flow_requests.values():
            for config_ref, timeout, line, _ in requests:
                effective = _request_timeouts(config_ref, timeout, known, default, values)
                if effective is None:
                    continue  # a configuration this check cannot see, such as one from a library
                if any(value is None for value in effective):
                    problem = "has no responseTimeout, on the request or on its configuration, so it waits 10 s"
                elif setting == "from-properties" and any(
                    "${" not in (value or "") and "#[" not in (value or "") for value in effective
                ):
                    problem = "has a responseTimeout that is written in the configuration, not read from a property"
                else:
                    continue
                message = (
                    f"This http:request {problem}; {source} ask for an explicit timeout"
                    f"{' read from a property' if setting == 'from-properties' else ''} (resilience.http-timeout: "
                    f"{setting}, rule RES-01). Without one it fails with HTTP:TIMEOUT after 10 seconds (measured on "
                    "Mule 4.9.22). Set responseTimeout on the request or its http:request-config."
                )
                findings.append(
                    Finding(CHECK, "warning", message, config.path, line, rule="http-timeout", subject=problem)
                )
    return findings


def required_producer_ack(project: Path) -> tuple[str, str]:
    """The weakest producerAck allowed, messaging.kafka-producer-ack or ALL, and whose setting it is."""
    return _convention(project, "messaging", "kafka-producer-ack", "ALL")


def check_kafka_attributes(configs: list[ConfigFile], convention: tuple[str, str]) -> list[Finding]:
    """A Kafka connection attribute that Mule reads as an element name or refuses, so the start fails; a class of the
    Kafka client that the connector cannot use; a value that only the first attempt of a publish sends; and a producer
    connection whose producerAck is weaker than the conventions require."""
    required, source = convention
    findings = []
    for config in configs:
        for element, attribute, line in config.kafka_attributes:
            message = (
                f"{attribute} on kafka:{element}: Mule reads a fixed or ${{...}} value as the name of another "
                "element, so the application does not start (\"Element '...' is not defined in the Mule Registry\"), "
                'and it refuses a #[...] value ("doesn\'t support expressions"); measured on Mule 4.9.9 with Kafka '
                "connector 4.12.2. The schema accepts both, and a MUnit run without --check-all-flows does not show "
                f"the first case. Use the child element: {KAFKA_REFERENCE_ATTRIBUTES[attribute]}."
            )
            findings.append(Finding(CHECK, "error", message, config.path, line, rule="kafka-attribute"))
        for key, value, line in config.kafka_serializers:
            effect = (
                "a listener receives no record, and kafka:consume fails"
                if key == "key.deserializer"
                else 'kafka:publish fails with MULE:UNKNOWN ("Can\'t convert")'
            )
            message = (
                f"{key} is set to {value.rpartition('.')[2]} of the Kafka client. The connector passes streams, which "
                f"this class does not take, so {effect} (measured on Mule 4.9.22 with Kafka connector 4.12.2). A test "
                "with mocks does not show it. Remove the property: the connector sets its own class, and the payload "
                "and the key are binary."
            )
            findings.append(Finding(CHECK, "error", message, config.path, line, rule="kafka-serializer", subject=key))
        for use, name, line in config.kafka_values_once:
            cause, fix = (
                (
                    f'vars.{name} holds header values made with "as Binary"',
                    "Give the values as text, such as {'x-error': vars.code as String}: kafka:publish writes UTF-8 "
                    "bytes, and the binary headers of a listener can stay in the map",
                )
                if use == "headers"
                else (
                    f"vars.{name} holds attributes.key as the listener gave it, a stream",
                    f'Set {name} with "attributes.key as Binary" (null when the record has no key)',
                )
            )
            message = (
                f"This kafka:publish is repeated by an until-successful, and {cause}, set before the scope. The first "
                f"attempt reads the {use}, and the next attempt sends {'them' if use == 'headers' else 'it'} empty, "
                f"without an error (measured on Mule 4.9.22 with Kafka connector 4.12.2). {fix}."
            )
            findings.append(
                Finding(CHECK, "warning", message, config.path, line, rule="kafka-value-once", subject=f"{use} {name}")
            )
        for element, ack, line in config.producers:
            value = (ack or "NONE").strip().upper()
            if value not in PRODUCER_ACKS or PRODUCER_ACKS.index(value) >= PRODUCER_ACKS.index(required):
                continue  # a placeholder, or strong enough
            uses = "uses NONE, the default" if ack is None else f"uses {value}"
            loss = (
                "With NONE, kafka:publish returns before the broker stores the record, and a record the broker rejects "
                "is lost without an error (measured with Kafka connector 4.12.2; a dead-letter publish in an error "
                "handler raised nothing and the source record was committed)."
                if value == "NONE"
                else "With LEADER_ONLY, a record is lost when the leader fails before a replica has it (Kafka "
                "documentation)."
            )
            message = (
                f'kafka:{element} {uses}, and {source} require producerAck="{required}" '
                f'(messaging.kafka-producer-ack). {loss} Set producerAck="{required}", or lower '
                "messaging.kafka-producer-ack in mule-conventions.yaml when the team accepts the loss."
            )
            subject = f"{element} {value}"
            findings.append(
                Finding(CHECK, "warning", message, config.path, line, rule="kafka-producer-ack", subject=subject)
            )
    return findings


def _script_text(project: Path, resources: Path, path: str, entry: list[Any]) -> tuple[str, str, int]:
    """(file, text, first line) of one script of an ee:transform, inline or from its resource file."""
    _, resource, body, first = entry
    if resource and not body.strip():
        local = None if "${" in resource else local_file(project, (resources,), resource)
        text = (_read_text(local) if local else None) or ""
        return (path_in(project, local) if local else path), text, 1
    return path, body, first


# A literal for "vars.x default <literal>": a number, a quoted string, true, false or null.
LITERAL = r"(?:-?\d+(?:\.\d+)?|\"[^\"\n]*\"|'[^'\n]*'|true|false|null)"


def _expression(script: str) -> str:
    """The body of a DataWeave script without comments and header, on one line."""
    kept = mask(script, keep_strings=True)
    body = kept.split("---", 1)[1] if re.search(r"^\s*---", kept, re.MULTILINE) else kept
    return " ".join(body.split())


def _same_either_way(setter: str, name: str, before_read: str, after_read: str) -> bool:
    """The read gets the same value before and after the setter: it sets null (read, then clear), or it is
    vars.<name> default <literal> and the read uses the same default."""
    expression = _expression(setter)
    if expression == "null":
        return True
    found = re.fullmatch(rf"vars\s*\.\s*{re.escape(name)}\s+default\s+({LITERAL})", expression)
    if not found:
        return False
    # default binds less tightly than +, ++, as and most other operators, so the read must stand alone:
    # vars.x default 0 + 1 is vars.x default (0 + 1), and 1 + vars.x default 0 is (1 + vars.x) default 0.
    after = re.match(rf"\s+default\s+{re.escape(found.group(1))}\s*(?:[,)\]}}]|$)", after_read)
    return after is not None and re.search(r"(?:^|[(\[{,:]|(?<![=!<>~])=)\s*$", before_read) is not None


def check_transform_variables(configs: list[ConfigFile], project: Path) -> list[Finding]:
    """A script of an ee:transform that reads a variable another ee:set-variable of the same transform sets."""
    resources = project / "src" / "main" / "resources"
    findings = []
    for config in configs:
        for scripts in config.transforms:
            set_here = {name for name, *_ in scripts if name}
            texts = [_script_text(project, resources, config.path, entry) for entry in scripts]
            setters = {entry[0]: text for entry, (_, text, _) in zip(scripts, texts) if entry[0]}
            for (owner, *_), (file, text, start) in zip(scripts, texts):
                masked, with_strings = mask(text), mask(text, keep_strings=True)
                reported: set[str] = set()
                for match in VARIABLE_READ.finditer(with_strings):
                    name = match.group("name") or match.group("quoted") or match.group("key")
                    if masked[match.start()] == " " or name == owner or name not in set_here or name in reported:
                        continue  # inside a string or comment, the script's own variable, or set elsewhere
                    before, after = with_strings[: match.start()], with_strings[match.end() :]
                    if _same_either_way(setters.get(name, ""), name, _expression(before), after):
                        continue
                    reported.add(name)
                    message = (
                        f"This script reads vars.{name}, which another ee:set-variable of the same ee:transform "
                        "sets. Every script of one ee:transform reads the event as it was before the transform, so "
                        f"this read gets null when {name} did not exist before, or its old value, whichever script "
                        f"comes first (measured on Mule 4.9.22; a conversion such as vars.{name} as Date then fails "
                        f"with MULE:EXPRESSION, and a default hides the null, so the value is wrong without an "
                        f"error). To use the new value, read vars.{name} in a later processor, or "
                        "compute the value in this script too. A read of the old value on purpose, such as a swap of "
                        "two variables, can stay."
                    )
                    line = start + text.count("\n", 0, match.start())
                    findings.append(Finding(CHECK, "warning", message, file, line, rule="transform-variable"))
    return findings


SKILLS = Path(__file__).resolve().parent.parent.parent  # the folder of the skills, when they are installed together
# The reference that explains a rule, named once per rule: (skill, file in its references folder).
RULE_REFERENCES = {
    "credentials-redirect": ("mule-flows", "http-and-apikit.md"),
    "autodiscovery-flow": ("mule-flows", "http-and-apikit.md"),
    "parallel-unbounded": ("mule-flows", "loops-parallel-and-duplicates.md"),
    "scheduler-overlap": ("mule-flows", "flows-and-properties.md"),
    "retry-unfiltered": ("mule-flows", "error-handling.md"),
    "retry-catch-all": ("mule-flows", "error-handling.md"),
    "kafka-attribute": ("mule-flows", "kafka.md"),
    "kafka-serializer": ("mule-flows", "kafka.md"),
    "kafka-value-once": ("mule-flows", "kafka.md"),
    "kafka-producer-ack": ("mule-flows", "kafka.md"),
    "kafka-poll-timeout": ("mule-flows", "kafka.md"),
    "http-timeout": ("mule-flows", "http-and-apikit.md"),
    "http-protocol": ("mule-flows", "http-and-apikit.md"),
    "wsc-address": ("mule-flows", "soap.md"),
    "error-mapping-any": ("mule-flows", "error-handling.md"),
    "json-text": ("mule-flows", "flows-and-properties.md"),
    "store-default-null": ("mule-flows", "object-store-and-batch.md"),
    "error-mapping-lost": ("mule-flows", "error-handling.md"),
    "error-type-case": ("mule-flows", "error-handling.md"),
    "error-namespace": ("mule-flows", "error-handling.md"),
    "variable-name-space": ("mule-flows", "flows-and-properties.md"),
    "expression-brackets": ("mule-flows", "flows-and-properties.md"),
    "oauth-refresh-condition": ("mule-flows", "http-and-apikit.md"),
    "sql-from-values": ("mule-flows", "database.md"),
    "cron-time-zone": ("mule-flows", "flows-and-properties.md"),
    "schema-file": ("mule-flows", "validation.md"),
    "logger-secret": ("mule-flows", "logging.md"),
    "logger-attributes": ("mule-flows", "logging.md"),
    "cache-invalidate-strategy": ("mule-flows", "object-store-and-batch.md"),
    "unreachable-handler": ("mule-flows", "error-handling.md"),
    "property": ("mule-flows", "flows-and-properties.md"),
    "transform-variable": ("mule-flows", "flows-and-properties.md"),
    "dw-module": ("mule-dataweave", "language.md"),
    "infix-precedence": ("mule-dataweave", "language.md"),
    "concat-default": ("mule-dataweave", "language.md"),
    "default-hash": ("mule-dataweave", "language.md"),
    "error-field": ("mule-flows", "error-handling.md"),
    "date-pattern": ("mule-dataweave", "dates-and-numbers.md"),
    "event-before-spy": ("mule-munit", "mocking.md"),
    "mock-target": ("mule-munit", "mocking.md"),
    "mock-scope": ("mule-munit", "mocking.md"),
    "test-variable": ("mule-munit", "mocking.md"),
    "assert-never-fails": ("mule-munit", "assertions-and-errors.md"),
    "conventions-invalid": ("mule-flows", "conventions.md"),
    "variable-unknown": ("mule-flows", "flows-and-properties.md"),
    "attributes-lost": ("mule-flows", "flows-and-properties.md"),
    "uri-param": ("mule-flows", "http-and-apikit.md"),
    "password-literal": ("mule-project", "secure-properties.md"),
    "cron-fields": ("mule-flows", "flows-and-properties.md"),
    "listener-error-body": ("mule-flows", "http-and-apikit.md"),
    "property-type": ("mule-flows", "flows-and-properties.md"),
    "sql-parameter": ("mule-flows", "database.md"),
    "vm-queue": ("mule-flows", "transactions-and-restarts.md"),
    "time-unit": ("mule-flows", "flows-and-properties.md"),
    "records-lost": ("mule-flows", "loops-parallel-and-duplicates.md"),
    "variable-lost": ("mule-flows", "loops-parallel-and-duplicates.md"),
    "mock-literal": ("mule-munit", "mocking.md"),
    "nested-placeholder": ("mule-project", "properties-and-environments.md"),
    "selector-hyphen": ("mule-flows", "flows-and-properties.md"),
    "duplicate-check": ("mule-flows", "loops-parallel-and-duplicates.md"),
    "target-value": ("mule-flows", "flows-and-properties.md"),
    "http-reconnect": ("mule-flows", "http-and-apikit.md"),
    "request-headers": ("mule-flows", "http-and-apikit.md"),
    "db-pool": ("mule-flows", "database.md"),
    "foreach-collection": ("mule-flows", "loops-parallel-and-duplicates.md"),
    "dollar-name": ("mule-flows", "http-and-apikit.md"),
}


def application_configs(project: Path) -> tuple[list[ConfigFile], list[str]]:
    """The configuration files in src/main/mule and src/test/munit and the files they import, also from dependency
    jars; and the imports that could be read from neither."""
    configs: list[ConfigFile] = []
    for folder in (project / "src" / "main" / "mule", project / "src" / "test" / "munit"):
        for path in sorted(folder.rglob("*.xml")) if folder.is_dir() else []:
            parsed = parse_or_finding(path, project)
            if isinstance(parsed, ConfigFile):
                configs.append(parsed)
    with tempfile.TemporaryDirectory(prefix="mule-lint-") as copies:
        found, library_configs, unreadable = read_imports(project, configs, Library(project, Path(copies).resolve()))
    return configs + [config for config in found if isinstance(config, ConfigFile)] + library_configs, unreadable


def point_to_references(findings: list[Finding]) -> None:
    """Name the reference of a rule at its first finding, so the reader opens it when it matters."""
    named: set[str] = set()
    for finding in findings:
        reference = RULE_REFERENCES.get(finding.rule or "")
        if reference and finding.rule not in named:
            named.add(finding.rule or "")
            path = SKILLS / reference[0] / "references" / reference[1]
            where = str(path) if path.is_file() else f"references/{reference[1]} of the {reference[0]} skill"
            finding.message += f" See {where}."


def find_problems(project: Path) -> tuple[list[Finding], bool]:
    """Run every check on the project; return (findings, whether every file and property source could be read)."""
    root = project / "src" / "main" / "mule"
    findings: list[Finding] = []
    configs: list[ConfigFile] = []
    complete = True
    for path in sorted(root.rglob("*.xml")) if root.is_dir() else []:
        parsed = parse_or_finding(path, project)
        if isinstance(parsed, Finding):
            findings.append(parsed)
            complete = False
        else:
            configs.append(parsed)
    suites, suite_findings = read_suites(project)
    with tempfile.TemporaryDirectory(prefix="mule-lint-") as folder:
        library = Library(project, Path(folder).resolve())  # resolved, as the copies are
        found, library_configs, external = read_imports(project, configs, library)
        for parsed in found:
            if isinstance(parsed, Finding):
                findings.append(parsed)
                complete = False
            else:
                configs.append(parsed)
        if complete:
            # A configuration file that could not be read can define globals and properties: skip these checks then.
            findings += check_config_refs(configs + library_configs, external)
            findings += check_flow_refs(configs + library_configs, project, external)
            findings += check_autodiscovery(configs + library_configs, external)
            findings += check_cache_invalidations(configs + library_configs, external)
            property_findings, complete = check_properties(configs, project, library, library_configs, external)
            findings += property_findings
            elements = [element for config in configs + library_configs for element in config.elements]
            findings += check_mock_targets(suites, elements)
    for config in configs:
        findings += _schema_findings(config.path, config.schema_problems)
    for suite in suites:
        findings += _schema_findings(suite.path, suite.schema_problems)
    findings += suite_findings
    findings += check_lost_events(suites)
    findings += check_mock_literals(suites)
    findings += check_mock_scopes(suites)
    findings += check_test_variables(suites, configs)
    findings += check_negated_matchers(suites, configs + library_configs)
    findings += check_error_handlers(configs)
    findings += check_error_mappings(configs)
    findings += check_json_texts(configs)
    findings += check_null_defaults(configs)
    findings += check_team_file(project)
    findings += check_error_types(configs, team_error_namespaces(project))
    findings += check_variable_names(configs)
    findings += check_refresh_rules(configs)
    findings += check_sql_texts(configs)
    findings += check_sql_parameters(configs)
    findings += check_bare_expressions(configs)
    values = property_values(configs, project)
    findings += check_redirects(configs, values)
    findings += check_cron_zones(configs, values)
    findings += check_http_protocols(configs, values)
    findings += check_soap_addresses(configs, values)
    findings += check_schema_files(configs, project, values)
    findings += check_loggers(configs)
    findings += check_logged_variables(configs)
    findings += check_kafka_poll_timeouts(configs + library_configs, values)
    findings += check_http_timeouts(configs + library_configs, http_timeout_setting(project), values)
    findings += check_concurrency(configs)
    findings += check_unfiltered_retries(configs)
    findings += check_swallowed_retries(configs, library_configs)
    findings += check_kafka_attributes(configs, required_producer_ack(project))
    findings += check_status_code_text(configs, project)
    findings += check_error_fields(configs, project)
    findings += check_date_patterns(configs, project)
    findings += check_infix_precedence(configs, project)
    findings += check_concat_default(configs, project)
    findings += check_transform_variables(configs, project)
    sources = _dataweave_sources(configs, project)
    findings += check_literal_secrets(configs)
    findings += check_cron_fields(configs, values)
    findings += check_vm_queues(configs, library_configs)
    findings += check_uri_params(configs)
    findings += check_property_types(sources)
    findings += check_hyphen_selectors(sources)
    findings += check_idempotent_validators(configs)
    findings += check_mixed_expressions(configs)
    findings += check_targets(configs)
    findings += check_dynamic_config_refs(configs)
    findings += check_repeated_globals(configs)
    findings += check_http_reconnects(configs)
    findings += check_request_headers(configs, library_configs)
    findings += check_error_objects(configs)
    findings += check_dollar_names(sources)
    findings += check_default_hashes(sources)
    findings += check_open_selects(configs, library_configs, sources)
    findings += check_foreach_collections(configs)
    findings += check_nested_placeholders(configs)
    findings += check_error_responses(configs, library_configs)
    findings += check_lost_attributes(configs + library_configs)
    findings += check_lost_records(configs + library_configs)
    findings += check_lost_variables(configs, library_configs)
    findings += check_schedulers(configs, values)
    if complete:
        findings += check_unknown_variables(configs + library_configs, sources, external)
    module_findings, modules_read = check_dataweave_modules(configs, project)
    findings += module_findings
    complete = complete and modules_read
    return findings, complete


def lint(project: Path) -> dict[str, Any]:
    """Run every check on the project and return the result as a JSON-ready dictionary."""
    findings, complete = find_problems(project)
    findings.sort(key=lambda finding: finding.severity != "error")  # an agent may see only the start of a long output
    point_to_references(findings)
    status = "errors" if any(finding.severity == "error" for finding in findings) else "clean"
    return {"check": CHECK, "status": status, "complete": complete, "findings": [f.output() for f in findings]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check a Mule 4 application without Maven.")
    parser.add_argument("--project", type=Path, default=Path.cwd(), help="project root (default: current directory)")
    args = parser.parse_args(argv)
    project: Path = args.project.resolve()
    if not (project / "src" / "main" / "mule").is_dir():
        parser.error(f"--project: no src/main/mule in {project}")
    result = lint(project)
    sys.stdout.write(json.dumps(result, indent=2) + "\n")
    return 1 if result["status"] == "errors" else 0


if __name__ == "__main__":
    sys.exit(main())
