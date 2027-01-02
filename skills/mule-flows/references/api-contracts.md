# API contracts

An API contract is the RAML or OAS file that describes an HTTP API: its resources, methods, parameters, bodies, statuses and error bodies. This page says when you may write or change one and what to decide in it. The behaviour of APIkit at runtime is in [http-and-apikit.md](http-and-apikit.md); notes there marked as measured state their versions.

## Who may change a contract

Decide one of these for each API, and say which in your plan:

- **Use it unchanged.** The contract exists, and the task does not ask or allow you to change it. Implement it as it is. When it disagrees with the specification you were given, report the difference as an open question; do not edit the contract to fit your code.
- **Write a new one.** The task asks for an API that has no contract, and asks for a contract or allows one. Put it where the project keeps its contracts, `src/main/resources/api/` by default. Connect it to an APIkit router only when the application already uses APIkit or the plan chose it; a contract can also describe an API that a plain HTTP listener implements.
- **Revise one.** The task asks for a change to an existing contract. Keep the version that callers use unchanged, change a copy for the next version, and list the questions about compatibility.
- **No contract.** A specification in prose does not require RAML, OAS or APIkit. A plain HTTP listener is a valid choice; say in the plan that the API has no machine-readable contract.

Treat a contract that comes in as a dependency, for example from Exchange, as an authoritative input. Make an allowed revision in its source or in a draft of its next version, never in a copy that Maven extracted or generated. When you cannot open such a dependency, keep it as the contract: do not replace it with a smaller contract written by hand in the project, and report the missing contract as an open question that blocks the parts that need it.

Adding something is not always compatible. A new required field in a request, a tighter pattern or length, or a new value in a response enum can break a caller that worked before. Name such changes as open questions instead of calling them additive.

## What decides the content

The specification and an authoritative contract come first, then the team's conventions, then the defaults (see the precedence in [conventions.md](conventions.md)). When the specification gives an error body, for example `{"message": "Invalid SKU"}`, the contract describes that body, not the default `problem-details` shape.

Take constraints from the requirements, not from examples. A sample value is not an enum, and the length of a sample SKU is not its allowed length. When a requirement does not give a constraint, leave it open and list it as an assumption or question.

## Decisions to make on purpose

- **Optional and null.** In RAML, an optional property (`currency?: string`) rejects `null`: measured with APIkit 1.11.5, the router answered 400. Make a field nullable only when callers may send `null`, and tell callers to leave out fields they do not send.
- **Open and closed types.** A RAML type is open by default and accepts fields it does not declare; `additionalProperties: false` makes the router reject them with 400 (measured with APIkit 1.11.5, see [http-and-apikit.md](http-and-apikit.md)). A closed type finds misspelled fields; an open type lets a caller send more than you read.
- **Patterns.** A pattern ending in `$` let a trailing line feed through the router (measured with APIkit 1.11.5). When the requirement forbids it, check the value again in the flow with `matches`, and test the case through the listener. `\z` instead of `$` also made APIkit reject it, but `\z` is Java syntax: in JavaScript it means a literal `z`, so use it only when every tool that reads the contract accepts it.
- **Error responses.** Declare every status the specification names, with its body, so that tests and callers can rely on them. In OAS, a `default` response makes APIkit answer 200 when the flow sets no status, also when the contract declares 201 or 204: set the status as the last step of the flow then ([http-and-apikit.md](http-and-apikit.md)).

## Callers and callees

When a contract changes, change the tests of the application that implements it and the mocks of every application that calls it in the same piece of work.
