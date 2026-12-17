# Evaluations

These evaluations measure whether a skill makes an agent write better Mule 4 code. The same agent and model solve the same tasks with and without the skill, and an independent grader checks the result.

Results are in [RESULTS.md](RESULTS.md).

## Method

- **Main result: task success.** A task succeeds when the application builds without errors, every hidden MUnit test runs and passes, and no protected file was changed. Style can never make up for broken behaviour.
- **Tasks that ask for tests** (`"grading": "tests"` in `task.json`) grade the agent's MUnit tests instead. The grader takes only `src/test/munit` and `src/test/resources` from the workspace and runs them on the starter, which is a correct application. The task succeeds when the tests pass there with every flow started (at least `min_tests`, none skipped or disabled, with the coverage of `min_coverage` when set), every mutant is killed, and no protected file was changed. A mutant is a copy of the application with one planted bug that breaks a behaviour the prompt states; it is killed when at least one test fails or ends in an error on it. A coverage limit alone never kills a mutant. A run that ends as `environment` gives `"graded": false` and is graded again, not counted.
- **Tasks about the project setup** may name `graded_files` in `task.json`: `pom.xml`, `mule-artifact.json` or both, never a protected path. The grader then takes these files from the workspace too, so a project that no longer builds or runs fewer hidden tests fails. `environments` lists property sets, such as `{"mule.env": "prod"}`. The hidden tests run once with each set, passed as `-D` options, which win over the values in `pom.xml` and in `global-property` elements, and every run must pass. `grade.json` then lists each run under `runs`, with its `mule.env` value and the names of the other properties, never their values.
- **Count score:** `grade.json` also has `score`, with `passed` and `total`: for a hidden-test task, the hidden tests that passed over all property sets (0 when the build fails); for a task that grades tests, the mutants killed (0 when the tests do not pass on the correct application). A change of a protected file sets it to 0. A hidden-test grade with a machine problem (Maven, a port in use) has `"graded": false` and is graded again, as in tests mode. Pass or fail per task gave many ties in the harder rounds, so a round may name the score as its main measure in its rules file. `eval_results.py` summarizes it per condition and per pair.
- **Reported separately:** lint warnings, conventions, tokens, time and turns.
- **No LLM judge** in the first version. Architecture and clarity are reviewed by hand.
- **Tasks:** synthetic Mule 4.9 applications that follow the default conventions. No client code, names or values. Development tasks are used to improve the skill. Reserved tasks are written by another AI agent, not the one that writes the skills, kept outside the repository (in `~/.cache/mulesoft-skills-eval/private-tasks/`) and frozen before the comparison.
- **Runs:** Claude Code in print mode with one pinned model, from a separate configuration folder. That folder alone did not isolate the runs (see the note at the top of [RESULTS.md](RESULTS.md)), so since 0.4.4 the run settings also switch off the skills and plugins synced from the claude.ai account, the claude.ai connectors, auto-memory and every `CLAUDE.md`, and `--strict-mcp-config` drops all other MCP servers. The agent works in a fresh copy of the starter outside the repository. The file tools are allowed only by rules for the workspace path, so Claude Code denies them, and read-only commands such as `cat`, anywhere else; the agent may also run `mvn` through Bash. Everything else is denied, including web access and local documentation. Both conditions get the same prompt and environment. Since 2026-12-16 the runner adds one note after every task prompt: a refusal of a path outside the workspace applies only to that path, and the file tools inside the workspace and `mvn` keep working. Claude Code's refusal names the whole tool, and a run without the plugin once took it to mean that it had no shell; the plugin already told its agent the same.
- **Conditions:** `baseline` runs without any skill of this repository. `skill` builds the plugin with the `make build` code into the run folder and loads it with `--plugin-dir`; the agent may then also call the plugin's skills (no other skill), read the plugin folder and run each skill's scripts there: the four shared check scripts and the scripts of the skill itself, such as `dw_run.py`. `meta.json` records the plugin's SHA-256 hash and the Skill calls that ran, so a run in which the skill never triggered is visible.
- **Limits:** a run stops after `--timeout` seconds (default 600) or before the request in flight and one more turn would take it over `--max-tokens` (default 1,000,000 input, cache and output tokens, counted from the event stream). `meta.json` says which limit stopped it. The stream is read every half second, between turns, so a burst of fast turns can still pass the token limit; `over_limit` then marks the run.
- **Audit:** a run is invalid when a tool call that ran names a path outside its workspace. The plugin folder, Maven, the JDK, the run's own Java temp folder (the sandbox lets the run write there) and the folder where Claude Code keeps the output of the agent's own background commands count as inside. A path field or Glob pattern outside always counts. A word of a Bash command outside counts when it names something that exists, because it may be a search pattern such as `/api/`; `meta.json` lists the others apart. A wildcard is judged by the folder before it, so `../outside/*.txt` counts when `../outside` exists. Since 0.4.4 a run is also invalid when its start event lists an MCP server, a plugin other than the one under test and Claude Code's built-in ones, or a skill of another plugin (`foreign_context` in `meta.json`). The runner also lists the entries of `/tmp` before and after the run. A new or changed entry makes the run invalid when its full path appears in the run's events, for example the log of a local stub server that the agent started from a script (`temp_written`). `/tmp` is shared with other programs, so the other changed entries are only listed (`temp_changed_not_named`), and a path that the run builds at run time is not found. Entries that the run created are moved into its `tmp-moved` folder, so no later run can read them; Claude Code's own folders there are skipped. `meta.json` also counts the flagged paths by class (`outside_classes`). The classes, and why each is harmless, are in `tools/eval_triage.py`; they come from the triage of the 2026-12 rounds. The classes never change `valid`: the rules file of a round names, before the round starts, the classes it accepts, and the batch script decides from the counts.
- **Workspace and early stops:** before grading, the runner writes `workspace.json`: the files added, removed and changed against the starter, and every build output folder (`target`) with its size and whether it sits next to a `pom.xml`. `meta.json` holds only the counts. `stopped_early` names a run that ended before its work: `usage limit` when the last result event is an error with the text of a subscription limit, `API error` for a server error or an overload (this text is not measured yet; a 4xx error such as a prompt that is too long is not a stop cause), or `no model request`. A run that the runner stopped at its own limit has no stop cause. Such a run is run again, not counted. Any other error result, such as an error exit after real work, is for the round's rules file. `calls` counts refused calls, failed calls, check runs and failed check runs. A failed check is a non-zero exit of the check script, so lint findings and failing tests count too, while a failed Maven call is only the exit of the command, so failed calls are not comparable between conditions.

## Layout

```
evals/tasks/<id>/
  task.json        manifest: prompt, protected paths, hidden test prefix, expected test count, solutions
  prompt.md        the task as the agent sees it
  starter/         the application the agent starts from
  hidden/          hidden MUnit suites, added only at grading time
  solutions/       reference (must pass) and broken solutions (must fail), as overlays of changed files
  mutants/         tests tasks only: one folder per mutant, an overlay of the changed application files
```

## Commands

The harness finds Maven 3.9 in `EVAL_MAVEN_HOME` and JDK 17 in `JAVA_HOME`, or else `mvn` on `PATH` and the JDK that `java_home -v 17` (macOS) or `java` on `PATH` names. It stops with a message when the Maven is not 3.9 or the folder holds no JDK. The python3 that skill scripts use in a run is in `EVAL_PYTHON_TOOLS` (default: the macOS Command Line Tools folder).

Grade a candidate or prove a task (needs Maven 3.9 and the local Maven repository; runs offline):

```
PYTHONPATH=shared/scripts uv run python tools/eval_grade.py --task evals/tasks/get-order --self-test --maven <maven 3.9 bin/mvn>
PYTHONPATH=shared/scripts uv run python tools/eval_grade.py --task evals/tasks/get-order --candidate <workspace>
```

Run the agent on a task (paid: uses the subscription logged in to `~/.cache/mulesoft-skills-eval/claude-config`):

```
PYTHONPATH=shared/scripts:tools uv run python tools/eval_run.py --task evals/tasks/get-order --condition baseline
PYTHONPATH=shared/scripts:tools uv run python tools/eval_run.py --task evals/tasks/get-order --condition skill
```

With `--agent copilot`, GitHub Copilot CLI runs the agent instead (paid in AI credits of the GitHub account that `gh auth token` gives). Add `--model`, for example `claude-haiku-5.5`, `--reasoning-effort` and, if needed, `--max-ai-credits`. The token limit does not apply, because Copilot's event stream has no input token counts. A run has no AI credit cap by default: with a cap, Copilot shows the agent the share it has used after each tool call, and in one run a model stopped early to save credits, with its last edit not built. The `--timeout` still ends a run. Copilot's own command sandbox refuses every local port, which MUnit needs, so these runs are held by Copilot's path and tool rules, an offline Maven with an empty settings file and a fresh Copilot home folder; `tools/eval_copilot.py` lists the rules and their weak point (python3 is allowed as a whole; `meta.json` lists such calls in `other_python`). The runner turns Copilot's events into Claude Code's shape (`events-claude-shape.jsonl`), so the audit is the same. Copilot runs are not directly comparable with Claude Code runs.

Runs are stored in `~/.cache/mulesoft-skills-eval/runs/<run id>/`: the agent's event stream, its final workspace, `meta.json` (versions, limits, usage as the CLI reports it, timing, audit, plugin hash and Skill calls), `workspace.json` and `grade.json`. The line the runner prints holds `valid`, `stopped_early`, `cli_version`, both token meters and the grade, for a batch script to copy into its result file.

Run a batch from a plan file (paid like the runs it starts). The plan names the agent, the model, the tasks, the arms (each a condition and, if needed, another checkout whose plugin the arm runs), the runs in their frozen order, the budget and the result file; the docstring of `tools/eval_batch.py` shows the format. Before each run the batch reads the plan again, so a raised cap or `"paused": true` takes effect at the next run. It skips runs that already have a result line, so a stopped batch continues where it stopped, and it stops on its own when the budget would be passed, when a run made no model request (often the network), at a usage limit or API error, and when the CLI version changes. A run that stopped early keeps its line and runs again on the next start. To stop a run that is under way, stop the batch and its child processes (the runner, `eval_run.py` and the agent); the run writes no line and runs again on the next start. `eval_results.py` compares one baseline arm with one skill arm, so a file with two skill arms is split by arm first. The output shows no scores unless `--show-scores` is given. `--dry-run` lists the runs still to do.

```
uv run python tools/eval_batch.py <plan.json> [--dry-run] [--show-scores]
```

Summarize result files (one JSON object per run and line, as a batch writes them; each file has its own round numbers): success per condition, paired outcomes with an exact sign test, and token overhead as the ratio of means, the mean and the median of the paired ratios. Records that are excluded, invalid, not graded or incomplete are listed apart, and two counted records for the same run in one file stop the tool with exit code 2. `used_total`, the running total of a batch, is never used. Records with `stopped_early` are listed apart, and the summary warns when the counted runs of one file name more than one `cli_version`.

```
uv run python tools/eval_results.py <results.jsonl> [<results.jsonl> ...] [--json]
```

Audit where the tokens of runs go: the tool reads each run's event stream and prints, per condition, the mean requests, the first context and an estimate of the tokens that each kind of tool call adds to the context and that later requests send again (skill loads, skill file reads, workspace reads, edits, checks, Maven, other commands, refused calls). The text of a skill that Claude Code adds after a Skill call counts for that call. The estimate shares the growth of a request by the length of its results, so it is not what removing a call would save. It also counts checks run again with no edit in between. A check counts only when Python runs the script in a plain shell command; a command with a backslash or a here-document counts as an other command. It names runs by a hash, because the runner puts the task id into the folder name, and prints only categories, counts and names from fixed lists or the built plugin, never a prompt, command, path or file content. Result files are trusted: their aliases and file names are printed. With `--results`, each run gets its task and success from the one result record with the same condition, time and tokens; a run without one, or whose context shrinks, is left out of the summary.

```
PYTHONPATH=shared/scripts:tools uv run python tools/eval_audit.py <run folder> [...] [--results <results.jsonl> ...] [--runs-out <runs.jsonl>] [--json]
```

The `tokens` of a run is counted from the event stream. The stream carries almost none of the output tokens, thinking included, so it is lower than the usage the CLI reports at the end (in `meta.json`) by about the output tokens of the run: about 12k per run on average in the clean rounds of 0.4.4, 0.4.5 and 0.5.0 with Sonnet (4k to 26k in single runs), and 211k to 360k per run with Haiku on the main task of the round of 2026-12-15, more in runs without the plugin. In one run of that round the gap was larger than the output tokens. The line the runner prints therefore also holds `cli_tokens` and `output_tokens` from the CLI's usage. A run that the runner stopped has no CLI usage, so these are `null` and the limit always uses the stream.

## Rules

- CI never starts Maven or a paid run. The harness has unit tests with fakes.
- Every task proves its tests before use: the starter fails, the reference passes and every broken solution fails (`--self-test`).
- Hidden tests do not depend on names the agent chooses. Names they need, such as configuration names, are in the prompt or fixed by the starter.
- The skill author never opens the reserved tasks; the harness shows only their results.
- Sandbox: the permission rules cannot see inside `mvn` or the skill scripts, so every Bash command runs in the Claude Code sandbox (`sandbox-settings.json` in the run folder). It denies reads of the home folder, `TMPDIR` and every entry already in `/tmp`, and allows reads only of the workspace, the run's temp folders, Maven, the JDK, `~/.m2/repository` and the built plugin. Writes go only to the workspace and the run's temp folders, and there is no network. A Maven option that points outside the workspace fails, and the audit still marks the run invalid.
- Build output (`target` folders) is recorded apart and never counts as a leftover, and the prompts of new tasks say so. The permission rules give the agent no delete command, so a task must not ask it to remove files.
- One round runs on one Claude Code version.
- Each section of [RESULTS.md](RESULTS.md) names its token meter (streamed or the CLI total) and uses the same meter for every condition.
- Known limit: files created in `/tmp` after a run starts are not denied. Keep reserved tasks and their results out of `/tmp`.
