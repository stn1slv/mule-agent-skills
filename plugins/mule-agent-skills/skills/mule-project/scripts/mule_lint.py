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
- ``property``: a ``${key}`` placeholder in a configuration file is not defined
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
  first import; when a parent POM is missing from the local repository, one
  warning lists the modules and names that parent. An imported module name with a hyphen is an error: DataWeave
  cannot parse it. Inline DataWeave is the text of
  the ee: elements and ``#[...]`` expressions. The module list is the one of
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
  (Mule 4.9.9, HTTP connector 1.11.1). Other parents, a type with ``*`` or a
  property placeholder, and an ``on-error ref`` are not judged.

- ``concat-default``: ``a ++ b default c`` without parentheses, where ``b``
  is not a literal. Warning: ``++`` and ``default`` group from left to right,
  so ``default`` replaces the whole concatenation and the text before ``++``
  is lost when ``b`` is null (measured on Mule 4.9.22: ``"a" ++ null default
  "d"`` is ``"d"``). A ``++`` inside parentheses, a call argument or another
  operand is not judged.

- ``status-code-text``: ``attributes.statusCode`` (also through ``message.``
  or ``error.errorMessage.``) compared with ``==`` or ``!=`` to a string, such
  as ``attributes.statusCode == '401'``. Error: the status code is a Number,
  and a Number never equals a string (measured on Mule 4.9.9), so the
  condition is always false (``!=``: always true). ``~=``, ``as String`` and
  other paths, such as ``payload.statusCode``, are not reported.

- ``infix-precedence``: ``contains``, ``startsWith``, ``endsWith``,
  ``matches`` or ``mod`` written between two operands, with an ``and``, ``or``
  or ``not`` beside it that is not inside parentheses, such as
  ``payload.tags contains "a" and vars.ok`` or ``vars.ok and vars.t matches
  /a/``; for ``mod`` also a comparison or a calculation, such as ``vars.n mod
  2 == 0``. Error: the call takes all of it as its operand, so the expression
  fails or gives a wrong value (measured on Mule 4.9.9 and 4.9.22).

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
  ``http:request`` and no ``try``. Warning: it retries every error, also a 4xx
  that a retry cannot fix, and ends with ``MULE:RETRY_EXHAUSTED`` (measured on
  Mule 4.9.9). A request with its own ``http:response-validator`` is not
  judged. The message adds the duplicate risk of a POST or PATCH.

- ``variable-name-space``: a ``set-variable`` or ``ee:set-variable`` whose
  ``variableName`` has a space inside, such as ``"Set flag"``. Warning: only
  ``vars."Set flag"`` reads it, and ``vars.flag`` stays null (measured on Mule
  4.9.22). Spaces at the start and the end are removed, so they are not
  reported.

- ``retry-catch-all``: an ``on-error-continue`` without ``when`` whose type
  is missing or ``ANY``, in a ``try`` inside an ``until-successful``, that
  does not raise an error again. Warning: the ``try`` then ends without an
  error, so the scope never retries (measured on Mule 4.9.22: the body ran
  once).

- ``expression-brackets``: an attribute whose whole value looks like an
  expression, such as ``correlationId="vars.trackingId"``, but has no
  ``#[ ]``. Warning: Mule takes it as plain text (measured on Mule 4.9.22).
  ``foreach collection``, ``parallel-foreach collection`` and ``when
  expression``, which Mule reads as expressions anyway, are not reported,
  nor attributes that hold names, such as ``doc:name`` or ``variableName``.

- ``oauth-refresh-condition``: a ``refreshTokenWhen`` of an OAuth grant
  that is always true, reads the body (``payload``), or does not compare
  ``attributes.statusCode`` with the number 401. Warning. Measured on Mule
  4.9.22 with OAuth module 1.1.32: ``true`` sends every request twice with a
  new token; a check of the body fails with ``MULE:EXPRESSION`` on a 401 with
  an empty body; a rule that is false for a 401 leaves the request without a
  response and without an error. A property placeholder is not judged.

- ``sql-from-values``: a ``db:sql`` whose text carries values: an
  interpolation ``$(...)`` inside SQL quotes, ``++`` in the SQL expression, a
  whole statement that is only ``#[payload]`` or a variable, or an ``#[...]``
  inside plain SQL text. Warning: the Database Connector documentation says to
  pass values as input parameters. An interpolation outside quotes, such as a
  table name, is not reported.

- ``cron-time-zone``: a ``cron`` ``timeZone`` (also one that a property
  file gives) that Java does not know, such as ``CEST`` or ``EDT``, or that
  Java reads in another way than many people expect: ``EST``, ``MST`` and
  ``HST`` are fixed offsets without daylight saving time, ``IST`` is India and
  ``BST`` is Bangladesh. Warning: Mule 4.9.22 passes the value to
  ``java.util.TimeZone`` and, for an unknown ID, logs a warning and runs in
  GMT (read from the runtime; the Java values measured with JDK 17).

- ``logger-secret``: a core ``logger`` whose message reads a ``secure::``
  property (``${secure::...}`` or ``p('secure::...')``). Warning: the log
  gets the value in clear text. A check whether the value is set, such as
  ``p('secure::key') != null``, is not reported.

- ``logger-attributes``: a core ``logger`` at INFO or above (the default
  level) without a message, or whose message is only ``#[message]``,
  ``#[attributes]``, ``#[attributes.headers]`` or
  ``#[attributes.queryParams]``, or that writes the headers or query
  parameters as a whole inside a longer expression. Warning: measured on Mule 4.9.22, the text of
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
  otherwise a warning: on an older Java the fields still work.

- ``date-pattern``: the ``format`` of a DataWeave coercion to or from a String
  or a date type (``as String {format: ...}``), whose letters do not
  mean what they seem to: ``Y`` (week-based year) without ``w``, ``h`` (1 to
  12) without ``a``, ``D`` (day of the year) next to ``M``, or an unquoted
  ``T``. A pattern with ``#`` or ``0`` is a number format and is skipped.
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
  "application/json")`` without an ``output`` directive. Error, and a warning
  for ``set-payload``: Mule writes the text as JSON once more, so the receiver
  gets a JSON string in quotes instead of the object (measured on Mule 4.9.22).

- ``event-before-spy``: a ``munit:set-event`` with a payload or attributes
  stands before a ``munit-tools:spy`` of the same test, with no step that uses
  the event in between. Warning: the spy sets the payload and the attributes to
  null, and only the variables stay (measured on Mule 4.9.9 with MUnit 3.4.0
  and on Mule 4.9.22 with MUnit 3.7.5).

- ``mock-target``: a ``munit-tools:mock-when`` returns a payload and no
  variables, but every processor that it matches has a ``target``. Warning: the
  variable is not set, and the payload that the processor leaves alone is
  replaced (measured with the same versions for ``http:request`` and
  ``flow-ref``). A matcher with an expression or a placeholder is not judged.

Output: {"check", "status", "complete", "findings"}. Each finding has the fields
of the other check scripts plus ``rule``, the name of the check that found it.
The first finding of a rule with a reference page ends with the page to read. status is "errors" when a
finding has severity error, otherwise "clean"; warnings do not change it.
"complete" is false when a file could not be analysed; the findings say which.

"clean" means only that these rules found nothing. The DataWeave reader is a
light scanner, not a parser, so the MUnit run remains the certain check for
imports and properties. Known limits: a template is read only in a logger
message (other attributes count only when they start with ``#[``); attribute
values reach the scanner with line breaks turned into spaces, so a ``//``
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
import json
import re
import tempfile
import xml.parsers.expat
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import conventions
from project_files import (
    dependency_jars,
    dependency_modules,
    deployment_properties,
    local_file,
    local_repository,
    missing_parent,
    pom_chain,
    read_properties,
    read_property_keys,
)

CHECK = "mule-lint"
CORE = "http://www.mulesoft.org/schema/mule/core"
EE = "http://www.mulesoft.org/schema/mule/ee/core"
SECURE = "http://www.mulesoft.org/schema/mule/secure-properties"
HTTP = "http://www.mulesoft.org/schema/mule/http"
KAFKA = "http://www.mulesoft.org/schema/mule/kafka"
FILE = "http://www.mulesoft.org/schema/mule/file"
VM = "http://www.mulesoft.org/schema/mule/vm"
OS = "http://www.mulesoft.org/schema/mule/os"
WSC = "http://www.mulesoft.org/schema/mule/wsc"
VALIDATION = "http://www.mulesoft.org/schema/mule/validation"
GATEWAY = "http://www.mulesoft.org/schema/mule/api-gateway"
OAUTH = "http://www.mulesoft.org/schema/mule/oauth"
DB = "http://www.mulesoft.org/schema/mule/db"
DOC = "http://www.mulesoft.org/schema/mule/documentation"
JSON = "http://www.mulesoft.org/schema/mule/json"
XML_MODULE = "http://www.mulesoft.org/schema/mule/xml-module"
SOCKETS = "http://www.mulesoft.org/schema/mule/sockets"
MUNIT = "http://www.mulesoft.org/schema/mule/munit"
MUNIT_TOOLS = "http://www.mulesoft.org/schema/mule/munit-tools"
# The attribute that names the schema file of a validate-schema operation. The XML module takes a comma-separated list.
SCHEMA_ATTRIBUTES = {(JSON, "validate-schema"): "schema", (XML_MODULE, "validate-schema"): "schemas"}
# Dependency classifiers of an API specification, fragment or Exchange asset: an archive, not a jar, whose files
# this check does not read.
SPEC_CLASSIFIERS = {"raml", "raml-fragment", "oas", "oas3", "json-schema", "evented-api", "wsdl", "xsd", "asyncapi"}
# Kafka connection attributes that Mule reads as the name of another element, and the child element to use instead
KAFKA_REFERENCE_ATTRIBUTES = {
    "bootstrapServers": '<kafka:bootstrap-servers><kafka:bootstrap-server value="..."/></kafka:bootstrap-servers>',
    "topicPatterns": '<kafka:topic-patterns><kafka:topic-pattern value="..."/></kafka:topic-patterns>',
}
# Properties of the Kafka client for which the connector needs its own classes, and those of the client itself.
KAFKA_SERIALIZERS = {"key.deserializer", "key.serializer", "value.serializer"}
KAFKA_CLIENT_CLASSES = "org.apache.kafka.common.serialization."
# Elements whose text is sent or stored as it is written, with the operation or source they belong to.
SENT_CONTENT = {
    (HTTP, "body"): "http:body",
    (KAFKA, "message"): "kafka:message",
    (FILE, "content"): "file:content",
    (VM, "content"): "vm:content",
}
OUTPUT_DIRECTIVE = re.compile(r"\boutput\s+[\w*]+/")
WRITE_CALL = re.compile(r"\s*write\s*\(")
# The format of "as Binary", the start of a DataWeave map, and the key of a Kafka record as the listener gave it, with
# the field of the map that holds it.
NULL_DEFAULT = re.compile(r"\s*#\[\s*(?:output\s+application/java\s*---\s*)?null\s*\]\s*")
BINARY_FORMAT = re.compile(r"\bas\s+Binary\s*\{[^{}]*\}")
AS_BINARY = re.compile(r"\bas\s+Binary\b")
# A call around "as Binary", such as toBase64(vars.x as Binary): its result is judged by the call, not by the operand.
BINARY_OPERAND = re.compile(r"\b(?!if\(|unless\()\w+\([^()]*\bas\s+Binary\b[^()]*\)")
DEFINITION = re.compile(r"\b(?:fun|var)\s+(\w+)([^\n]*)")
MAP = re.compile(r"\{[^{}]*:")
RAW_KEY = re.compile(r"(?:(\w+)[\"']?\s*:\s*)?(?<![\w.])attributes\.key\b(?!\s*(?:is\b|[=!]=))")
KEY_CONVERTED = re.compile(r"\battributes\.key\s+as\b|\b\w+\(\s*attributes\.key\b")
# Common mistakes that the schemas refuse, for the rule schema. How messages write a namespace:
SCHEMA_PREFIXES = {
    CORE: "",
    EE: "ee:",
    HTTP: "http:",
    KAFKA: "kafka:",
    SOCKETS: "sockets:",
    MUNIT: "munit:",
    MUNIT_TOOLS: "munit-tools:",
}
_TIMEOUT_UNIT = "Remove it: responseTimeout is in milliseconds"
_TIMEOUT_PLACE = "Set responseTimeout, in milliseconds, on http:request-config or http:request"
_SOCKET = "sockets:tcp-client-socket-properties, inside http:client-socket-properties"
# (namespace, element, attribute that it does not have): what to write
UNKNOWN_ATTRIBUTES = {
    (HTTP, "request", "responseTimeoutUnit"): _TIMEOUT_UNIT,
    (HTTP, "request", "responseTimeUnit"): _TIMEOUT_UNIT,
    (HTTP, "request-config", "responseTimeoutUnit"): _TIMEOUT_UNIT,
    (HTTP, "request-config", "responseTimeUnit"): _TIMEOUT_UNIT,
    (HTTP, "request-connection", "responseTimeout"): _TIMEOUT_PLACE,
    (HTTP, "request-connection", "responseTimeoutUnit"): _TIMEOUT_PLACE,
    (HTTP, "request-connection", "connectionTimeout"): f"Set connectionTimeout, in milliseconds, on {_SOCKET}",
    (SOCKETS, "tcp-client-socket-properties", "connectionTimeoutUnit"): (
        "Remove it: connectionTimeout is in milliseconds"
    ),
    (CORE, "set-payload", "mediaType"): "Write mimeType",
    (KAFKA, "message-listener", "topic"): "Name the topic in kafka:topic-patterns of the kafka:consumer-config",
    (KAFKA, "message-listener", "outputMimeType"): (
        "Remove it: the payload is the record as bytes, so read it in DataWeave, such as "
        "read(payload, 'application/json')"
    ),
    (MUNIT, "enable-flow-source", "name"): "Write value",
    (MUNIT_TOOLS, "error", "description"): (
        "It takes typeId, and then the description is empty, or cause, such as "
        "#[java!java::lang::RuntimeException::new('text')], and then the type is MULE:UNKNOWN"
    ),
}
# (namespace, element that does not exist): the element to write
UNKNOWN_ELEMENTS = {
    (CORE, "cron-scheduling-strategy"): "cron, inside the scheduling-strategy of the scheduler",
    (CORE, "error-handling"): "error-handler",
    (KAFKA, "consumer-connection"): "kafka:consumer-plaintext-connection",
    (KAFKA, "consumer-plain-connection"): "kafka:consumer-plaintext-connection",
    (KAFKA, "producer-plain-connection"): "kafka:producer-plaintext-connection",
    (MUNIT_TOOLS, "before"): "munit-tools:before-call",
    (MUNIT_TOOLS, "then-throw"): 'munit-tools:then-return with <munit-tools:error typeId="..."/> in it',
}
NULL_EXPRESSION = re.compile(r"#\[(?:\s*output\s[^\]]*---)?\s*null\s*\]")
# (namespace, element): its children of the same namespace that must come in this order; others are not judged
CHILD_ORDER = {
    (HTTP, "request"): ("body", "headers", "uri-params", "query-params", "response-validator"),
    (EE, "transform"): ("message", "variables"),
}
# Header names and values that carry credentials. Bare "token" is left out: paging headers use it too.
# http:headers that only take a variable, such as #[vars.headers]
HEADER_VARIABLE = re.compile(r"\s*(?:#\[)?\s*vars\.([A-Za-z_]\w*)\s*\]?\s*$")
CREDENTIAL_HEADER = re.compile(
    r"authorization|api[-_]?key|subscription-key|client[-_]secret|x-auth-token|x-access-token|\bbearer\b", re.IGNORECASE
)
UNBOUND_PREFIX = xml.parsers.expat.errors.codes[xml.parsers.expat.errors.XML_ERROR_UNBOUND_PREFIX]
SEPARATOR = " "  # expat joins the namespace URI and the local name with it
# Built-in properties, from "Configuring Properties" in the Mule 4.9 documentation.
BUILT_IN_PROPERTIES = frozenset({"app.home", "app.name", "domain.name", "api.name", "mule.home"})
# A value that looks like a DataWeave selector, such as vars.orderId, in an attribute without #[ ].
BARE_EXPRESSION = re.compile(r"(?:vars|payload|attributes|message|error)\.[A-Za-z_][\w.]*")
# Attributes that Mule reads as an expression also without #[ ] (measured on Mule 4.9.22 for foreach collection and
# choice when expression), and attributes that hold names, not values.
IMPLICIT_EXPRESSIONS = frozenset(
    {("foreach", "collection"), ("parallel-foreach", "collection"), ("when", "expression")}
)
NAME_ATTRIBUTES = frozenset(
    {
        "name",
        "variableName",
        "target",
        "config-ref",
        "ref",
        "file",
        "resource",
        "category",
        "raml",
        "flowRef",
        "objectStore",
        "path",
    }
)
# A value that names a file, such as error.yaml or payload.json, is not an expression.
FILE_NAME = re.compile(r"\.(?:xml|ya?ml|properties|dwl|json|csv|txt|log|raml|wsdl|xsd|jks|p12|pem)$", re.IGNORECASE)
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
PLACEHOLDER = re.compile(r"(?<!\\)\$\{([^{}]+)\}")
NAME = r"[A-Za-z_][A-Za-z0-9_]*"
# An import clause in a DataWeave header, matched after strings and comments are blanked; it can span lines.
# The look-behind skips selectors of a field named import, such as payload.import or payload.@import.
IMPORT = re.compile(
    rf"(?<![\w:!$.@*?^#&])import\s+(?:(?:\*|{NAME}(?:\s+as\s+{NAME})?(?:\s*,\s*{NAME}(?:\s+as\s+{NAME})?)*)\s+from\s+)?"
    rf"(?P<module>(?:java!)?{NAME}(?:::{NAME})*(?:-[A-Za-z0-9_:-]*)?)"
)
# A "/" after one of these characters, keywords or regex-taking functions starts a regex literal;
# after any other operand it divides.
REGEX_PRECEDERS = frozenset("=(,:[{!&|?+-*%<>~;")
REGEX_KEYWORDS = frozenset(
    {
        "and",
        "case",
        "contains",
        "default",
        "do",
        "else",
        "find",
        "if",
        "match",
        "matches",
        "not",
        "or",
        "replace",
        "scan",
        "splitBy",
        "unless",
    }
)
KNOWN_NAMES_LIMIT = 20
PROPERTY_SUFFIXES = (".yaml", ".yml", ".properties")
TRANSFORM_SCRIPTS = ("set-payload", "set-attributes", "set-variable")  # the script elements of an ee:transform


@dataclass
class Finding:
    """One problem, in the format every check script prints, plus the rule that found it."""

    check: str
    severity: str
    message: str
    file: str | None = None
    line: int | None = None
    column: int | None = None
    rule: str | None = None
    # For comparing two runs, not part of the output. subject: what the finding is about, without the parts of the
    # message that an unrelated edit changes. keys: (file, subject, line) of each place the finding stands for; the
    # file is "" when only the first of several places is known. unreadable: the file that could not be read.
    subject: str = ""
    keys: list[tuple[str, str, int | None]] = field(default_factory=list)
    unreadable: str | None = None

    def __post_init__(self) -> None:
        self.keys = self.keys or [(self.file or "", self.subject or self.message, self.line)]

    def output(self) -> dict[str, Any]:
        return {name: value for name, value in vars(self).items() if name not in {"subject", "keys", "unreadable"}}


@dataclass
class ConfigFile:
    """What the checks need from one configuration file."""

    path: str
    globals: dict[str, str] = field(default_factory=dict)  # name -> namespace URI
    references: list[tuple[str, str, int]] = field(default_factory=list)  # (target, namespace URI, line)
    placeholders: list[tuple[str, int]] = field(default_factory=list)  # (key, line)
    property_files: list[str] = field(default_factory=list)
    secure_files: list[str] = field(default_factory=list)
    global_properties: set[str] = field(default_factory=set)
    imports: list[str] = field(default_factory=list)
    scripts: list[tuple[str, int]] = field(default_factory=list)  # (DataWeave text, first line)
    # Per error-handler element, its on-error-propagate and on-error-continue children in order:
    # (element name, type or None, has a when condition, line). An <on-error ref=...> is (on-error, None, True, line).
    error_handlers: list[list[tuple[str, str | None, bool, int]]] = field(default_factory=list)
    # (source, target, line, namespace of the operation that holds the mapping)
    error_mappings: list[tuple[str | None, str | None, int, str]] = field(default_factory=list)
    raised_errors: list[tuple[str, int]] = field(default_factory=list)  # (type, line) per raise-error
    spaced_variables: list[tuple[str, str, int]] = field(default_factory=list)  # (element, variableName, line)
    # Attribute values that look like an expression but have no #[ ]: (element, attribute, value, line)
    bare_expressions: list[tuple[str, str, str, int]] = field(default_factory=list)
    refresh_rules: list[tuple[str, int]] = field(default_factory=list)  # (refreshTokenWhen, line) per OAuth grant
    sql_texts: list[tuple[str, int]] = field(default_factory=list)  # (text, first line) per db:sql
    cron_zones: list[tuple[str, int]] = field(default_factory=list)  # (timeZone, line) per cron scheduling strategy
    # (element, schema value, line) per json:validate-schema and xml-module:validate-schema
    schema_files: list[tuple[str, str, int]] = field(default_factory=list)
    # (message or None, level, line) per core logger
    loggers: list[tuple[str | None, str, int]] = field(default_factory=list)
    cache_strategies: set[str] = field(default_factory=set)  # cachingStrategy-ref of every ee:cache
    # (element, cachingStrategy-ref, line) per ee:invalidate-cache and ee:invalidate-key
    cache_invalidations: list[tuple[str, str, int]] = field(default_factory=list)
    # http:request-config name -> (credentials in the config, followRedirects or None, line)
    request_configs: dict[str, tuple[bool, str | None, int]] = field(default_factory=dict)
    # Per http:request: [config-ref or None, followRedirects or None, credentials in its headers, line,
    # the variable its headers are taken from or None]
    requests: list[list[Any]] = field(default_factory=list)
    # Number of an http:request in the file -> its error-mapping elements: (attributes, line)
    request_mappings: dict[int, list[tuple[dict[str, str], int]]] = field(default_factory=dict)
    credential_variables: set[str] = field(default_factory=set)  # variables set to a map with a credential header
    kafka_attributes: list[tuple[str, str, int]] = field(default_factory=list)  # (element, attribute, line)
    # Per Kafka producer connection: (element, producerAck or None, line)
    producers: list[tuple[str, str | None, int]] = field(default_factory=list)
    # Per ee:transform, its scripts: [variable name or None for the payload and attributes, resource or None,
    # inline DataWeave text, first line]
    transforms: list[list[list[Any]]] = field(default_factory=list)
    unbounded_parallel: list[int] = field(default_factory=list)  # lines of parallel-foreach to report
    overlapping_schedulers: list[int] = field(default_factory=list)  # lines of scheduler to report
    flows: dict[str, tuple[str, bool]] = field(default_factory=dict)  # name -> (flow or sub-flow, http:listener source)
    # (flowRef, line) per api-gateway:autodiscovery
    autodiscoveries: list[tuple[str, int]] = field(default_factory=list)
    # Kafka consumer configuration name -> (maximumPollingInterval, maximumPollingIntervalTimeUnit) of its connection
    kafka_consumers: dict[str, tuple[str | None, str | None]] = field(default_factory=dict)
    # Per flow with a Kafka listener: (flow, config-ref, maximumPollingInterval, its unit, line) of the listener
    kafka_sources: list[tuple[str, str, str | None, str | None, int]] = field(default_factory=list)
    http_protocols: list[tuple[str, str, int]] = field(default_factory=list)  # (element, protocol property, line)
    soap_addresses: list[tuple[str, int]] = field(default_factory=list)  # (address of a wsc:connection, line)
    null_defaults: list[int] = field(default_factory=list)  # lines of an os:default-value that is null
    # Per value that is only a write() to JSON without an output directive: (element, line)
    json_texts: list[tuple[str, int]] = field(default_factory=list)
    # Per kafka:additional-property that names a class of the Kafka client: (key, class, line)
    kafka_serializers: list[tuple[str, str, int]] = field(default_factory=list)
    # Per value that a retried kafka:publish sends only once: (headers or key, variable, line)
    kafka_values_once: list[tuple[str, str, int]] = field(default_factory=list)
    request_timeouts: dict[str, str] = field(default_factory=dict)  # http:request-config name -> responseTimeout
    default_response_timeout: str | None = None  # defaultResponseTimeout of the global <configuration>
    # Per flow, sub-flow or top-level error-handler: its http:request calls as (config-ref, responseTimeout, line,
    # inside async), and the flows it calls as (name, inside async)
    flow_requests: dict[str, list[tuple[str | None, str | None, int, bool]]] = field(default_factory=dict)
    flow_calls: dict[str, list[tuple[str, bool]]] = field(default_factory=dict)
    # Per until-successful that retries an http:request on every error: (line, the requests' methods)
    unfiltered_retries: list[tuple[int, list[str]]] = field(default_factory=list)
    # Per on-error-continue that takes every error of a try inside an until-successful: (scope line, handler line)
    swallowed_retries: list[tuple[int, int]] = field(default_factory=list)
    # Every element: (local name, what _plain_attributes keeps)
    elements: list[tuple[str, dict[str, str]]] = field(default_factory=list)
    # What the schemas refuse: (what is wrong, message, line)
    schema_problems: list[tuple[str, str, int]] = field(default_factory=list)


class _UnsupportedError(Exception):
    """The file uses a feature this check does not read, such as a DOCTYPE."""


def _relative(project: Path, path: Path) -> str:
    return path.relative_to(project).as_posix()


def _directly_retried(tags: list[str]) -> bool:
    """The try that holds the current handler stands in the body of the innermost until-successful, not inside an
    error handler or an async scope there (their errors never reach the until-successful)."""
    scope = max(i for i, tag in enumerate(tags) if tag == CORE + SEPARATOR + "until-successful")
    between = tags[scope + 1 : -3]
    return not any(tag in (CORE + SEPARATOR + "error-handler", CORE + SEPARATOR + "async") for tag in between)


class _SchemaReader:
    """Collect the common schema mistakes of a file, element by element."""

    def __init__(self, problems: list[tuple[str, str, int]]) -> None:
        self.problems = problems
        # Per open element: its namespace, its name, and its children so far whose place matters.
        self.open: list[tuple[str, str, list[str]]] = []

    def start(self, uri: str, local: str, attributes: dict[str, str], line: int) -> None:
        name = SCHEMA_PREFIXES.get(uri, "") + local
        for attribute in attributes:
            fix = UNKNOWN_ATTRIBUTES.get((uri, local, attribute))
            if fix:
                self._add(f"{name} {attribute}", f"{name} has no attribute {attribute}", fix, line)
        # With typeId, MUnit takes only null as the cause: an exception and a text both end the test (measured).
        cause = attributes.get("cause", "#[null]").strip()
        if (uri, local) == (MUNIT_TOOLS, "error") and "typeId" in attributes and not NULL_EXPRESSION.fullmatch(cause):
            problem = f"{name} has both typeId and cause, so the test ends with an error"
            self.problems.append((f"{name} typeId cause", f"{problem}. Keep typeId to mock an error type.", line))
        if (uri, local) in UNKNOWN_ELEMENTS:
            self._add(name, f"There is no element {name}", f"Write {UNKNOWN_ELEMENTS[(uri, local)]}", line)
        if self.open:
            self._place(uri, local, name, line)
        self.open.append((uri, local, []))

    def end(self) -> None:
        self.open.pop()

    def _place(self, uri: str, local: str, name: str, line: int) -> None:
        """Compare the element with the children of its parent before it."""
        parent_uri, parent, before = self.open[-1]
        holder = SCHEMA_PREFIXES.get(parent_uri, "") + parent
        order = CHILD_ORDER.get((parent_uri, parent), ()) if uri == parent_uri else ()
        if local in order:
            later = [child for child in before if order.index(child) > order.index(local)]
            if later:
                before.clear()  # one finding, not one for each child that follows
                prefix = SCHEMA_PREFIXES[uri]
                fix = f"The order in {holder} is {', '.join(prefix + child for child in order)}"
                self._add(f"{holder} order", f"{name} stands after {prefix}{later[0]}", fix, line)
            before.append(local)
        elif parent_uri == CORE and parent in ("flow", "try", "sub-flow"):
            handler = uri == CORE and local == "error-handler"
            if handler and parent == "sub-flow":
                fix = "Put it in a try inside the sub-flow, or in the flow that calls it"
                self._add("sub-flow error-handler", "A sub-flow cannot hold an error-handler", fix, line)
            elif "error-handler" in before:
                before.clear()  # one finding for each handler
                fix = f"The error-handler must be the last element of the {parent}"
                self._add(
                    f"{parent} error-handler", f"{name} stands after the error-handler of its {parent}", fix, line
                )
            if handler:
                before.append(local)

    def _add(self, subject: str, problem: str, fix: str, line: int) -> None:
        self.problems.append((subject, f"{problem}, so Mule refuses the file. {fix}.", line))


def _json_text_only(expression: str) -> bool:
    """Whether the expression is nothing but write(..., "application/json") and names no output: Mule then writes the
    JSON text once more, as a JSON string."""
    script = expression.strip()
    if not (script.startswith("#[") and script.endswith("]")):
        return False
    script = script[2:-1]
    masked = _mask(script)
    header, separator, body = masked.rpartition("---")
    call = WRITE_CALL.match(body)
    if OUTPUT_DIRECTIVE.search(header) or not call:
        return False
    first = len(header) + len(separator)
    depth, start, arguments = 1, call.end(), []
    for index in range(call.end(), len(body)):
        character = body[index]
        depth += (character in "([{") - (character in ")]}")
        if (character == "," and depth == 1) or depth == 0:
            arguments.append(script[first + start : first + index].strip())
            start = index + 1
        if depth == 0:  # the call must end where the script ends
            return not body[start:].strip() and arguments[1:2] in (["'application/json'"], ['"application/json"'])
    return False


class _KafkaReader:
    """Collect the values that a retried kafka:publish can send only once, element by element."""

    def __init__(self, found: list[tuple[str, str, int]]) -> None:
        self.found = found
        self.depth = 0
        self.scopes: list[int] = []  # the open until-successful scopes, by line
        # Per variable of the open flow that holds such a value: what holds it ("headers" for a header map, "" for the
        # key itself, or the field with the key) and the scopes it was set in
        self.variables: dict[str, tuple[str, list[int]]] = {}
        self.names: list[str] = []  # the open ee:set-variable elements, by variable name
        self.lines: list[int] = []  # the open kafka:publish elements

    def start(self, uri: str, local: str, attributes: dict[str, str], line: int) -> None:
        self.depth += 1
        if self.depth == 2:
            self.variables.clear()
        if (uri, local) == (CORE, "until-successful"):
            self.scopes.append(line)
        elif (uri, local) == (CORE, "set-variable"):
            self._set(attributes.get("variableName", ""), attributes.get("value", ""))
        elif (uri, local) == (EE, "set-variable"):
            self.names.append(attributes.get("variableName", ""))
        elif (uri, local) == (KAFKA, "publish"):
            self.lines.append(line)
            self._use("key", attributes.get("key", ""))

    def end(self, uri: str, local: str, body: str) -> None:
        self.depth -= 1
        if (uri, local) == (CORE, "until-successful"):
            self.scopes.pop()
        elif (uri, local) == (EE, "set-variable"):
            self._set(self.names.pop(), body)
        elif (uri, local) == (KAFKA, "headers") and self.lines:
            self._use("headers", body)
        elif (uri, local) == (KAFKA, "publish"):
            self.lines.pop()

    def _set(self, name: str, value: str) -> None:
        code = _mask(value, keep_strings=True)
        text = BINARY_FORMAT.sub("as Binary", _mask(value))
        is_map = MAP.search(text) is not None
        merged = [self.variables[read][1] for read, path in self._reads(code) if not path and self._holds(read)]
        key = None if KEY_CONVERTED.search(code) else RAW_KEY.search(code)
        self.variables.pop(name, None)
        if is_map and self._binary_values(text):
            self.variables[name] = ("headers", list(self.scopes))
        elif merged:
            self.variables[name] = ("headers", merged[0])
        elif key and bool(key.group(1)) == is_map:
            self.variables[name] = (key.group(1) or "", list(self.scopes))

    @staticmethod
    def _binary_values(text: str) -> bool:
        """Whether a map in the script gets a value made with "as Binary", there or by a function or variable."""
        text = BINARY_OPERAND.sub(" ", text)
        header, separator, body = text.rpartition("---")
        if AS_BINARY.search(body):
            return True
        names = [m.group(1) for m in DEFINITION.finditer(header) if separator and AS_BINARY.search(m.group(2))]
        return any(re.search(rf":\s*{name}\b", body) for name in names)

    def _holds(self, name: str) -> bool:
        return self.variables.get(name, ("", []))[0] == "headers"

    @staticmethod
    def _reads(expression: str) -> list[tuple[str, str]]:
        """The variables that the expression reads, each with the field that follows."""
        found = []
        for match in VARIABLE_READ.finditer(expression):
            field_name = re.match(r"\s*(?:\.|\[)\s*[\"']?(\w+)", expression[match.end() :])
            name = match.group("name") or match.group("quoted") or match.group("key")
            found.append((name, field_name.group(1) if field_name else ""))
        return found

    def _use(self, use: str, expression: str) -> None:
        for name, path in dict.fromkeys(self._reads(_mask(expression, keep_strings=True))):
            holds, scopes = self.variables.get(name, (None, []))
            held = holds == "headers" and not path if use == "headers" else holds == path
            if held and set(self.scopes) - set(scopes):  # a scope repeats the publish, not the variable
                self.found.append((use, name, self.lines[-1]))


def _plain_attributes(uri: str, attributes: dict[str, str]) -> dict[str, str]:
    """The attributes without a namespace, doc:name and doc:id as written, and the namespace of the element (xmlns)."""
    plain = {
        (f"doc:{name.rpartition(SEPARATOR)[2]}" if name.startswith(DOC + SEPARATOR) else name): value
        for name, value in attributes.items()
        if SEPARATOR not in name or name.startswith(DOC + SEPARATOR)
    }
    return {**plain, "xmlns": uri}


@dataclass
class _Mock:
    """A mock-when that returns a payload and no variables."""

    processor: str
    attributes: dict[str, str]  # what the processor must have
    line: int


@dataclass
class Suite:
    """What the rules need from one MUnit suite."""

    path: str
    schema_problems: list[tuple[str, str, int]] = field(default_factory=list)
    lost_events: list[tuple[str, int, int]] = field(default_factory=list)  # (test, line of the event, of the spy)
    mocks: list[_Mock] = field(default_factory=list)
    elements: list[tuple[str, dict[str, str]]] = field(default_factory=list)  # as in ConfigFile, for its own flows


STEPS_OF_TEST = ((MUNIT, "behavior"), (MUNIT, "execution"))


class _TestReader:
    """Collect the events that a spy clears and the mocks that return only a payload."""

    def __init__(self, suite: Suite) -> None:
        self.suite = suite
        self.open: list[tuple[str, str]] = []
        self.test = ""
        self.set_event = 0  # the line of the last munit:set-event that is a step of the test
        self.event: int | None = None  # its line, while it holds a payload or attributes that no step has used
        self.lost: tuple[str, int, int] | None = None  # an event that a spy cleared, until a step uses it
        self.mock: _Mock | None = None
        self.usable = True  # every attribute of the open mock can be compared
        self.returns: set[str] = set()

    def start(self, uri: str, local: str, attributes: dict[str, str], line: int) -> None:
        parent = self.open[-1] if self.open else ("", "")
        element = (uri, local)
        self.open.append(element)
        if element == (MUNIT, "test"):
            self.test, self.event, self.lost = attributes.get("name", ""), None, None
        elif parent in STEPS_OF_TEST:
            self._step(element, line)
        elif parent == (MUNIT, "set-event") and local in ("payload", "attributes") and self.open[-3] in STEPS_OF_TEST:
            self.event = self.set_event
        if element == (MUNIT_TOOLS, "mock-when"):
            self.mock, self.usable, self.returns = _Mock(attributes.get("processor", ""), {}, line), True, set()
        elif self.mock and element == (MUNIT_TOOLS, "with-attribute"):
            name, value = attributes.get("attributeName", ""), attributes.get("whereValue", "#[]")
            if "#[" in value or "${" in value or ":" in name.replace("doc:", "", 1):
                self.usable = False  # an expression, a placeholder or another namespace
            self.mock.attributes[name] = value
        elif self.mock and parent == (MUNIT_TOOLS, "then-return"):
            self.returns.add(local)

    def end(self) -> None:
        element = self.open.pop()
        if element == (MUNIT, "test"):
            self._use_event()
        elif element == (MUNIT_TOOLS, "mock-when") and self.mock:
            if self.usable and "payload" in self.returns and not self.returns & {"variables", "error"}:
                self.suite.mocks.append(self.mock)
            self.mock = None

    def _step(self, element: tuple[str, str], line: int) -> None:
        """A direct child of munit:behavior or munit:execution, in the order in which they run."""
        if element in ((MUNIT, "set-event"), (CORE, "set-payload")):
            self.set_event, self.event, self.lost = line, None, None
        elif element == (MUNIT_TOOLS, "spy"):
            if self.event:
                self.lost, self.event = (self.test, self.event, line), None
        elif element != (MUNIT_TOOLS, "mock-when"):  # it leaves the event as it is
            self._use_event()

    def _use_event(self) -> None:
        if self.lost:
            self.suite.lost_events.append(self.lost)
        self.event = self.lost = None


def parse_config(path: Path, project: Path) -> ConfigFile:
    """Read one configuration file; raise ExpatError when it is not well-formed, _UnsupportedError for a
    DOCTYPE or an encoding that Python cannot read."""
    config = ConfigFile(_relative(project, path))
    parser = xml.parsers.expat.ParserCreate(namespace_separator=SEPARATOR)
    depth = 0
    starts: list[int | None] = []  # per open element: the line where its text starts
    tags: list[str] = []  # the open elements, as "uri local"
    handlers: list[list[tuple[str, str | None, bool, int]]] = []  # the open error-handler elements
    bodies: list[list[str]] = []  # per open element: its text
    request_config: list[str] = []  # the open http:request-config, by name
    variables: list[str] = []  # the open ee:set-variable elements, by variable name
    transforms: list[list[list[Any]]] = []  # the open ee:transform elements and their scripts
    parallel: list[list[Any]] = []  # the open parallel-foreach elements: [line, has maxConcurrency, calls out]
    flow: list[str] = []  # the open top-level flow or sub-flow, by name
    consumer: list[str] = []  # the open kafka:consumer-config, by name
    # The open until-successful scopes: [line, has a try, methods of requests without a response validator]
    retries: list[list[Any]] = []
    # The open on-error-continue elements of a try inside an until-successful: [line, takes every error, raises]
    continues: list[list[Any]] = []
    in_async = 0  # how many async scopes are open
    schema = _SchemaReader(config.schema_problems)
    kafka = _KafkaReader(config.kafka_values_once)

    def doctype(*_: object) -> None:
        raise _UnsupportedError("a DOCTYPE declaration")

    def start(tag: str, attributes: dict[str, str]) -> None:
        nonlocal depth, in_async
        line = parser.CurrentLineNumber
        uri, _, local = tag.rpartition(SEPARATOR)
        parent = tags[-1] if tags else ""
        tags.append(tag)
        depth += 1
        schema.start(uri, local, attributes, line)
        kafka.start(uri, local, attributes, line)
        if (uri, local) == (WSC, "connection") and "address" in attributes:
            config.soap_addresses.append((attributes["address"].strip(), line))
        if uri == HTTP and local in ("request-connection", "listener-connection"):
            protocol = PLACEHOLDER.fullmatch(attributes.get("protocol", "").strip())
            if protocol:
                config.http_protocols.append((local, protocol.group(1), line))
        if (uri, local) == (CORE, "set-payload") and _json_text_only(attributes.get("value", "")):
            config.json_texts.append(("set-payload", line))
        if uri == KAFKA and local == "additional-property" and attributes.get("key", "").strip() in KAFKA_SERIALIZERS:
            chosen = attributes.get("value", "").strip()
            if chosen.startswith(KAFKA_CLIENT_CLASSES):
                config.kafka_serializers.append((attributes["key"].strip(), chosen, line))
        if uri == KAFKA and local.endswith("-connection"):
            if local.startswith("producer-"):
                config.producers.append((local, attributes.get("producerAck"), line))
            config.kafka_attributes += [
                (local, name, line) for name in KAFKA_REFERENCE_ATTRIBUTES if name in attributes
            ]
        if uri == CORE and local == "parallel-foreach":
            parallel.append([line, "maxConcurrency" in attributes, False])
        elif parallel and (
            ("config-ref" in attributes and not uri.endswith(LOCAL_MODULES)) or (uri == CORE and local == "flow-ref")
        ):
            for scope in parallel:
                scope[2] = True
        if depth == 2 and uri == CORE and local in ("flow", "sub-flow") and "name" in attributes:
            flow[:] = [attributes["name"]]
            config.flows.setdefault(attributes["name"], (local, False))
        elif depth == 2 and uri == CORE and local == "error-handler":
            flow[:] = [f"error-handler {attributes.get('name', '')}"]  # not a flow name: no flow-ref reaches it
        elif depth == 2:
            flow.clear()
        elif depth == 3 and flow and uri == HTTP and local == "listener":
            config.flows[flow[0]] = (config.flows[flow[0]][0], True)
        if depth == 2:
            consumer[:] = [attributes.get("name", "")] if uri == KAFKA and local == "consumer-config" else []
        elif depth == 3 and consumer and uri == KAFKA and local.endswith("-connection"):
            config.kafka_consumers[consumer[0]] = (
                attributes.get("maximumPollingInterval"),
                attributes.get("maximumPollingIntervalTimeUnit"),
            )
        if depth == 3 and flow and uri == KAFKA and local in ("message-listener", "batch-message-listener"):
            config.kafka_sources.append(
                (
                    flow[0],
                    attributes.get("config-ref", ""),
                    attributes.get("maximumPollingInterval"),
                    attributes.get("maximumPollingIntervalTimeUnit"),
                    line,
                )
            )
        if uri == CORE and local == "until-successful":
            retries.append([line, False, []])
        elif retries and uri == CORE and local == "try":
            retries[-1][1] = True
        elif retries and uri == HTTP and local == "request":
            retries[-1][2].append(attributes.get("method", "GET"))
        elif retries and uri == HTTP and local == "response-validator" and parent == HTTP + SEPARATOR + "request":
            retries[-1][2].pop()  # the request decides which statuses fail: not judged
        if (
            retries
            and uri == CORE
            and local == "on-error-continue"
            and len(tags) >= 3
            and tags[-3] == CORE + SEPARATOR + "try"
            and _directly_retried(tags)
        ):
            types = {t.strip().upper() for t in (attributes.get("type") or "ANY").split(",")}
            # An earlier on-error-propagate (or a shared handler) lets some errors reach the until-successful.
            earlier = any(handler[0] != "on-error-continue" for handler in (handlers[-1] if handlers else []))
            every = "when" not in attributes and bool(types & ANY_TYPES) and not earlier
            continues.append([line, every, False])
        elif continues and uri == CORE and local == "raise-error":
            continues[-1][2] = True
        if depth == 2 and uri == CORE and local == "configuration" and "defaultResponseTimeout" in attributes:
            config.default_response_timeout = attributes["defaultResponseTimeout"]
        if depth == 2 and uri == HTTP and local == "request-config" and "responseTimeout" in attributes:
            config.request_timeouts[attributes.get("name", "")] = attributes["responseTimeout"]
        if flow and depth > 2 and uri == HTTP and local == "request":
            config.flow_requests.setdefault(flow[0], []).append(
                (attributes.get("config-ref"), attributes.get("responseTimeout"), line, in_async > 0)
            )
        if flow and depth > 2 and uri == CORE and local == "flow-ref" and "name" in attributes:
            config.flow_calls.setdefault(flow[0], []).append((attributes["name"], in_async > 0))
        if uri == CORE and local == "async":
            in_async += 1
        config.elements.append((local, _plain_attributes(uri, attributes)))
        if uri == GATEWAY and local == "autodiscovery":
            config.autodiscoveries.append((attributes.get("flowRef", ""), line))
        if uri == CORE and local == "scheduler":
            value = attributes.get("disallowConcurrentExecution")
            if value is None or value.strip().lower() == "false":
                config.overlapping_schedulers.append(line)
        if uri == CORE and local == "error-handler":
            handlers.append([])
        elif handlers and parent == CORE + SEPARATOR + "error-handler":
            if uri == CORE and local in ("on-error-propagate", "on-error-continue"):
                handlers[-1].append((local, attributes.get("type"), "when" in attributes, line))
            elif uri == CORE and local == "on-error":
                handlers[-1].append((local, None, True, line))  # a shared handler: its type is not read here
        for attribute, value in attributes.items():
            if (
                SEPARATOR not in attribute
                and attribute not in NAME_ATTRIBUTES
                and (local, attribute) not in IMPLICIT_EXPRESSIONS
                and BARE_EXPRESSION.fullmatch(value.strip())
                and not FILE_NAME.search(value.strip())
            ):
                prefix = "" if uri == CORE else "ee:" if uri == EE else f"{uri.rstrip('/').rsplit('/', 1)[-1]}:"
                config.bare_expressions.append((f"{prefix}{local}", attribute, value.strip(), line))
        if uri == EE and local == "cache" and attributes.get("cachingStrategy-ref"):
            config.cache_strategies.add(attributes["cachingStrategy-ref"])
        elif uri == EE and local in ("invalidate-cache", "invalidate-key") and attributes.get("cachingStrategy-ref"):
            config.cache_invalidations.append((f"ee:{local}", attributes["cachingStrategy-ref"], line))
        if uri == CORE and local == "cron" and attributes.get("timeZone", "").strip():
            config.cron_zones.append((attributes["timeZone"].strip(), line))
        if (uri, local) in SCHEMA_ATTRIBUTES and attributes.get(SCHEMA_ATTRIBUTES[(uri, local)], "").strip():
            element = ("json:" if uri == JSON else "xml-module:") + local
            config.schema_files.append((element, attributes[SCHEMA_ATTRIBUTES[(uri, local)]].strip(), line))
        if uri == OAUTH and "refreshTokenWhen" in attributes:
            config.refresh_rules.append((attributes["refreshTokenWhen"], line))
        if uri == CORE and local == "logger":
            config.loggers.append((attributes.get("message"), attributes.get("level", "INFO").strip().upper(), line))
        variable_name = attributes.get("variableName", "").strip()
        dynamic = variable_name.startswith(("#[", "${"))
        if local == "set-variable" and uri in (CORE, EE) and not dynamic and re.search(r"\s", variable_name):
            config.spaced_variables.append((f"{'ee:' if uri == EE else ''}{local}", attributes["variableName"], line))
        if uri == CORE and local == "raise-error" and "type" in attributes:
            config.raised_errors.append((attributes["type"], line))
        if uri == CORE and local == "error-mapping":
            holders = [t for t in tags[:-1] if t != CORE + SEPARATOR + "error-mappings"]
            operation = holders[-1].rpartition(SEPARATOR)[0] if holders else ""
            config.error_mappings.append((attributes.get("sourceType"), attributes.get("targetType"), line, operation))
            if holders and holders[-1] == HTTP + SEPARATOR + "request" and config.requests:
                config.request_mappings.setdefault(len(config.requests), []).append((attributes, line))
        if uri == HTTP and local == "request-config":
            request_config.append(attributes.get("name", ""))
            config.request_configs[request_config[-1]] = (False, attributes.get("followRedirects"), line)
        elif uri == HTTP and local == "request":
            config.requests.append([attributes.get("config-ref"), attributes.get("followRedirects"), False, line, None])
        elif uri == EE and local == "set-variable":
            variables.append(attributes.get("variableName", ""))
        elif (
            uri == CORE
            and local == "set-variable"
            and attributes.get("variableName")
            and CREDENTIAL_HEADER.search(_mask(attributes.get("value", ""), keep_strings=True))
        ):
            config.credential_variables.add(attributes["variableName"])
        elif request_config and (
            (uri == HTTP and local == "authentication")
            or (
                uri == HTTP
                and local == "default-header"
                and CREDENTIAL_HEADER.search(attributes.get("key", "") + " " + attributes.get("value", ""))
            )
        ):
            _, follow, first = config.request_configs[request_config[-1]]
            config.request_configs[request_config[-1]] = (True, follow, first)
        if uri == EE and local == "transform":
            transforms.append([])
        elif transforms and uri == EE and local in TRANSFORM_SCRIPTS:
            name = attributes.get("variableName", "") if local == "set-variable" else None
            transforms[-1].append([name, attributes.get("resource"), "", line])
        starts.append(None)
        bodies.append([])
        if depth == 2 and "name" in attributes:
            config.globals.setdefault(attributes["name"], uri)
        if uri == CORE and local == "configuration-properties" and "file" in attributes:
            # Mule 4.9.22 found config\dev.yaml on macOS too (measured), so a backslash is a folder separator.
            config.property_files.append(attributes["file"].replace("\\", "/"))
        if uri == SECURE and local == "config" and "file" in attributes:
            config.secure_files.append(attributes["file"])
        if uri == CORE and local == "global-property" and "name" in attributes:
            config.global_properties.add(attributes["name"])
        if uri == CORE and local == "import" and "file" in attributes:
            config.imports.append(attributes["file"])
        for name, value in attributes.items():
            if name == "config-ref":
                config.references.append((value, uri, line))
            config.placeholders.extend((match.group(1), line) for match in PLACEHOLDER.finditer(value))
            if uri == CORE and local == "logger" and name == "message":
                # A logger message is a template: literal text with #[...] expressions anywhere in it.
                config.scripts.extend((expression, line) for expression in _expressions(value))
            elif value.startswith("#["):
                config.scripts.append((value[2:-1] if value.endswith("]") else value[2:], line))

    def text(data: str) -> None:
        if bodies:
            if starts[-1] is None:
                starts[-1] = parser.CurrentLineNumber
            bodies[-1].append(data)

    def end(tag: str) -> None:
        nonlocal depth, in_async
        depth -= 1
        schema.end()
        if tag == CORE + SEPARATOR + "async":
            in_async -= 1
        tags.pop()
        if tag == CORE + SEPARATOR + "error-handler":
            config.error_handlers.append(handlers.pop())
        elif tag == HTTP + SEPARATOR + "request-config":
            request_config.pop()
        elif tag == EE + SEPARATOR + "transform":
            config.transforms.append(transforms.pop())
        elif tag == CORE + SEPARATOR + "on-error-continue" and continues:
            handler_line, every, raises = continues.pop()
            if every and not raises and retries:
                config.swallowed_retries.append((retries[-1][0], handler_line))
        elif tag == CORE + SEPARATOR + "until-successful" and retries:
            scope_line, has_try, methods = retries.pop()
            if methods and not has_try:
                config.unfiltered_retries.append((scope_line, methods))
            if retries and has_try:
                retries[-1][1] = True
        elif tag == CORE + SEPARATOR + "parallel-foreach":
            line, bounded, calls = parallel.pop()
            if calls and not bounded:
                config.unbounded_parallel.append(line)
        first, body = starts.pop(), "".join(bodies.pop())
        uri, _, local = tag.rpartition(SEPARATOR)
        kafka.end(uri, local, body)
        if (uri, local) == (OS, "default-value") and first is not None and NULL_DEFAULT.fullmatch(body):
            config.null_defaults.append(first)
        if (uri, local) in SENT_CONTENT and first is not None and _json_text_only(body):
            config.json_texts.append((SENT_CONTENT[(uri, local)], first))
        if tag == DB + SEPARATOR + "sql" and first is not None and body.strip():
            config.sql_texts.append((body, first))
        if transforms and tag in {EE + SEPARATOR + name for name in TRANSFORM_SCRIPTS} and first is not None:
            transforms[-1][-1][2:] = [body, first]
        name = variables.pop() if tag == EE + SEPARATOR + "set-variable" else None
        if first is None or not body.strip():
            return
        if name and CREDENTIAL_HEADER.search(_mask(body, keep_strings=True)):
            config.credential_variables.add(name)
        in_request = bool(tags) and tags[-1] == HTTP + SEPARATOR + "request" and bool(config.requests)
        # Header names are string literals in the DataWeave map, so only the comments are removed.
        headers = tag == HTTP + SEPARATOR + "headers" and in_request
        if headers and CREDENTIAL_HEADER.search(_mask(body, keep_strings=True)):
            config.requests[-1][2] = True
        elif headers and (variable := HEADER_VARIABLE.match(_mask(body))):
            config.requests[-1][4] = variable.group(1)
        config.placeholders.extend(
            (match.group(1), first + body.count("\n", 0, match.start())) for match in PLACEHOLDER.finditer(body)
        )
        # Element text is DataWeave in the ee: elements (such as ee:set-payload) or when written as #[...];
        # other text, such as SQL in db:sql, is not.
        if tag.rpartition(SEPARATOR)[0] == EE:
            config.scripts.append((body, first))
        elif body.lstrip().startswith("#["):
            start = body.index("#[") + 2
            script = body[start:].rstrip()
            config.scripts.append((script.removesuffix("]"), first + body.count("\n", 0, start)))

    parser.StartDoctypeDeclHandler = doctype
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = text
    _parse_all(parser, path)
    return config


def _parse_all(parser: xml.parsers.expat.XMLParserType, path: Path) -> None:
    content = path.read_bytes()
    _check_encoding(content)
    parser.Parse(content, True)


def _check_encoding(content: bytes) -> None:
    """Raise _UnsupportedError when Python cannot decode the encoding that the XML declaration names. A separate
    parser without handlers does it, so that a LookupError or ValueError can only come from the encoding."""
    try:
        xml.parsers.expat.ParserCreate().Parse(content[: content.find(b">") + 1], True)
    except xml.parsers.expat.ExpatError:
        pass  # the declaration alone is no document; the real parser reports what is wrong with the file
    except (LookupError, ValueError) as err:
        raise _UnsupportedError(f"the encoding in its XML declaration cannot be read ({err})") from err


def _matching_files(resources: Path, name: str) -> list[Path] | None:
    """Return the files a property file name selects; None when a placeholder makes the name unsafe."""
    pattern = re.sub(r"\*+", "*", PLACEHOLDER.sub("*", name))
    if pattern.startswith(("/", "\\")) or ".." in Path(pattern).parts or "${" in pattern:
        return None
    if "*" not in pattern:
        return [resources / pattern] if (resources / pattern).is_file() else []
    # A placeholder can match any file, so only property files count.
    return sorted(
        path for path in resources.glob(pattern) if path.is_file() and path.suffix.lower() in PROPERTY_SUFFIXES
    )


def _property_values(configs: list[ConfigFile], project: Path) -> dict[str, set[str]]:
    """Every value that the project's property files give each key, in any environment; unreadable files are skipped."""
    values: dict[str, set[str]] = {}
    for config in configs:
        for name in config.property_files:
            for folder in (project / "src" / "main" / "resources", project / "src" / "test" / "resources"):
                for path in _matching_files(folder, name) or []:
                    try:
                        entries = read_properties(path)
                    except (OSError, ValueError):
                        continue
                    for key, value in entries.items():
                        values.setdefault(key, set()).add(value)
    return values


def _keys_or_error(path: Path) -> set[str] | str:
    """Return the keys of a property file, or why it could not be read."""
    try:
        return read_property_keys(path)
    except (OSError, ValueError) as err:
        return str(err)


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _parse_or_finding(path: Path, project: Path) -> ConfigFile | Finding:
    """Parse a configuration file, or return the finding that explains why it could not be analysed."""
    try:
        return parse_config(path, project)
    except (xml.parsers.expat.ExpatError, _UnsupportedError, OSError) as err:
        return _not_read(err, path, _relative(project, path))


def _not_read(err: Exception, path: Path, file: str) -> Finding:
    if isinstance(err, xml.parsers.expat.ExpatError):
        message = f"Not well-formed XML: {xml.parsers.expat.ErrorString(err.code)}"
        prefix = _undeclared_prefix(path, (err.lineno, err.offset)) if err.code == UNBOUND_PREFIX else None
        if prefix:
            uri = {"doc": DOC, "xsi": "http://www.w3.org/2001/XMLSchema-instance"}.get(prefix)
            what = f'xmlns:{prefix}="{uri}"' if uri else f"xmlns:{prefix} and its schema location"
            message += f" '{prefix}'. Declare {what} on the root element"
        return Finding(CHECK, "error", message, file, err.lineno, err.offset + 1, "xml", unreadable=file)
    return Finding(CHECK, "warning", f"File not analysed: {err}", file, rule="xml", unreadable=file)


def _undeclared_prefix(path: Path, place: tuple[int, int]) -> str | None:
    """The first prefix without an xmlns declaration in the element at this line and column, where the parser stopped
    with "unbound prefix": its message does not name the prefix."""
    parser = xml.parsers.expat.ParserCreate()  # without namespaces it reads past an undeclared prefix
    scopes = [{"xml", "xmlns"}]
    found: list[str] = []

    def start(tag: str, attributes: dict[str, str]) -> None:
        scopes.append(scopes[-1] | {name[6:] for name in attributes if name.startswith("xmlns:")})
        if (parser.CurrentLineNumber, parser.CurrentColumnNumber) == place:
            prefixes = (name.partition(":")[0] for name in (tag, *attributes) if ":" in name)
            found.extend(prefix for prefix in prefixes if prefix not in scopes[-1])

    parser.StartElementHandler = start
    parser.EndElementHandler = lambda _: scopes.pop()
    with contextlib.suppress(xml.parsers.expat.ExpatError, OSError):  # a later mistake: what came before still counts
        parser.Parse(path.read_bytes(), True)
    return found[0] if found else None


def _read_suites(project: Path) -> tuple[list[Suite], list[Finding]]:
    """The MUnit suites, and a finding for each one that cannot be read. They are read apart from the application's
    files: a mistake in a test must not stop the other rules, which need every file of the application."""
    folder = project / "src" / "test" / "munit"
    suites, findings = [], []
    for path in sorted(folder.rglob("*.xml")) if folder.is_dir() else []:
        file = _relative(project, path)
        try:
            suites.append(_read_suite(path, file))
        except (xml.parsers.expat.ExpatError, _UnsupportedError, OSError) as err:
            findings.append(_not_read(err, path, file))
    return suites, findings


def _read_suite(path: Path, file: str) -> Suite:
    suite = Suite(file)
    schema, tests = _SchemaReader(suite.schema_problems), _TestReader(suite)
    parser = xml.parsers.expat.ParserCreate(namespace_separator=SEPARATOR)

    def start(tag: str, attributes: dict[str, str]) -> None:
        uri, _, local = tag.rpartition(SEPARATOR)
        schema.start(uri, local, attributes, parser.CurrentLineNumber)
        tests.start(uri, local, attributes, parser.CurrentLineNumber)
        suite.elements.append((local, _plain_attributes(uri, attributes)))

    def end(_: str) -> None:
        schema.end()
        tests.end()

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    _parse_all(parser, path)
    return suite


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


def check_mocks_and_events(project: Path, elements: list[tuple[str, dict[str, str]]]) -> list[Finding]:
    """The rules event-before-spy and mock-target, for munit_run.py."""
    suites, _ = _read_suites(project)
    return check_lost_events(suites) + check_mock_targets(suites, elements)


def _schema_findings(file: str, problems: list[tuple[str, str, int]]) -> list[Finding]:
    return [
        Finding(CHECK, "error", message, file, line, rule="schema", subject=subject)
        for subject, message, line in problems
    ]


def _identity(path: Path) -> tuple[int, int]:
    status = path.stat()
    return status.st_dev, status.st_ino


class _Library:
    """A folder that mirrors the classpath of the dependency jars, filled on first use: their property files, and
    the .xml entries that imports name."""

    def __init__(self, project: Path, folder: Path) -> None:
        self.project, self.path = project, folder
        self._entries: dict[str, Path] | None = None

    def entries(self) -> dict[str, Path]:
        if self._entries is None:
            self._entries = _jar_entries(self.project, self.path)
        return self._entries


def _read_imports(
    project: Path, configs: list[ConfigFile], library: _Library
) -> tuple[list[ConfigFile | Finding], list[ConfigFile], list[str]]:
    """Follow the imports: project files are linted, files from dependency jars only supply globals and property files.

    Returns the imported project files (or the findings for those that could not be read), the library files, and
    the imports that could be read neither from the project nor from a jar of the local Maven repository. The jar
    entries are copied into library, which mirrors the classpath; the property files of the jars go there too.
    """
    root, resources = project / "src" / "main" / "mule", project / "src" / "main" / "resources"
    # Files are told apart by identity: on a file system that ignores case, Common.xml and common.xml are one file.
    read = {_identity(project / config.path) for config in configs}
    seen: set[str] = set()  # the jar entries
    found: list[ConfigFile | Finding] = []
    library_configs: list[ConfigFile] = []
    unreadable: list[str] = []
    pending = [name for config in configs for name in config.imports]
    while pending:  # imported files can import other files
        name = pending.pop(0)
        local = None if "${" in name else local_file(project, (resources, root), name)
        if local is not None:
            if _identity(local) in read:
                continue
            read.add(_identity(local))
            parsed = _parse_or_finding(local, project)
            found.append(parsed)
            if isinstance(parsed, ConfigFile):
                pending += parsed.imports
            continue
        jars = library.entries()
        entry = name.lstrip("/")
        if "${" in name or entry not in jars or f"jar:{entry}" in seen:
            if "${" in name or entry not in jars:
                unreadable.append(name)
            continue
        seen.add(f"jar:{entry}")
        copy = _library_target(library.path, entry)
        copied = False
        if copy is not None:
            with contextlib.suppress(OSError, zipfile.BadZipFile), zipfile.ZipFile(jars[entry]) as archive:
                copied = _copy_entry(archive, entry, copy)
        if copy is None or not copied:
            unreadable.append(name)
            continue
        try:
            parsed_library = parse_config(copy, library.path)
        except (xml.parsers.expat.ExpatError, _UnsupportedError, OSError):
            unreadable.append(name)
            continue
        parsed_library.path = f"{jars[entry].name}!/{entry}"
        library_configs.append(parsed_library)
        pending += parsed_library.imports
    return found, library_configs, list(dict.fromkeys(unreadable))


# A jar entry larger than this is not copied: configuration and property files are small.
LIBRARY_ENTRY_LIMIT = 5 * 1024 * 1024


def _library_target(library: Path, entry: str) -> Path | None:
    """Where a jar entry goes in the library folder; None for an entry that could leave it or is not a file."""
    if entry.startswith(("/", "META-INF/")) or entry.endswith("/") or "\\" in entry or ".." in entry.split("/"):
        return None
    target = (library / entry).resolve()
    return target if target.is_relative_to(library.resolve()) else None


def _copy_entry(archive: zipfile.ZipFile, entry: str, target: Path) -> bool:
    """Copy one jar entry; False when it is too large or cannot be written, such as a file where a folder is."""
    try:
        if archive.getinfo(entry).file_size > LIBRARY_ENTRY_LIMIT:
            return False
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(archive.read(entry))
    except (OSError, KeyError, zipfile.BadZipFile):
        return False
    return True


def _jar_entries(project: Path, library: Path) -> dict[str, Path]:
    """The .xml entries of the dependency jars, by entry name; the property files of the jars are copied into
    library. The first jar that holds an entry wins."""
    entries: dict[str, Path] = {}
    for jar in dependency_jars(project):
        with contextlib.suppress(OSError, zipfile.BadZipFile), zipfile.ZipFile(jar) as archive:
            for entry in archive.namelist():
                target = _library_target(library, entry)
                if target is None:
                    continue
                if entry.endswith(".xml"):
                    entries.setdefault(entry, jar)
                elif entry.lower().endswith(PROPERTY_SUFFIXES) and not target.exists():
                    _copy_entry(archive, entry, target)
    return entries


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


def _count(items: list[str], one: str, many: str) -> str:
    return f"1 {one}" if len(items) == 1 else f"{len(items)} {many}"


def _names_only(names: list[str], line: int) -> list[tuple[str, str, int | None]]:
    """The keys of a finding that shows only the first place of each name: that place can move to another file."""
    return [("", name, line) for name in names]


def _listed(names: list[str], limit: int = 10) -> str:
    return ", ".join(names[:limit]) + (f" and {len(names) - limit} more" if len(names) > limit else "")


def check_properties(
    configs: list[ConfigFile],
    project: Path,
    library: _Library | None = None,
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
                files = _matching_files(resources, name)
                if files is not None:
                    files += _matching_files(test_resources, name) or []
                if files == [] and library is not None:
                    library.entries()  # copies the property files of the dependency jars
                    files = _matching_files(library.path, name)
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
                    keys = _keys_or_error(path)
                    shown = None
                    if library is not None and path.resolve().is_relative_to(library.path):
                        shown = f"{path.resolve().relative_to(library.path).as_posix()} in a dependency jar"
                    in_jar = shown is not None
                    if isinstance(keys, str) and (from_jar or in_jar):
                        unreadable.append(shown or name)  # a library file: like an import that cannot be read
                    elif isinstance(keys, str):
                        message = (
                            f"Property file '{_relative(project, path)}' could not be read ({keys}), so property keys "
                            "were not checked."
                        )
                        problem = Finding(
                            CHECK,
                            "warning",
                            message,
                            config.path,
                            rule="property",
                            subject=f"file {_relative(project, path)}",
                        )
                        problem.unreadable = _relative(project, path)
                        problems.append(problem)
                    else:
                        target |= keys
    if problems:
        return problems, False
    first: dict[str, tuple[str, int]] = {}
    count: dict[str, int] = {}
    for config in configs:
        for key, line in config.placeholders:
            prefix, separator, rest = key.partition("::")
            if separator and prefix != "secure":
                continue  # another properties provider, such as file::
            if (rest in secure) if separator else (key in plain):
                continue
            first.setdefault(key, (config.path, line))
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
        places = _names_only([key], line)
        findings.append(Finding(CHECK, "warning", message, file, line, rule="property", keys=places))
    return findings, True


def _regex_allowed(script: str, out: list[str], index: int) -> bool:
    """Tell whether a "/" at index starts a regex literal rather than a division."""
    k = index - 1
    while k >= 0 and script[k].isspace():
        k -= 1
    if k < 0:
        return True
    if out[k] == " ":
        return False  # a string or comment ends here: an operand, so "/" divides
    if script[k] in REGEX_PRECEDERS:
        return True
    start = k
    while start > 0 and (script[start - 1].isalnum() or script[start - 1] == "_"):
        start -= 1
    return script[start : k + 1] in REGEX_KEYWORDS


def _regex_end(script: str, index: int) -> int | None:
    """Return the end of the regex literal that starts at index, or None when the line has no closing "/"."""
    k = index + 1
    in_class = False
    while k < len(script) and script[k] != "\n":
        if script[k] == "\\":
            k += 2
            continue
        if script[k] == "[":
            in_class = True
        elif script[k] == "]":
            in_class = False
        elif script[k] == "/" and not in_class:
            return k + 1
        k += 1
    return None


def _mask(script: str, keep_strings: bool = False) -> str:
    """Blank the strings, regex literals and comments of a DataWeave script, keeping every line break in place.
    With keep_strings, string literals stay as they are."""
    out = list(script)
    i = 0
    while i < len(script):
        end: int | None
        if script.startswith("//", i):
            end = script.find("\n", i)
            end = len(script) if end < 0 else end
        elif script.startswith("/*", i):
            end = script.find("*/", i + 2)
            end = len(script) if end < 0 else end + 2
        elif script[i] in "\"'`":
            end = i + 1
            while end < len(script) and script[end] != script[i]:
                end += 2 if script[end] == "\\" else 1
            end = min(end + 1, len(script))
            if keep_strings:
                i = end
                continue
        elif script[i] == "/" and _regex_allowed(script, out, i):
            end = _regex_end(script, i)
            if end is None:
                i += 1
                continue
        else:
            i += 1
            continue
        for k in range(i, end):
            if out[k] != "\n":
                out[k] = " "
        i = end
    return "".join(out)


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


def _template_start(template: str, position: int) -> int:
    """Return where the next unescaped #[ starts.

    As in Mule's template parser, a backslash right before #[ makes it literal text, whatever comes before it.
    """
    start = template.find("#[", position)
    while start > 0 and template[start - 1] == "\\":
        start = template.find("#[", start + 2)
    return start


def _expressions(template: str) -> list[str]:
    """Return the #[...] expressions embedded in a template, such as a logger message."""
    found = []
    start = _template_start(template, 0)
    while start >= 0:
        body = template[start + 2 :]
        depth = 1
        for index, char in enumerate(_mask(body)):
            depth += {"[": 1, "]": -1}.get(char, 0)
            if depth == 0:
                found.append(body[:index])
                start = _template_start(template, start + 2 + index + 1)
                break
        else:
            found.append(body)
            break
    return found


def _imports(script: str, *, module_file: bool) -> list[tuple[str, int]]:
    """Return (module, line offset) for each import in the header of a DataWeave script.

    The header ends at the first "---" outside strings, regex literals, comments and nested blocks. A .dwl
    file without one is a module and is all header; an inline expression without one has no header.
    """
    masked = _mask(script)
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
            name = _relative(project, path)
            findings.append(Finding(CHECK, "warning", message, name, rule="dw-module", unreadable=name))
        else:
            sources.append((_relative(project, path), text, 1, True))
    read_all = not findings
    unknown: dict[str, tuple[str, int]] = {}
    hyphens: dict[str, tuple[str, int]] = {}
    uses: dict[str, int] = {}
    for file, text, first, module_file in sources:
        for module, offset in _imports(text, module_file=module_file):
            if "-" in module and not module.startswith("java!"):
                hyphens.setdefault(module, (file, first + offset))
                continue
            if module.startswith("java!") or module in DATAWEAVE_MODULES or module in local:
                continue
            unknown.setdefault(module, (file, first + offset))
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
        count = f" (imported {uses[module]} times)" if uses[module] > 1 else ""
        message = (
            f"DataWeave module '{module}'{count} is not in the DataWeave 2.9 standard library or in "
            "src/main/resources; unless a dependency supplies it, the scripts that import it fail when they run."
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


# The HTTP status code of the message attributes, a Number. Not a longer path such as payload.attributes.statusCode.
_STATUS_PATH = r"(?<![\w.?$])(?:message\??\.)?(?:error\??\.errorMessage\??\.)?attributes\??\.statusCode\b"
_TEXT = r"(?P<q>[\"'])[^\"'\n]*(?P=q)"
STATUS_TEXT = (
    re.compile(rf"(?P<path>{_STATUS_PATH})(?:\s+default\s+\d+)?\s*\)?\s*(?P<op>==|!=)\s*{_TEXT}"),
    re.compile(
        rf"{_TEXT}\s*(?P<op>==|!=)\s*(?P<open>\()?\s*(?P<path>{_STATUS_PATH})"
        r"(?(open)(?:\s+default\s+\d+)?\s*\))(?!\s*(?:as\b|default\b|\.))"
    ),
)


def _dataweave_sources(configs: list[ConfigFile], project: Path) -> list[tuple[str, str, int]]:
    """(file, DataWeave text, its first line) for each script of the configuration files and each .dwl file."""
    resources = project / "src" / "main" / "resources"
    sources = [(c.path, text, line) for c in configs for text, line in c.scripts]
    for path in sorted(resources.rglob("*.dwl")) if resources.is_dir() else []:
        text = _read_text(path)
        if text is not None:  # check_dataweave_modules reports a file it cannot read
            sources.append((_relative(project, path), text, 1))
    return sources


def check_status_code_text(configs: list[ConfigFile], project: Path) -> list[Finding]:
    """A status code of the message attributes, a Number, compared with == or != to a string."""
    findings = []
    for file, text, first in _dataweave_sources(configs, project):
        masked = _mask(text)
        for pattern in STATUS_TEXT:
            for match in pattern.finditer(text):
                start, quote = match.start("path"), match.start("q")
                if masked[start] == " " or masked[quote] != " ":
                    continue  # the path is inside a string or comment, or the quote does not start a string
                outcome = "always false" if match.group("op") == "==" else "always true"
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
    r"(?<![\w.$?])error\??\.(?:(?:childErrors|suppressedErrors)(?:\s*\[[^\]\n]*\])?\s*\??\.)?"
    r"(?P<field>muleMessage|errors)\b"
)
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
        masked = _mask(text)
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
    return problems


def check_date_patterns(configs: list[ConfigFile], project: Path) -> list[Finding]:
    """A date format in DataWeave whose letters do not mean what they seem to: Y, h, D, or an unquoted T."""
    findings = []
    for file, text, first in _dataweave_sources(configs, project):
        masked = _mask(text)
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
_INFIX = re.compile(r"(?<![\w.$])(?P<name>contains|startsWith|endsWith|matches)(?=\s)")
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


def _is_infix(with_strings: str, match: re.Match[str]) -> bool:
    """Whether a name is an infix call: an operand ends before it, and it is no key and no operand itself."""
    before = _tail(with_strings, match.start())
    previous = re.search(r"(\w+)$", before)
    if not before or not _OPERAND_END.match(before[-1]) or (previous and previous.group(1) in _NOT_OPERANDS):
        return False  # a prefix call such as contains(a, b), or the start of an expression
    return not _NOT_INFIX_AFTER.match(with_strings, match.end())


def _infix_logical(text: str) -> list[_Call]:
    """Each infix call whose right operand runs into an "and" or "or"."""
    masked, with_strings = _mask(text), _mask(text, keep_strings=True)
    found = []
    for match in _INFIX.finditer(masked):
        if not _is_infix(with_strings, match):
            continue
        depth, index = 0, match.end()
        while index < len(masked):
            char = masked[index]
            if char in "([{":
                depth += 1
            elif char in ")]}":
                depth -= 1
                if depth < 0:
                    break
            elif depth == 0:
                if _ENDS.match(masked, index):
                    break
                logical = _LOGICAL.match(masked, index)
                if logical and (index == 0 or not (masked[index - 1].isalnum() or masked[index - 1] in "_$.#@*&")):
                    if text[match.end() : index].strip():  # a right operand stands before the and / or
                        found.append((match.start(), match.group("name"), logical.group("op"), index))
                    break
            index += 1
    return found


# Where the left operand of an infix call starts, scanning backwards at one nesting level.
_LEFT_STOPS = re.compile(
    r"(?:,|;|->|---|(?<![=!<>~])=(?!=)|(?<!:):(?!:)|(?<![\w.$@#])(?:if|else|var|fun|do|case|match|unless|otherwise|default))$"
)
_CONDITION = re.compile(r"(?<![\w.$@#])(?:if|unless)\s*$")
_LEFT_LOGICAL = re.compile(r"(?<![\w.$@#])(?:and|or|not)$")
_MOD = re.compile(r"(?<![\w.$@#:])mod\b(?!\s*[(:.])")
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
    masked, with_strings = _mask(text), _mask(text, keep_strings=True)
    found = []
    for match in _MOD.finditer(masked):
        if not _is_infix(with_strings, match):
            continue
        depth, index = 0, match.end()
        while index < len(masked):
            char = masked[index]
            if char in "([{":
                depth += 1
            elif char in ")]}":
                depth -= 1
                if depth < 0:
                    break
            elif depth == 0:
                if _ENDS.match(masked, index):
                    break
                named = masked[index - 1].isalnum() or masked[index - 1] in "_$.#@*&"
                operator = _AFTER_MOD.match(masked, index) or (None if named else _LOGICAL.match(masked, index))
                if operator and masked[match.end() : index].strip():
                    found.append((match.start(), "mod", operator.group(0), index))
                    break
            index += 1
    return found


def _infix_left(text: str) -> list[_Call]:
    """Each infix call whose left operand takes the operator before it."""
    masked, with_strings = _mask(text), _mask(text, keep_strings=True)
    found = []
    for match in sorted([*_INFIX.finditer(masked), *_MOD.finditer(masked)], key=lambda m: m.start()):
        if not _is_infix(with_strings, match):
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
    """An infix call such as contains or mod, without parentheses, whose operands take an operator beside the call."""
    findings = []
    for file, text, first in _dataweave_sources(configs, project):
        right = [*_infix_logical(text), *_mod_right(text)]
        left = _infix_left(text)
        masked = _mask(text) if left or right else ""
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
            measured = (
                "Measured on Mule 4.9.22: '7 mod 2 == 1' fails (\"You called the function 'mod' with these "
                "arguments\"), and '7 mod 4 + 1' is 2"
                if name == "mod"
                else 'Measured on Mule 4.9.9: \'["a"] contains "a" and false\' fails ("Cannot coerce String (a) to '
                'Boolean"), and with a Boolean operand the result is wrong without an error'
            )
            form = _parentheses(masked, position, f"(a {name} b) {op} c", first=position not in second)
            message = (
                f"'{name} ... {op}': in DataWeave the right operand of {name} runs to the end of the expression, "
                f"so it takes the '{op}' and what follows. {measured}. Put parentheses around the call: "
                f"{form}."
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


def _concat_defaults(text: str) -> list[tuple[int, str]]:
    """(position, operand) for each "a ++ b default c" whose ++ stands at the same level as the default."""
    masked, with_strings = _mask(text), _mask(text, keep_strings=True)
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


ANY_TYPES = frozenset({"ANY", "MULE:ANY"})
# Parent error types, measured on Mule 4.9.9 with HTTP connector 1.11.1 (error.errorType.parentErrorType, and a
# handler for the parent placed first took the child). Every other HTTP: type measured has MULE:ANY as its parent.
ERROR_PARENTS = {
    "HTTP:UNAUTHORIZED": "HTTP:CLIENT_SECURITY",
    "HTTP:FORBIDDEN": "HTTP:CLIENT_SECURITY",
    "HTTP:CLIENT_SECURITY": "MULE:CLIENT_SECURITY",
    "MULE:CLIENT_SECURITY": "MULE:SECURITY",
    "HTTP:CONNECTIVITY": "MULE:CONNECTIVITY",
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
                judged = local != "on-error" and not any("*" in t or "${" in t for t in types)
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
        for element, line in config.json_texts:
            sent = element != "set-payload"
            message = (
                f"{element} holds only write(..., 'application/json') and no output directive. Mule writes that text "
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
                    f"protocol on http:{element} reads ${{{key}}}, which a property file sets to {value!r}. The "
                    "connector takes only HTTP and HTTPS, in capital letters, so the application does not start "
                    f"(\"Could not transform simple value '{value}' to type 'Protocol'\", measured on Mule 4.9.22). "
                    f"MUnit shows it only when it starts this configuration. {fix} in the property file."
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


def team_error_namespaces(project: Path) -> set[str] | None:
    """errors.custom-namespace in upper case, only when the team's conventions file sets it."""
    try:
        result = conventions.effective(project)
    except conventions.ConventionsError:
        return None  # conventions.py reports an invalid team file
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
                for listed in (type_ or "").split(","):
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
            message = (
                f'{element} {attribute}="{value}" has no #[ ], so Mule takes it as the text "{value}", not as the '
                'value it names (measured on Mule 4.9.22: correlationId="vars.myId" sent the text vars.myId). '
                f'Write {attribute}="#[{value}]".'
            )
            findings.append(Finding(CHECK, "warning", message, config.path, line, rule="expression-brackets"))
    return findings


# A check of the status code for 401 with a number, such as attributes.statusCode == 401 or [401, 403] contains ...
_STATUS_401 = re.compile(r"attributes\s*\.\s*statusCode")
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
            masked = _mask(expression)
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
            elif not (_STATUS_401.search(masked) and _NUMBER_401.search(masked)):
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


def _interpolation_in_sql_quotes(content: str, quote: str) -> bool:
    """Whether a $(...) of a DataWeave string stands inside an SQL quote, read from left to right."""
    in_quote, index = False, 0
    while index < len(content):
        if content.startswith("$(", index):
            if in_quote:
                return True
            depth, index = 0, index + 1
            while index < len(content):  # skip the interpolated expression, whose quotes are its own
                depth += content[index] == "("
                depth -= content[index] == ")"
                index += 1
                if depth == 0:
                    break
        elif content.startswith(quote, index):
            in_quote, index = not in_quote, index + len(quote)
        else:
            index += 1
    return False


def _quoted_interpolation(expression: str) -> bool:
    """An interpolation $(...) inside SQL quotes: \\'...\\' in a DataWeave string in single quotes, '...' in one in
    double quotes."""
    for match in _DW_STRING.finditer(expression):
        single, double = match.group(1), match.group(2)
        if (single is not None and _interpolation_in_sql_quotes(single, "\\'")) or (
            double is not None and _interpolation_in_sql_quotes(double, "'")
        ):
            return True
    return False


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
                if _quoted_interpolation(expression):
                    problem = "puts a value into the SQL text inside quotes with $(...)"
                elif "++" in _mask(expression):
                    problem = "is built with ++"
                else:
                    continue  # an interpolation outside quotes, such as a table name, is a dynamic query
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
    for root in pom_chain(project / "pom.xml", local_repository()):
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
# Inside a longer expression: the headers or query parameters as a whole, not one field of them.
WHOLE_HEADERS = re.compile(
    r"(?<!sizeOf\()(?<!keysOf\()(?<!isEmpty\()(?<!namesOf\()"
    r"\battributes\.(?:headers|queryParams)\b(?!\s*(?:[.\[]|==|!=|\)\s*(?:==|!=|>|<)))"
)
QUIET_LEVELS = {"DEBUG", "TRACE"}
# A secure property read into the message: a placeholder, or p() / Mule::p() in an expression.
SECRET_READ = re.compile(r"\$\{\s*secure::|\bp\s*\(\s*['\"]secure::")
# Only whether the value is set: p('secure::x') == null, != null, or isEmpty(p('secure::x')).
SECRET_PRESENCE = re.compile(
    r"\bp\s*\(\s*['\"]secure::[^'\"]*['\"]\s*\)\s*(?:==|!=)\s*null|isEmpty\s*\(\s*(?:Mule::)?p\s*\(\s*['\"]secure::"
)


def check_loggers(configs: list[ConfigFile]) -> list[Finding]:
    """Core loggers that write secrets, or whole attributes or messages at INFO and above."""
    findings = []
    for config in configs:
        if "!/" in config.path:
            continue  # a file from a dependency jar
        for message, level, line in config.loggers:
            if message is not None and SECRET_READ.search(message) and not SECRET_PRESENCE.search(message):
                text = (
                    "This logger writes a secure property: the log gets its value in clear text. Log that the value "
                    "is set, never the value."
                )
                findings.append(Finding(CHECK, "warning", text, config.path, line, rule="logger-secret"))
            if level in QUIET_LEVELS:
                continue
            inside = " ".join(_expressions(message)) if message is not None else ""
            if message is None or WHOLE_LOGGED.fullmatch(message.strip()) or WHOLE_HEADERS.search(inside):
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


# Modules whose operations take a config-ref but call no other system.
LOCAL_MODULES = ("/validation", "/os", "/json-logger")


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


def check_unfiltered_retries(configs: list[ConfigFile]) -> list[Finding]:
    """An until-successful around an http:request without a try inside: every error is retried, a 4xx too."""
    findings = []
    for config in configs:
        for line, methods in config.unfiltered_retries:
            unsafe = sorted({m.upper() for m in methods if m.upper() in ("POST", "PATCH")})
            duplicate = (
                f" A {' or '.join(unsafe)} that timed out or lost its connection may already have been applied, so a "
                "retry can create a duplicate unless the target ignores repeats."
                if unsafe
                else ""
            )
            message = (
                "This until-successful retries its http:request on every error, also on a 4xx that a retry cannot "
                "fix, and after the last try the flow gets MULE:RETRY_EXHAUSTED instead of the HTTP error "
                "(measured on Mule 4.9.9). Catch the errors that a retry cannot fix inside the scope with a try and "
                f"on-error-continue, and raise them after it.{duplicate}"
            )
            subject = " ".join(["until-successful", *unsafe])
            findings.append(
                Finding(CHECK, "warning", message, config.path, line, rule="retry-unfiltered", subject=subject)
            )
    return findings


def check_swallowed_retries(configs: list[ConfigFile]) -> list[Finding]:
    """An on-error-continue inside an until-successful that takes every error, so the scope never retries."""
    findings = []
    for config in configs:
        for scope_line, line in config.swallowed_retries:
            message = (
                f"This on-error-continue takes every error of its try inside the until-successful on line "
                f"{scope_line}, so the try ends without an error and the scope never retries (measured on Mule "
                "4.9.22: the body ran once). Give it the types that a retry cannot fix, or raise the error again "
                "inside it, so that the other errors reach the until-successful."
            )
            subject = "on-error-continue"
            findings.append(
                Finding(CHECK, "warning", message, config.path, line, rule="retry-catch-all", subject=subject)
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


# producerAck values from the weakest to the strongest; a connection without the attribute uses NONE.
PRODUCER_ACKS = ("NONE", "LEADER_ONLY", "ALL")


def http_timeout_setting(project: Path) -> str:
    """resilience.http-timeout of the team's conventions: from-properties (the default), literal or default."""
    try:
        chosen = conventions.effective(project)["conventions"].get("resilience", {}).get("http-timeout")
    except conventions.ConventionsError:
        chosen = None  # conventions.py reports an invalid team file
    return chosen or "from-properties"


def check_http_timeouts(configs: list[ConfigFile], setting: str, values: dict[str, set[str]]) -> list[Finding]:
    """An http:request without a responseTimeout, or with a literal one when the team reads it from properties."""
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
                    f"This http:request {problem}; the team's conventions ask for an explicit timeout"
                    f"{' read from a property' if setting == 'from-properties' else ''} (resilience.http-timeout: "
                    f"{setting}, rule RES-01). Without one it fails with HTTP:TIMEOUT after 10 seconds (measured on "
                    "Mule 4.9.22). Set responseTimeout on the request or its http:request-config."
                )
                findings.append(
                    Finding(CHECK, "warning", message, config.path, line, rule="http-timeout", subject=problem)
                )
    return findings


def required_producer_ack(project: Path) -> str:
    """The weakest producerAck the team allows: messaging.kafka-producer-ack of its conventions, ALL by default."""
    try:
        chosen = conventions.effective(project)["conventions"].get("messaging", {}).get("kafka-producer-ack")
    except conventions.ConventionsError:
        chosen = None  # conventions.py reports an invalid team file
    return chosen or "ALL"


def check_kafka_attributes(configs: list[ConfigFile], required: str = "ALL") -> list[Finding]:
    """A Kafka connection attribute that Mule reads as an element name or refuses, so the start fails; a class of the
    Kafka client that the connector cannot use; a value that only the first attempt of a publish sends; and a producer
    connection whose producerAck is weaker than the team requires."""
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
                f'kafka:{element} {uses}, and the team\'s conventions require producerAck="{required}" '
                f'(messaging.kafka-producer-ack). {loss} Set producerAck="{required}", or lower '
                "messaging.kafka-producer-ack in mule-conventions.yaml when the team accepts the loss."
            )
            subject = f"{element} {value}"
            findings.append(
                Finding(CHECK, "warning", message, config.path, line, rule="kafka-producer-ack", subject=subject)
            )
    return findings


# A variable read: vars.name, vars."name" or vars["name"]. Not a longer path such as payload.vars.name.
VARIABLE_READ = re.compile(
    rf"(?<![\w.$@#])vars\s*(?:\.\s*(?:(?P<name>{NAME})|(?P<q>[\"'])(?P<quoted>[^\"'\n]+)(?P=q))"
    rf"|\[\s*(?P<q2>[\"'])(?P<key>[^\"'\n]+)(?P=q2)\s*\])"
)


def _script_text(project: Path, resources: Path, path: str, entry: list[Any]) -> tuple[str, str, int]:
    """(file, text, first line) of one script of an ee:transform, inline or from its resource file."""
    _, resource, body, first = entry
    if resource and not body.strip():
        local = None if "${" in resource else local_file(project, (resources,), resource)
        text = (_read_text(local) if local else None) or ""
        return (_relative(project, local) if local else path), text, 1
    return path, body, first


# A literal for "vars.x default <literal>": a number, a quoted string, true, false or null.
LITERAL = r"(?:-?\d+(?:\.\d+)?|\"[^\"\n]*\"|'[^'\n]*'|true|false|null)"


def _expression(script: str) -> str:
    """The body of a DataWeave script without comments and header, on one line."""
    kept = _mask(script, keep_strings=True)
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
                masked, with_strings = _mask(text), _mask(text, keep_strings=True)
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
    "error-field": ("mule-flows", "error-handling.md"),
    "date-pattern": ("mule-dataweave", "dates-and-numbers.md"),
    "event-before-spy": ("mule-munit", "mocking.md"),
    "mock-target": ("mule-munit", "mocking.md"),
}


def application_elements(project: Path) -> tuple[list[tuple[str, dict[str, str]]], list[str]]:
    """Every element of the configuration files in src/main/mule and src/test/munit and of the files they import,
    also from dependency jars, as (local name, attributes); and the imports that could be read from neither."""
    configs: list[ConfigFile] = []
    for folder in (project / "src" / "main" / "mule", project / "src" / "test" / "munit"):
        for path in sorted(folder.rglob("*.xml")) if folder.is_dir() else []:
            parsed = _parse_or_finding(path, project)
            if isinstance(parsed, ConfigFile):
                configs.append(parsed)
    with tempfile.TemporaryDirectory(prefix="mule-lint-") as copies:
        found, library_configs, unreadable = _read_imports(project, configs, _Library(project, Path(copies).resolve()))
    every = configs + [config for config in found if isinstance(config, ConfigFile)] + library_configs
    return [element for config in every for element in config.elements], unreadable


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
        parsed = _parse_or_finding(path, project)
        if isinstance(parsed, Finding):
            findings.append(parsed)
            complete = False
        else:
            configs.append(parsed)
    suites, suite_findings = _read_suites(project)
    with tempfile.TemporaryDirectory(prefix="mule-lint-") as folder:
        library = _Library(project, Path(folder).resolve())  # resolved, as the copies are
        found, library_configs, external = _read_imports(project, configs, library)
        for parsed in found:
            if isinstance(parsed, Finding):
                findings.append(parsed)
                complete = False
            else:
                configs.append(parsed)
        if complete:
            # A configuration file that could not be read can define globals and properties: skip these checks then.
            findings += check_config_refs(configs + library_configs, external)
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
    findings += check_error_handlers(configs)
    findings += check_error_mappings(configs)
    findings += check_json_texts(configs)
    findings += check_null_defaults(configs)
    findings += check_error_types(configs, team_error_namespaces(project))
    findings += check_variable_names(configs)
    findings += check_refresh_rules(configs)
    findings += check_sql_texts(configs)
    findings += check_bare_expressions(configs)
    values = _property_values(configs, project)
    findings += check_redirects(configs, values)
    findings += check_cron_zones(configs, values)
    findings += check_http_protocols(configs, values)
    findings += check_soap_addresses(configs, values)
    findings += check_schema_files(configs, project, values)
    findings += check_loggers(configs)
    findings += check_kafka_poll_timeouts(configs + library_configs, values)
    findings += check_http_timeouts(configs + library_configs, http_timeout_setting(project), values)
    findings += check_concurrency(configs)
    findings += check_unfiltered_retries(configs)
    findings += check_swallowed_retries(configs)
    findings += check_kafka_attributes(configs, required_producer_ack(project))
    findings += check_status_code_text(configs, project)
    findings += check_error_fields(configs, project)
    findings += check_date_patterns(configs, project)
    findings += check_infix_precedence(configs, project)
    findings += check_concat_default(configs, project)
    findings += check_transform_variables(configs, project)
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
