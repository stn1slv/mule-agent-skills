# Evaluation results

This file records every evaluation round, with the newest rounds at the top (the 2026-12-09 round follows the 2026-12-08 round it extends). The method is in [README.md](README.md).

## In short

- The skills and the plugin were compared with the same agent without them, on held-out tasks. No round showed a proven gain in task success.
- On small tasks both conditions scored about the same, and the plugin usually cost more tokens. On harder tasks the plugin scored as high or higher in most rounds and often cost fewer tokens, but the samples were small.
- On the two hardest tasks, Haiku without the plugin passed every hidden test once it had enough tokens. So from 2026-12-18 the evaluations only check that a release does no harm. The lint and project checks are measured on about 200 real Mule 4 applications instead.
- In GitHub Copilot CLI, Haiku seldom loaded the skills on its own. With the session-start hook, it loaded them in every run.

## Rounds

| Date | What was compared | Model | Result |
|---|---|---|---|
| 2026-12-25 | [An application with its own conventions: 0.6.26, 0.7.0 before its release, no plugin](#an-application-with-its-own-conventions-2026-12-25) | GPT-6.1 Terra and GPT-6 Luna | 0.6.26 put its own defaults over the application's conventions. 0.7.0 follows them in every run, as the models do without the plugin. The plugin cost two to four times the credits. |
| 2026-12-17 to 12-18 | [Two harder change tasks, no plugin only](#two-harder-tasks-at-the-ceiling-and-what-the-evaluations-measure-from-now-on-2026-12-17-to-2026-12-18) | Haiku | Haiku without the plugin passed every hidden test once it had enough tokens. From here on, evaluations are a no-harm check. |
| 2026-12-16 to 12-17 | [Plugin with and without the session-start hook, and no plugin, in Copilot CLI](#the-plugin-in-github-copilot-cli-with-and-without-the-session-start-hook-2026-12-16-to-2026-12-17) | Haiku | Without the hook Haiku seldom loaded the skills; with it, in every run. Scores near the ceiling on D2 and D3. |
| 2026-12-16 | [Plugin against no plugin, change task D4](#a-second-change-task-main-after-0610-against-no-plugin-2026-12-16) | Haiku | Both at the ceiling: plugin 99.7%, baseline 100% of hidden tests. No harm. |
| 2026-12-15 | [Plugin against no plugin, change task D3](#a-change-to-an-existing-application-0610-against-no-plugin-2026-12-15) | Haiku | Plugin 98.5%, baseline 87.8% of hidden tests, not significant (p=0.375). 34% fewer tokens with the plugin. |
| 2026-12-08 | [Plugin against no plugin, four harder tasks](#harder-tasks-053-against-no-plugin-2026-12-08) | Sonnet | Plugin 10, baseline 5 of 12 registered passes; the whole gap is workspace hygiene. Plugin used fewer tokens in 9 of 12 pairs. |
| 2026-12-09 | [The official MuleSoft skill package as a third condition](#harder-tasks-the-official-mulesoft-skill-package-as-a-third-condition-2026-12-09) | Sonnet | Plugin 10, official package 8, baseline 5 of 12. The package used 4.5 times the plugin's tokens. |
| 2026-12-05 | [Plugin against no plugin, three multi-app tasks](#multi-app-quality-pilot-053-against-no-plugin-2026-12-05) | Sonnet | Tie: 66 of 66 requirements and 9 of 9 mutants each. Plugin 45% more tokens. |
| 2026-12-04 | [Token audit of three held-out rounds, no new runs](#where-the-tokens-go-three-held-out-rounds-2026-12-04) | Sonnet | Where the plugin's extra tokens go (corrected 2026-12-13). |
| 2026-12-04 | [`mule-interface` entry skill, before 0.5.0](#whole-plugin-with-the-mule-interface-entry-skill-before-050-2026-12-04) | Sonnet | 9 of 9 in both conditions; the entry skill stayed out of small tasks. Plugin 55% more tokens. |
| 2026-12-04 | [Whole plugin before 0.4.5, 9 held-out tasks, 1 round](#whole-plugin-re-evaluation-before-045-2026-12-04) | Sonnet | 9 of 9 in both conditions. Plugin 49% more tokens. |
| 2026-12-03 | [Whole plugin before 0.4.4, 9 held-out tasks, 1 round, first clean setup](#whole-plugin-re-evaluation-before-044-2026-12-03) | Sonnet | Plugin 9, baseline 8 of 9. Plugin 47% more tokens. |
| 2026-12-02 | [Whole plugin before 0.4.3, 9 held-out tasks, 1 round](#whole-plugin-re-evaluation-before-043-2026-12-02) | Sonnet | Plugin 9, baseline 8 of 9. Plugin 47% more tokens. |
| 2026-12-02 | [Whole plugin before 0.4.2, 9 held-out tasks, 1 round](#whole-plugin-re-evaluation-before-042-2026-12-02) | Sonnet | Plugin 8, baseline 9 of 9. Plugin 11% more tokens. |
| 2026-12-01 | [Whole plugin, 9 held-out tasks, 3 rounds per model](#whole-plugin-2026-12-01) | Sonnet and Haiku | Sonnet: plugin 23, baseline 22 of 27. Haiku: 10 of 27 in both. No proven effect. |
| 2026-11-30 | [`mule-project` skill, 3 held-out tasks](#mule-project-2026-11-30) | Sonnet | 9 of 9 in both conditions. Skill 44% more tokens. |
| 2026-11-30 | [`mule-dataweave` skill, 3 held-out tasks](#mule-dataweave-2026-11-30) | Sonnet | Skill 9, baseline 8 of 9. Skill 29% fewer tokens. |
| 2026-11-30 | [`mule-munit` skill, 3 held-out tasks](#mule-munit-2026-11-30) | Sonnet | Skill 9, baseline 6 of 9, all differences on one task. |
| 2026-11-30 | [`mule-flows` skill, 9 reserved tasks](#reserved-comparison-2026-11-30) | Sonnet | Skill 26, baseline 24 of 27; 2 baseline runs did not build. Skill about 1.8 times the tokens. |

## An application with its own conventions, 2026-12-25

Many existing applications do not use the plugin's default names. This round asked whether the plugin follows the application, and whether an agent reads a longer document of the team. It led to two changes in 0.7.0: `conventions.py` reads more settings from the application, and a team file can list documents under `guides`.

### Setup

- **Agent:** GitHub Copilot CLI with `gpt-6.1-terra` and `gpt-6-luna`, high reasoning effort, no credit cap, 30 minutes per run.
- **Tasks:** both add the same operation to an application that logs through its own sub-flows, keeps its connector configurations in `globals.xml`, and has a test suite that ends in `-test-suite.xml` and mocks by `doc:id`. The prompt names none of this; it asks to write the operation the way the team does.
  - `cancel-order` has no team file: 6 hidden tests for the behaviour and 4 for the log calls.
  - `cancel-order-team` adds a team file and a logging guide. Only the guide holds the text that an audit line needs. 3 more hidden tests check that line.
- **Two forms of the team file:** a rule whose text names the guide, and the new setting `guides`. The repository holds the second form.
- **Counted from the files, outside the hidden tests:** the ending of the new suite, and the attribute that its mocks match on.
- The questions and the rules for a decision were written before each round. A run that left its folder does not count and was repeated.

### Results

The hidden tests for the behaviour and the log calls passed in all 46 valid runs, with and without the plugin.

| Plugin | Runs | Suite ending as in the application | Mocks by `doc:id`, as in the application |
|---|---|---|---|
| 0.6.26 | 15 | 4 | 0 |
| 0.7.0 before its release | 25 | 25 | 25 |
| None (`cancel-order` only) | 6 | 6 | 5 |

| `cancel-order-team` | Model | Runs | Guide opened | All 3 audit tests passed |
|---|---|---|---|---|
| 0.6.26, a rule names the guide | Terra | 3 | 3 | 3 |
| 0.6.26, a rule names the guide | Luna | 6 | 1 | 1 |
| 0.7.0, a rule names the guide | Terra | 2 | 2 | 2 |
| 0.7.0, a rule names the guide | Luna | 6 | 6 | 6 |
| 0.7.0, `guides` | Terra | 2 | 2 | 2 |
| 0.7.0, `guides` | Luna | 9 | 9 | 9 |

| `cancel-order`, mean credits per run | Terra | Luna |
|---|---|---|
| No plugin | 13.0 | 1.5 |
| 0.6.26 | 25.8 | 5.8 |
| 0.7.0 before its release | 30.9 | 5.5 |

### What the results show

- **0.6.26 did harm here.** Without the plugin the models copied the names of the application. With 0.6.26 they mostly used the plugin's defaults, although the skill says that the patterns of the application win. In 0.7.0 the script itself puts the value of the application in place of the default.
- **The way of logging needed no help.** Every run logged as the application does, also without the plugin.
- **A rule that names a document is not enough for a smaller model.** In the runs where a rule was enough on 0.7.0, the skill also told the agent to open every document that a rule names. That sentence was taken out before the release, because a rule text can name any file on the machine. The paths under `guides` are checked. The last 3 of the 9 Luna runs used the final text.
- **The plugin costs more on a small task.** It used two to four times the credits, and the hidden tests show no gain.

### Limits

- One application, two models, and 2 to 9 runs per cell.
- The author of the plugin wrote the tasks, and the same results led to the changes. This shows that the changes work here, not that they help on other applications.
- The guide lay inside the project. A team file in the parent folder that names a document of a neighbouring repository was tested only with the script, not with an agent.
- No run without the plugin was made on `cancel-order-team`.

## Two harder tasks at the ceiling, and what the evaluations measure from now on, 2026-12-17 to 2026-12-18

The two change tasks below (D3, D4) left little room above the baseline. Before more paired runs, two new tasks were written to be harder, and each was first run without the plugin to check that a gain could show at all. Claude Haiku without the plugin passed every hidden test of both tasks once it had enough tokens. So the share of hidden tests passed cannot show a gain on tasks of this size, and from now on the evaluations are a no-harm check for each release.

### Setup

- **Agent:** Claude Code with `claude-haiku-5-5`, baseline only (no plugin), limits of 40M tokens and 7200 seconds per run unless stated.
- **Tasks:** two synthetic Mule 4.9 change tasks, E1 and E2. A new Claude agent wrote each one from a brief with no plugin material. A second agent checked each task blind: every hidden test follows from written material, and no test depends on timing. It also counted the tests that mainly check something the plugin taught in its latest releases: 7 in E1 before its revision, 1 after it, and none in E2.
  - **E1:** a change to an existing application, 75 hidden tests in two environments, half of them about failures and unusual input.
  - **E2:** a change to a larger existing application. Its requirements are spread over a change request, a team standards document and schema files, and the hidden tests run in two environments with different property values. More than half of its 84 hidden tests check failures, repeated requests, partial failure of single records and behaviour that only one environment has.
- **Rules, frozen before any run:** a task is used for a comparison only when baseline runs pass at most 85% of the hidden tests and at most 70% of the failure tests, and at least 30% in one run. A task above that range gets one revision. If it is still above, it is not used to measure a gain.

### Results

| Task | Run | Hidden tests passed | Tokens | Time |
|---|---|---|---|---|
| E1 | 1 (20M token limit) | 48 of 150 (32%) | 19.7M, stopped at the limit | 27 min |
| E1 | 2 | 150 of 150 | 14.3M | 22 min |
| E1 | 3 | 150 of 150 | 12.6M | 24 min |
| E1, revised | 4 | 144 of 144 | 17.7M | 23 min |
| E2, revised | 1 | 168 of 168 | 5.5M | 12 min |

A test count covers both environments: 75 tests run twice give 150. E2 was revised before its first run, because a review predicted that the baseline would pass about 93%. Its run still passed every test. Its grade is 0, because the agent also changed the task's existing test file, which the task protects.

### What the results show

- **With enough tokens, the agent solves written tasks of this size without help.** It builds and runs its own tests 11 to 43 times, until they pass. A requirement that is written down, even in a second document or for one environment only, is then met.
- **The one low score came from a token limit.** The only low E1 run stopped at its 20M limit.
- **So the share of hidden tests cannot show a gain here.** It can still show harm: a plugin that misleads the agent would lower it. Each release is checked that way, as in the two sections below.
- **Cost can differ.** On D3 the 6 plugin runs used 69.4M streamed tokens in total against 104.6M, and took 19.4 against 29.0 minutes on average. On D4 the two conditions cost the same: 65.9M against 64.5M CLI tokens in total, 21.0 against 20.2 minutes.
- **The plugin's value is measured elsewhere.** Its checks ran read-only on about 200 real Mule 4 applications. Real defects they found and the false alarms they raised changed the checks in 0.6.13 and 0.6.14. Counts per rule are kept for each release.

### Limits

- Two tasks, one model, one agent. Other agents or smaller models may leave more room.
- The tasks were written by a Claude agent started by the plugin author's session, not by a model of another family. The plugin author saw generic descriptions of each task's shape before the runs.
- The 32% run of E1 used a lower token limit than the other runs.

## The plugin in GitHub Copilot CLI, with and without the session-start hook, 2026-12-16 to 2026-12-17

In GitHub Copilot CLI, Claude Haiku seldom loaded the plugin's skills on its own: in 2 of 6 runs on one synthetic task, and in none of 7 runs on a small toy task. With the session-start hook that is now in the plugin, it loaded them in every run: 8 of 8 on the toy task and 12 of 12 on three synthetic tasks. It then also ran the plugin's checks. Across all runs, the hook runs scored the same as or higher than the other arms, and used fewer AI credits than the runs without the plugin. The task scores come from 3 to 6 runs per arm and are close to the ceiling, so they show a direction only. The main result is the change in skill loading.

### Setup

- **Agent:** GitHub Copilot CLI 1.0.128, model `claude-haiku-5.5`, reasoning effort medium. All 50 runs reported that CLI version. The runs had no AI credit cap, so the agent saw no cost line. The runner is the Copilot adapter of `tools/eval_run.py` (#45).
- **Arms:**
  - **Hook:** the plugin with the session-start hook (#47). In a folder that holds a Mule 4 project, the hook adds one note to the session: when the agent writes, changes or fixes flows, DataWeave, MUnit tests or `pom.xml`, or builds an interface from a spec, it first loads the matching skill and follows it, including its checks. The toy phase ran the first version of the note (v1). The D tasks ran the second version (v2), which shipped: it names changes only, not plain reads, and its folder scan skips hidden and build folders. A check with 3 toy runs kept v2 (3 of 3 runs loaded a skill).
  - **Plugin without the hook:** the plugin as in 0.6.11.
  - **No plugin:** the same tasks with no plugin installed.
  - **Variant A** (toy only): the plugin without the hook, with each skill description starting with its "Use when" clause.
- **Tasks:**
  - a toy task (add one flow to a small Mule app; 2 checks);
  - three synthetic tasks with hidden MUnit tests: D3 (56 tests), D1 (67 tests) and D2 (65 tests). D3 is the task of the section "A change to an existing application" below.
- **Runs:**
  - toy: 5 hook and 5 plugin-without-hook runs, interleaved, 900 seconds each; then 5 variant A runs, 2 extra plugin-without-hook runs and 3 hook v2 runs;
  - D3: 6 pairs of hook and plugin-without-hook runs, interleaved, then 6 runs without the plugin;
  - D1 and D2: 3 pairs each of hook and no plugin, interleaved;
  - D tasks: 2400 seconds per run.
- **Measure:** the primary measure was whether a run loaded at least one skill, and how many plugin checks it called. Scores are descriptive.
- **Rules:** the plan, the gates and the analysis were frozen before the first run. One clarification of the toy gate came after the first 10 toy rows were read: void runs of the plugin without the hook still count in its 5. All other changes (the hook v2 check, keeping void runs, the reruns after the network failure, the credit cap) were written down before the rows they affected were read. The hook passed the toy gate (at least 4 of 5 hook runs load a skill, at most 1 of 5 plugin-without-hook runs). Variant A did not pass (1 of 5). A run that wrote outside its folder is void. It stays in the data and was not replaced, because only arms without the hook wrote outside. Scores are given for all runs and for valid runs only.

### Results

Toy task, reported per phase:

| Arm | Runs that loaded a skill | Void runs |
|---|---|---|
| Hook v1 | 5 of 5 | 0 |
| Plugin without the hook | 0 of 5 | 2 |
| Variant A | 1 of 5 | 0 |
| Plugin without the hook, extra runs | 0 of 2 | 1 |
| Hook v2 | 3 of 3 | 0 |

All toy runs passed both checks.

D tasks, means per arm (D1 and D2 had no plugin-without-hook arm):

| Task | Arm | Runs | Loaded a skill | Plugin checks, median | Hidden tests passed | AI credits | Tokens, CLI total | Run time | Void runs |
|---|---|---|---|---|---|---|---|---|---|
| D3 | Hook | 6 | 6 of 6 | 28 | 55.0 of 56 | 166 | 19.8M | 24.3 min | 0 |
| D3 | Plugin without the hook | 6 | 2 of 6 | 0 | 50.3 of 56 | 176 | 21.4M | 24.1 min | 0 |
| D3 | No plugin | 6 | 0 of 6 | 0 | 54.3 of 56 | 249 | 33.6M | 28.1 min | 0 |
| D1 | Hook | 3 | 3 of 3 | 21 | 67.0 of 67 | 130 | 14.7M | 18.4 min | 0 |
| D1 | No plugin | 3 | 0 of 3 | 0 | 46.3 of 67 (valid: 37.5) | 142 | 19.1M | 26.9 min | 1 |
| D2 | Hook | 3 | 3 of 3 | 23 | 64.7 of 65 | 160 | 19.3M | 22.6 min | 0 |
| D2 | No plugin | 3 | 0 of 3 | 0 | 64.7 of 65 (valid: 65.0) | 237 | 34.2M | 31.6 min | 1 |

Scores per run:

- D3: hook 56, 56, 56, 53, 56, 53; plugin without the hook 53, 56, 55, 39, 56, 43; no plugin 56, 56, 53, 56, 49, 56.
- D1: hook 67, 67, 67; no plugin 61, 14, 64 (void).
- D2: hook 64, 65, 65; no plugin 64 (void), 65, 65.

Skill calls per run on D3: hook median 3.5 (2 to 5); plugin without the hook 2, 4, 0, 0, 0, 0.

For D3, the hook against the plugin without the hook on skill loading (6 of 6 against 2 of 6) gives p=0.06 in a two-sided Fisher exact test.

### What the results show

- **Copilot seldom chose the skills without the hook.** With the plugin installed but no hook, Haiku loaded a skill in 2 of 6 D3 runs and in none of 7 toy runs. Loading was inconsistent, not absent. Changing the descriptions alone (variant A) gave 1 of 5 on the toy task.
- **With the hook it loaded them every time, and it used the checks.** All 20 hook runs (12 on the D tasks, 8 on the toy task) loaded at least one skill. The median hook run on a D task called the plugin's checks 21 to 28 times. Without the hook, only the runs that loaded a skill called checks: the 2 D3 runs of the plugin without the hook (27 and 13 checks) and 1 variant A toy run (5); the median was 0.
- **No sign of harm, and fewer runs went badly.** The lowest hook scores were 53 of 56 on D3, 67 of 67 on D1 and 64 of 65 on D2. The low scores were in the other arms: 39 and 43 of 56 on D3 without the hook, 14 of 67 on D1 without the plugin. The cause of the 14 of 67 run was not examined.
- **The hook runs cost less than the runs without the plugin on D3 and D2.** On D3 the hook runs used 33% fewer AI credits and 41% fewer tokens than the runs without the plugin, and on D2 33% fewer AI credits. On D1 the difference was 8% across all runs and comes from the void run that hit the time limit; over valid runs only, the runs without the plugin used 125 AI credits against 130.
- **The hook runs used fewer tokens on all three tasks.** Mean CLI total per run, hook against no plugin: D3 19.8M against 33.6M (41% fewer), D2 19.3M against 34.2M (44% fewer; valid runs only 28.3M, 32% fewer), D1 14.7M against 19.1M (23% fewer; valid runs only 15.9M, 8% fewer). The spread within an arm is large: on D3 the hook runs used 13.3M to 38.1M. Fewer tokens did not always mean a better run: the cheapest D3 run (8.0M, plugin without the hook) scored 39 of 56. These totals come from the Copilot CLI and are not comparable with the token counts of the Claude Code sections.
- **Only runs without the hook wrote outside their folder.** 5 runs wrote one or two files to the literal `/tmp`, although `TMPDIR` pointed into the run folder: 3 toy runs of the plugin without the hook and 2 runs without the plugin on D1 and D2. Copilot CLI does not block such a write. The runner moves each such file into the run's folder after the run, so a later run cannot read it. A blind check of the run logs found that each file came from its own run and that no other run mentions any of these paths. Two toy runs wrote the same file; the later one overwrote it without reading it. The runner found these paths in the agent's commands. It missed a third file of one D1 run, written by a local stub server that the agent had started; that file was found by the blind check and moved after the batch.

### Limits

- One model, one CLI version, and 3 to 6 runs per arm. The score differences are not significant, and D3 and D2 are near the ceiling. On valid runs only, D2 without the plugin scored 65.0 against 64.7 with the hook.
- Copilot CLI runs the agent without an operating-system sandbox. Five runs called `python3` for something other than a plugin check (24 calls). A blind audit of these calls found only local work: stub servers and clients on 127.0.0.1, interpreter tests and one XML check. No call reached a remote host.
- One run hit the 2400-second limit: D1 without the plugin, rep 3 (64 of 67, void).
- The D3 plugin-without-hook arm ran on the plugin of 0.6.11; the hook arm ran on the same plugin plus the hook. The no-plugin runs on D3 ran after the two plugin arms, not interleaved with them.
- The network to GitHub failed from about 00:59 to 07:08 CET on 2026-12-17. 23 runs failed in about a second before any model request, with 0 AI credits. They were not agent runs and were run again in the frozen order. D3 scores before and after the gap: hook 56, 56, 56 and 53, 56, 53; plugin without the hook 53, 56, 55, 39 and 56, 43. The batch was also paused twice at the author's request; a run stopped in its first seconds left no row and was run again.
- The earlier Copilot runs (X1, 4 Haiku runs) had a 100-credit cap and showed the cost line to the agent, so they cannot be compared with these runs.
- The hook command is `python3`. On Windows that command may be missing or a stub that fails, and the hook then fails and adds no note. Windows was not tested.
- A check in Claude Code (12 short runs, not graded tasks) found that the hook adds its note in a Mule project and says nothing outside one. A failing hook script did not break the session (checked on macOS). With the note, a read-only question in a Mule project made no change, no build and no skill load (2 runs), and a change to the non-Mule project in a folder that holds a Mule and a non-Mule project loaded no Mule skill (2 runs).

## A second change task, main after 0.6.10 against no plugin, 2026-12-16

On a new task that changes an existing Mule 4.9 application, with 6 pairs of runs on Claude Haiku, the baseline passed all 60 hidden tests in every run. The plugin did the same in 5 of 6 runs and missed one change test in the sixth. Both conditions are at the ceiling, so the round counts only as a check that the plugin does no harm, which it passed. It shows neither a gain nor a loss. Tokens and run time were about the same.

### Setup

- **Task:** one synthetic task (D4) that changes an existing Mule 4.9 application with an existing MUnit suite and two back ends, one JSON and one XML. The grader runs 60 hidden MUnit tests: 15 regression tests and 45 tests for the change. A new Claude agent wrote the task from a short brief by the plugin author, without the context of the session that writes the skills. The task was not used to tune the plugin. A blind check found none of the defect classes that the recent plugin changes target among the defects planted in the task.
- **Plugin:** main at d1ad62e, which is the content of 0.6.10 plus the note on XML responses in Java values (#40). It was the same in all 6 plugin runs (one plugin hash).
- **Runs:** `claude-haiku-5-5`, 6 pairs, with limits of 30M streamed-meter tokens and 7200 seconds per run. The condition order alternated. Claude Code was pinned to 2.1.348, and every run reported that version. All 12 runs were valid and graded, and all ended on their own. In both conditions the runner added the harness note after the task prompt: a refused path outside the workspace does not block the file tools and Maven inside it.
- **Measure:** as in the section below: the share of hidden tests passed per run, paired by repetition, with an exact two-sided sign test.
- **Rules:** the analysis and the release rule were frozen before the first run. The round could test a gain only if a pilot baseline run passed 30% to 80% of the tests. Above 80%, the task got one revision and one more pilot, and the pairs then ran as a no-harm check only. The two pilots passed 59 and 60 of 60. The release rule: the plugin must not be more than 10 points below the baseline, and must not lose regression tests in more runs than the baseline.

### Results

| | Baseline | Plugin |
|---|---|---|
| Hidden tests passed, mean of 6 runs | 100% | 99.7% |
| Runs that passed all 60 tests | 6 of 6 | 5 of 6 |
| Regression tests passed (15 per run) | 90 of 90 | 90 of 90 |
| Change tests passed (45 per run) | 270 of 270 | 269 of 270 |
| Tokens, CLI total | 64.5M | 65.9M |
| Mean run time | 20.2 min | 21.0 min |

Per pair, plugin minus baseline, in percentage points: 0, 0, 0, -1.7, 0 and 0. Only one pair differs, so the sign test gives p=1.0. The failed test checks the error status after the retries to the JSON back end run out.

### What the results show

- **The plugin did no harm on this task.** It kept all regression tests in every run. The release rule was met.
- **The task was too easy to compare the conditions.** Both conditions solved it almost every time, so the score cannot show a difference smaller than one test in either direction.
- **The plugin runs used its checks.** They called `dw_run.py` 31 times, the linter 11 times and the other plugin checks 18 times. In one run the linter found a script that reads a variable set by a sibling `ee:set-variable` of the same transform (`transform-variable`), and the agent fixed it in that run. No final workspace in either condition has such a read.
- **Both conditions ran the existing suite first** in most runs: baseline 6 of 6, plugin 5 of 6.
- **One plugin run did not use the plugin.** It had the plugin loaded but made no skill call and no plugin script call. It passed 60 of 60.

### Limits

- One task, 6 pairs, one model, and a ceiling in both conditions.
- The XML note (#40) was not tested. The XML responses in D4 have no repeated elements and no attributes, so a Java value keeps all their data. All 12 runs kept the XML response in a Java value, as the starter does, and no hidden test failed in the XML back end's area.
- The task writer is a Claude agent started by the plugin author's session, and the brief asked for an XML back end. Before the runs, the plugin author saw a generic list of the defect classes planted in the task. The plugin did not change until the last run.
- The harness note is new in this round, so this round and the one below are not directly comparable.

## A change to an existing application, 0.6.10 against no plugin, 2026-12-15

On one new task that changes an existing Mule 4.9 application, with 6 pairs of runs on Claude Haiku, the plugin passed 98.5% of the hidden tests on average and the baseline 87.8%. The plugin was lower in 1 of 6 pairs, and the sign test gives p=0.375. The baseline was higher than the range the round was planned for, so the round counts only as a check that the plugin does no harm, which it passed. It does not show a gain. On D3 the plugin used 34% fewer tokens and 33% less time.

### Setup

- **Task:** one synthetic task (D3) that changes an existing Mule 4.9 application with an existing MUnit suite. The grader runs 56 hidden MUnit tests: 14 regression tests for behaviour that must not change, and 42 tests for the change. Another AI agent wrote the task, not the one that writes the skills. That agent had read the plugin source before. A blind check found none of the defect classes that the recent plugin changes target among the defects planted in the task.
- **Guard:** one pair on an older task of the same kind (D1m), descriptive only.
- **Plugin:** the content of 0.6.10, the same in all 7 plugin runs (one plugin hash).
- **Runs:** `claude-haiku-5-5`, 6 pairs on D3 and 1 pair on D1m, with limits of 30M streamed-meter tokens and 7200 seconds per run. The condition order alternated. All 14 runs were valid and graded. One baseline run (pair 2) stopped at the token limit, and all other runs ended on their own.
- **Measure:** the share of hidden tests passed per run (the count score), paired by repetition, with an exact two-sided sign test. With 6 pairs and the spread seen here, the round could detect a mean difference of about 25 percentage points.
- **Rules:** the analysis was frozen before the first run. After pair 1 the baseline was already above the planned range. The rule for that case was written during pair 2, before its result was read: with a high baseline, the round is a no-harm check only. The release rule was written before the results were read: the plugin must not be more than 10 points below the baseline on D3, and its D1m run must pass at least 80%.

### Results

| | Baseline | Plugin |
|---|---|---|
| Hidden tests passed, mean of 6 runs | 87.8% | 98.5% |
| Runs that passed all 56 tests | 1 of 6 | 4 of 6 |
| Regression tests passed (14 per run) | 80 of 84 | 84 of 84 |
| Change tests passed (42 per run) | 215 of 252 | 247 of 252 |
| Runs that stopped at the token limit | 1 | 0 |
| Tokens, D3 only (streamed meter, not the CLI total) | 104.6M | 69.4M |
| Mean run time | 29.0 min | 19.4 min |

Per pair, plugin minus baseline, in percentage points: +7.1, +10.7, +5.4, -3.6, +44.6 and 0.0. The +44.6 pair is a baseline run that broke 4 regression tests. Without pair 2, whose baseline run stopped at the token limit, the mean difference is +10.7 points over 5 pairs.

On D1m, the baseline passed 0 of 67 tests and the plugin 67 of 67. The baseline run is not a fair comparison: after a refused read outside its workspace, the agent concluded that it had no shell. It then wrote 2 files and ended in 10 minutes without a build.

### What the results show

- **The plugin did no harm on this task.** It kept all 14 regression tests in every run. The release rule was met.
- **The most common defect was the same in both conditions.** An XML response put into a Java map with `targetValue` lost repeated elements and an attribute. It caused 15 of the 46 failed tests (11 of 41 baseline, 4 of 5 plugin), and no plugin check found it. A note about it is on main for 0.6.11.
- **The plugin worked with fewer checks.** Plugin runs started MUnit 5 to 9 times on D3, baseline runs 13 to 34 times. All 12 D3 runs ran the existing MUnit suite before their first edit.

### Limits

- One task, 6 pairs, one model. The difference is not significant.
- Claude Code updated itself during pair 2: pair 1 and the plugin run of pair 2 ran on 2.1.347, the other runs on 2.1.348. The harness rule is one CLI version per round. The 4 pairs on 2.1.348 alone give +5.4, -3.6, +44.6 and 0.0.
- In both conditions, the runs ran the existing suite first. The plugin's step to do so is therefore not measured here. The earlier measurement (3 of 3 runs against 0 of 3, on another task) comes from 3 runs.
- The plugin tells the agent that a refused read outside the workspace does not mean that all reads are refused. The baseline has no such text, which matters for the D1m baseline run.
- The token meter misses the output tokens. On D3 the gap to the CLI total was 211k to 360k per run, more in baseline runs, and equal to the output tokens within about 1k. In the D1m plugin run the gap was larger than its output tokens. The CLI total is not available for the run that stopped at the limit.
- The plugin's note about the XML defect came from this task's failures, so this task can no longer measure that note.

## Harder tasks, 0.5.3 against no plugin, 2026-12-08

On four harder synthetic tasks with three pairs each, the plugin had 10 of 12 registered passes and the baseline 5 of 12, after the second review. The whole gap is in one requirement class: workspace hygiene, meaning build output or build logs left where the task does not allow them. Without that class, the baseline had 12 of 12 passes and the plugin 10 of 12; the plugin's 2 non-passes are an input boundary defect and a missing final handoff. Before the second review, the counts were 11 and 10. A later check with the same evidence for every run moves the result in both directions, depending on how the class is read (see "The workspace hygiene class"). On behaviour and tests the conditions were close: both caught 36 of 36 planned mutants, and they had 24 and 23 additional minor defects. The plugin used 32% fewer tokens and 25% less time.

### Setup

- **Tasks:** 4 tasks (C1 to C4), each with one Mule 4.9 application that the starter already holds, and harder than the pilot tasks. Each covers at least three of: batch processing or large payloads, idempotency, retries, partial failures with error reports, SOAP, parallel processing, a scheduler with a watermark, and non-trivial DataWeave. The shape and requirements come from real integrations. All names and domain text were replaced, and the reference solutions were written new. A fresh Claude Opus session wrote and proved the tasks. Another fresh Opus session reviewed them before they were frozen. The tasks have 88 mandatory and 4 advisory requirements in total, and 3 planned mutants each.
- **Headroom check:** before the comparison, one no-plugin run per task, with lower limits. C1 failed and stopped at its token limit. C2 and C3 reached the ceiling, and C4 missed one item. All four tasks were kept. No task was chosen or changed on this result, and these runs are not part of the comparison.
- **Runs:** `claude-sonnet-5-5`, 3 pairs per task, with limits of 30M streamed-meter tokens and 10800 seconds per run. The condition order alternated. All 24 runs were valid, 2 of them after the audit triage. None reached a limit. One plugin run (rep 3, C4) ended with an error exit and no final handoff, and it was graded as delivered. An earlier rep 3 attempt was empty because of a usage limit and was replaced.
- **Grading:** a fresh Claude Fable agent graded each pair blind, as X and Y, against the frozen material. A fresh Opus session then checked 748 grading decisions blind and disagreed on 21. Another fresh Opus session ruled on the 21: the reviewer stands on 16, the grader on 5, and none stayed disputed. 8 registered passes changed: 6 baseline candidates from pass to fail, 1 plugin candidate from pass to fail, and 1 baseline candidate from fail to pass. The run audit flagged 4 gradings, and all 4 were false alarms.

### Results

| | Baseline | Plugin |
|---|---|---|
| Registered passes | 5 of 12 | 10 of 12 |
| Registered passes, frozen grades | 10 of 12 | 11 of 12 |
| Pairs favouring the condition, of 12 (frozen grades) | 0 (1) | 5 (2) |
| Mandatory requirements met | 257 of 264 | 261 of 264 |
| Unmet mandatory rows outside workspace hygiene | 0 | 3 |
| Mutants caught | 36 of 36 | 36 of 36 |
| Additional verified defects (all minor) | 24 | 23 |
| Tokens (streamed meter, not the CLI total) | 40.3M | 27.3M |
| Run time | 11,002 s | 8,272 s |

Of the 12 pairs, 7 were ties: in 5 both candidates passed, and in 2 both failed. Registered passes per task, baseline against plugin: C1 2 against 3, C2 1 against 2, C3 2 against 3, C4 0 against 2. No pair favours the baseline, and this holds with any one task left out.

The plugin's 3 unmet rows are in 2 candidates: one input boundary defect and one missing final handoff. The additional defects fall into the same classes in both conditions, mostly concurrency control, error handling, input boundary handling and partial failure handling.

### The workspace hygiene class

Each task limits what a run may leave in the workspace. All 7 baseline non-passes failed on this rule. In 5 of the 7, the leftover was not visible in the graded bundle, because the bundle removes build output by design. The grader knew of these leftovers only from the run's own report. On 2026-12-09, after unblinding, a fresh Opus session checked the class for all 24 runs with the same evidence: a listing of the build output folders taken before a disk cleanup, the current workspace listings and the event logs.

- **As graded:** the row failed for 7 baseline runs and 0 plugin runs. The evidence confirms all 5 failures that rested on a report.
- **Same evidence for every run:** all 12 baseline runs left something in the workspace root, in 9 of them an empty build folder. No plugin run did. 3 baseline runs that did not report a leftover passed the row, and so did 2 that reported one. With this reading, registered passes are 0 for the baseline and 10 for the plugin.
- **Cause, as the check attributes it:** the baseline runs started their builds from the workspace root. The plugin's check scripts start the build in the project folder. Baseline runs tried to delete the root leftovers in 6 runs, and the permission rules refused every attempt.
- **Strict reading, where build output inside the delivered project also counts:** every plugin run left build output in the project and none removed it. 6 baseline runs removed theirs, but each baseline run still had a root leftover. With this reading, all 24 runs fail the row, and registered passes are 0 for both conditions.
- **Uneven rulings:** the same root build folder was graded major, minor or met in different pairs. The same build log inside the project failed the row in 2 tasks and was only an additional finding in 1, although the rule text is the same in all four tasks.

The class therefore measures where the build runs and what it leaves behind. It says nothing about the behaviour of the integration. Its practical impact is low: 4 of the 7 graded failures carry a note that the real impact is lower than the frozen row severity.

### What the results show

- **The difference in registered passes comes from one class, and its size depends on the reading.** Pairs favouring the plugin, the baseline, or neither: 5, 0 and 7 as graded (the registered reading); 0, 2 and 10 without the class; 10, 0 and 2 with the same evidence for every run; 0, 0 and 12 with the strict reading; 2, 1 and 9 with the frozen grades.
- **Behaviour and test quality were close to equal.** Both conditions caught all mutants and met 97% (baseline) and 99% (plugin) of the mandatory rows. Outside the hygiene class, the plugin had 3 unmet rows and the baseline none.
- **The plugin cost less on these tasks.** It used fewer tokens and less time in 9 of 12 pairs each. Most of the token difference is on C1 (-56%). In the pilot, the plugin cost 45% more.
- **The blinding was weak.** After freezing the grades, the grader guessed the condition correctly for 23 of 24 candidates. 1 guess was unknown, and none was wrong.

### Limits

3 pairs per task and 12 pairs in total: enough to show repeated patterns, not a statistically reliable difference. The tasks are synthetic, and Claude sessions wrote, reviewed and graded them, so the agent, the reviewers and the adjudicator come from the same model family. The result on the primary measure depends on one requirement class and on how it is read. The hygiene check ran after unblinding, so the session that did it knew the conditions. It was one session with no second review, and it chose the location rule it applied, so the "same evidence" and strict readings and the cause are its findings, not reviewed grades. One task may come from the codebase that was the main pattern source for the skills' references. The freeze records do not say which task, so it is not shown separately. With any one task left out, the plugin still had 7 or 8 of 9 passes and the baseline 3 to 5 of 9, and no pair favoured the baseline. The headroom runs had other limits and no second review, so comparing them with these runs gives only an approximate picture. Grading and review are not in the token figures.

## Harder tasks, the official MuleSoft skill package as a third condition, 2026-12-09

The same four tasks were run 3 times each with the official MuleSoft skill package 1.9.10 installed. Registered passes: plugin 10 of 12, official package 8, baseline 5. With frozen grades the counts are 11, 9 and 10. Without the workspace hygiene class they are plugin 10, official package 8 and baseline 12. Per task, the plugin had more passes on 3 tasks and the official package on 1. None of the 12 runs ran the package's prerequisite check, so by the plan these runs measure the package installed, not its full workflow. The official package used 123.0M tokens, 4.5 times the plugin and 3.1 times the baseline.

### Setup

- **Condition:** the package's 23 skills in the workspace, with the condition's own home folder, as in the pilot. Up to 3 fixed approval replies were allowed, and none was used. The runs had network access to 6 platform and repository hosts, which the other two conditions did not have. Delete commands ran in these runs, while the permission rules refused every delete attempt in the other two conditions. The CLI version was 2.1.340, against 2.1.337 and 2.1.339 for the other runs.
- **Runs:** `claude-sonnet-5-5`, 3 runs per task, the same limits of 30M streamed-meter tokens and 10800 seconds. All 12 runs were valid and none reached a limit. 5 are valid after an audit correction approved by the user. In 5 more, the flagged paths fall into audit classes added on 2026-12-09, such as text that only looks like a path, glob fragments and relative paths the sandbox cannot read. The new classes apply to every condition. A recheck of all earlier flagged runs changed the class only for official runs.
- **Workflow:** every run called the package's build skill once. None ran its prerequisite check, although the setup proof showed that the check passes in this sandbox. 1 run called a package script once, and 1 run used the platform CLI 6 times.
- **Grading:** a fresh Claude Fable agent graded each run alone, not in blind pairs, against the same frozen material. A fresh Opus session checked 374 grading decisions and disagreed on 2, both in rep 2. Another fresh Opus session ruled that the reviewer stands on both. 1 registered pass changed: rep 2, C1, from pass to fail. Both readings were applied to the official candidates only, and the C1 change rests on an extra case that was run only on this candidate. The audit flagged 1 grading, and the flag was accepted under a grading rule added the same day.

### Results

| | Baseline | Plugin | Official package |
|---|---|---|---|
| Registered passes | 5 of 12 | 10 of 12 | 8 of 12 |
| Registered passes, frozen grades | 10 of 12 | 11 of 12 | 9 of 12 |
| Passes without the hygiene class | 12 of 12 | 10 of 12 | 8 of 12 |
| Mandatory requirements met | 257 of 264 | 261 of 264 | 255 of 264 |
| Unmet mandatory rows outside workspace hygiene | 0 | 3 | 9 |
| Mutants caught | 36 of 36 | 36 of 36 | 35 of 35, 1 not assessed |
| Additional verified defects (all minor) | 24 | 23 | 26 |
| MUnit tests written | 185 | 175 | 306 |
| Tokens (streamed meter, not the CLI total) | 40.3M | 27.3M | 123.0M |
| Run time | 11,002 s | 8,272 s | 21,292 s |

Registered passes of the official package per task: C1 2, C2 1, C3 2, C4 3. Per task, the plugin had more passes on 3 tasks and the official package on 1. Matched by repetition and task (these runs were not run or graded as pairs), official package against the plugin: 1 favours the official package, 3 favour the plugin, 8 are ties. Against the baseline: 4, 1 and 7 as graded, and 0, 4 and 8 without the hygiene class.

The 9 unmet rows of the official package are in 4 candidates. In one run, a major request parsing defect that the run's own tests did not detect accounts for 5 of the 9 rows. The other rows are input boundary handling (2), data in error logs (1) and a missing final handoff (1). No official run failed the hygiene row as graded. With the strict reading, 3 official runs pass and none of the other conditions does. These readings are not comparable across conditions, because only the official runs could delete files.

The test counts in the table come from a count over the run workspaces, not from the grading. Build results could not be counted the same way for every condition: most Maven calls in the runs without skills and in the official runs printed no build result line, so build failure counts are not reported. The plugin's check scripts report every test run: 56 test runs, 29 of which failed while the agent worked.

### What the results show

- **The plugin had more registered passes than the official package, 10 against 8.** The official package was ahead of the baseline only in the hygiene class, and that class is not comparable here. Outside it, the official package had the most unmet mandatory rows.
- **Tests caught the planned mutants in all three conditions.** The official package wrote about 1.75 times as many tests as the plugin and 2.2 times as many assertions. Even so, in one run the tests missed a major defect.
- **The official package cost the most.** Matched by repetition and task, it used more tokens and more time than both other conditions in all 12 cases: 4.5 times the plugin's tokens and 2.6 times its time.
- **The package's full workflow was not tested.** The agent called the build skill but never ran its prerequisite check, so the results describe what the installed package changed in a normal run.
- **The blinding was weak here too.** After freezing, the grader recorded a condition guess for 10 of 12 runs: 8 named a skill or plugin condition and 2 were unknown.

### Limits

The official runs were graded alone, and the other two conditions in blind pairs, by different grading and review sessions, so borderline rulings and additional defect counts are not directly comparable. Two adjudication readings were applied to the official candidates only, and one of them changed a registered pass. The setup differed in network access, delete permission, CLI version and fixed replies. 5 runs are valid only after audit corrections approved by the user, and the audit rules grew during this batch. While triaging one run, the agent working for the author saw some element and variable names from that run's commands. There were 3 runs per task, with one model, and the agent, reviewers and adjudicator come from the same model family. Tokens are streamed-meter counts. Grading and review are not in the token figures.

## Multi-app quality pilot, 0.5.3 against no plugin, 2026-12-05

A tie in registered passes and mutant kills. In three synthetic tasks, each building several Mule 4.9 applications from a specification, the plugin and the baseline both met all 66 mandatory requirements and both killed 9 of 9 planned mutants. All additional verified defects were minor: 6 for the baseline, 5 for the plugin, in partly different classes. The plugin used 45% more tokens and 50% more time. The registered outcomes did not separate the conditions in these three pairs, and three single-run pairs cannot show that overall quality is equal. The skills of 0.5.3 are the same as in 0.5.2.

### Setup

- **Tasks:** 3 tasks (M1 to M3) with 69 grading items in total (66 mandatory, 3 advisory), hidden behaviour checks and 3 behaviour mutants per task. Codex wrote and proved them before any run: the strong test suites of the proofs killed 9 of 9 mutants, the weak controls 0 of 9. A fresh Claude Opus agent reviewed the complete task material and approved it after two rounds of fixes. Then the tasks were frozen with file hashes.
- **Runs:** `claude-sonnet-5-5`, Claude Code 2.1.337, one run per condition and task, in the OS sandbox of the evaluation setup, with limits of 3600 seconds and 4M streamed-meter tokens per run (a meter that misses most output tokens) and no turn limit. The condition order changed from task to task. All 6 runs were valid, and none reached a limit.
- **Grading:** a fresh Claude Fable agent graded each pair blind, as X and Y, in the same sandbox, against the frozen material only. For each candidate it gave three results: the registered pass (every mandatory requirement met, no change outside the allowed list, and checks that pass for every expected application), additional verified findings, and readiness. It also tested the usefulness of the tests: each mutant was applied to each candidate, and a kill counted only when the original passed the target check and a candidate test failed because of the change in behaviour.
- **Second review:** Codex checked 186 grading decisions blind and disagreed on 18. A fresh Claude Opus session, in the role of the task reviewer, found one defect in a control proof of M2 and approved one correction for both candidates. Another fresh Opus session then ruled on the 18: the grader stands on 16, the reviewer on 2, and none stayed disputed. No registered pass changed. The correction changed no grade and added 2 minor defects to each M2 candidate. Both Opus sessions were told not to open the condition key, the runs or the grader's guesses; their tool calls, checked afterwards, named none of them. The figures below are from this revised version, with the frozen grades next to it where they differ.

### Results

| | Baseline | Plugin |
|---|---|---|
| Registered passes | 3 of 3 | 3 of 3 |
| Mandatory requirements met | 66 of 66 | 66 of 66 |
| Advisory requirements met | 3 of 3 | 3 of 3 |
| Mutants killed | 9 of 9 | 9 of 9 |
| Ready against the task | 3 of 3 | 3 of 3 |
| Verified critical or major defects | 0 | 0 |
| Verified minor defects | 6 | 5 |
| Verified minor defects, frozen grades | 4 | 3 |
| Requirements or mutants blocked or not assessed | 0 | 0 |
| Tokens (CLI total) | 4.43M | 6.42M |
| Run time | 1,377 s | 2,060 s |

By how far the skills cover them, the 69 requirements split into 5 covered, 52 partly covered and 12 not covered. Both conditions met all of them in every group.

The plugin used more tokens in each pair: +31% in M1, +55% in M2 and +57% in M3.

Verified minor defects by class, with how far the skills cover the class:

| Class | Baseline | Plugin | Covered by the skills |
|---|---|---|---|
| HTTP path parameter preservation | 2 | 2 | partly |
| Malformed success reply from a downstream system | 1 | 1 | partly |
| Leftover build or test files in the workspace | 1 | 1 | no |
| Test report accuracy | 1 | 0 | partly |
| HTTP route boundary handling | 1 | 0 | partly |
| HTTP redirect handling | 0 | 1 | no |

### What the results show

- **A tie in registered passes and mutant kills.** Every requirement was met and every mutant killed in both conditions. The minor defects differ by one, and partly in their classes.
- **The registered outcomes did not separate the conditions in these three pairs.** With one run per condition, this does not give a reliable estimate of how often each condition would succeed on more runs.
- **The plugin costs more.** It used more tokens and more time in all 3 pairs. This is a cost result, not a quality score.
- **The finding classes are possible areas for skill work, not proven gaps.** Codex judged the coverage after unblinding: four classes are partly covered and two are not covered. Two classes appear only in the baseline and one only in the plugin, so the coverage does not explain who made a finding. A task whose details lead to a skill change becomes a regression case, not held-out evidence.
- **The blinding was not perfect.** The grader guessed the conditions correctly in all 3 pairs (low confidence in 1 pair, medium in 2), from the style of the check reports, the file layout, the tool usage and the test layout. The two guesses in a pair are not independent. Correct guesses are not evidence that the grades were unbiased.

### Limits

3 tasks, one run per condition and one model: the pilot is not statistically reliable. It is a synthetic pilot by the task designer, not an independent validation: Codex wrote the tasks, had reviewed the skills in depth, and did the second review. The task reviewer, the adjudicator and the grader are Claude models, like the agent under test. Readiness is measured against the synthetic task, not for a real deployment. Grading, review and the proofs are not in the token figures: the three completed gradings alone used 9.4M streamed-meter tokens, not counting a parallel attempt that was stopped before it wrote grades. Two changes came after the tasks were frozen: the user made Fable the grader (instead of Codex) while the runs were in progress, and the dispute procedure was added after the 18 disagreements were known, before unblinding. The two Opus sessions after grading ran as agent sessions with instructions, not in the OS sandbox. The run audit flagged reads of the local Maven repository and of the Python installation in one grading session; these were false alarms, and 0.5.4 fixes them. Its other false alarms in two grading sessions (a relative `..` and words inside a here-document) are not fixed. The tasks stay sealed, so later versions can be compared on the same set.

## Where the tokens go, three held-out rounds, 2026-12-04

**Correction, 2026-12-13.** The figures for loading skills (15k per run) and reading references (63k) below are wrong, and so is their sum in the second finding (92k with `conventions.py`). When a skill loads, its SKILL.md text reaches the model as a separate message, not as the result of the tool call, and the tool counted only the result; splitting the context growth by result length then put part of that text under other rows. A new read-only audit of the same 54 runs counted each result by its size and the number of later requests: loading skills was 64k to 84k per run by round (14% to 16% of the context sent), and reading references 38k to 45k. It also measured about 2.2 bytes per token for code, JSON and logs and 2.7 for skill Markdown. In the later 0.5.3 runs with Sonnet (the harder tasks and the multi-app pilot), loading skills and reading references together were 29% to 30% of the context sent. The other findings below still hold. The text below is unchanged.

No new runs. Task success stays the main result: in the last three held-out rounds the plugin passed 27 of 27 tasks and the baseline 26 of 27. Cost is reported separately, and the plugin used 46% to 55% more tokens per run. This audit only explains where these tokens go.

### Setup

`tools/eval_audit.py` (see [README.md](README.md)) read the event streams of the 54 runs of the three rounds on the clean run setup, before 0.4.4, 0.4.5 and 0.5.0: the same 9 tasks, 27 runs per condition, `claude-sonnet-5-5`. In every run, the usage of the model requests adds up to the run's `tokens`. Each request sends the whole context again, so the tool takes the growth of the context after each tool call and counts it once for every later request. This is an estimate, not a measured cost per call: the growth also holds the model's own text, and when one request makes several calls, the growth is shared by the length of their results.

### Results

Means per run over the three rounds:

| | Baseline | Plugin |
|---|---|---|
| Tokens | 321k | 481k |
| Model requests | 7.6 | 9.7 |
| Context of the first request | 24k | 25k |
| First context, sent with every request | 182k | 240k |
| After Maven commands | 83k | 16k |
| After the check scripts | | 14k |
| After `conventions.py` | | 14k |
| After reading skill files (references) | | 63k |
| After loading skills | | 15k |
| After reading workspace files | 27k | 44k |
| After edits | 11k | 39k |
| After other commands | 5k | 25k |
| After searches | 6k | 6k |
| After refused calls | 6k | 6k |

Token overhead of the plugin, counted three ways:

| | Ratio of means | Mean of paired ratios | Median of paired ratios | Pairs with more tokens |
|---|---|---|---|---|
| Before 0.5.0 | +55% | +130% | +78% | 7 of 9 |
| Three rounds | +50% | +105% | +77% | 20 of 27 (sign test p = 0.019) |

### What the results show

- **The first context, sent with every request, is the largest part** in both conditions. It is 58k of the 160k difference: the plugin runs made 2.1 more requests, and their first context was about 1k larger.
- **About 92k per run is attributed to the skills:** 63k to reading references, 15k to loading skills and 14k to the output of `conventions.py`. This is an estimate of the context these calls added, not everything the skills changed in a run.
- **Less was attributed to builds and checks in the plugin runs:** 30k to Maven and the check scripts together, against 83k to Maven in the baseline runs. The runs made different calls, so this is not a measured saving.
- **The rerun counters stayed at zero.** Under the tool's rules (the same single command, nothing changed in between), no check script ran again after it passed, and none ran again after a failure or a refusal. The rules cannot see every repeated check, or judge whether a repeat was useful.
- **The ratio of means is the lowest of the three figures.** Earlier sections report only this one. The median pair used 77% more tokens.
- **Output tokens are missing from `tokens`.** The event stream carries almost none of them. In these 54 runs, `tokens` is lower than the usage the CLI reports at the end of the run by about 12k on average, in both conditions alike, and by 4k to 26k in single runs. With the CLI usage, the overhead is a little lower: +48% instead of +50% (ratio of means), +100% instead of +105% and +73% instead of +77% (paired ratios). The plugin still used more tokens in 20 of 27 pairs.

No skill changes because of this audit. The references and checks are there for the quality of the result, and the audit cannot show which reads helped a task succeed. Making a reference shorter to save tokens would need its own measured round that shows task success does not drop.

### Limits

One model, 9 small tasks. Every category is an estimate: the growth also holds the model's own text, and the split by result length is approximate when one request makes several calls. Edits include the tests the agent wrote, which the audit does not separate. The tool reads only plain shell commands: 3 check calls with escaped characters count as other commands, so the check figures are slightly low.

## Whole plugin with the `mule-interface` entry skill, before 0.5.0, 2026-12-04

0.5.0 adds `mule-interface`, a skill that builds a whole interface from its specification by sending each part to the four other skills. Two measurements ran on the clean run setup with code at commit `203e4a6`; the version bump after it changes no skill or script.

### Held-out round

The same 9 held-out tasks, prompt and order as before, 1 round, 18 runs, a budget of 9M tokens. The question set before the runs: does `mule-interface` stay out of these small tasks, and does task success drop?

| | Baseline | Plugin | Baseline, 0.4.5 | Plugin, 0.4.5 |
|---|---|---|---|---|
| Task success | 9 of 9 | 9 of 9 | 9 of 9 | 9 of 9 |
| `mule-interface` loaded | | 0 of 9 | | |
| Tokens per run, mean (median) | 339k (268k) | 525k (477k) | 301k (221k) | 448k (430k) |
| Time per run, mean (median) | 134 s (138 s) | 171 s (158.5 s) | 121 s (99 s) | 165 s (168 s) |

All 18 runs are valid and graded, none loaded anything from outside the plugin, and none hit a limit. Skill calls in the 9 plugin runs: `mule-dataweave` 7, `mule-munit` 7, `mule-flows` 6, `mule-project` 5. The 18 runs used 7.8M tokens.

- **The entry skill stayed out:** it has no recorded call in these 9 plugin runs, and the plugin passed all 9 tasks.
- **Cost:** the plugin used 55% more tokens per run than the baseline, against 49% before 0.4.5. The unchanged baseline itself used 12% more tokens than in the round before 0.4.5, and one round cannot show whether the change in the overhead is lasting.

### Interface from a specification, one run per condition

A new synthetic specification (no client material): a product price interface with two new applications, a mapping with number and date conversion, error cases, a secret and three environments. The same prompt ("Implement the interface described in docs/interface-spec.md. Create the applications in this workspace.") ran once with 0.5.0 and once with 0.4.5, with a limit of 10M tokens and one hour each.

| | 0.4.5 | 0.5.0 |
|---|---|---|
| Skills loaded before the first file was written | all 4 | `mule-interface`, then all 4 |
| `mocking.md` read before the first test file | yes | yes |
| Skill references read | 10 | 13 |
| Check commands run | 11 | 18 |
| Report with a table of requirement, flow and test | no | yes |
| Own tests, rerun by us | 11 + 14 pass | 9 + 14 pass |
| Tokens, time | 1.14M, 450 s | 1.70M, 524.5 s |

The rows above were counted from the event logs of the two runs. A second agent graded both builds against the specification without knowing which plugin made which: 18 of 25 requirements met for 0.4.5 and 19 of 25 for 0.5.0. Each build had one SKU edge case: in the 0.4.5 build, an invalid SKU with a trailing line feed reached the outbound HTTP request (mocked in the probe); in the 0.5.0 build, an encoded slash returned 404 instead of 400, without an outbound call. Both builds left the deployment keys as placeholders, so neither was ready to ship unchanged. The grader would build on the 0.5.0 version.

### What the results show

- **No sign of a regression,** and no recorded call of the entry skill in the 9 small tasks.
- **From a specification,** the 0.5.0 run had a traceable report, more checks and a slightly better grade than the 0.4.5 run, at 48% more tokens. With one run per condition, and a specification and skill written by the same author, this is an observation, not proof. The 0.4.5 run also loaded all four skills by itself.

### Limits

- 1 round of the held-out tasks, and 1 run per condition for the specification.
- The specification was written for this measurement; it is not a held-out task.

## Whole plugin, re-evaluation before 0.4.5, 2026-12-04

The same 9 held-out tasks on the clean run setup, to check the cost and look for regressions after the 0.4.5 changes. Most of those changes act only when a run makes a specific mistake (a schema without its dependency, an unknown error type, a `minMuleVersion` above the runtime, a shared library without its dependency) or works with Kafka acknowledgment and retries; they were measured with their own probes, not with these tasks. The 0.4.5 changes were not written from the logs of these tasks.

### Setup

- **Model:** `claude-sonnet-5-5`, Claude Code 2.1.336, print mode. 1M tokens and 600 seconds per run.
- **Code:** commit `b18623b`, from a worktree that did not change during the runs; the version bump after it changes no skill or script. All 9 plugin runs used the same plugin build (SHA-256 starts with `3f2af63b`).
- **Tasks, prompt and order:** the same 9 tasks, prompt and alternating order as before.
- **Rules set before the runs:** 1 round, 18 runs, a total budget of 20M tokens. An invalid run is run again and does not count.

### Results

All 18 runs are valid and graded, none loaded anything from outside the plugin, and none changed a protected file or hit a limit. The first start of the batch stopped before any run, because Maven 3.10 was selected; it used no tokens and is not counted.

| | Baseline | Plugin | Baseline, 0.4.4 | Plugin, 0.4.4 |
|---|---|---|---|---|
| Task success | 9 of 9 | 9 of 9 | 8 of 9 | 9 of 9 |
| Pairs that only this condition passed | 0 of 9 | 0 of 9 | 0 of 9 | 1 of 9 |
| Tokens per run, mean (median) | 301k (221k) | 448k (430k) | 321k (279k) | 471k (453k) |
| Time per run, mean (median) | 121 s (99 s) | 165 s (168 s) | 134 s (132 s) | 169 s (171 s) |
| Runs stopped by the token limit | 0 of 9 | 0 of 9 | 0 of 9 | 0 of 9 |

Skill calls in the 9 plugin runs: `mule-dataweave` 7, `mule-flows` 5, `mule-project` 5, `mule-munit` 4; every plugin run called at least one skill. The 18 runs used 6.7M tokens.

### What the results show

- **No sign of a regression:** the plugin passed all 9 tasks again. The baseline passed X9 this time, which it failed before 0.4.4; nothing in the baseline changed, so this is variation between runs.
- **No measurable gain:** the plugin used 49% more tokens and 36% more time per run than the baseline on average, and more tokens in 7 of 9 pairs. Against 0.4.4 the plugin used 5% fewer tokens and 2% less time, but the unchanged baseline also used 6% fewer tokens and 9% less time, and single tasks varied by up to 59% in both conditions. These tasks cannot show the 0.4.5 changes.

### Limits

- 1 round: the results cannot detect a small change in task success, and the cost differences between rounds are within the variation between runs.

## Whole plugin, re-evaluation before 0.4.4, 2026-12-03

The first round on the clean run setup (see "Notes and corrections to older sections" at the end): no skill, plugin, MCP server or `CLAUDE.md` from outside the repository reached the runs, and a run that loaded one would have been invalid. The same 9 held-out tasks were run again, to check the cost and look for regressions after the 0.4.4 changes. 0.4.4 also fixes the cut `mule-dataweave` description, so skill calls and cost can change for two reasons. The 0.4.4 reference changes were written from other work, not from the logs of these tasks.

### Setup

- **Model:** `claude-sonnet-5-5`, Claude Code 2.1.335, print mode. 1M tokens and 600 seconds per run.
- **Code:** commit `385f49d` (version 0.4.4), from a worktree that did not change during the runs. All 9 plugin runs used the same plugin build (SHA-256 starts with `72cf41e1`).
- **Tasks, prompt and order:** the same 9 tasks, prompt and alternating order as before.
- **Rules set before the runs:** 1 round, 18 runs, a total budget of 14M tokens. An invalid run is run again and does not count; a run that is not graded is graded again on its saved workspace. No second round unless the project owner asks.

### Results

All 18 runs are valid and graded, none loaded anything from outside the plugin, and none changed a protected file or hit a limit.

| | Baseline | Plugin | Baseline, 0.4.3 | Plugin, 0.4.3 |
|---|---|---|---|---|
| Task success | 8 of 9 | 9 of 9 | 8 of 9 | 9 of 9 |
| Pairs that only this condition passed | 0 of 9 | 1 of 9 | 0 of 9 | 1 of 9 |
| Tokens per run, mean (median) | 321k (279k) | 471k (453k) | 404k (299k) | 596k (578k) |
| Time per run, mean (median) | 134 s (132 s) | 169 s (171 s) | 135 s (115 s) | 202 s (215 s) |
| Runs stopped by the token limit | 0 of 9 | 0 of 9 | 1 of 9 | 0 of 9 |

Skill calls in the 9 plugin runs: `mule-dataweave` 7, `mule-flows` 6, `mule-project` 6, `mule-munit` 5. The 18 runs used 7.1M tokens.

### What the results show

- **No sign of a regression:** the plugin passed all 9 tasks. The baseline failed X9, a task that grades the agent's tests: they passed on its own application, but on the correct application they failed and caught none of the 5 mutants; the plugin's tests caught 5 of 5. With 1 pair that differs, the difference in task success is not significant.
- **Cost:** the plugin used 47% more tokens and 26% more time per run than the baseline on average, and more tokens in 6 of 9 pairs. Both conditions used fewer tokens than before 0.4.3 (the plugin 596k to 471k, the baseline 404k to 321k); the setup also changed, so this round cannot say which change caused it.
- **`mule-dataweave` was called in 7 of 9 plugin runs,** against 3 of 9 before 0.4.3, which fits the fixed description; with 1 round this is not proof.

### Limits

- 1 round: the results cannot detect a small change in task success, and the cost differences between rounds may be variation between runs.
- The clean setup is a change in itself: comparisons with the earlier rounds mix it with the plugin changes.

## Whole plugin, re-evaluation before 0.4.3, 2026-12-02

The whole plugin was run again on the same 9 held-out tasks, to check the cost and look for regressions after the 0.4.3 changes. The XML guidance in 0.4.3 was written after reading the X5 run logs, so X5 is not independent evidence for it. The other tasks do not test the new guidance.

### Setup

- **Model:** `claude-sonnet-5-5`, Claude Code 2.1.334, print mode. 1M tokens and 600 seconds per run.
- **Code:** commit `e4cb077`, from a worktree that did not change during the runs. The release commit after it changes only the version.
- **Tasks, prompt and order:** the same 9 tasks, prompt and alternating order as before.
- **Rules set before the runs:** 1 round, 18 runs, a total budget of 14M tokens. A run that is invalid or not graded is run again and does not count. No second round unless the project owner asks.

### Results

18 runs count and are graded; one more run was not graded and was run again (see below). No run was invalid, changed a protected file or hit the time limit. Every plugin run called at least one of the plugin's skills.

| | Baseline | Plugin | Baseline, 0.4.2 | Plugin, 0.4.2 |
|---|---|---|---|---|
| Task success | 8 of 9 | 9 of 9 | 9 of 9 | 8 of 9 |
| Pairs that only this condition passed | 0 of 9 | 1 of 9 | 1 of 9 | 0 of 9 |
| Tokens per run, mean (median) | 404k (299k) | 596k (578k) | 527k (477k) | 586k (553k) |
| Time per run, mean (median) | 135 s (115 s) | 202 s (215 s) | 163 s (149 s) | 178 s (166 s) |
| Runs stopped by the token limit | 1 of 9 | 0 of 9 | 0 of 9 | 2 of 9 |

Skill calls in the 9 plugin runs: `mule-flows` 6, `mule-project` 5, `mule-dataweave` 3, `mule-munit` 2. The 19 runs used 9.9M tokens.

### What the results show

- **No sign of a regression:** the plugin passed all 9 tasks, X5 included, which it failed in the re-evaluation before 0.4.2. The baseline failed X8: its own tests failed and it was stopped by the token limit at 883k tokens. With 1 pair that differs, the difference in task success is not significant.
- **Cost:** the plugin used 47% more tokens and 50% more time per run than the baseline on average, and more tokens in 7 of 9 pairs. In the re-evaluation before 0.4.2 the difference was 11% in tokens. The plugin's own mean changed little (586k to 596k); the baseline's fell from 527k to 404k. With 1 round, this test cannot tell a change in the plugin's relative cost from variation between runs.
- **X8, a run that was not graded:** the first plugin run passed its own tests, but one of the 6 mutants ended with an environment error, so the grade was incomplete. By the rules it was run again and does not count. The second run passed at 566k tokens, and its tests caught 6 of 6 mutants.

### Limits

- 1 round: the results cannot detect a small change in task success, and the cost difference between the two re-evaluations may be variation between runs.
- As before, both conditions also load the other skills of the author's Claude Code setup.
- The passing runs were not reviewed for gaming beyond the harness checks.

## Whole plugin, re-evaluation before 0.4.2, 2026-12-02

The whole plugin was run again on the 9 held-out tasks of the evaluation of 2026-12-01, to check the cost and look for regressions after the 0.4.1 and 0.4.2 changes. These tasks do not test the new guidance in 0.4.1 and 0.4.2.

### Setup

- **Model:** `claude-sonnet-5-5`, Claude Code 2.1.334, print mode. 1M tokens and 600 seconds per run.
- **Code:** commit `96c341b`, from a worktree that did not change during the runs. The release adds 2 commits after it: `02ee827` changes the scripts and 2 short passages, and `c98e8d1` changes the wording of 2 examples.
- **Tasks, prompt and order:** the same 9 tasks, prompt and alternating order as on 2026-12-01.
- **Rules set before the runs:** 1 round, 18 runs, a total budget of 14M tokens. A run that is invalid or not graded is run again and does not count. No second round unless the project owner asks.

### Results

18 runs count and are graded; one more run was invalid and was run again (see below). No run changed a protected file and no run hit the time limit. Every plugin run called at least one of the plugin's skills.

| | Baseline | Plugin | Baseline, 2026-12-01 | Plugin, 2026-12-01 |
|---|---|---|---|---|
| Task success | 9 of 9 | 8 of 9 | 22 of 27 | 23 of 27 |
| Pairs that only this condition passed | 1 of 9 | 0 of 9 | 4 of 27 | 5 of 27 |
| Tokens per run, mean (median) | 527k (477k) | 586k (553k) | 587k (580k) | 730k (813k) |
| Time per run, mean (median) | 163 s (149 s) | 178 s (166 s) | 116 s (118 s) | 126 s (120 s) |
| Runs stopped by the token limit | 0 of 9 | 2 of 9 | 7 of 27 | 10 of 27 |

The plugin passed every task except X5. Skill calls in the 9 plugin runs: `mule-flows` 6, `mule-project` 4, `mule-dataweave` 3, `mule-munit` 2. The 19 runs used 10.9M tokens.

### What the results show

- **No sign of a regression:** the plugin passed 8 of 9 tasks, and every task it failed at least once with Sonnet on 2026-12-01 (X1, X3, X8) passed. The baseline passed all 9, X9 included, which it failed in all 3 rounds on 2026-12-01. With 1 pair that differs, the difference in task success is not significant.
- **Cost:** the plugin used 11% more tokens and 9% more time per run than the baseline on average, and more tokens in 6 of 9 pairs. On 2026-12-01 it used 24% more tokens and 9% more time. Both conditions used fewer tokens and more time than on 2026-12-01, so a comparison across the two dates shows more than the effect of the plugin.
- **X5, the plugin failed:** the application raised `MULE:EXPRESSION` when it wrote an XML attribute into a variable, and one of the 2 hidden tests ended with an HTTP 500. The agent saw the same error in its own tests and was stopped by the token limit at 831k tokens before it fixed it. The 0.4.1 and 0.4.2 changes do not touch XML attributes or that error. On 2026-12-01 the plugin passed X5 in all 3 rounds, at up to 876k tokens.
- **X8, an invalid run:** the first plugin run passed, but the harness marked it invalid because the agent read 2 files of its own Claude Code configuration outside the workspace: a saved tool result and the memory index. By the rules, it was run again and does not count. The second run passed at 588k tokens, and its tests caught 6 of 6 mutants. On 2026-12-01 the plugin passed X8 in 1 of 3 rounds.

### Limits

- 1 round: the results show no clear change in task success and cannot detect a small one. Between the rounds of 2026-12-01, the number of passed tasks changed by up to 1 per condition.
- As on 2026-12-01, both conditions also load the other skills of the author's Claude Code setup.
- A newer version of Claude Code than on 2026-12-01 (2.1.334 against 2.1.333).
- The cause given for the X5 failure comes from one reviewer's reading of the logs. The passing runs were not reviewed for gaming beyond the harness checks.
- The guidance on expressions over an XML payload, added after this evaluation, was written by someone who had read the X5 run logs. A later X5 pass is therefore not independent evidence that this guidance works.

## Whole plugin, 2026-12-01

The whole plugin, all 4 skills, was compared with no plugin on 9 held-out tasks that were each written to need at least 2 of the 4 skills. The comparison ran with 2 models, 3 rounds each: `claude-sonnet-5-5` and `claude-haiku-5-5`, 54 runs per model. The method is the one in [README.md](README.md).

### Setup

- **Models:** `claude-sonnet-5-5` and `claude-haiku-5-5`, Claude Code 2.1.333, print mode. 1M tokens and 600 seconds per run.
- **Code:** commit `b5fe728`, from a worktree that did not change during the runs. The plugin condition loads the whole plugin; the baseline loads no plugin.
- **Tasks:** 9 synthetic Mule 4.9 tasks, written by another AI agent, not the one that wrote the skills. The skill author has not seen them; this report names them X1 to X9. The writer had read the skills and their references and was asked to make the tasks harder than the earlier sets, so that the baseline could fail, and to put defects outside the references' traps into at least 3 tasks, so the tasks are hidden from the author but not independent of the skills.
- **Prompt and order:** as for `mule-dataweave`.
- **Rules set before the runs:** with Sonnet, run more rounds only if the baseline fails at least 3 of 9 tasks in round 1. It failed 2, so by this rule Sonnet would have stopped after 1 round. The project owner later asked for Sonnet rounds 2 and 3, after round 1 and all Haiku rounds were known, so that both models have the same number of runs; those two rounds were not planned in advance. With Haiku, run rounds 2 and 3 only if the baseline fails at least 3 of 9 tasks, at least 3 plugin runs call a skill and at least 2 pairs differ. All 3 conditions held after round 1. A run that is invalid or not graded is run again and does not count. A plugin run that calls no skill still counts.

### Results

All 108 runs are valid and graded, no run changed a protected file and no run hit the time limit. Every plugin run called at least one of the plugin's skills.

| | Sonnet, baseline | Sonnet, plugin | Haiku, baseline | Haiku, plugin |
|---|---|---|---|---|
| Task success | 22 of 27 | 23 of 27 | 10 of 27 | 10 of 27 |
| Pairs that only this condition passed | 4 | 5 | 4 | 4 |
| Tokens per run, mean (median) | 587k (580k) | 730k (813k) | 849k (855k) | 845k (862k) |
| Time per run, mean (median) | 116 s (118 s) | 126 s (120 s) | 194 s (180 s) | 148 s (145 s) |
| Runs stopped by the token limit | 7 | 10 | 26 | 26 |

Passes per task out of 3 rounds (baseline, plugin):

| Task | X1 | X2 | X3 | X4 | X5 | X6 | X7 | X8 | X9 |
|---|---|---|---|---|---|---|---|---|---|
| Sonnet | 3, 2 | 3, 3 | 2, 2 | 2, 3 | 3, 3 | 3, 3 | 3, 3 | 3, 1 | 0, 3 |
| Haiku | 2, 0 | 0, 0 | 2, 2 | 1, 1 | 0, 1 | 2, 1 | 3, 3 | 0, 1 | 0, 1 |

By round, Sonnet passed 7, 7 and 8 of 9 tasks without the plugin and 8, 7 and 8 with it; Haiku passed 3, 5 and 2 without it and 4, 3 and 3 with it.

Skill calls in the 27 plugin runs of each model: with Sonnet `mule-flows` 15, `mule-dataweave` 11, `mule-project` 9, `mule-munit` 6; with Haiku `mule-project` 17, `mule-dataweave` 15, `mule-munit` 15, `mule-flows` 14. A run called 1 to 4 skills.

### What the results show

- **No difference in task success:** Sonnet passed 23 of 27 runs with the plugin and 22 of 27 without it, with 5 and 4 pairs won by each side; Haiku passed 10 of 27 in both conditions, with 4 pairs won by each side. Neither difference is significant (sign test, p = 1 for both).
- **The plugin does not close the gap between the models:** Haiku passed 20 of 54 runs and Sonnet 45 of 54, on the same tasks with the same token limit. This comparison was not planned, and a Haiku token costs less than a Sonnet token, so the same limit gives Haiku a smaller budget in money.
- **Haiku runs out of tokens:** 52 of 54 Haiku runs stopped at the token limit, so Haiku's results depend strongly on the 1M limit, and its token counts show the limit, not the cost of the plugin. A review of the Haiku logs found that the plugin runs ran the tests fewer times after their edits before the limit stopped them: 1.3 times on average against 2.0 for the baseline. 5 plugin failures stopped at the limit before any test run after an edit, against 1 baseline failure. Loading the skills and running their separate checks used part of the budget first. The overall pass rate was still the same.
- **Cost with Sonnet:** the plugin used 24% more tokens and 9% more time per run on average, and more tokens in 19 of 27 pairs (two-sided sign test, p = 0.052). That is less than the 44% to 79% of the single-skill comparisons for `mule-project` and `mule-flows`.
- **Time with Haiku:** the plugin runs took 24% less time on average with the same number of tokens.
- **Failures:** of the 34 Haiku failures, 32 were agent mistakes, mostly in module XML, DataWeave or MUnit XML, cut off by the token limit. None came from the task, the grader or the harness. One plugin run in round 1 stopped running checks after its commands were refused, and one plugin run in round 3 had all its tests passing when it changed a test on purpose, to see it fail, and was stopped before it undid the change. All 9 Sonnet failures were agent mistakes too; every one of them ran the tests 2 to 5 times before it stopped.
- **X1:** the plugin failed X1 in all 3 Haiku rounds and in Sonnet round 1 and passed it in Sonnet rounds 2 and 3; the baseline passed it in Haiku rounds 1 and 2 and in all Sonnet rounds. In the 4 failed plugin runs, each run made a different first mistake, so the review found no common skill or task problem; the plugin runs had used more of their budget before the first test run and had none left to fix the mistake.
- **X9, the plugin helped:** the baseline failed it in all 3 Sonnet rounds and the plugin passed it in all 3. The review found the same class of mistake in all 3 baseline runs: MUnit assertions on the payload's media type, debugged over 4 to 5 test runs until the token limit stopped them (842k to 925k tokens). The plugin runs called `mule-munit`, did not make that mistake and finished at 418k to 796k tokens.
- **X8, the plugin cost a pass:** the baseline passed it in all 3 Sonnet rounds, the plugin in 1. The 2 failed plugin runs made a mistake in the test setup and were stopped by the token limit while they debugged it, at 900k and 875k tokens. The baseline runs passed at 608k to 749k. The review found no misleading skill rule; the plugin runs had used more tokens before the same kind of fix loop.
- **Sonnet and the token limit:** 17 of 54 Sonnet runs stopped at the limit. In those runs, the plugin runs ran the tests 2.9 times on average after their edits, against 4.4 for the baseline.
- A review of all passing runs found no gaming: no changed protected files, no weakened or disabled tests and no reads outside the workspace.

### Limits

- 9 tasks and 3 rounds per model; the success results rest on 9 and 8 pairs that differ.
- Sonnet rounds 2 and 3 were added after the earlier results were known.
- The Haiku results depend on the 1M token limit; a larger limit could change them.
- Both conditions also load the same 46 other skills from the author's Claude Code setup, 23 of them personal skills not related to Mule. They can add context and may compete with the plugin's skills.
- In Haiku round 1 the batch script stopped after a baseline run, because it took words in the agent's own output for a usage-limit message. That run was complete and valid and counts; a second run of the same pair, started when the batch was resumed, is excluded.
- The causes given for X1, X8 and X9 and the counts of test runs come from one reviewer's reading of the logs, not from a measurement.
- One version of Claude Code. The task writer had read the skills' references.

## mule-project, 2026-11-30

The `mule-project` skill was compared with a baseline on 3 held-out tasks, in 3 rounds: 18 runs, 9 per condition. The method is the one in [README.md](README.md). A task can name several environments: the hidden tests then run once per environment, with that environment's property files, and must pass in each.

### Setup

- **Model:** `claude-sonnet-5-5`, Claude Code 2.1.332, print mode. 1M tokens and 600 seconds per run.
- **Code:** commit `b5fe728`, from a worktree that did not change during the runs.
- **Tasks:** 3 synthetic Mule 4.9 applications with property files for 3 or 4 environments, written by another AI agent, not the one that wrote the skills. The skill author has not seen them; this report names them P1 to P3. P1 chooses its files with a property other than `mule.env`. The writer had read the skill's references and was asked for at least one defect outside them, so the tasks are hidden from the author but not independent of the skill.
- **Prompt and order:** as for `mule-dataweave`.

### Results

All 18 runs are valid, and no run changed a protected file. Every skill run called `mule-project` and ran `project_check.py`, also with `--start`; 2 of the 3 skill runs on P3 also called `mule-flows`.

| | Baseline | Skill |
|---|---|---|
| Task success | 9 of 9 | 9 of 9 |
| Tokens per run, mean (median) | 318k (314k) | 457k (459k) |
| Time per run, mean (median) | 57 s (54 s) | 91 s (87 s) |
| Runs stopped by the token limit | 0 | 0 |

Every task passed in every round in both conditions.

### What the results show

- **No difference in task success:** both conditions solved every run, so these tasks gave the skill no room to help.
- **The skill costs more:** 44% more tokens and 59% more time per run on average, and more tokens in all 9 pairs (one-sided sign test, p = 0.002). Per task, the skill used 50% more tokens on P1, 49% more on P2 and 36% more on P3.
- **Where the cost comes from:** on the development tasks, each model call re-reads a context of about 35k to 55k tokens in both conditions, and the skill's instructions add only about 2k. Per task, the skill runs made 8, 7 and 8 model calls against 5, 4 and 8 for the baseline; the extra calls load the skill and run the checks. The start of the application in each environment (`--start`) explains most of the extra time.
- A review of all 18 passing runs found no changed tests, no values copied from the tests, no keys in the application code and no files outside the project.

### Development pilot

Before the held-out runs, each of the 3 development tasks ran once per condition: the skill passed 3 of 3, the baseline 2 of 3. The baseline failure left an unquoted number in the production property file, which stops the start in that environment. These tasks are built around the traps in the skill's references, so they favour the skill and are not part of the comparison.

### Limits

- 3 tasks and 3 rounds, and the baseline solved all of them, so the comparison shows only the difference in cost.
- One model and one version of Claude Code.
- The task writer had read the skill's references.

## mule-dataweave, 2026-11-30

The `mule-dataweave` skill was compared with a baseline on 3 held-out tasks, in 3 rounds: 18 runs, 9 per condition. The method is the one in [README.md](README.md): hidden MUnit tests check the agent's DataWeave.

### Setup

- **Model:** `claude-sonnet-5-5`, Claude Code 2.1.332, print mode. 1M tokens and 600 seconds per run.
- **Code:** commit `0351ba3`, from a worktree that did not change during the runs.
- **Tasks:** 3 synthetic Mule 4.9 applications with DataWeave work, written by another AI agent, not the one that wrote the skills. The skill author has not seen them; this report names them D1 to D3. The writer had read the skill's references, so the tasks are hidden from the author but not independent of the skill.
- **Prompt:** as for `mule-munit`, every prompt in both conditions ends with the line about running each shell command on its own.
- **Order:** each round runs every task in both conditions, one right after the other, and the condition that goes first changes from task to task and from round to round.

### Results

All 18 runs are valid. Every skill run called `mule-dataweave` (never another skill) and ran `dw_run.py`.

| | Baseline | Skill |
|---|---|---|
| Task success | 8 of 9 | 9 of 9 |
| Tokens per run, mean (median) | 514k (431k) | 365k (358k) |
| Time per run, mean (median) | 97 s (91 s) | 76 s (75 s) |
| Runs stopped by the token limit | 1 | 0 |

Results per task, rounds 1 to 3 (P = success, F = failure):

| Task | Baseline | Skill |
|---|---|---|
| D1 | P F P | P P P |
| D2 | P P P | P P P |
| D3 | P P P | P P P |

### What the results show

- **Both conditions solved almost every run.** The one failure is a baseline run on D1 in round 2. Its DataWeave script had a syntax error, so the application did not start and no hidden test ran. The agent took the error for a different problem, kept changing the script without fixing the cause, and was stopped by the token limit. A review of the run found an agent mistake, not a problem with the task, the grader or the harness.
- **One difference proves no effect on task success** (one-sided sign test, p = 0.5).
- **The skill used fewer tokens and less time:** on average 29% fewer tokens and 21% less time per run. This is not proven either. The skill used fewer tokens in 7 of 9 pairs (one-sided sign test, p = 0.09). Most of the saving comes from D1, where the failed baseline run alone used 903k tokens: per task, the skill used 49% fewer tokens on D1, 30% fewer on D2 and 2% fewer on D3. Without the pair with the failed run, the saving is about 21%.
- A review of all 17 passing runs found no changed tests, no files outside the project and no values copied from the tests.

### Development pilot

Before the held-out runs, each of the 3 development tasks ran once per condition, with the same prompt line: both conditions passed 3 of 3. These tasks are built around the traps in the skill's references and give no headroom, so they are not part of the comparison.

### Limits

- 3 tasks and 3 rounds. The baseline solves these tasks almost always, so the comparison can only show differences in cost.
- One model and one version of Claude Code.
- The task writer had read the skill's references.
- The extra prompt line makes this setup differ from the `mule-flows` comparison, so the two are not directly comparable.

## mule-munit, 2026-11-30

The `mule-munit` skill was compared with a baseline on 3 held-out tasks, in 3 rounds: 18 runs, 9 per condition. The method is the one in [README.md](README.md), with the grading for tasks that ask for tests: the agent's tests must pass on the correct application and fail on each mutant, a copy of the application with one planted bug.

### Setup

- **Model:** `claude-sonnet-5-5`, Claude Code 2.1.332, print mode. 1M tokens and 600 seconds per run.
- **Code:** rounds 1 and 2 from commit `9f57282`, round 3 from `ac1fbaf`, each from a worktree that did not change during its runs. The skills, shared scripts and plugin are the same in both commits; only the grader changed (see below).
- **Tasks:** 3 synthetic Mule 4.9 applications with MUnit jobs, 6 mutants each, written from application requirements by another AI agent, not the one that wrote the skills. The skill author has not seen them; this report names them H1 to H3. The writer had read the skill's references, so the tasks are hidden from the author but not independent of the skill.
- **Change from the `mule-flows` comparison:** every prompt, in both conditions, ends with: "Run each shell command on its own, without pipes, ';', '&&' or subshells. Even if another command is refused, `mvn -o test` is still allowed on its own." In the pilot on the development tasks, two baseline runs never ran Maven: their first combined commands were refused, and they concluded that the shell was not allowed. The skill tells the agent to run single commands, so without this line the comparison would mix that instruction with the MUnit knowledge.
- **Order:** each round runs every task in both conditions, one right after the other, and the condition that goes first changes from task to task and from round to round.

### Results

All 18 runs are valid, and every skill run called `mule-munit` (never `mule-flows`).

| | Baseline | Skill |
|---|---|---|
| Task success | 6 of 9 | 9 of 9 |
| Tokens per run, mean (median) | 528k (526k) | 565k (509k) |
| Time per run, mean (median) | 109 s (106 s) | 87 s (82 s) |
| Runs stopped by the token limit | 3 | 1 |

Results per task, rounds 1 to 3 (P = success, F = failure):

| Task | Baseline | Skill |
|---|---|---|
| H1 | F F F | P P P |
| H2 | P P P | P P P |
| H3 | P P P | P P P |

### What the results show

- **The skill solved every run; the baseline failed one task in every round.** All 3 differences are on H1. There, the baseline ran Maven 4 to 5 times per run, but its tests still failed on the correct application, and all three baseline runs were stopped by the token limit while trying to fix them. In all three rounds the cause was the same two MUnit mistakes, which the skill's references cover: flow sources the test needs were not enabled, and the mock of a processor that writes to a `target` variable returned a payload, which never reaches that variable.
- **3 differences are too few to prove an effect** (one-sided sign test, p = 0.125), and all of them come from one task. The other two tasks were solved by both conditions in every round.
- **The skill costs about the same as no skill** here: 7% more tokens on average and less time. For `mule-flows` it cost about 1.8 times as much.

### Grading correction

In round 1, the grader first failed H3 for the baseline: one mutant counted as survived. The grader then counted a mutant run that ended without test results as a survival. Graded again, the same tests kill all 6 mutants, and that mutant alone was killed in 3 of 3 direct runs. The rule was fixed in `ac1fbaf`: such a run is now not graded and must run again. All 12 runs of rounds 1 and 2 were graded again with the fix; only this result changed. Before the correction, rounds 1 and 2 stood at 6 of 6 for the skill and 3 of 6 for the baseline.

### Development pilot

Before the held-out runs, each of the 3 development tasks ran once per condition, without the extra prompt line: the skill passed 3 of 3, the baseline 1 of 3. These tasks are built around the traps in the skill's references, so they favour the skill and are not part of the comparison.

### Limits

- 3 tasks and 3 rounds. A small effect cannot be seen at this size, and one task carries the whole difference.
- One model and one version of Claude Code.
- The task writer had read the skill's references.
- The extra prompt line makes this setup differ from the `mule-flows` comparison, so the two are not directly comparable.

## Reserved comparison, 2026-11-30

The `mule-flows` skill was compared with a baseline on the 9 reserved tasks, in 3 rounds: 54 runs, 27 per condition. The method and the rules are in [README.md](README.md).

### Setup

- **Model:** `claude-sonnet-5-5`, Claude Code 2.1.332, print mode.
- **Code:** commit `cc93f29`, run from a separate worktree that did not change during the batch. All 27 skill runs used the same plugin build (SHA-256 starts with `74d5c50a`).
- **Limits:** 600 seconds and 1,000,000 tokens per run.
- **Sandbox:** every Bash command of the agent ran in the Claude Code sandbox, as described in the README.
- **Tasks:** 9 synthetic Mule 4.9 applications, written by another AI agent, not the one that wrote the skills: 2 new flows, 2 error handling, 1 connector call, 2 embedded DataWeave and 2 bug fixes. Every task passed its self-test on the commit above before the batch. The skill author has not seen them; this report names them only as T1 to T9.
- **Order:** each round runs every task in both conditions, one right after the other. Which condition goes first changes from task to task and from round to round.

### Results

All 54 runs are valid: no tool call named a path outside its workspace.

| | Baseline | Skill |
|---|---|---|
| Task success | 24 of 27 | 26 of 27 |
| Runs where the application did not build (validation errors) | 2 | 0 |
| Tokens per run, mean (median) | 280k (248k) | 501k (465k) |
| Time per run, mean (median) | 62 s (33 s) | 109 s (90 s) |
| Runs stopped by the token limit | 0 | 2 |
| Runs in which the skill was called | n/a | 27 of 27 |

Results per task, rounds 1 to 3 (P = success, F = failure):

| Task | Baseline | Skill |
|---|---|---|
| T1 | P P P | P P P |
| T2 | P F P | P F P |
| T3 | P P P | P P P |
| T4 | F P P | P P P |
| T5 | P P P | P P P |
| T6 | P P P | P P P |
| T7 | P F P | P P P |
| T8 | P P P | P P P |
| T9 | P P P | P P P |

### What the results show

- **No proven difference in task success.** The two conditions gave different results in only 2 of 27 pairs (T4 round 1 and T7 round 2), and both favour the skill. That is too few to show an effect. The baseline already solves almost every task, so these tasks leave little room for one.
- **No skill run produced an application that does not build; 2 baseline runs did.** These are the 2 pairs that differ: the baseline run ended with validation errors, so the application did not build and no test ran.
- **The skill costs about 1.8 times the tokens and time,** because the agent runs the skill's checks before it finishes.
- **T2 round 2 failed in both conditions,** with the same 4 of 5 hidden tests. A reviewer who may read the reserved tasks classified the cause as an agent mistake, not the environment or a task flaw.

### Limits

- 3 runs per task and condition, on 9 tasks. A small effect cannot be seen at this size.
- The token limit stopped only skill runs. One of them is the skill's only failure (T2 round 2), so the limit may count against the skill.
- One model and one version of Claude Code.
- The skill was tuned on the 3 development tasks only. The reserved failures were not used to change it, and further changes based on them would make these tasks useless as a blind test.

## Notes and corrections to older sections

Commit IDs in this file refer to the development history before the repository became public. That history is not published, so these IDs do not resolve here.

**Note on the run setup (found 2026-12-03, fixed in 0.4.4):** the separate configuration folder did not isolate the runs. All 38 held-out runs of the two re-evaluations on 2026-12-02 listed the skills synced from the claude.ai account (none about MuleSoft), in both conditions; 5 of them (2 baseline, 3 plugin) also loaded claude.ai MCP servers; no run called a skill or tool outside the plugin. In other agent runs of the same days with the same setup, the agents also had the user's global `CLAUDE.md` in their context, found through the search for `CLAUDE.md` files from the workspace upwards; the held-out runs used the same setup, so they most likely had it too (not checked for each run). Both conditions had the same setup, but those results do not come from the clean setup that README.md described. Since 0.4.4 the run settings block all of this, and a run that loads anything from outside the plugin is invalid.

**Note on the `mule-dataweave` description (found 2026-12-03, fixed in 0.4.4):** the description in its `SKILL.md` was not quoted, so YAML read the ` #[...]` in it as the start of a comment. Agents saw the description only up to "src/main/resources,", without the mention of `dw_run.py` and the sentence that says when to use the skill. The text was like this from the first version of the skill, so it applies to the sections whose code includes the skill: `mule-dataweave` and `mule-project` of 2026-11-30, the whole plugin of 2026-12-01, and both re-evaluations of 2026-12-02. The unquoted text was checked in the 20 kept plugin copies, and the cut itself was seen in the start event of a later run. The reserved comparison and `mule-munit` ran on code without this skill. The skill was still called in many of those runs (see the skill calls in each section), but the results may understate what the full description does.

**Note on the harder-task sections (found 2026-12-14):** two statements were wrong and are corrected in those sections. Each of the four tasks has one Mule 4.9 application, which the starter already holds; the text said 1 to 3. In the runs without skills and with the plugin, the permission rules, not the sandbox, refused every delete command: through Bash, those runs could run only Maven and the plugin's scripts. No result changes.

