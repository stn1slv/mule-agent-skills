"""The rules of mule_lint.py that follow the elements of a file. mule_lint.py describes each rule."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence

from mule_config import (
    ANY_TYPES,
    CHECK,
    CORE,
    DOC,
    EE,
    HTTP,
    MUNIT,
    MUNIT_TOOLS,
    NAME,
    PLACEHOLDER,
    VARIABLE_READ,
    ConfigFile,
    Element,
    Finding,
    Suite,
    expressions,
    mask,
)

Source = tuple[str, str, int]  # (file, DataWeave text, its first line)


def own_elements(configs: list[ConfigFile]) -> Iterator[tuple[ConfigFile, Element]]:
    """Every element of the project's own files; a file from a dependency jar only supplies names."""
    for config in configs:
        if "!/" not in config.path:
            for element in config.tree:
                yield config, element


def edits(a: str, b: str) -> int:
    """How many letters differ between two names: one added, left out, changed, or two neighbours swapped."""
    before: list[int] = []
    row = list(range(len(b) + 1))
    for i, letter in enumerate(a, 1):
        older, before, row = before, row, [i]
        for j, other in enumerate(b, 1):
            cost = min(before[j] + 1, row[j - 1] + 1, before[j - 1] + (letter != other))
            if i > 1 and j > 1 and letter == b[j - 2] and a[i - 2] == other:
                cost = min(cost, older[j - 2] + 1)
            row.append(cost)
    return row[-1]


# Attributes that name a variable which the element sets, by the end of their name: variableName, counterVariableName,
# outboundHeadersMapName and httpStatusVarName of the APIkit router, and others.
_SETS_VARIABLE = ("variable", "variablename", "varname", "mapname")
# Variables that Mule sets without an attribute: foreach, the APIkit router and a batch job.
_GIVEN_VARIABLES = ("counter", "rootMessage", "outboundHeaders", "batchJobInstanceId")


def _set_variables(configs: list[ConfigFile]) -> dict[str, str] | None:
    """Every variable that the files set, by its name in small letters; None when one has a name that is not fixed, or
    a flow of another file can set some."""
    names = {name.lower(): name for name in _GIVEN_VARIABLES}
    flows = {name for config in configs for name in config.flows}
    for config in configs:
        for element in config.tree:
            for attribute, value in element.attributes.items():
                if attribute != "target" and not attribute.lower().endswith(_SETS_VARIABLE):
                    continue
                if "#[" in value or "${" in value:
                    return None
                names[value.strip().lower()] = value.strip()
            called = element.attributes.get("name", "")
            if (element.uri, element.local) == (CORE, "flow-ref") and "#[" not in called and called not in flows:
                return None
    for flow in flows:  # the router sets a variable for each URI parameter: get:\orders\(orderId):api-config
        names.update({name.lower(): name for name in re.findall(r"\((\w+)\)", flow)})
    return names


def _similar(name: str, names: Iterable[str]) -> str | None:
    """The set variable that a name which nothing sets is probably meant for."""
    if len(name) < 4:
        return None
    limit = 2 if len(name) >= 8 else 1
    found = []
    for other in names:
        if abs(len(name) - len(other)) > limit or re.sub(r"\d", "", name) == re.sub(r"\d", "", other):
            continue  # order1 and order2 are two names, not a typing mistake
        distance = edits(name, other)
        if distance <= limit:
            found.append((distance, other))
    return min(found)[1] if found else None


def check_unknown_variables(configs: list[ConfigFile], sources: list[Source], external: list[str]) -> list[Finding]:
    """A variable that DataWeave reads and nothing in the project sets, while a variable with a similar name exists."""
    names = None if external else _set_variables(configs)
    if names is None:
        return []
    findings = []
    seen: set[str] = set()
    for file, text, first in sources:
        if "vars" not in text:
            continue
        masked, with_strings = mask(text), mask(text, keep_strings=True)
        if defines("vars", masked):
            continue
        for match in VARIABLE_READ.finditer(with_strings):
            name = match.group("name") or match.group("quoted") or match.group("key")
            if masked[match.start()] == " " or name.lower() in names or name.lower() in seen:
                continue
            seen.add(name.lower())
            other = _similar(name.lower(), names)
            if other is None:
                continue
            message = (
                f"vars.{name} is read, but nothing in the project sets it, so it is null, without an error. The "
                f"project sets {names[other]}: write that name (upper and lower case make no difference, measured on "
                f"Mule 4.9.22), or set {name}."
            )
            line = first + text.count("\n", 0, match.start())
            findings.append(
                Finding(CHECK, "warning", message, file, line, rule="variable-unknown", keys=[("", name, line)])
            )
    return findings


_KEEPS_EVENT = {"set-variable", "remove-variable", "logger", "raise-error", "parse-template"}
_KEEPS = {"file:write", "os:store", "vm:publish"}  # operations without a result (measured on Mule 4.9.22)


def _inline_scripts(element: Element) -> Iterator[tuple[str, int]]:
    """(text, first line) of each expression of an element: its #[...] attributes and its text."""
    for value in element.attributes.values():
        if "#[" in value:
            yield value, element.line
    if element.text_line and (element.uri == EE or "#[" in element.text):
        yield element.text, element.text_line


class _Follower:
    """Follow the event through the processors of a flow: which element replaced a part of it last. A subclass says
    which elements replace that part, and what it looks for in the elements behind one."""

    def __init__(self, configs: list[ConfigFile]) -> None:
        self.flows = _by_name(configs, "flow", "sub-flow")
        self.found: dict[tuple[int, str], tuple[Element, str, int]] = {}  # (line, field): source, field, line

    def replaces(self, element: Element) -> bool | None:
        """Whether the element replaces the part; None when that is not certain."""
        raise NotImplementedError

    def read(self, text: str, first: int, source: Element) -> None:
        """Look at an expression behind the source."""
        raise NotImplementedError

    def flow(self, element: Element) -> None:
        self._chain(element.children, None, (), report=True)

    def _chain(
        self, elements: list[Element], source: Element | None, called: tuple[str, ...], *, report: bool
    ) -> Element | None:
        """The element whose result the event holds after these processors; None when that is not certain."""
        for element in elements:
            if (element.uri, element.local) == (CORE, "error-handler"):
                for handler in element.children if report else []:
                    self._chain(handler.children, None, called, report=True)
                continue
            source = self._after(element, source, called, report=report)
        return source

    def _after(
        self, element: Element, source: Element | None, called: tuple[str, ...], *, report: bool
    ) -> Element | None:
        name, children = element.name, element.children
        if source and report:
            for part in [element] if name in _SCOPES else element.walk():
                self._read(part, source)
        if name in ("try", "until-successful"):
            after = self._chain(children, source, called, report=report)
            return None if _stops_errors(element) and after is not source else after
        if name in ("foreach", "async"):  # the event after it is the one before it
            self._chain(children, source if name == "async" else None, called, report=report)
            return source
        if name == "choice":
            ends = []
            for branch in children:
                if source and report and branch.local == "when":
                    self._read(branch, source)
                ends.append(self._chain(branch.children, source, called, report=report))
            if not any(branch.local == "otherwise" for branch in children):
                ends.append(source)
            # An http:request first: fewer fields are missing after it than after the operation of another branch.
            return min(ends, key=lambda end: end.uri != HTTP if end else True) if None not in ends else None
        if name == "flow-ref" and not element.attributes.get("target"):
            called_name = element.attributes.get("name", "")
            flow = self.flows.get(called_name)
            if flow is None or called_name in called or any(c.local == "error-handler" for c in flow.children):
                return None
            return self._chain(flow.children, source, (*called, called_name), report=False)
        if name in ("parallel-foreach", "scatter-gather"):
            for route in [element] if name == "parallel-foreach" else children:
                inside = None if name == "parallel-foreach" else source
                self._chain(route.children, inside, called, report=report)
        if element.attributes.get("target"):
            return source
        replaced = self.replaces(element)
        return element if replaced else source if replaced is False else None

    def _read(self, element: Element, source: Element) -> None:
        for text, first in _inline_scripts(element):
            if text != element.attributes.get("targetValue"):  # it reads the result of its own operation
                self.read(text, first, source)

    def _find(self, pattern: re.Pattern[str], part: str, text: str, first: int, source: Element) -> None:
        masked = mask(text)
        if re.search(rf"\([^()]*\b(?:message|{part})\b[^()]*\)\s*->|\bvar\s+(?:message|{part})\b", masked):
            return  # a parameter or a variable of the script
        for match in pattern.finditer(masked):
            line = first + text.count("\n", 0, match.start())
            self.found.setdefault((line, match.group("field")), (source, match.group("field"), line))


_SCOPES = ("try", "until-successful", "foreach", "async", "choice", "parallel-foreach", "scatter-gather")

# Fields that only the attributes of an http:listener have, not those of a response.
_LISTENER_FIELDS = (
    "uriParams|queryParams|queryString|method|listenerPath|requestPath|requestUri|relativePath|maskedRequestPath"
    "|rawRequestPath|rawRequestUri|remoteAddress|localAddress"
)
_ATTRIBUTE_READ = r"(?<![\w.$@#])(?:message\s*\.\s*)?attributes\s*\??\.\s*"
_LISTENER_FIELD = re.compile(rf"{_ATTRIBUTE_READ}(?P<field>{_LISTENER_FIELDS})\b")
_HTTP_FIELD = re.compile(rf"{_ATTRIBUTE_READ}(?P<field>{_LISTENER_FIELDS}|headers)\b")
# Operations and scopes that put their own attributes, or none, in the place of the old ones (measured on Mule 4.9.22).
_REPLACES_ATTRIBUTES = {
    "db:bulk-insert",
    "db:delete",
    "db:insert",
    "db:select",
    "db:update",
    "file:list",
    "file:read",
    "http:request",
    "os:contains",
    "os:retrieve",
    "parallel-foreach",
    "scatter-gather",
    "vm:consume",
    "vm:publish-consume",
}


class _LostAttributes(_Follower):
    """Reads of the listener's attributes after an element that replaced them."""

    def replaces(self, element: Element) -> bool | None:
        name = element.name
        if name in _REPLACES_ATTRIBUTES:
            return True
        if element.name == "ee:transform":
            return None if any(part.local == "set-attributes" for part in element.walk()) else False
        kept = (element.uri == CORE and (element.local in _KEEPS_EVENT or element.local == "set-payload")) or (
            name in _KEEPS or element.uri.endswith("/validation")
        )
        return False if kept else None

    def read(self, text: str, first: int, source: Element) -> None:
        self._find(_LISTENER_FIELD if source.uri == HTTP else _HTTP_FIELD, "attributes", text, first, source)


class _LostRecords(_Follower):
    """Reads of a field of the payload after a parallel-foreach or a scatter-gather, whose result holds messages."""

    def replaces(self, element: Element) -> bool | None:
        if element.name == "parse-template":
            return None  # its text is the payload
        if element.name in ("parallel-foreach", "scatter-gather"):
            return True
        if element.name == "ee:transform":
            message = [part for part in element.children if part.local == "message"]
            return None if any(part.local == "set-payload" for m in message for part in m.children) else False
        kept = (element.uri == CORE and element.local in _KEEPS_EVENT) or (
            element.name in _KEEPS or element.uri.endswith("/validation")
        )
        return False if kept else None

    def read(self, text: str, first: int, source: Element) -> None:
        self._find(
            _RECORD_FIELD if source.local == "parallel-foreach" else _ROUTE_FIELD, "payload", text, first, source
        )


_MESSAGE_FIELDS = r"(?!(?:payload|attributes|exceptionPayload)\b)"
_PAYLOAD = r"(?<![\w.$@#])(?:message\s*\.\s*)?payload"
_ROUTE_FIELD = re.compile(rf"{_PAYLOAD}\s*\??\.\s*(?P<field>{_MESSAGE_FIELDS}{NAME})\b(?!\s*::)")
_RECORD_FIELD = re.compile(
    rf"{_PAYLOAD}(?:\s*\[\s*-?\d+\s*\]|\s+(?:map|filter|maxBy|minBy|orderBy|distinctBy|groupBy|sumBy)\s*\(?\s*\$)?"
    rf"\s*\??\.\s*\*?(?P<field>{_MESSAGE_FIELDS}{NAME})\b(?!\s*::)"
)


def _followed(
    reader: type[_Follower], configs: list[ConfigFile]
) -> Iterator[tuple[str, Element, str, list[tuple[str, int]]]]:
    """(file, source, its line and, when it stands in a flow of another file, that file, its fields with their lines) of
    what a follower finds in the flows of the project."""
    files = {element: config.path for config in configs for element in config.tree}
    for config in configs:
        if "!/" in config.path:
            continue  # a file from a dependency jar only supplies flows
        follower = reader(configs)
        for element in config.tree:
            if element.uri == CORE and element.local in ("flow", "sub-flow") and element.parent is not None:
                follower.flow(element)
        fields: dict[Element, list[tuple[str, int]]] = {}
        for source, field, line in follower.found.values():
            fields.setdefault(source, []).append((field, line))
        for source, places in fields.items():
            other = "" if files[source] == config.path else f" of {files[source]}"
            yield config.path, source, f"line {source.line}{other}", places


def check_lost_attributes(configs: list[ConfigFile]) -> list[Finding]:
    """A read of the listener's attributes, such as uriParams, after an operation that replaced them."""
    findings = []
    for file, source, line, places in _followed(_LostAttributes, configs):
        names = list(dict.fromkeys(f"attributes.{field}" for field, _ in places))
        where = f' (path "{source.attributes.get("path", "")}")' if source.name == "http:request" else ""
        fix = "the operation" if source.uri != CORE else f"the {source.name}"
        message = (
            f"{' and '.join(names)} {'are' if len(names) > 1 else 'is'} read after {_article(source.name)} without a "
            f"target{where} on {line}, which puts its own attributes, or none, in the place of the "
            "listener's. So the value is null, without an error "
            f"(measured on Mule 4.9.22). Save it in a variable before, or give {fix} a target."
        )
        findings.append(
            Finding(CHECK, "warning", message, file, places[0][1], rule="attributes-lost", keys=_places(places))
        )
    return findings


def _places(places: list[tuple[str, int]]) -> list[tuple[str, str, int | None]]:
    return [("", field, line) for field, line in places]


def _article(name: str) -> str:
    return f"an {name}" if name.startswith(("http", "os")) else f"a {name}"


def check_lost_records(configs: list[ConfigFile]) -> list[Finding]:
    """A read of a field of the records after a parallel-foreach or a scatter-gather."""
    findings = []
    for file, source, line, places in _followed(_LostRecords, configs):
        field = places[0][0]
        if source.local == "parallel-foreach":
            result = "a list with one message for each item, and the field stands in its payload"
            fix = f"payload map $.payload.{field}, or, for the records from before, payload.{field} with a target on it"
        else:
            result = 'an object with one message for each route, under "0", "1" and so on'
            fix = f"payload.'0'.payload.{field}, or, for the value from before, payload.{field} with a target on it"
        message = (
            f"The field {field} of the payload is read after a {source.local} without a target on {line}, "
            f"whose result is {result}. So the value is null, without an error (measured on Mule 4.9.22). Write {fix}."
        )
        findings.append(
            Finding(CHECK, "warning", message, file, places[0][1], rule="records-lost", keys=_places(places))
        )
    return findings


def _setters(element: Element, *, deep: bool = True) -> Iterator[tuple[str, Element]]:
    """(name in small letters, element) for each variable that this element or, when deep, one inside it sets."""
    for part in element.walk() if deep else [element]:
        name = part.attributes.get("variableName") if part.local == "set-variable" else part.attributes.get("target")
        if name and "#[" not in name:
            yield name.strip().lower(), part


def _reads_variable(element: Element, name: str) -> int | None:
    """The line where an element itself reads a variable."""
    for text, first in _inline_scripts(element):
        masked = mask(text)
        for match in VARIABLE_READ.finditer(mask(text, keep_strings=True)):
            read = match.group("name") or match.group("quoted") or match.group("key")
            if read.lower() == name and masked[match.start()] != " ":
                return first + text.count("\n", 0, match.start())
    return None


def _adds_to(setter: Element, name: str) -> bool:
    """Whether a variable is set to itself plus something, like a counter or a list that grows. A map such as
    vars.headers ++ {...} is not judged: the flow can mean the one from before the scope."""
    pattern = re.compile(
        rf"\bvars\.{re.escape(name)}\s*(?:default\s*[^)]{{0,20}}\))?\s*(?:\+(?!\+)|\+\+\s*\[|<<)", re.IGNORECASE
    )
    return any(pattern.search(mask(text)) for text, _ in _inline_scripts(setter))


def _behind(scope: Element) -> Iterator[Element]:
    """The elements that run after a scope in the same flow, without the error handlers."""
    inner, outer = scope, scope.parent
    while outer is not None and outer.uri == CORE and outer.local not in ("mule", "error-handler"):
        if outer.local not in ("choice", "scatter-gather", "first-successful", "round-robin"):  # other branches
            for sibling in outer.children[outer.children.index(inner) + 1 :]:
                if sibling.local != "error-handler":
                    yield from sibling.walk()
        if outer.local in ("async", "parallel-foreach"):
            break  # nothing leaves it
        inner, outer = outer, outer.parent


_DROPS_VARIABLES = ("parallel-foreach", "async")  # and a scatter-gather or a flow-ref with a target


def _lost_setters(scope: Element, flows: dict[str, Element], calls: dict[str, set[bool]]) -> Iterator[Element]:
    """The elements that set a variable which does not leave this scope."""
    target = bool(scope.attributes.get("target"))
    if scope.uri == CORE and (scope.local in _DROPS_VARIABLES or (scope.local == "scatter-gather" and target)):
        yield from (part for part in scope.walk() if part is not scope)
    name = scope.attributes.get("name", "")
    if scope.name == "flow-ref" and target and name in flows and calls[name] == {True}:
        yield from (part for part in flows[name].walk() if part.name == "set-variable")


def check_lost_variables(configs: list[ConfigFile], library_configs: list[ConfigFile]) -> list[Finding]:
    """A variable that only a scope or a called flow sets, one whose variables end with it, and that the flow reads
    after it."""
    known = configs + library_configs
    flows = _by_name(known, "flow", "sub-flow")
    everywhere: dict[str, int] = {}
    calls: dict[str, set[bool]] = {}  # name of a flow: whether each flow-ref to it has a target
    for config in known:
        for element in config.tree:
            if element.name == "flow-ref":
                called = element.attributes.get("name", "")
                calls.setdefault(called, set()).add(bool(element.attributes.get("target")))
            if element.parent is None:
                for name, _ in _setters(element):
                    everywhere[name] = everywhere.get(name, 0) + 1
    dynamic = any("#[" in called for called in calls)
    findings = []
    for config, scope in own_elements(configs):
        if scope.name == "flow-ref" and dynamic:
            continue  # another flow-ref can call the same flow without a target
        inside: dict[str, list[Element]] = {}
        for part in _lost_setters(scope, flows, calls):
            for name, setter in _setters(part, deep=False):
                inside.setdefault(name, []).append(setter)
        for name, setters in inside.items():
            counts = any(_adds_to(setter, name) for setter in setters)
            if everywhere[name] > len(setters) and (scope.name == "flow-ref" or not counts):
                continue  # another place sets it too, so the value from before can be meant
            for element in _behind(scope):
                line = _reads_variable(element, name)
                if line is None:
                    if any(found == name and part is element for found, part in _setters(element)):
                        break
                    continue
                shown = setters[0].attributes.get("variableName") or setters[0].attributes.get("target")
                before = "the value from before" if everywhere[name] > len(setters) else "null"
                called = scope.attributes.get("name", "")
                place = {"flow-ref": f"in {called}, which the flow-ref with a target calls"}.get(
                    scope.name, f"inside the {scope.name}{' with a target' if scope.name == 'scatter-gather' else ''}"
                )
                message = (
                    f"vars.{shown} is set {place} on line {scope.line} and read after it, but a variable that is set "
                    f"there does not leave it: here it has {before}, without an error (measured on Mule 4.9.22). "
                    + {
                        "parallel-foreach": "Count or collect from the result of the scope, the list of messages in "
                        "payload or in its target; or use foreach, which keeps the variables.",
                        "async": "Set it outside the scope, or do the work that needs it inside.",
                    }.get(
                        scope.name,
                        f"Without the target the {scope.name} keeps the variables; or read the value from the target, "
                        "with a payload that holds it.",
                    )
                )
                findings.append(
                    Finding(CHECK, "warning", message, config.path, line, rule="variable-lost", subject=shown or "")
                )
                break
    return findings


_ENTRY = re.compile(r"""\s*(?:(?P<name>[A-Za-z_]\w*)|(?P<q>["'])(?P<text>(?:(?!(?P=q))[^\\$])+)(?P=q))\s*:(?!:)""")


def object_entries(expression: str) -> dict[str, str] | None:
    """The keys of an expression that is one object with fixed keys, #[{id: vars.id, "a-b": 1}], also after a header,
    each with the text of its value; None for anything else, such as #[payload] or a key in brackets."""
    script = expression.strip()
    if not script.startswith("#[") or not script.endswith("]"):
        return None
    script = script[2:-1]
    masked = mask(script)
    body = masked.find("---") + 3 if "---" in masked else 0
    start = body + len(masked[body:]) - len(masked[body:].lstrip())
    if not masked.startswith("{", start):
        return None
    entries: dict[str, str] = {}
    clean = mask(script, keep_strings=True)
    depth, first = 0, start + 1
    for index in range(start, len(masked)):
        depth += (masked[index] in "([{") - (masked[index] in ")]}")
        if depth == 0 or (depth == 1 and masked[index] == "," and index > start):
            entry = clean[first:index]
            key = _ENTRY.match(entry)
            if key:
                entries[key.group("name") or key.group("text")] = entry[key.end() :].strip()
            elif entry.strip():
                return None
            first = index + 1
        if depth == 0:
            return None if masked[index + 1 :].strip() else entries
    return None


def check_uri_params(configs: list[ConfigFile]) -> list[Finding]:
    """A {name} in the path of an http:request that its http:uri-params do not give."""
    findings = []
    for config, element in own_elements(configs):
        path = element.attributes.get("path", "")
        if (element.uri, element.local) != (HTTP, "request") or "#[" in path:
            continue
        holders = [child for child in element.children if (child.uri, child.local) == (HTTP, "uri-params")]
        given = object_entries(holders[0].text) if holders else {}
        if given is None:
            continue  # a map from a variable or with keys that are not fixed
        for name in dict.fromkeys(re.findall(r"(?<!\$)\{([\w.-]+)\}", path)):
            if name in given:
                continue
            has = f"gives only {', '.join(given)}" if given else "gives no value" if holders else "is missing"
            message = (
                f'The path "{path}" has {{{name}}}, and http:uri-params {has}, so no request is sent: it fails with '
                'MULE:UNKNOWN ("Illegal character in path", measured on Mule 4.9.22; the name is compared with upper '
                f"and lower case). A mocked test does not show it. Give {name} in http:uri-params."
            )
            findings.append(
                Finding(CHECK, "error", message, config.path, element.line, rule="uri-param", subject=f"{path} {name}")
            )
    return findings


# Attributes of a connection, a key store or an authentication that hold a secret, in small letters.
_SECRET_ATTRIBUTES = {
    "accesstoken",
    "clientsecret",
    "keypassphrase",
    "keypassword",
    "passphrase",
    "password",
    "privatekey",
    "proxypassword",
    "secret",
    "secretkey",
    "securitytoken",
    "sessiontoken",
    "sharedsecret",
    "token",
}


def check_literal_secrets(configs: list[ConfigFile]) -> list[Finding]:
    """A password or another secret written into a global element of a configuration file."""
    findings = []
    for config, element in own_elements(configs):
        top = element
        while top.parent is not None and top.parent.parent is not None:
            top = top.parent
        if top.uri == CORE or ":mem" in element.attributes.get("url", ""):
            continue  # a processor in a flow, or a database in memory
        if element.local == "trust-store":
            continue  # its password protects public certificates
        names = [
            name
            for name, value in element.attributes.items()
            if name.lower() in _SECRET_ATTRIBUTES and value.strip() and not re.search(r"[$#!]\s*[{\[]", value)
        ]
        if not names:
            continue
        listed = " and ".join(names)
        message = (
            f"{element.name} has its {listed} written in the configuration file, so the secret is in the repository "
            f'and in every built application. Move it to a secure properties file and write {names[0]}="'
            '${secure::...}", with the encryption key given at the start.'
        )
        subject = f"{element.name} {listed}"
        findings.append(
            Finding(CHECK, "warning", message, config.path, element.line, rule="password-literal", subject=subject)
        )
    return findings


def check_cron_fields(configs: list[ConfigFile], values: dict[str, set[str]]) -> list[Finding]:
    """A cron expression that the scheduler does not read, as many write it for the cron of Unix."""
    findings = []
    for config, element in own_elements(configs):
        if (element.uri, element.local) != (CORE, "cron") or "#[" in element.attributes.get("expression", "#["):
            continue
        written = element.attributes["expression"].strip()
        key = PLACEHOLDER.fullmatch(written)
        for expression in sorted(values.get(key.group(1), set())) if key else [written]:
            fields = expression.split()
            if not fields or "${" in expression or expression.startswith("!["):
                continue
            if len(fields) < 6:
                problem = (
                    f"has {len(fields)} field{'s' * (len(fields) > 1)}, and Mule needs six: seconds, minutes, hours, "
                    'day of month, month, day of week ("Unexpected end of expression.")'
                )
                fix = f"Write the seconds first: 0 {fields[0]} {fields[1]} * * ?" if len(fields) == 5 else "Add them"
                if len(fields) == 5 and fields[2:] != ["*", "*", "*"]:
                    fix = 'Write the seconds first, and ? for the day field that you do not use, as in "0 30 5 * * ?"'
            elif (fields[3] == "?") == (fields[5] == "?"):
                problem = (
                    "sets both the day of month and the day of week, which the scheduler does not support"
                    if fields[3] != "?"
                    else "has ? for both the day of month and the day of week"
                )
                fix = 'Write ? for exactly one of them, as in "0 30 5 * * ?" or "0 30 5 ? * MON-FRI"'
            else:
                continue
            shown = f'"{expression}"' + (f" (from {written})" if key else "")
            message = (
                f"The cron expression {shown} {problem}, so the application does not start (measured on Mule 4.9.22 "
                f"and with its Quartz 2.3.2). {fix}."
            )
            findings.append(
                Finding(CHECK, "error", message, config.path, element.line, rule="cron-fields", subject=written)
            )
    return findings


_UNSAFE = ("POST", "PATCH")


def _enclosing(element: Element, *names: str) -> Element | None:
    """The nearest element around this one that is one of the core elements with these names."""
    parent = element.parent
    while parent is not None and not (parent.uri == CORE and parent.local in names):
        parent = parent.parent
    return parent


def _stops_errors(scope: Element) -> bool:
    """Whether a try can end without an error after one: a handler that continues, or one from another place."""
    for handlers in scope.children:
        if handlers.local == "error-handler":
            return "ref" in handlers.attributes or any(h.local != "on-error-propagate" for h in handlers.children)
    return False


def check_unfiltered_retries(configs: list[ConfigFile]) -> list[Finding]:
    """An until-successful around an http:request without a try inside that takes some of the errors: every error is
    retried, a 4xx too."""
    findings = []
    for config, scope in own_elements(configs):
        if (scope.uri, scope.local) != (CORE, "until-successful"):
            continue
        requests = [
            element
            for element in scope.walk()
            if (element.uri, element.local) == (HTTP, "request")
            and _enclosing(element, "until-successful") is scope
            and not any(child.local == "response-validator" for child in element.children)  # it decides what fails
        ]
        if requests and not any(element.local == "try" and _stops_errors(element) for element in scope.walk()):
            unsafe = sorted({m for r in requests if (m := r.attributes.get("method", "GET").upper()) in _UNSAFE})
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
                Finding(CHECK, "warning", message, config.path, scope.line, rule="retry-unfiltered", subject=subject)
            )
    return findings


def _takes_every_error(handler: Element) -> bool:
    types = {t.strip().upper() for t in (handler.attributes.get("type") or "ANY").split(",")}
    when = re.sub(r"[\s#\[\]]", "", handler.attributes.get("when", "true"))
    return handler.local == "on-error-continue" and bool(types & ANY_TYPES) and when == "true"


def check_swallowed_retries(configs: list[ConfigFile], library_configs: list[ConfigFile]) -> list[Finding]:
    """An on-error-continue inside an until-successful that takes every error, so the scope never retries."""
    findings = []
    known = configs + library_configs
    flows, shared = _by_name(known, "flow", "sub-flow"), _by_name(known, "error-handler")
    raising = {name for name, flow in flows.items() if any(e.local == "raise-error" for e in flow.walk())}
    for config, own in own_elements(configs):
        body = own.parent
        if own.local != "error-handler" or body is None or (body.uri, body.local) != (CORE, "try"):
            continue
        scope = _enclosing(body, "until-successful", "error-handler", "async")
        if scope is None or scope.local != "until-successful":
            continue  # its errors never reach an until-successful
        name = own.attributes.get("ref")
        handler = next(iter((own if name is None else shared.get(name, own)).children), None)
        # An earlier on-error-propagate (or another shared handler) lets some errors reach the until-successful.
        while handler is not None and handler.local == "on-error-continue" and not _takes_every_error(handler):
            siblings = handler.parent.children if handler.parent else []
            handler = next(iter(siblings[siblings.index(handler) + 1 :]), None)
        if handler is None or not _takes_every_error(handler):
            continue
        if any(e.local == "raise-error" or e.attributes.get("name") in raising for e in handler.walk()):
            continue
        what, line = "This on-error-continue takes every error of its try inside", handler.line
        if name is not None:
            what, line = (
                f"The on-error-continue of the error-handler '{name}' takes every error of this try in",
                own.line,
            )
        message = (
            f"{what} the until-successful on line {scope.line}, so the try ends without an error and the scope never "
            "retries (measured on Mule 4.9.22: the body ran once). Give it the types that a retry cannot fix, or "
            "raise the error again inside it, so that the other errors reach the until-successful."
        )
        subject = "on-error-continue"
        findings.append(Finding(CHECK, "warning", message, config.path, line, rule="retry-catch-all", subject=subject))
    return findings


def _by_name(configs: list[ConfigFile], *names: str) -> dict[str, Element]:
    """The top-level core elements with one of these element names, by their name attribute."""
    found: dict[str, Element] = {}
    for config in configs:
        for element in config.tree:
            if element.uri == CORE and element.local in names and element.parent and element.parent.parent is None:
                found.setdefault(element.attributes.get("name", ""), element)
    return found


def _calls_out(element: Element, flows: dict[str, Element], seen: set[str]) -> bool:
    """Whether a flow calls a connector or the APIkit router, itself or through a flow-ref."""
    for child in element.children:
        if (child.uri, child.local) in ((CORE, "error-handler"), (CORE, "async"), (HTTP, "listener")):
            continue  # what a handler or an async scope does has no error for the caller, or another one
        if child.uri not in (CORE, EE) and ("config-ref" in child.attributes or child.local == "router"):
            return True
        name = child.attributes.get("name", "")
        if (child.uri, child.local) == (CORE, "flow-ref") and name in flows and name not in seen:
            seen.add(name)
            if _calls_out(flows[name], flows, seen):
                return True
        if _calls_out(child, flows, seen):
            return True
    return False


def check_error_responses(configs: list[ConfigFile], library_configs: list[ConfigFile]) -> list[Finding]:
    """Listeners that answer an error of a connector with its description, for want of an http:error-response body."""
    known = configs + library_configs
    flows, shared = _by_name(known, "flow", "sub-flow"), _by_name(known, "error-handler")
    settings = [e for config in known for e in config.tree if (e.uri, e.local) == (CORE, "configuration")]
    defaults = [e.attributes["defaultErrorHandler-ref"] for e in settings if "defaultErrorHandler-ref" in e.attributes]
    found: dict[str, list[tuple[str, int]]] = {}  # file: (flow, line of its listener)
    for config, listener in own_elements(configs):
        flow = listener.parent
        if (listener.uri, listener.local) != (HTTP, "listener") or flow is None or flow.local != "flow":
            continue
        answers = [child for child in listener.children if child.local == "error-response"]
        if any(child.local == "body" for answer in answers for child in answer.children):
            continue
        own = next((child for child in flow.children if child.local == "error-handler"), None)
        name = own.attributes.get("ref") if own else next(iter(defaults), None)
        handlers = shared.get(name) if name is not None else own
        if name is not None and handlers is None:
            continue  # a handler that is not in the project
        if handlers and any(_takes_every_error(h) or h.local == "on-error" for h in handlers.children):
            continue
        if _calls_out(flow, flows, set()):
            found.setdefault(config.path, []).append((flow.attributes.get("name", ""), listener.line))
    findings = []
    for file, places in found.items():
        names = ", ".join(name for name, _ in places[:3]) + (f" and {len(places) - 3} more" if len(places) > 3 else "")
        message = (
            f"The http:listener of {names} has no http:body in an http:error-response, so an error of a connector "
            "reaches the client as its description, in text/plain with status 500 (measured on Mule 4.9.22). It can "
            "hold a host name, a query or a value. Add an http:error-response with an http:body that an error handler "
            'fills, such as #[output application/json --- vars.errorBody default {title: "Internal error"}].'
        )
        keys: list[tuple[str, str, int | None]] = [("", name, line) for name, line in places]
        findings.append(Finding(CHECK, "warning", message, file, places[0][1], rule="listener-error-body", keys=keys))
    return findings


# A property read in DataWeave, p('key') or Mule::p('key'), with a fixed key.
PROPERTY_CALL = re.compile(
    r"(?<![\w.$@#:])(?:Mule::)?p\s*\(\s*(?P<q>['\"`])(?P<key>(?:(?!(?P=q))[^$\\\n])+)(?P=q)\s*\)"
)
_LITERAL = r"(?P<value>\d+(?:\.\d+)?|true|false)\b"
_COMPARED_AFTER = re.compile(rf"\s*(?P<op>==|!=)\s*{_LITERAL}(?!\s*(?:as\b|\())")
# What can follow p('key') when it is the whole right side: 10 == p('key') * 2 compares the product.
_OPERAND_ENDS = re.compile(r"\s*(?:$|[)\]},]|---|(?:and|or|else)\b)")
_COMPARED_BEFORE = re.compile(rf"(?:^|[^\w.\s\])+]|\b(?:and|or|not|else)\s)\s*{_LITERAL}\s*(?P<op>==|!=)\s*$")


def check_property_types(sources: list[Source]) -> list[Finding]:
    """A property compared with a number or a Boolean: p() always gives a text, so == is never true."""
    findings = []
    for file, text, first in sources:
        calls = list(PROPERTY_CALL.finditer(text)) if "=" in text else []
        masked = mask(text) if calls else ""
        if not calls or defines("p", masked):
            continue
        for call in calls:
            if masked[call.start()] == " ":
                continue
            compared = _COMPARED_AFTER.match(masked, call.end())
            if not compared and _OPERAND_ENDS.match(masked, call.end()):
                compared = _COMPARED_BEFORE.search(masked, max(0, call.start() - 60), call.start())
            if not compared:
                continue
            value, key = compared.group("value"), call.group("key")
            kind = "Boolean" if value in ("true", "false") else "Number"
            message = (
                f"p('{key}') {compared.group('op')} {value} is always "
                f"{'false' if compared.group('op') == '==' else 'true'}: a property is a text, also when its file has "
                f"{value} without quotes (measured on Mule 4.9.22). Write p('{key}') as {kind} "
                f"{compared.group('op')} {value}, or compare with '{value}'."
            )
            line = first + text.count("\n", 0, call.start())
            findings.append(Finding(CHECK, "error", message, file, line, rule="property-type", subject=key))
    return findings


_SQL_SKIPPED = re.compile(r"(?P<text>'(?:[^']|'')*')|\"[^\"]*\"|`[^`]*`|--[^\n]*|/\*.*?\*/", re.DOTALL)
_SQL_NAME = re.compile(r"(?<![:\w\])\"]):([A-Za-z_]\w*)")
_SQL_IN = re.compile(r"\bIN\s*\(\s*:([A-Za-z_]\w*)\s*\)", re.IGNORECASE)
_LIST_STEP = re.compile(r"\b(?:map|filter|flatMap|splitBy|distinctBy)\b(?!\s*:)|\.\s*\*\s*\w+\s*$")
_LIST_NAME = re.compile(r"(?:vars|payload|attributes)(?:\.\w+)*\.\w*(?:[iI]ds|IDS|[cC]odes|[nN]ames|[kK]eys|List)")


def _outside_brackets(expression: str) -> str:
    """The masked expression without what stands inside round, square and curly brackets."""
    depth, kept = 0, []
    for char in mask(expression):
        depth -= char in ")]}"
        kept.append(char if depth == 0 and char not in "([{" else " ")
        depth += char in "([{"
    return "".join(kept)


def _many_values(expression: str) -> str | None:
    """How an input parameter holds several values: "a list" or "one text"; None for one value or when unknown."""
    outside = _outside_brackets(expression)
    if re.search(r"\b(?:reduce|then)\b", outside):
        return None
    if re.search(r"\bjoinBy\b", outside):  # with another separator, such as "-", it can be one key
        return "one text" if re.search(r"\bjoinBy\s*\(?\s*(['\"])[^'\"]*,[^'\"]*\1", expression) else None
    if re.fullmatch(r"\[[^\[\]]*\]", expression) or _LIST_STEP.search(outside) or _LIST_NAME.fullmatch(expression):
        return "a list"
    return None


def check_sql_parameters(configs: list[ConfigFile]) -> list[Finding]:
    """The :name of an SQL text: one that db:input-parameters do not give, in quotes, or for a list in IN (...)."""
    findings = []
    for config, element in own_elements(configs):
        if not element.uri.endswith("/db") or element.local not in ("select", "insert", "update", "delete"):
            continue
        parts = {child.local: child for child in element.children}
        sql = parts["sql"].text if "sql" in parts else ""
        holder = parts.get("input-parameters")
        given = object_entries(holder.text) if holder else {}
        rest = _SQL_SKIPPED.sub(lambda match: " " * len(match.group()), sql)
        if given is None or "#[" in sql or "\\" in sql or "$$" in sql or "'" in rest:
            continue  # an expression, parameters from a variable, or quotes that this check does not read
        problems = []
        for name in dict.fromkeys(_SQL_NAME.findall(rest)):
            if name not in given:
                has = f"give only {', '.join(given)}" if given else "are missing or empty"
                problems.append(
                    (
                        name,
                        "error",
                        f"The SQL text has :{name}, and db:input-parameters {has}, so every call fails with "
                        f"MULE:UNKNOWN (\"Parameter '{name}' was not bound for query\", measured with Database "
                        "connector 1.16.6; the name is compared with upper and lower case). A mocked test does not "
                        f"show it. Give {name} in db:input-parameters.",
                    )
                )
        quoted = [m.group("text") for m in _SQL_SKIPPED.finditer(sql) if m.group("text")]
        problems += [
            (
                name,
                "warning",
                f":{name} stands inside quotes in the SQL text, so it is the text ':{name}' and not the parameter: "
                "the query finds nothing, without an error (measured on H2). Take the quotes away; for a LIKE, "
                "put the % signs into the value in db:input-parameters.",
            )
            for name in dict.fromkeys(name for text in quoted for name in _SQL_NAME.findall(text) if name in given)
        ]
        for name in dict.fromkeys(_SQL_IN.findall(rest)):
            many = _many_values(given.get(name, ""))
            if many:
                effect = "fails with DB:QUERY_EXECUTION" if many == "a list" else "finds nothing, without an error"
                problems.append(
                    (
                        name,
                        "warning",
                        f"IN (:{name}) is one value in SQL, and db:input-parameters give {many} there, so the query "
                        f"{effect} (measured on H2; other databases were not measured). Write one parameter for each "
                        "value, IN (:id0, :id1), built from the list together with db:input-parameters.",
                    )
                )
        for name, severity, message in problems:
            line = parts["sql"].text_line + sql.count("\n", 0, sql.find(f":{name}"))
            findings.append(Finding(CHECK, severity, message, config.path, line, rule="sql-parameter", subject=name))
    return findings


_VM_WAITS = ("consume", "publish-consume")


def check_vm_queues(configs: list[ConfigFile], library_configs: list[ConfigFile]) -> list[Finding]:
    """A VM operation or listener whose queue its vm:config does not have, or whose timeout is probably meant in
    milliseconds."""
    queues: dict[str, set[str] | None] = {}  # per vm:config: its queues; None when it is not known for certain
    for config in configs + library_configs:
        for element in config.tree:
            if element.name == "vm:config":
                name = element.attributes.get("name", "")
                names = {e.attributes.get("queueName", "") for e in element.walk() if e.name == "vm:queue"}
                known = name not in queues and not any("${" in queue for queue in names)
                queues[name] = names if known else None
    findings = []
    for config, element in own_elements(configs):
        if element.name not in ("vm:listener", "vm:publish", "vm:consume", "vm:publish-consume"):
            continue
        reference, queue = element.attributes.get("config-ref", ""), element.attributes.get("queueName", "")
        declared = queues.get(reference)
        if declared is not None and queue and queue not in declared and not re.search(r"[#$]\s*[\[{]", queue):
            has = f"has only {', '.join(sorted(declared))}" if declared else "has no vm:queue"
            fails = "the application does not start" if element.local == "listener" else "every call fails"
            message = (
                f"{element.name} uses the queue '{queue}', and the vm:config '{reference}' {has}, so {fails} "
                f"(\"queue '{queue}' is not defined\", measured on Mule 4.9.22). Write a queue that exists, or add "
                f'<vm:queue queueName="{queue}"/> to the vm:queues.'
            )
            findings.append(Finding(CHECK, "error", message, config.path, element.line, rule="vm-queue", subject=queue))
        timeout = element.attributes.get("timeout", "").strip()
        if not timeout.isdigit() or "timeoutUnit" in element.attributes or element.local not in _VM_WAITS:
            continue
        seconds = int(timeout)
        if seconds >= 500 and (seconds % 1000 == 0 or seconds % 60):
            message = (
                f'{element.name} has timeout="{timeout}" without a timeoutUnit, and the default unit is SECONDS: it '
                f"waits up to {seconds / 60:.0f} minutes for a message (the default is in the schema of the VM "
                f'connector). For milliseconds add timeoutUnit="MILLISECONDS"; otherwise write timeoutUnit="SECONDS".'
            )
            subject = f"{queue} {timeout}"
            findings.append(
                Finding(CHECK, "warning", message, config.path, element.line, rule="time-unit", subject=subject)
            )
    return findings


def check_mock_literals(suites: list[Suite]) -> list[Finding]:
    """A payload, attributes or variable of a then-return whose value is plain text: the suite does not start."""
    findings = []
    for suite in suites:
        for element in suite.tree:
            value = element.attributes.get("value", "").strip()
            if element.name not in ("munit-tools:payload", "munit-tools:attributes", "munit-tools:variable"):
                continue
            if not value or re.search(r"[#$]\s*[\[{]", value):
                continue
            if _enclosing_named(element, "munit-tools:then-return") is None:
                continue
            message = (
                f'value="{value}" on {element.name} in a then-return is plain text, and MUnit looks for a global '
                f"element with that name, so no test of the suite runs (\"Element '{value}' is not defined in the Mule "
                'Registry", measured with MUnit 3.7.5 on Mule 4.9.22). Write an expression: value="#['
                f"'{value}']\". In munit:set-event plain text works."
            )
            findings.append(
                Finding(CHECK, "error", message, suite.path, element.line, rule="mock-literal", subject=element.name)
            )
    return findings


def _enclosing_named(element: Element, name: str) -> Element | None:
    """The nearest element around this one with this name, such as munit-tools:then-return."""
    parent = element.parent
    while parent is not None and parent.name != name:
        parent = parent.parent
    return parent


def _without_calls(expression: str, pattern: str) -> str:
    """The expression with the calls of these functions, name(...), replaced by spaces."""
    masked, kept = mask(expression), list(expression)
    for call in re.finditer(rf"(?<![\w.$]){pattern}\s*\(", masked):
        depth, end = 1, call.end()
        while end < len(masked) and depth:
            depth += (masked[end] == "(") - (masked[end] == ")")
            end += 1
        kept[call.start() : end] = " " * (end - call.start())
    return "".join(kept)


# What a call or a comparison with null tells about a value is not the value.
_ABOUT = r"(?:sizeOf|isEmpty|isBlank|keysOf|namesOf|typeOf)"
_SECURE = r"(?:Mule::)?p\s*\(\s*['\"]secure::[^'\"]*['\"]\s*\)"
_SECRET_PLACEHOLDER = re.compile(r"\$\{\s*secure::")
_SECRET_VALUE = re.compile(rf"{_SECURE}(?!\s*\)*\s*(?:==|!=)\s*null)")
# The attributes, or their headers or query parameters, as a whole and not one field of them.
_WHOLE_ATTRIBUTES = re.compile(
    r"(?<![\w.$])(?:message\s*\.\s*)?attributes(?:\s*\.\s*(?:headers|queryParams))?\s*(?=$|[)}\],]|\+\+|default\b|as\b)"
)


def logs_secret(message: str) -> bool:
    """Whether a logger message writes a secure property, not only whether it is set."""
    return bool(_SECRET_PLACEHOLDER.search(message)) or any(
        _SECRET_VALUE.search(_without_calls(code, _ABOUT)) for code in expressions(message)
    )


def _selects_field(code: str, start: int, end: int) -> bool:
    """Whether brackets around this part of the code are followed by a selector of one field, as in
    (attributes.headers default {})['x-request-id']. (attributes default {}).headers is still a whole."""
    if not re.search(r"(?:^|[^\w\s])\s*\(\s*$", code[:start]):
        return False  # no brackets, or the ones of a call
    depth = 0
    for index in range(end, len(code)):
        depth += (code[index] in "([{") - (code[index] in ")]}")
        if depth < 0:
            selector = re.match(r"\)\s*\??\s*(?:\[|\.\s*\*?\s*(?P<name>\w*))", code[index:])
            if selector is None:
                return False
            more = re.match(r"\s*\??[.\[]", code[index + selector.end() :])
            return selector["name"] not in ("headers", "queryParams") or more is not None
    return False


def logs_attributes(message: str) -> bool:
    """Whether a logger message writes the whole attributes, headers or query parameters, itself or with write()."""
    codes = [mask(_without_calls(code, r"(?!(?:write|log|if)\b)[A-Za-z_][\w:]*")) for code in expressions(message)]
    return any(
        not re.match(r"\s*\)*\s*(?:==|!=)", code[found.end() :])
        and not _selects_field(code, found.start(), found.end())
        for code in codes
        for found in _WHOLE_ATTRIBUTES.finditer(code)
    )


def check_logged_variables(configs: list[ConfigFile]) -> list[Finding]:
    """A logger that writes a variable which the same flow set from a secure property."""
    findings = []
    for config in configs:
        if "!/" in config.path:
            continue  # a file from a dependency jar
        secrets: dict[str, tuple[str, int]] = {}  # per variable, in small letters: its name and where it is set
        for element in config.tree:
            if element.uri == CORE and element.local in ("flow", "sub-flow"):
                secrets = {}
            name = element.attributes.get("variableName", "")
            if element.uri in (CORE, EE) and element.local == "set-variable" and name:
                value = element.attributes.get("value", element.text).strip()
                code = (
                    value[2:-1] if value.startswith("#[") else value.rpartition("---")[2] if element.uri == EE else ""
                )
                secrets.pop(name.lower(), None)
                if re.fullmatch(r"\$\{\s*secure::[^{}]*\}", value) or re.fullmatch(_SECURE, code.strip()):
                    secrets[name.lower()] = (name, element.line)
            if (element.uri, element.local) != (CORE, "logger") or not secrets:
                continue
            for code in expressions(element.attributes.get("message", "")):
                shown = _without_calls(code, _ABOUT)
                for match in VARIABLE_READ.finditer(shown):
                    read = (match.group("name") or match.group("quoted") or match.group("key")).lower()
                    if read not in secrets or re.match(r"\s*\)*\s*(?:==|!=)", shown[match.end() :]):
                        continue
                    if mask(shown)[match.start()] == " ":
                        continue
                    name, line = secrets.pop(read)
                    text = (
                        f"This logger writes vars.{name}, which line {line} sets from a secure property: the log gets "
                        "its value in clear text. Log that the value is set, never the value."
                    )
                    findings.append(
                        Finding(CHECK, "warning", text, config.path, element.line, rule="logger-secret", subject=name)
                    )
    return findings


_CONTEXT = {"vars", "payload", "attributes", "message", "error", "correlationId", "flow", "app", "server", "mule", "p"}
_HYPHEN_NAME = re.compile(
    rf"(?<![\w.$@#])(?:vars|payload|attributes|message|error)(?:\s*\??\.\s*\*?{NAME}|\s*\[[^\[\]\n]*\])*"
    rf"\s*\??\.\s*\*?(?P<name>{NAME}-(?P<next>{NAME})(?:-{NAME})*)(?!\s*(?:\(|::)|\w)"
)


def defines(name: str, masked: str) -> bool:
    """Whether a script gives this name a value itself: a variable, a function, a parameter, a binding of using (...),
    an import or a pattern of a case."""
    word = rf"(?<![\w.$@#]){re.escape(name)}\b"
    return bool(
        re.search(
            rf"\b(?:var|fun|input|ns)\s+{word}|\bimport\b(?:(?!\bfrom\b|---).)*{word}|{word}\s*->"
            rf"|\([^()]*{word}[^()]*(?:\([^()]*\)[^()]*)*\)\s*->|\bfun\b[^\n]*[(,]\s*{word}\s*[,:=)]"
            rf"|[(,]\s*{word}\s*(?::[^=\n]*?)?(?<![!~<>=])=(?!=)|\bcase\b[^\n]*(?<!-){word}|~\s*{word}",
            masked,
            re.DOTALL,
        )
    )


def _may_be_bound(name: str, masked: str) -> bool:
    """Whether a script may give this name a value; a name alone in brackets or from import * counts too."""
    return (
        name in _CONTEXT
        or defines(name, masked)
        or re.search(rf"\bimport\s+\*\s+from\s+(?!dw::)|[(,]\s*{re.escape(name)}\s*[,)]", masked) is not None
    )


def check_hyphen_selectors(sources: list[Source]) -> list[Finding]:
    """A field with a hyphen without quotes, vars.order-id: DataWeave reads it as vars.order minus id."""
    findings = []
    for file, text, first in sources:
        masked = mask(text) if "-" in text else ""
        for match in _HYPHEN_NAME.finditer(masked):
            if _may_be_bound(match.group("next"), masked):
                continue
            whole, name = text[match.start() : match.end()], match.group("name")
            message = (
                f"{whole} is a subtraction in DataWeave, and nothing in the script defines {match.group('next')}, so "
                f'the script does not compile ("Unable to resolve reference of: `{match.group("next")}`", measured '
                f"on Mule 4.9.22). Put the name with the hyphen in quotes: {whole[: -len(name)]}'{name}'."
            )
            line = first + text.count("\n", 0, match.start("name"))
            findings.append(Finding(CHECK, "error", message, file, line, rule="selector-hyphen", subject=name))
    return findings


# Sources whose events have no ID that a repeated message brings again.
_WITHOUT_MESSAGE_ID = ("/http", "/file", "/ftp", "/ftps", "/sftp", "/email")


def _runs_after(element: Element, scope: Element) -> bool:
    """Whether something that can fail runs after the element inside the scope."""
    inner = element
    while inner is not scope and inner.parent is not None:
        outer = inner.parent
        if outer.local not in ("choice", "scatter-gather", "first-successful", "round-robin"):  # other branches
            later = outer.children[outer.children.index(inner) + 1 :]
            if any(s.local not in ("error-handler", "logger", "set-variable", "remove-variable") for s in later):
                return True
        inner = outer
    return False


def check_idempotent_validators(configs: list[ConfigFile]) -> list[Finding]:
    """An idempotent-message-validator that compares the correlation ID where it says nothing about a repeated message,
    or that stands inside an until-successful, so the second attempt is refused."""
    findings = []
    for config, element in own_elements(configs):
        if element.name != "idempotent-message-validator":
            continue
        retry = _enclosing(element, "until-successful")
        loop = _enclosing(element, "foreach", "parallel-foreach")
        flow = _enclosing(element, "flow")
        source = flow.children[0] if flow and flow.children else None
        fix = 'Give the ID of the content, such as idExpression="#[payload.id]"'
        if retry and _runs_after(element, retry):
            subject = "until-successful"
            message = (
                "This idempotent-message-validator stands inside an until-successful. The first attempt stores the ID, "
                "so every later one fails with MULE:DUPLICATE_MESSAGE: the work behind the validator is not repeated, "
                "and the scope ends with that error in the place of the first one (measured on Mule 4.9.22). Put the "
                "validator before the until-successful."
            )
        elif "idExpression" in element.attributes:
            continue
        elif loop:
            subject = loop.name
            message = (
                f"This idempotent-message-validator has no idExpression, so it compares the correlation ID, which is "
                f"the same for all items of the {loop.name} on line {loop.line}: every item after the first fails with "
                f"MULE:DUPLICATE_MESSAGE (measured on Mule 4.9.22). {fix}."
            )
        elif source and (
            source.name == "scheduler" or (source.uri.endswith(_WITHOUT_MESSAGE_ID) and "listener" in source.local)
        ):
            subject = source.name
            why = (
                "a repeated request has the same ID only when its client sends the same X-Correlation-ID header "
                "(measured on Mule 4.9.22: without the header the second request passed)"
                if source.name == "http:listener"
                else "every event gets a new one, so nothing is ever a duplicate"
            )
            message = (
                "This idempotent-message-validator has no idExpression, so it compares the correlation ID. After "
                f'{source.name} {why}. {fix}; idExpression="#[correlationId]" states that the correlation ID is meant.'
            )
        else:
            continue
        findings.append(
            Finding(CHECK, "warning", message, config.path, element.line, rule="duplicate-check", subject=subject)
        )
    return findings


_NESTED = re.compile(r"(?<!\\)\$\{[^{}]*\$\{[^{}]*\}[^{}]*\}")


def check_nested_placeholders(configs: list[ConfigFile]) -> list[Finding]:
    """A placeholder inside a placeholder, ${host.${env}}: Mule does not resolve it and does not start."""
    findings = []
    for config, element in own_elements(configs):
        texts = [(v, element.line) for name, v in element.attributes.items() if not name.startswith(DOC)]
        if element.uri != EE and element.text_line:
            texts.append((element.text, element.text_line))
        for value, line in texts:
            for match in _NESTED.finditer(value) if "${" in value else []:
                message = (
                    f"{match.group()} has a placeholder inside a placeholder. Mule looks for a key up to the first "
                    "closing brace, does not find it, and the application does not start (\"Couldn't find "
                    'configuration property value for key", measured on Mule 4.9.22). Use one key, and give it a value '
                    "in the property file of each environment, such as ${mule.env}.yaml."
                )
                where = line + value.count("\n", 0, match.start()) if value is element.text else line
                subject = match.group()
                findings.append(
                    Finding(CHECK, "error", message, config.path, where, rule="nested-placeholder", subject=subject)
                )
    return findings


def check_schedulers(configs: list[ConfigFile], values: dict[str, set[str]]) -> list[Finding]:
    """A scheduler whose work stands in an async scope, so disallowConcurrentExecution has no effect; and a frequency
    that is probably meant in seconds."""
    findings = []
    for config, element in own_elements(configs):
        if element.name == "fixed-frequency" and "timeUnit" not in element.attributes:
            written = element.attributes.get("frequency", "").strip()
            key = PLACEHOLDER.fullmatch(written)
            for value in sorted(values.get(key.group(1), set())) if key else [written]:
                if not value.isdigit() or int(value) >= 100:
                    continue
                shown = f'frequency="{written}"' + (f" ({value})" if key else "")
                message = (
                    f"fixed-frequency has {shown} without a timeUnit, and the default unit is MILLISECONDS (measured "
                    f"on Mule 4.9.22): the flow starts {1000 / max(1, int(value)):.0f} times in a second. Write the "
                    'timeUnit that is meant, such as timeUnit="SECONDS".'
                )
                findings.append(
                    Finding(CHECK, "warning", message, config.path, element.line, rule="time-unit", subject=written)
                )
        source = element.parent.children[0] if element.parent else element
        if element.name != "async" or source.name != "scheduler":
            continue
        guarded = source.attributes.get("disallowConcurrentExecution", "").strip().lower() == "true"
        steps = (
            [c for c in source.parent.children[1:] if c.name not in ("logger", "error-handler")]
            if source.parent
            else []
        )
        if guarded and steps == [element]:
            message = (
                "The whole work of this scheduler flow stands in an async scope, so a run ends as soon as the scope "
                'starts, and disallowConcurrentExecution="true" does not hold the next run back: runs of 600 ms every '
                "100 ms overlapped (measured on Mule 4.9.22). Take the async scope away."
            )
            findings.append(Finding(CHECK, "warning", message, config.path, element.line, rule="scheduler-overlap"))
    return findings


def _expression_parts(value: str) -> list[tuple[bool, str]] | None:
    """The parts of a text around and in its #[...]: (whether it is an expression, text). None when a #[ is not "
    "closed."""
    parts, start = [], 0
    while (found := value.find("#[", start)) >= 0:
        depth = end = 0
        for index, char in enumerate(mask(value[found + 1 :])):
            depth += (char == "[") - (char == "]")
            if depth == 0:
                end = found + 1 + index
                break
        if not end:
            return None
        if value[start:found]:
            parts.append((False, value[start:found]))
        parts.append((True, value[found + 2 : end]))
        start = end + 1
    return parts + ([(False, value[start:])] if value[start:] else [])


_SIMPLE = re.compile(r"[\w.]+(?:\([^()]*\))?")


def _joined(parts: list[tuple[bool, str]]) -> str | None:
    """One expression that joins the parts; None when a text has a quote or another special character."""
    if any(not dynamic and re.search(r"['\"\\$&<]", text) for dynamic, text in parts):
        return None
    return " ++ ".join(
        (text.strip() if _SIMPLE.fullmatch(text.strip()) else f"({text.strip()})") if dynamic else f"'{text}'"
        for dynamic, text in parts
    )


def check_mixed_expressions(configs: list[ConfigFile]) -> list[Finding]:
    """An attribute, or the text of an http:body, with a #[...] inside a longer text. Only a few texts are templates."""
    findings = []
    for config, element in own_elements(configs):
        if element.uri in (MUNIT, MUNIT_TOOLS) or element.local in ("logger", "parse-template", "global-property"):
            continue
        places = [(f'{name}="{value}"', name, value, element.line) for name, value in element.attributes.items()]
        if element.name == "http:body" and element.text_line:
            line = element.text_line + element.text[: len(element.text) - len(element.text.lstrip())].count("\n")
            places.append((f"the text {_short(element.text)}", "", element.text, line))
        for shown, name, value, line in places:
            whole = value.strip()
            if (
                "#[" not in whole
                or " " in name
                or "\\#[" in whole
                or name in ("regex", "pattern", "targetValue", "target")
            ):
                continue
            if name == "config-ref" or (whole.startswith("#[") and not whole.endswith("]") and "#[" not in whole[2:]):
                continue
            parts = _expression_parts(whole)
            if parts is None or len(parts) < 2:
                continue
            joined = _joined(parts)
            form = f'{name}="#[{joined}]"' if name else f"#[{joined}]"
            message = (
                f"{element.name} has {shown}, a text with an expression inside. Mule evaluates a value only when all "
                "of "
                "it is one #[...]; otherwise the expression is dropped, sent or stored as written, or the element "
                "fails "
                'with MULE:EXPRESSION (measured on Mule 4.9.22: path="/orders/#[vars.id]" requested /orders/). '
                + (f"Write {form}." if joined else "Write one expression that joins the parts with ++.")
            )
            findings.append(
                Finding(CHECK, "warning", message, config.path, line, rule="expression-brackets", subject=whole)
            )
    return findings


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= 60 else f"{text[:57]}..."


_NOT_IN_TARGET = re.compile(r"(?<![\w.$@#])(?P<name>vars(?=\s*\??\.|\s*\[)|correlationId\b)(?!\s*:)")


def check_targets(configs: list[ConfigFile]) -> list[Finding]:
    """A targetValue that reads what it cannot see, and a target that is not the plain name of a variable."""
    findings = []
    for config, element in own_elements(configs):
        if element.uri in (MUNIT, MUNIT_TOOLS):
            continue
        target, value = element.attributes.get("target", "").strip(), element.attributes.get("targetValue", "")
        read = _NOT_IN_TARGET.search(mask(value)) if "#[" in value else None
        messages = []
        if read and not defines(read.group("name"), mask(value)):
            messages.append(
                f"targetValue reads {read.group('name')}, but there it knows only the result: payload, attributes and "
                f"message. So {element.name} does its work and then fails with MULE:EXPRESSION (measured on Mule "
                "4.9.22). Keep the result as it is, and join it with the other values in the next set-variable."
            )
        name = target[5:] if target.startswith("vars.") else "" if target.startswith("#[") else None
        if name is not None:
            result = (
                "a flow-ref then sets a variable with that text as its name, and an operation of a connector stops the "
                "start of the application"
                if target.startswith("#[")
                else f'the result goes into a variable whose name is "{target}", so {target} is null'
            )
            fix = f'target="{name}"' if name else "the plain name of the variable"
            messages.append(
                f'target="{target}" of {element.name} is not the name of a variable: {result} (measured on Mule '
                f"4.9.22). Write {fix}."
            )
        findings += [
            Finding(CHECK, "error", message, config.path, element.line, rule="target-value", subject=target)
            for message in messages
        ]
    return findings


def check_dynamic_config_refs(configs: list[ConfigFile]) -> list[Finding]:
    """A config-ref with an expression, which stops the start."""
    return [
        Finding(
            CHECK,
            "error",
            f"config-ref of {element.name} is an expression, {element.attributes['config-ref']}, but Mule looks for a "
            "configuration with that text as its name, so the application does not start (measured on Mule 4.9.22). "
            "Name "
            "the configuration, and choose between two with a choice, or put the expression into the configuration.",
            config.path,
            element.line,
            rule="config-ref",
            subject=element.attributes["config-ref"],
        )
        for config, element in own_elements(configs)
        if element.attributes.get("config-ref", "").strip().startswith("#[")
    ]


def check_repeated_globals(configs: list[ConfigFile]) -> list[Finding]:
    """A global-property that one file sets to two values."""
    findings = []
    seen: dict[tuple[str, str], Element] = {}
    for config, element in own_elements(configs):
        if element.name != "global-property":
            continue
        name = element.attributes.get("name", "")
        first = seen.setdefault((config.path, name), element)
        if first.attributes.get("value") != element.attributes.get("value"):
            message = (
                f"The global-property {name} is set on line {first.line} too, to another value. The application starts "
                "without a word and uses the last one (measured on Mule 4.9.22). Remove one of them."
            )
            findings.append(
                Finding(CHECK, "warning", message, config.path, element.line, rule="property", subject=name)
            )
    return findings


_RECONNECTS = ("reconnect", "reconnect-forever")


def check_http_reconnects(configs: list[ConfigFile]) -> list[Finding]:
    """A reconnect strategy of an http:request or its connection, which does not repeat a request."""
    findings = []
    for config, element in own_elements(configs):
        holder = element.parent
        if element.local not in _RECONNECTS or element.uri != CORE or holder is None:
            continue
        if holder.name == "reconnection":
            holder = holder.parent
        if holder is None or holder.name not in ("http:request", "http:request-connection"):
            continue
        message = (
            f"{element.local} of an {holder.name} does not repeat a request: a refused connection failed at once with "
            "HTTP:CONNECTIVITY, and after a 500, a 503 or a timeout nothing was sent again (measured on Mule 4.9.22 "
            "with HTTP connector 1.11.1). To repeat a call that may be sent twice, put the http:request into an "
            "until-successful that retries only errors that can pass; otherwise remove the element."
        )
        findings.append(Finding(CHECK, "warning", message, config.path, element.line, rule="http-reconnect"))
    return findings


_LENGTH = re.compile(r"(?P<q>['\"]?)0*[1-9]\d*(?P=q)")


def check_request_headers(configs: list[ConfigFile], library_configs: list[ConfigFile]) -> list[Finding]:
    """The http:headers of an http:request that pass on the length of another body, or repeat a default header."""
    defaults: dict[str, dict[str, str]] = {}  # name of an http:request-config: its default headers, by small letters
    for config in configs + library_configs:
        for element in config.tree:
            if element.name == "http:request-config":
                keys = [e.attributes.get("key", "") for e in element.walk() if e.name == "http:default-header"]
                defaults[element.attributes.get("name", "")] = {key.lower(): key for key in keys if "${" not in key}
    findings = []
    for config, element in own_elements(configs):
        if element.name != "http:headers" or element.parent is None or element.parent.name != "http:request":
            continue
        script = element.text.strip()
        problems = []
        if re.fullmatch(r"#\[\s*(?:output\s+application/java\s*---\s*)?attributes\s*\.\s*headers\s*\]", script):
            problems.append(
                (
                    "attributes.headers",
                    "http:headers passes on all headers of the message before it, also Host and Content-Length. The "
                    "server gets the Host of this application, and a body that is longer than the first one is cut at "
                    "the old length (measured on Mule 4.9.22 with HTTP connector 1.11.1). Send only the headers that "
                    "the server needs, or take away host, content-length, transfer-encoding and connection.",
                )
            )
        given = object_entries(script) or {}
        for name, value in given.items():
            if name.lower() == "content-length" and _LENGTH.fullmatch(value):
                problems.append(
                    (
                        name,
                        f"http:headers sets {name} to {value}. A longer body is cut there, and with a shorter one the "
                        "server waits for the rest (measured on Mule 4.9.22 with HTTP connector 1.11.1). Leave it "
                        "out; the connector sets it.",
                    )
                )
            default = defaults.get(element.parent.attributes.get("config-ref", ""), {}).get(name.lower())
            if default:
                problems.append(
                    (
                        name,
                        f"http:headers sets {name}, and http:default-headers of the configuration sets {default}. The "
                        "request sends both values, not only its own (measured on Mule 4.9.22 with HTTP connector "
                        "1.11.1). Set the header in one place.",
                    )
                )
        for subject, message in problems:
            findings.append(
                Finding(CHECK, "warning", message, config.path, element.line, rule="request-headers", subject=subject)
            )
    return findings


_ERROR_OUTPUT = re.compile(r"(?:%dw\s+2\.\d+\s+)?output\s+application/(?:json|xml|yaml)\b[^\n]*?\s*---\s*error")


def check_error_objects(configs: list[ConfigFile]) -> list[Finding]:
    """An answer that is the whole error object."""
    findings = []
    for config, element in own_elements(configs):
        holder = element.parent
        value = element.attributes.get("value", "") if element.name == "set-payload" else element.text
        script = value.strip()
        script = script[2:-1].strip() if script.startswith("#[") and script.endswith("]") else script
        if holder is None or element.name not in ("set-payload", "ee:set-payload", "http:body"):
            continue
        if element.name == "http:body":
            answers = holder.name in ("http:response", "http:error-response")
            if not answers or not (value.strip() == "#[error]" or _ERROR_OUTPUT.fullmatch(script)):
                continue
        else:
            step = element
            while step.uri == EE and step.parent is not None:
                step = step.parent
            flow = _enclosing(element, "flow")
            served = flow and any(child.name == "http:listener" for child in flow.children)
            later = step.parent.children[step.parent.children.index(step) + 1 :] if step.parent else []
            replaced = any(s.local in ("set-payload", "transform") for s in later)
            if not served or replaced or not _ERROR_OUTPUT.fullmatch(script):
                continue
        message = (
            "The answer to the client is the whole error object: about 4 to 8 KB with the class names and the source "
            "of "
            "the failing element in this file, which can hold a host name or a query (measured on Mule 4.9.22). Write "
            "the fields that the client needs, such as a fixed title for each error type."
        )
        line = element.text_line or element.line
        findings.append(
            Finding(CHECK, "warning", message, config.path, line, rule="listener-error-body", subject="error")
        )
    return findings


_ODATA = "top|filter|select|orderby|expand|skip|count|search|format|apply|skiptoken|deltatoken|inlinecount"
_DOLLAR_NAME = re.compile(rf"(?<![\\$])\$(?P<name>{_ODATA})\b(?!\s*\()")


def check_dollar_names(sources: list[Source]) -> list[Finding]:
    """'$top' in a DataWeave string, which is the value of the name top, not the text."""
    findings = []
    for file, text, first in sources:
        if "$" not in text:
            continue
        masked, with_strings = mask(text), mask(text, keep_strings=True)
        for match in _DOLLAR_NAME.finditer(with_strings):
            start, name = match.start(), match.group("name")
            before = with_strings[start - 1 : start]
            if masked[start] != " " or before not in ("'", '"', "`", "?", "&", ";") or _may_be_bound(name, masked):
                continue
            message = (
                f"In a DataWeave string, ${name} stands for the value of {name}, which the script does not define, so "
                f"the script fails with MULE:EXPRESSION (measured on Mule 4.9.22). For the text write \\${name}."
            )
            line = first + text.count("\n", 0, start)
            findings.append(Finding(CHECK, "error", message, file, line, rule="dollar-name", subject=name))
    return findings


def _begins_transaction(element: Element) -> bool:
    """Whether a try around the element or the source of its flow starts a transaction, which keeps one connection."""
    parent = element.parent
    while parent is not None:
        places = parent.children[:1] if parent.name == "flow" else [parent]
        if any(p.attributes.get("transactionalAction", "INDIFFERENT") not in ("INDIFFERENT", "NONE") for p in places):
            return True
        parent = parent.parent
    return False


def _only_first(text: str, name: str) -> bool | None:
    """Whether a script reads a list only with isEmpty(...) or by an index; None when it does not read it."""
    masked, reads = mask(text), 0
    for match in re.finditer(rf"(?<![\w.$@#]){name}\b", masked):
        after = masked[match.end() :]
        if not re.match(r"\s*\[\s*\d+\s*\]", after) and not (
            re.search(r"\bisEmpty\s*\(\s*$", masked[: match.start()]) and re.match(r"\s*\)", after)
        ):
            return False
        reads += 1
    return True if reads else None


def _rows_left_open(select: Element, sources: list[Source]) -> bool:
    """Whether the flow reads only the first rows of this db:select."""
    value = select.attributes.get("targetValue", "").strip()
    if value not in ("", "#[payload]"):
        return _only_first(value, "payload") is True
    target = select.attributes.get("target", "")
    if target:
        flow = _enclosing(select, "flow", "sub-flow")
        parts = list(flow.walk()) if flow else []
        if flow and not any(part.name == "flow-ref" or "resource" in part.attributes for part in parts):
            sources = [("", text, line) for part in parts for text, line in _inline_scripts(part)]
        name = rf"vars\s*\.\s*{re.escape(target)}"
        quoted = re.compile(rf"vars\s*(?:\.\s*|\[\s*)['\"]{re.escape(target)}['\"]|\bvars\b(?!\s*\??[.\[])")
        if not re.fullmatch(r"\w+", target) or any(quoted.search(mask(t, keep_strings=True)) for _, t, _ in sources):
            return False
        reads = [_only_first(text, name) for _, text, _ in sources]
        return True in reads and False not in reads
    found = False
    siblings = select.parent.children if select.parent else []
    for element in siblings[siblings.index(select) + 1 :]:
        allowed = ("set-variable", "logger", "choice", "when", "otherwise", "set-payload", "transform", "message")
        parts = list(element.walk())
        if any(part.local not in allowed or "resource" in part.attributes for part in parts):
            return False
        reads = [_only_first(text, "payload") for part in parts for text, _ in _inline_scripts(part)]
        if False in reads:
            return False
        found = found or True in reads
        if any(part.local == "set-payload" for part in parts):
            return found and element.name != "choice"
    return found


def check_open_selects(
    configs: list[ConfigFile], library_configs: list[ConfigFile], sources: list[Source]
) -> list[Finding]:
    """A db:select in a loop whose rows are not read to the end, on a configuration with a pool: each round keeps its
    connection."""
    pools: dict[str, str] = {}  # name of a db:config with a pool: its maxPoolSize
    for config in configs + library_configs:
        for element in config.tree:
            pool = [e for e in element.walk() if e.name == "db:pooling-profile"] if element.name == "db:config" else []
            if pool:
                pools[element.attributes.get("name", "")] = pool[0].attributes.get("maxPoolSize", "5").strip()
    findings = []
    for config, element in own_elements(configs):
        loop = _enclosing(element, "foreach", "parallel-foreach")
        size = pools.get(element.attributes.get("config-ref", ""))
        if element.name != "db:select" or loop is None or size is None or size == "0" or _begins_transaction(element):
            continue
        if not _rows_left_open(element, sources):
            continue
        limit = f"maxPoolSize {size}" if size.isdigit() else "its maxPoolSize"
        message = (
            "The flow reads only the first row of this db:select, or only whether there is one, so the rows are not "
            "read "
            f"to the end and each round of the {loop.name} keeps its connection until the event ends. The pool of "
            f"{element.attributes['config-ref']} has {limit}: with 3 connections the 4th item failed with "
            "DB:CONNECTIVITY "
            "(measured on Mule 4.9.22 with Database connector 1.16.6; maxRows and an in-memory stream did not help). "
            "Read "
            'all rows at once, such as targetValue="#[output application/java --- payload map $]" with a target.'
        )
        findings.append(Finding(CHECK, "warning", message, config.path, element.line, rule="db-pool"))
    return findings


_LAZY_MAP = re.compile(r"(?<![\w.$'\"@#])(?:map|pluck)\b(?!\s*[:.,=])")
_READS_ALL = re.compile(
    r"\b(?:filter|flatMap|orderBy|groupBy|distinctBy|reduce|joinBy|sizeOf|sum|avg|max|min|maxBy|minBy|try|to)\b(?!\s*:)|---"
)
_CONVERSION = re.compile(
    r"\s+as\s+(?P<type>Number|Boolean|Date|DateTime|LocalDateTime|LocalTime|Time|Period|TimeZone)\b"
)
_LAMBDA_ITEM = re.compile(r"[\s(]*?(?:\(\s*(?P<a>\w+)\s*(?:[,:][^()]*)?\)|(?P<b>\w+))\s*->")
_KEEPS_PAYLOAD = {
    *_KEEPS,
    "set-variable",
    "remove-variable",
    "logger",
    "idempotent-message-validator",
    "ee:set-variable",
}
_XML_ELEMENTS = re.compile(r"(?<![\w.$@#])payload\b[^\s,;(){}]*\.\s*\*")
_READS_XML = re.compile(r"(?<![\w.$@#])payload\b[\w.*?]*\.@|(?<![\w.$@#])payload\b[\w.*?]*\.\w+#\w")


def _operand(text: str) -> str:
    """The value at the end of a text: a selector such as $.q, or a group in brackets that is not a call."""
    if not text.endswith(")"):
        found = re.search(r"[\w.$'\"\[\]*?@#]+$", text)
        return found[0] if found else ""
    depth = 0
    for index in range(len(text) - 1, -1, -1):
        depth += (text[index] == ")") - (text[index] == "(")
        if depth == 0:
            return "" if re.search(r"[\w'\"]$", text[:index]) else text[index:]
    return ""


def _late_error(script: str) -> str | None:
    """What can raise an error in the map of a script whose result is read item by item."""
    masked = mask(script)
    for match in _LAZY_MAP.finditer(masked):
        before, after = masked[: match.start()], masked[match.end() :]
        calls, closed = "", before
        while calls != closed:
            calls, closed = closed, re.sub(r"\([^()]*\)", "", closed)
        inside_call = any(
            name not in ("map", "flatten", "if", "else", "default") for name in re.findall(r"(\w+)\s*\(", calls)
        )
        if inside_call or _READS_ALL.search(after) or re.search(r"\bto\s+\S+\s*$", before.rstrip(") ")):
            continue
        if re.search(r"\bfail\s*\(", after):
            return "a fail(...)"
        if re.search(r"\b(?:if|unless|match|case)\b", after):
            continue
        prefix = not re.search(r"[\w)\]}'\"$]\s*$", before)  # map(list, lambda)
        named = _LAMBDA_ITEM.search(after) if prefix else _LAMBDA_ITEM.match(after)
        item = re.escape(named["a"] or named["b"]) if named else ""
        for conversion in _CONVERSION.finditer(after):
            if re.search(rf"\b{item}\b" if item else r"(?<!\$)\$(?!\$)", _operand(after[: conversion.start()])):
                return f"a conversion (as {conversion['type']})"
    return None


def _last_setter(steps: list[Element], flows: dict[str, Element], depth: int = 0) -> Element | None:
    """The last of these steps that can set the payload, also in a flow that they call; None when none does."""
    for step in reversed(steps):
        if step.name in _KEEPS_PAYLOAD or "target" in step.attributes or step.name.startswith("validation:"):
            continue
        if step.name in ("error-handler", "munit-tools:assert-that", "munit-tools:assert-equals"):
            continue
        called = flows.get(step.attributes.get("name", "")) if step.name == "flow-ref" else None
        found = _last_setter(called.children, flows, depth + 1) if called is not None and depth < 5 else step
        if found is not None:
            return found
    return None


def _payload_from(element: Element, flows: dict[str, Element]) -> Element | None:
    """The element that set the payload before this one, when that is certain."""
    while element.parent is not None:
        siblings = element.parent.children
        found = _last_setter(siblings[: siblings.index(element)], flows)
        if found is not None or element.parent.name not in ("try", "choice", "when", "otherwise"):
            return found
        element = element.parent
        if element.name in ("when", "otherwise") and element.parent is not None:
            element = element.parent
    return None


def _gives(element: Element, *formats: str) -> bool:
    """Whether the element says itself that its result has one of these formats, such as "xml"."""
    names = "|".join(formats)
    if element.local not in ("set-payload", "transform"):
        return re.search(rf"/(?:{names})\b", element.attributes.get("outputMimeType", "")) is not None
    return any(
        re.search(rf"\boutput\s+(?:application|text)/(?:{names})\b", part.attributes.get("value", "") + part.text)
        or re.search(rf"/(?:{names})\b", part.attributes.get("mimeType", ""))
        for part in element.walk()
        if part.local == "set-payload"
    )


def _error_can_vanish(loop: Element) -> bool:
    """Whether a handler near the loop, or any handler at all, misses an error of its collection. A scope such as
    until-successful or an outer loop, and the caller of a flow without a source, get the error."""
    element = loop.parent
    while element is not None:
        handled = any(child.name == "error-handler" for child in element.children)
        if element.name == "sub-flow" or handled:
            return True
        if element.name == "flow":
            return (
                bool(element.children) and re.search(r"(?:listener|scheduler)$", element.children[0].local) is not None
            )
        if element.name in ("foreach", "parallel-foreach", "until-successful", "scatter-gather", "async"):
            return False
        element = element.parent
    return False


def check_foreach_collections(configs: list[ConfigFile]) -> list[Finding]:
    """The collection of a foreach that fails while the loop reads it: the error handlers do not get that error."""
    flows = _by_name(configs, "flow", "sub-flow")
    skipped = (
        "The loop reads the collection item by item, so the error comes outside of the steps that an error handler "
        "watches: the handlers of its flow do not run, nothing is logged, and an HTTP client gets a 500 (measured "
        "on Mule 4.9.22)."
    )
    findings = []
    for config, element in own_elements(configs):
        collection = element.attributes.get("collection", "")
        if element.name != "foreach" or not collection:
            continue
        origin = _payload_from(element, flows)
        cause = _late_error(collection)
        message = ""
        if cause and _error_can_vanish(element) and not (origin is not None and origin.name.startswith("db:")):
            message = (
                f"The collection of this foreach has {cause} in a map, which fails for a value that does not fit. "
                f"{skipped} Put the script into a set-variable before the loop, or convert inside the loop: there a "
                "handler gets the error."
            )
        elif _XML_ELEMENTS.search(mask(collection)) and not re.search(r"(?:#\[|^)\s*(?:%dw|output)\b", collection):
            body = "".join(text for part in element.walk() for text, _ in _inline_scripts(part))
            if (origin is not None and _gives(origin, "xml")) or _READS_XML.search(mask(body)):
                message = (
                    "The collection of this foreach reads elements of an XML payload and has no output directive, so "
                    'Mule writes each item as XML and fails with "Trying to output second root" for an item with two '
                    f"child elements. {skipped} Write #[output application/java --- ...]; when an item repeats a "
                    "child, map its fields, such as {lines: $.lines.*line}, because Java keeps only the last one."
                )
        if message:
            findings.append(Finding(CHECK, "warning", message, config.path, element.line, rule="foreach-collection"))
    return findings


_NEVER_MET = re.compile(r"\bnot\s*\(\s*(?:\w+::)*(?P<name>containsString|hasItem|hasSize|hasKey)\s*\(")
_PLAIN_PAYLOAD = re.compile(r"#\[\s*(?:payload|message\.payload)(?P<path>(?:\.[\w*'\"-]+)*)\s*\]")


def check_negated_matchers(suites: list[Suite], configs: list[ConfigFile]) -> list[Finding]:
    """not(...) around a matcher that a JSON payload never meets, so the assertion always passes."""
    flows = _by_name(configs, "flow", "sub-flow")
    findings = []
    for suite in suites:
        for element in suite.tree:
            matcher = _NEVER_MET.search(mask(element.attributes.get("is", "")))
            value = _PLAIN_PAYLOAD.fullmatch(element.attributes.get("expression", "").strip())
            if element.name != "munit-tools:assert-that" or matcher is None or value is None:
                continue
            if matcher["name"] == "containsString" and value["path"]:
                continue  # the text of a field is a text
            origin = _payload_from(element, flows)
            test = _enclosing_named(element, "munit:test")
            if origin is None and test is not None and _enclosing_named(element, "munit:validation") is not None:
                steps = [step for part in test.children if part.name == "munit:execution" for step in part.children]
                origin = _last_setter(steps, flows)
            if origin is None or not _gives(origin, "json"):
                continue
            java = "payload.^raw as String" if matcher["name"] == "containsString" else f"payload{value['path']}"
            message = (
                f"This assertion cannot fail: {matcher['name']} is never met by a JSON payload, so not(...) around it "
                "always passes, also when the value is there (measured with MUnit 3.7.5 on Mule 4.9.22). Write "
                f'expression="#[output application/java --- {java}]".'
            )
            findings.append(
                Finding(CHECK, "warning", message, suite.path, element.line, rule="assert-never-fails", subject=java)
            )
    return findings


def _mocked(element: Element) -> tuple[str, dict[str, str]]:
    """(processor, its attributes to match) of a mock-when."""
    pairs = {
        part.attributes.get("attributeName", ""): part.attributes.get("whereValue", "")
        for part in element.walk()
        if part.name == "munit-tools:with-attribute"
    }
    return element.attributes.get("processor", "").strip().removeprefix("mule:"), pairs


def check_mock_scopes(suites: list[Suite]) -> list[Finding]:
    """A mock that takes more calls than the test means, or fewer."""
    findings = []
    for suite in suites:
        for element in suite.tree:
            if element.name != "munit-tools:mock-when" or element.parent is None:
                continue
            processor, attributes = _mocked(element)
            siblings = element.parent.children
            behind = siblings[siblings.index(element) + 1 :]
            test = _enclosing_named(element, "munit:test")
            called = [
                step.attributes.get("name", "")
                for part in (test.children if test else [])
                for step in part.children
                if part.name == "munit:execution" and step.name == "flow-ref"
            ]
            general = [
                other.line
                for other in behind
                if other.name == "munit-tools:mock-when" and _mocked(other) == (processor, {})
            ]
            message = ""
            if processor == "flow-ref" and not attributes and called:
                message = (
                    f'This mock of flow-ref names no flow, so it also takes the flow-ref to "{called[0]}" in '
                    "munit:execution: the flow under test does not run, and its errors stay hidden. Add "
                    '<munit-tools:with-attribute attributeName="name" whereValue="..."/> with the flow to replace'
                )
            elif attributes and general and element.parent.name == "munit:behavior":
                message = (
                    f"The mock of {processor} on line {general[0]} has no attributes and comes later, and the last "
                    "mock that matches wins, so this one is never used. Put the general mock first"
                )
            elif element.parent.name == "munit:before-suite" and not any(step.name == "flow-ref" for step in behind):
                message = (
                    "A mock in munit:before-suite is there only for the first test that runs, and the order is not "
                    "the one of the file; the other tests call the real processor. Put it into the munit:behavior of "
                    "each test, or into munit:before-test"
                )
            if message:
                message += " (measured with MUnit 3.7.5 on Mule 4.9.22)."
                findings.append(
                    Finding(CHECK, "warning", message, suite.path, element.line, rule="mock-scope", subject=processor)
                )
    return findings


def _read_inside(steps: list[Element], name: str) -> bool:
    return any(_reads_variable(part, name.lower()) is not None for step in steps for part in step.walk())


def check_test_variables(suites: list[Suite], configs: Sequence[ConfigFile] = ()) -> list[Finding]:
    """A variable that a test sets where the flow under test does not get it."""
    findings = []
    flows = [element for config in configs for element in config.tree if element.parent is None]
    for suite in suites:
        for element in suite.tree:
            parent = element.parent
            if element.name != "set-variable" or parent is None:
                continue
            name = element.attributes.get("variableName", "")
            behind = parent.children[parent.children.index(element) + 1 :]
            message = ""
            if parent.name == "munit:before-suite":
                if any(step.name == "flow-ref" for step in behind) or _read_inside(behind, name):
                    continue  # it can prepare something there
                if not _read_inside([*flows, *(top for top in suite.tree if top.parent is None)], name):
                    continue  # its value matters, such as a call of Java that starts a server
                message = (
                    f"No test gets vars.{name}: a variable of munit:before-suite does not reach the tests. Set it in "
                    "the munit:behavior of each test, or in munit:before-test"
                )
            elif parent.name == "munit:behavior":
                events = [step for step in behind if step.name == "munit:set-event"]
                clone = events[0].attributes.get("cloneOriginalEvent", "false").strip() if events else ""
                until = behind[: behind.index(events[0]) + 1] if events else []
                again = {
                    value
                    for step in behind
                    for part in step.walk()
                    if part.name in ("munit:variable", "set-variable")
                    for value in (part.attributes.get("key", ""), part.attributes.get("variableName", ""))
                }
                if clone == "false" and name not in again and not _read_inside(until, name):
                    message = (
                        f"vars.{name} is lost: the munit:set-event on line {events[0].line} starts a new event. Set "
                        'the variable after it, in munit:variables, or write cloneOriginalEvent="true"'
                    )
            if message:
                message += " (measured with MUnit 3.7.5 on Mule 4.9.22)."
                findings.append(
                    Finding(CHECK, "warning", message, suite.path, element.line, rule="test-variable", subject=name)
                )
    return findings


def _ends_with_condition(masked: str) -> bool:
    """Whether a text ends with the condition of an if or unless, in its brackets."""
    depth = 0
    for index in range(len(masked) - 1, -1, -1):
        depth += (masked[index] == ")") - (masked[index] == "(")
        if depth == 0:
            return re.search(r"\b(?:if|unless)\s*$", masked[:index]) is not None
    return False


_DEFAULT_SHA1 = {"HMACWith": 2, "HMACBinary": 2, "hashWith": 1}  # arguments without an algorithm


def check_default_hashes(sources: list[Source]) -> list[Finding]:
    """A function of dw::Crypto without its last argument, the algorithm: it uses SHA-1."""
    findings = []
    for file, text, first in sources:
        masked = mask(text)
        if "Crypto" not in masked or re.search(r"\bfun\s+(?:HMACWith|HMACBinary|hashWith)\b", masked):
            continue
        for match in re.finditer(
            r"(?<![\w.])(?:dw::Crypto::|Crypto::)?(?P<name>HMACWith|HMACBinary|hashWith)\s*\(", masked
        ):
            before = masked[: match.start()].rstrip()
            if (
                re.search(r"[\w)\]}'\"$]$", before)
                and not re.search(r"\b(?:else|and|or|default|map|then|output\s+\S+)$", before)
                and not _ends_with_condition(before)
            ):
                continue  # between its two arguments: payload hashWith ("SHA-256")
            depth, commas = 1, 0
            for char in masked[match.end() :]:
                depth += (char in "([{") - (char in ")]}")
                commas += char == "," and depth == 1
                if depth == 0:
                    break
            name = match["name"]
            if depth or commas + 1 != _DEFAULT_SHA1[name]:
                continue
            strong = "SHA-256" if name == "hashWith" else "HmacSHA256"
            message = (
                f"{name} without an algorithm uses SHA-1, which is not safe for a signature or a check of data "
                f'(measured on Mule 4.9.22). Name the algorithm as the last argument, such as "{strong}".'
            )
            line = first + text.count("\n", 0, match.start())
            findings.append(Finding(CHECK, "warning", message, file, line, rule="default-hash", subject=name))
    return findings
