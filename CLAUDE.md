# CLAUDE.md

Follow [CONTRIBUTING.md](CONTRIBUTING.md). The points that matter most for an agent working on this repository:

- **Probe first.** Before you add or change a statement in a reference, a pattern in a script or a message that a script prints, check the behaviour with a probe: a small Mule application with MUnit tests that measure it, then the plugin's scripts run on it. See "Checking behaviour with a probe" in CONTRIBUTING.md. Keep a probe that a reference or script relies on in `probes/`, and run `make probes` after changing the scripts. For DataWeave alone, `dw_run.py` is the probe. Use the official documentation or a connector schema for what MUnit cannot measure, and say so in the text.
- **Claims as wide as the evidence.** Name the Mule, MUnit and plugin versions and the cases you measured.
- **Offline.** Run Maven and the scripts offline once the artifacts are local; ask before anything downloads other versions.
- **Sources, not the copy.** Edit `skills/` and `shared/`, then run `make build`; never edit `plugins/mule-agent-skills/` by hand.
- **Standard library only.** Scripts run with the Python 3.9 standard library; add no runtime dependency.
- **Checks.** Run `make lint` and `make test` before a commit.
- **No private data.** No client, employer or project names, hosts or values in code, text, fixtures or commit messages.
- **Mule 4 only.** No Mule 3 or MEL.
