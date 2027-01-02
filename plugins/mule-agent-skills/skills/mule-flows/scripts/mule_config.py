"""Read what a check needs from a Mule project's XML: its configuration files, the files they import, also from the
jars of its dependencies, its MUnit suites, and the DataWeave text in them. Shared by the check scripts; reads only.
"""

from __future__ import annotations

import contextlib
import functools
import re
import xml.parsers.expat
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from project_files import dependency_jars, local_file, read_properties, read_property_keys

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
OUTPUT_DIRECTIVE = re.compile(r"\boutput\s+(?P<format>[\w*]+(?:/[\w.*+-]+)?)")
WRITE_CALL = re.compile(r"\s*write\s*\(")
WRITE_INFIX = re.compile(r"\s*[\w.]+\s+write\b(?!\s*\()")
JSON_TYPE = re.compile(r"([\"'])(?:application/json(?:\s*;[^\"']*)?|json)\1")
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

# A value that looks like a DataWeave selector, such as vars.orderId, in an attribute without #[ ].
BARE_EXPRESSION = re.compile(
    r"(?:(?:vars|payload|attributes|message|error)\.[A-Za-z_][\w.]*"
    r"|(?:vars|payload|attributes)(?:\.[A-Za-z_]\w*|\[(?:-?\d+|'[^'\]]+'|\"[^\"\]]+\")\])+)"
    r"(?:\s+(?:default\s+(?:'[^']*'|\"[^\"]*\"|[\w.]+)|as\s+[A-Z]\w+))?"
)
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
# Attributes that hold a name with dots, such as error.orders: only vars. and attributes. are then
# an expression.
DOTTED_NAMES = frozenset(
    {"queueName", "destination", "topic", "key", "exchangeName", "routingKey", "channel", "subject"}
)
# A value that names a file, such as error.yaml or payload.json, is not an expression.
FILE_NAME = re.compile(r"\.(?:xml|ya?ml|properties|dwl|json|csv|txt|log|raml|wsdl|xsd|jks|p12|pem)$", re.IGNORECASE)

PLACEHOLDER = re.compile(r"(?<!\\)\$\{([^{}]+)\}")
NAME = r"[A-Za-z_][A-Za-z0-9_]*"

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

PROPERTY_SUFFIXES = (".yaml", ".yml", ".properties")
TRANSFORM_SCRIPTS = ("set-payload", "set-attributes", "set-variable")  # the script elements of an ee:transform

ANY_TYPES = frozenset({"ANY", "MULE:ANY"})

# Modules whose operations take a config-ref but call no other system.
LOCAL_MODULES = ("/validation", "/os", "/json-logger", "/crypto")

# A variable read: vars.name, vars."name" or vars["name"]. Not a longer path such as payload.vars.name.
VARIABLE_READ = re.compile(
    rf"(?<![\w.$@#])vars\s*(?:\.\s*(?:(?P<name>{NAME})|(?P<q>[\"'])(?P<quoted>[^\"'\n]+)(?P=q))"
    rf"|\[\s*(?P<q2>[\"'])(?P<key>[^\"'\n]+)(?P=q2)\s*\])"
)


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


@dataclass(eq=False)
class Element:
    """One element of a configuration file or a suite, with its place in the tree."""

    uri: str
    local: str
    attributes: dict[str, str]  # as expat gives them: "uri name" for an attribute with a namespace
    line: int
    parent: Element | None = field(default=None, repr=False)
    children: list[Element] = field(default_factory=list, repr=False)
    text: str = ""
    text_line: int = 0  # the line where the text starts

    @property
    def name(self) -> str:
        """The name with the usual prefix, such as http:request; no prefix for the core."""
        if self.uri == CORE:
            return self.local
        return f"{'ee' if self.uri == EE else self.uri.rpartition('/')[2]}:{self.local}"

    def walk(self) -> Iterator[Element]:
        """This element and everything inside it, in the order of the file."""
        yield self
        for child in self.children:
            yield from child.walk()


@dataclass
class ConfigFile:
    """What the checks need from one configuration file."""

    path: str
    tree: list[Element] = field(default_factory=list)  # every element, in the order of the file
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
    flow_references: list[tuple[str, int]] = field(default_factory=list)  # (name, line) per flow-ref
    # (flowRef, line) per api-gateway:autodiscovery
    autodiscoveries: list[tuple[str, int]] = field(default_factory=list)
    # Kafka consumer configuration name -> (maximumPollingInterval, maximumPollingIntervalTimeUnit) of its connection
    kafka_consumers: dict[str, tuple[str | None, str | None]] = field(default_factory=dict)
    # Per flow with a Kafka listener: (flow, config-ref, maximumPollingInterval, its unit, line) of the listener
    kafka_sources: list[tuple[str, str, str | None, str | None, int]] = field(default_factory=list)
    http_protocols: list[tuple[str, str, int]] = field(default_factory=list)  # (element, protocol property, line)
    soap_addresses: list[tuple[str, int]] = field(default_factory=list)  # (address of a wsc:connection, line)
    null_defaults: list[int] = field(default_factory=list)  # lines of an os:default-value that is null
    # Per value that is only a write() to JSON, with JSON or nothing as its output: (element, the output, line)
    json_texts: list[tuple[str, str, int]] = field(default_factory=list)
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
    # Every element: (local name, what _plain_attributes keeps)
    elements: list[tuple[str, dict[str, str]]] = field(default_factory=list)
    # What the schemas refuse: (what is wrong, message, line)
    schema_problems: list[tuple[str, str, int]] = field(default_factory=list)


class _UnsupportedError(Exception):
    """The file uses a feature this check does not read, such as a DOCTYPE."""


def path_in(project: Path, path: Path) -> str:
    return path.relative_to(project).as_posix()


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


def _without_brackets(body: str) -> str:
    """The masked text with the brackets around all of it replaced by spaces."""
    while body.strip().startswith("("):
        depth, start = 0, body.index("(")
        for end in range(start, len(body)):
            depth += (body[end] == "(") - (body[end] == ")")
            if depth == 0:
                break
        if depth or body[end + 1 :].strip():
            break
        body = f"{body[:start]} {body[start + 1 : end]} {body[end + 1 :]}"
    return body


def _json_text_only(script: str) -> str:
    """The output that a script names, or "no output", when the script is nothing but write(..., "application/json")
    and that output is JSON or missing: Mule then writes the JSON text once more, as a JSON string. Else empty."""
    if "write" not in script:
        return ""
    masked = mask(script)
    header, separator, body = masked.rpartition("---")
    first = len(header) + len(separator)
    body = _without_brackets(body)
    output = OUTPUT_DIRECTIVE.search(header)
    if output and output.group("format").lower() not in ("application/json", "json"):
        return ""
    result = output.group(0) if output else "no output"
    infix = WRITE_INFIX.match(body)
    if infix:  # payload write "application/json"
        return result if JSON_TYPE.fullmatch(script[first + infix.end() :].strip(" )\t\r\n")) else ""
    call = WRITE_CALL.match(body)
    if not call:
        return ""
    depth, start, arguments = 1, call.end(), []
    for index in range(call.end(), len(body)):
        character = body[index]
        depth += (character in "([{") - (character in ")]}")
        if (character == "," and depth == 1) or depth == 0:
            arguments.append(script[first + start : first + index].strip())
            start = index + 1
        if depth == 0:  # the call must end where the script ends
            only = not body[start:].strip() and len(arguments) > 1 and JSON_TYPE.fullmatch(arguments[1])
            return result if only else ""
    return ""


def _json_text_expression(expression: str) -> str:
    """The same for an expression in #[ ]."""
    script = expression.strip()
    return _json_text_only(script[2:-1]) if script.startswith("#[") and script.endswith("]") else ""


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
        code = mask(value, keep_strings=True)
        text = BINARY_FORMAT.sub("as Binary", mask(value))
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
        for name, path in dict.fromkeys(self._reads(mask(expression, keep_strings=True))):
            holds, scopes = self.variables.get(name, (None, []))
            held = holds == "headers" and not path if use == "headers" else holds == path
            if held and set(self.scopes) - set(scopes):  # a scope repeats the publish, not the variable
                self.found.append((use, name, self.lines[-1]))


TEXT_EXPRESSION = re.compile(r"""\s*#\[\s*(?:'([^'\\$]*)'|"([^"\\$]*)")\s*\]\s*""")


def fixed_text(value: str) -> str:
    """The value of an attribute, also when it is written as an expression with one text, such as #['Get order']."""
    text = TEXT_EXPRESSION.fullmatch(value)
    return value if text is None else text.group(1) or text.group(2) or ""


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
    tree: list[Element] = field(default_factory=list)  # every element, in the order of the file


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
            name, value = attributes.get("attributeName", ""), fixed_text(attributes.get("whereValue", "#[]"))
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


def _open(
    tree: list[Element], branch: list[Element], uri: str, local: str, attributes: dict[str, str], line: int
) -> None:
    """Add an element to the tree, inside the last of the open elements."""
    element = Element(uri, local, attributes, line, branch[-1] if branch else None)
    if branch:
        branch[-1].children.append(element)
    tree.append(element)
    branch.append(element)


def parse_config(path: Path, project: Path) -> ConfigFile:
    """Read one configuration file; raise ExpatError when it is not well-formed, _UnsupportedError for a
    DOCTYPE or an encoding that Python cannot read."""
    config = ConfigFile(path_in(project, path))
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
    in_async = 0  # how many async scopes are open
    schema = _SchemaReader(config.schema_problems)
    kafka = _KafkaReader(config.kafka_values_once)
    branch: list[Element] = []  # the open elements

    def doctype(*_: object) -> None:
        raise _UnsupportedError("a DOCTYPE declaration")

    def start(tag: str, attributes: dict[str, str]) -> None:
        nonlocal depth, in_async
        line = parser.CurrentLineNumber
        uri, _, local = tag.rpartition(SEPARATOR)
        parent = tags[-1] if tags else ""
        tags.append(tag)
        depth += 1
        _open(config.tree, branch, uri, local, attributes, line)
        schema.start(uri, local, attributes, line)
        kafka.start(uri, local, attributes, line)
        if (uri, local) == (WSC, "connection") and "address" in attributes:
            config.soap_addresses.append((attributes["address"].strip(), line))
        if uri == HTTP and local in ("request-connection", "listener-connection"):
            protocol = PLACEHOLDER.fullmatch(attributes.get("protocol", "").strip())
            if protocol:
                config.http_protocols.append((local, protocol.group(1), line))
        json_output = (
            _json_text_expression(attributes.get("value", "")) if (uri, local) == (CORE, "set-payload") else ""
        )
        if json_output:
            config.json_texts.append(("set-payload", json_output, line))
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
        elif depth == 3 and flow and flow[0] in config.flows and uri == HTTP and local == "listener":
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
        if uri == CORE and local == "flow-ref" and "name" in attributes:
            config.flow_references.append((attributes["name"], line))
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
                and (attribute not in DOTTED_NAMES or value.strip().startswith(("vars", "attributes")))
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
            and CREDENTIAL_HEADER.search(mask(attributes.get("value", ""), keep_strings=True))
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
                config.scripts.extend((expression, line) for expression in expressions(value))
            elif value.startswith("#["):
                config.scripts.append((value[2:-1] if value.endswith("]") else value[2:], line))
            elif uri == CORE and (local, name) in IMPLICIT_EXPRESSIONS and "#[" not in value:
                config.scripts.append((value, line))  # Mule reads it as an expression too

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
        elif tag == CORE + SEPARATOR + "parallel-foreach":
            line, bounded, calls = parallel.pop()
            if calls and not bounded:
                config.unbounded_parallel.append(line)
        first, body = starts.pop(), "".join(bodies.pop())
        element = branch.pop()
        element.text, element.text_line = body, first or 0
        uri, _, local = tag.rpartition(SEPARATOR)
        kafka.end(uri, local, body)
        if (uri, local) == (OS, "default-value") and first is not None and NULL_DEFAULT.fullmatch(body):
            config.null_defaults.append(first)
        if (uri, local) in SENT_CONTENT and first is not None and BARE_EXPRESSION.fullmatch(body.strip()):
            start = first + body[: len(body) - len(body.lstrip())].count("\n")
            config.bare_expressions.append((SENT_CONTENT[(uri, local)], "", body.strip(), start))
        json_output = _json_text_expression(body) if (uri, local) in SENT_CONTENT and first is not None else ""
        if json_output and first is not None:
            config.json_texts.append((SENT_CONTENT[(uri, local)], json_output, first))
        if tag == EE + SEPARATOR + "set-payload" and first is not None:
            json_output = _json_text_only(body)
            if json_output.startswith("output"):  # without the directive the payload is a String, not JSON
                config.json_texts.append(("ee:set-payload", json_output, first))
        if tag == DB + SEPARATOR + "sql" and first is not None and body.strip():
            config.sql_texts.append((body, first))
        if transforms and tag in {EE + SEPARATOR + name for name in TRANSFORM_SCRIPTS} and first is not None:
            transforms[-1][-1][2:] = [body, first]
        name = variables.pop() if tag == EE + SEPARATOR + "set-variable" else None
        if first is None or not body.strip():
            return
        if name and CREDENTIAL_HEADER.search(mask(body, keep_strings=True)):
            config.credential_variables.add(name)
        in_request = bool(tags) and tags[-1] == HTTP + SEPARATOR + "request" and bool(config.requests)
        # Header names are string literals in the DataWeave map, so only the comments are removed.
        headers = tag == HTTP + SEPARATOR + "headers" and in_request
        if headers and CREDENTIAL_HEADER.search(mask(body, keep_strings=True)):
            config.requests[-1][2] = True
        elif headers and (variable := HEADER_VARIABLE.match(mask(body))):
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


def matching_files(resources: Path, name: str) -> list[Path] | None:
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


def property_values(configs: list[ConfigFile], project: Path) -> dict[str, set[str]]:
    """Every value that the project's property files give each key, in any environment, or else a global-property.

    Unreadable files are skipped.
    """
    values: dict[str, set[str]] = {}
    for config in configs:
        for name in config.property_files:
            for folder in (project / "src" / "main" / "resources", project / "src" / "test" / "resources"):
                for path in matching_files(folder, name) or []:
                    try:
                        entries = read_properties(path)
                    except (OSError, ValueError):
                        continue
                    for key, value in entries.items():
                        values.setdefault(key, set()).add(value)
    defaults: dict[str, str] = {}
    for config in configs:
        for element in config.tree:
            if (element.uri, element.local) == (CORE, "global-property") and "value" in element.attributes:
                defaults.setdefault(element.attributes.get("name", ""), element.attributes["value"])
    for key, value in defaults.items():
        if key not in values and "${" not in value:
            values[key] = {value}
    return values


def keys_or_error(path: Path) -> set[str] | str:
    """Return the keys of a property file, or why it could not be read."""
    try:
        return read_property_keys(path)
    except (OSError, ValueError) as err:
        return str(err)


def parse_or_finding(path: Path, project: Path) -> ConfigFile | Finding:
    """Parse a configuration file, or return the finding that explains why it could not be analysed."""
    try:
        return parse_config(path, project)
    except (xml.parsers.expat.ExpatError, _UnsupportedError, OSError) as err:
        return _not_read(err, path, path_in(project, path))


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


def read_suites(project: Path) -> tuple[list[Suite], list[Finding]]:
    """The MUnit suites, and a finding for each one that cannot be read. They are read apart from the application's
    files: a mistake in a test must not stop the other rules, which need every file of the application."""
    folder = project / "src" / "test" / "munit"
    suites, findings = [], []
    for path in sorted(folder.rglob("*.xml")) if folder.is_dir() else []:
        file = path_in(project, path)
        try:
            suites.append(_read_suite(path, file))
        except (xml.parsers.expat.ExpatError, _UnsupportedError, OSError) as err:
            findings.append(_not_read(err, path, file))
    return suites, findings


def _read_suite(path: Path, file: str) -> Suite:
    suite = Suite(file)
    schema, tests = _SchemaReader(suite.schema_problems), _TestReader(suite)
    branch: list[Element] = []  # the open elements
    texts: dict[Element, list[str]] = {}  # the parts of their texts
    parser = xml.parsers.expat.ParserCreate(namespace_separator=SEPARATOR)

    def start(tag: str, attributes: dict[str, str]) -> None:
        uri, _, local = tag.rpartition(SEPARATOR)
        schema.start(uri, local, attributes, parser.CurrentLineNumber)
        tests.start(uri, local, attributes, parser.CurrentLineNumber)
        _open(suite.tree, branch, uri, local, attributes, parser.CurrentLineNumber)
        suite.elements.append((local, _plain_attributes(uri, attributes)))

    def text(data: str) -> None:
        if branch:
            branch[-1].text_line = branch[-1].text_line or parser.CurrentLineNumber
            texts.setdefault(branch[-1], []).append(data)

    def end(_: str) -> None:
        element = branch.pop()
        element.text = "".join(texts.pop(element, []))
        schema.end()
        tests.end()

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = text
    _parse_all(parser, path)
    return suite


def _identity(path: Path) -> tuple[int, int]:
    status = path.stat()
    return status.st_dev, status.st_ino


class Library:
    """A folder that mirrors the classpath of the dependency jars, filled on first use: their property files, and
    the .xml entries that imports name."""

    def __init__(self, project: Path, folder: Path) -> None:
        self.project, self.path = project, folder
        self._entries: dict[str, Path] | None = None

    def entries(self) -> dict[str, Path]:
        if self._entries is None:
            self._entries = _jar_entries(self.project, self.path)
        return self._entries


def read_imports(
    project: Path, configs: list[ConfigFile], library: Library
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
            parsed = parse_or_finding(local, project)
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


def _string_part_end(script: str, index: int, quote: str) -> tuple[int, bool]:
    """Where the text of a string ends that goes on at index: after the closing quote, or at the bracket of the next
    interpolation $(...), and whether it is an interpolation."""
    while index < len(script):
        if script[index] == quote:
            return index + 1, False
        if script.startswith("$(", index):
            return index + 1, True
        index += 2 if script[index] == "\\" else 1
    return len(script), False


def _blank(out: list[str], start: int, end: int) -> None:
    for index in range(start, end):
        if out[index] != "\n":
            out[index] = " "


@functools.lru_cache(maxsize=4096)  # many rules read the same scripts
def mask(script: str, keep_strings: bool = False) -> str:
    """Blank the strings, regex literals and comments of a DataWeave script, keeping every line break in place. The code
    in an interpolation, "$(...)", stays with its brackets. With keep_strings, string literals stay as they are."""
    out = list(script)
    interpolations: list[tuple[str, int]] = []  # (quote of the string, brackets open around it) per open $(...)
    i = brackets = 0
    while i < len(script):
        end: int | None
        char = script[i]
        if script.startswith("//", i):
            end = script.find("\n", i)
            end = len(script) if end < 0 else end
        elif script.startswith("/*", i):
            end = script.find("*/", i + 2)
            end = len(script) if end < 0 else end + 2
        elif char in "\"'`" or (char == ")" and interpolations and brackets == 1):
            first, quote = i, char
            if char == ")":  # the string around the interpolation goes on
                first, (quote, brackets) = i + 1, interpolations.pop()
            end, interpolated = _string_part_end(script, i + 1, quote)
            if interpolated:
                interpolations.append((quote, brackets))
                brackets = 1
            if not keep_strings:
                _blank(out, first, end)
            i = end + interpolated  # behind the bracket of $(
            continue
        elif char == "/" and _regex_allowed(script, out, i):
            end = _regex_end(script, i)
            if end is None:
                i += 1
                continue
        else:
            brackets += (char == "(") - (char == ")")
            i += 1
            continue
        _blank(out, i, end)
        i = end
    return "".join(out)


def _template_start(template: str, position: int) -> int:
    """Return where the next unescaped #[ starts.

    As in Mule's template parser, a backslash right before #[ makes it literal text, whatever comes before it.
    """
    start = template.find("#[", position)
    while start > 0 and template[start - 1] == "\\":
        start = template.find("#[", start + 2)
    return start


def expressions(template: str) -> list[str]:
    """Return the #[...] expressions embedded in a template, such as a logger message."""
    found = []
    start = _template_start(template, 0)
    while start >= 0:
        body = template[start + 2 :]
        depth = 1
        for index, char in enumerate(mask(body)):
            depth += {"[": 1, "]": -1}.get(char, 0)
            if depth == 0:
                found.append(body[:index])
                start = _template_start(template, start + 2 + index + 1)
                break
        else:
            found.append(body)
            break
    return found
