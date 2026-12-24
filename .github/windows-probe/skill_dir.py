"""Which base directory does Claude Code name for a skill on Windows, and does its path work unquoted in Git Bash?"""
import json, os, re, subprocess, sys, tempfile, time
from pathlib import Path
here, plugin, claude = Path(__file__).resolve().parent, Path(sys.argv[1]).resolve(), sys.argv[2]
work = Path(tempfile.mkdtemp(prefix="skilldir")).resolve(); app = work / "app"; app.mkdir(); log = work / "requests.jsonl"
srv = subprocess.Popen([sys.executable, str(here / "fake.py"), "8766", "x", str(log), "mule-project"]); time.sleep(2)
env = {**{k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC"))}, "ANTHROPIC_BASE_URL": "http://127.0.0.1:8766", "ANTHROPIC_API_KEY": "sk-ant-dummy", "CLAUDE_CONFIG_DIR": str(work / "config"), "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1"}
try:
    r = subprocess.run([claude, "-p", "LOADSKILLS please", "--model", "claude-sonnet-5-6", "--plugin-dir", str(plugin)], cwd=app, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, stdin=subprocess.DEVNULL)
    print("exit", r.returncode, r.stdout[-200:], r.stderr[-300:])
finally:
    srv.kill()
def texts(value):
    if isinstance(value, str): yield value
    elif isinstance(value, dict):
        for v in value.values(): yield from texts(v)
    elif isinstance(value, list):
        for v in value: yield from texts(v)
found = {m for line in log.read_text(encoding="utf-8").splitlines() for t in texts(json.loads(line)) for m in re.findall(r"Base directory for this skill: (.+)", t)}
print("base directory:", found)
bash = r"C:\Program Files\Git\bin\bash.exe" if os.name == "nt" else "/bin/bash"
for base in found:
    base = base.strip()
    for name, path in (("as given", base), ("quoted", f'"{base}"'), ("forward slashes", base.replace("\\", "/"))):
        done = subprocess.run([bash, "-c", f"{'py -3' if os.name == 'nt' else 'python3'} {path}/scripts/mule_lint.py --project ."], cwd=app, capture_output=True, text=True, errors="replace")
        print(f"Git Bash | {name} | exit {done.returncode} | {' '.join((done.stdout + done.stderr).split())[:160]}")
