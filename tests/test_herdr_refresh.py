"""Tests for herdr-refresh. Run from the repo root: uvx pytest tests

Most tests run the script in-process against FakeHerdr and a fake clock. No test talks to the real
herdr or signals a process it didn't start.
"""

import importlib.machinery
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.dont_write_bytecode = True  # a __pycache__ next to the script would end up in ~/.local/bin

SCRIPT = Path(__file__).parents[1] / "private_dot_local/bin/executable_herdr-refresh"
NOW = 1_800_000_000.0
INSTALLED = NOW - 3600
OLD, NEW = INSTALLED - 3600, INSTALLED + 60  # process start times
REAL_PATH = os.environ["PATH"]

# Excerpts of the real `--help` output, including its awkward lines.
CLAUDE_HELP = """\
Usage: claude [options] [command] [prompt]

Options:
  --add-dir <directories...>            More directories Claude can access
  --allowedTools, --allowed-tools <tools...>
                                        Comma or space-separated list of tools
  --append-system-prompt <prompt>       Add text to the end of the default
  --bg, --background                    Start the session in the background and
                                        --resume <session-id>, continues that
  --cloud [description|session_id|url]  Create a cloud session with the given
  -c, --continue                        Continue the most recent conversation in
  --dangerously-skip-permissions        Bypass all permission checks.
  -d, --debug [filter]                  Enable debug mode with optional category
                                        --debug='!hooks,!mcp')
  --fork-session                        When resuming, create a new session ID
  --from-pr [value]                     Resume a session linked to a PR by
  --model <model>                       Model for the current session. Use an
  -n, --name <name>                     Set a display name for this session
  -p, --print                           Print response and exit (useful for
  -r, --resume [value]                  Resume a conversation by session ID or
  --session-id <uuid>                   Use a specific session ID for the
  --settings <file-or-json>             Settings file or JSON string to load
  -w, --worktree [name]                 Create a git worktree for this session

Commands:
  attach <id|name>                      Open a background session
"""
PI_HELP = """\
Options:
  --model <pattern>              Model pattern or ID (supports "provider/id")
  --session <path|id>            Open a session by file path or full/partial ID
  --no-tools, -nt                Disable all tools by default
  --use-theme <name[/name]>      Set the initial interactive theme for this run
  --                             End option parsing
"""

RULE = "─" * 60


def claude_screen(draft="", rule=RULE, bottom=RULE):
    return f"⏺ ok\n\n✻ Worked for 1s\n\n{rule}\n❯\xa0{draft}\n{bottom}\n  Opus 5.5  |  ctx ░░░░ 3%\n  ⏵⏵ auto mode on\n"


def pi_screen(draft=""):
    return f" - pi-token-speed\n{RULE}\n\n{RULE}\n{draft}\n{RULE}\n~\n↑3.2k ↓20k 2.8%/131k (auto)\n"


class Clock:
    """Stands in for the time module: sleeping is instant and runs whatever was scheduled meanwhile."""

    def __init__(self):
        self.now, self.events = NOW, []

    def time(self):
        return self.now

    monotonic = time

    def sleep(self, seconds):
        self.now += seconds
        assert self.now < NOW + 6 * 3600, "still running after 6 simulated hours"
        due = [e for e in self.events if e[0] <= self.now]
        self.events = [e for e in self.events if e[0] > self.now]
        for _, action in due:
            action()

    def after(self, seconds, action):
        self.events.append((self.now + seconds, action))


class FakeHerdr:
    """Panes with a shell and maybe an agent, behind the same arguments and JSON as the herdr CLI."""

    def __init__(self, clock):
        self.clock, self.panes, self.pids = clock, {}, iter(range(90_000_000, 99_000_000))
        self.killed, self.typed, self.notifications, self.labels = [], [], [], {}
        self.on = {}  # {"pane run": callable(args)}: runs before the command, may raise
        self.next = {}  # overrides for agents started by `pane run`

    def add(self, pane="w1:p1", kind="claude", session="s1", started=OLD, **extra):
        value = {"kind": "path" if kind == "pi" else "id", "value": session} if session else None
        self.panes[pane] = {
            "kind": kind, "status": "idle", "session": value, "started": started, "name": None,
            "argv": None if kind == "pi" else [kind], "argv0": kind, "pid": next(self.pids), "shell": next(self.pids),
            "screen": pi_screen() if kind == "pi" else claude_screen(), "title": f"title {pane}",
            "children": [], "foreground": "agent", "ignores_sigterm": False, "lingers": False,
        } | extra
        return self.panes[pane]

    def record(self, pane):
        p = self.panes[pane]
        record = {"agent": p["kind"], "agent_status": p["status"], "pane_id": pane, "terminal_title_stripped": p["title"]}
        return record | ({"agent_session": p["session"]} if p["session"] else {}) | ({"name": p["name"]} if p["name"] else {})

    def __call__(self, *args):
        if hook := self.on.get(" ".join(args[:2])):
            hook(args)
        method = getattr(self, "_".join(args[:2]).replace("-", "_"))
        result = method(*args[2:])
        return result if isinstance(result, str) else json.dumps({"result": result or {}})

    def pane_for(self, pane, error="pane_not_found"):
        if pane not in self.panes or (error == "agent_not_found" and self.panes[pane]["kind"] is None):
            raise RuntimeError(json.dumps({"error": {"code": error, "message": f"{pane} not found"}}))
        return self.panes[pane]

    def agent_list(self):
        return {"agents": [self.record(p) for p, v in self.panes.items() if v["kind"]]}

    def agent_get(self, pane):
        self.pane_for(pane, "agent_not_found")
        return {"agent": self.record(pane)}

    def agent_read(self, pane, *_):
        return self.pane_for(pane, "agent_not_found")["screen"]

    def agent_rename(self, pane, name):
        self.pane_for(pane)["name"] = name

    def pane_process_info(self, _, pane):
        p = self.pane_for(pane)
        agent = {"pid": p["pid"], "argv0": p["argv0"], "name": p["kind"]} | ({"argv": p["argv"]} if p["argv"] else {})
        leader = {"agent": p["pid"], "shell": p["shell"], "other": 1234}[p["foreground"]]
        processes = {"agent": [{"pid": 77, "argv0": "caffeinate"}, agent], "shell": [], "other": [{"pid": 1234, "argv0": "vim"}]}
        info = {"foreground_process_group_id": leader, "foreground_processes": processes[p["foreground"]], "shell_pid": p["shell"]}
        return {"process_info": info}

    def pane_run(self, pane, command):
        p = self.pane_for(pane)
        self.typed.append((pane, command, p["foreground"]))
        if p["foreground"] == "shell" and not self.next.get("fails"):
            fresh = {"kind": command.split()[0], "status": "idle", "started": self.clock.now, "pid": next(self.pids)}
            p.update(fresh, foreground="agent", session=p["session"] or p["last_session"], **self.next)

    def pane_report_metadata(self, pane, *args):
        self.pane_for(pane)
        self.labels[pane] = None if "--clear-display-agent" in args else args[args.index("--display-agent") + 1]

    def notification_show(self, title, _, body):
        self.notifications.append((title, body))

    def kill(self, pid, sig):
        pane, p = next((k, v) for k, v in self.panes.items() if v["pid"] == pid)
        assert sig == signal.SIGTERM
        self.killed.append(pane)
        if p["ignores_sigterm"] or p["foreground"] == "shell":  # the latter: still exiting
            return
        p["foreground"], p["last_session"] = "shell", p["session"]
        if not p["lingers"]:
            p.update(kind=None, session=None, name=None)

    def ps(self, field, pid):
        for p in self.panes.values():
            if p["pid"] == pid and p["foreground"] == "agent":
                return {"lstart": time.strftime("%a %b %e %H:%M:%S %Y", time.localtime(p["started"])), "ppid": "1"}[field]
        return {"ppid": "1"}.get(field, "")


def load(monkeypatch, home, path):
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", path)
    monkeypatch.setenv("HERDR_BIN_PATH", "/nonexistent/herdr")  # never the real one
    monkeypatch.setenv("HERDR_SOCKET_PATH", str(home / "herdr.sock"))
    for name in ("XDG_STATE_HOME", "CLAUDE_CONFIG_DIR"):
        monkeypatch.delenv(name, raising=False)
    loader = importlib.machinery.SourceFileLoader("herdr_refresh", str(SCRIPT))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader("herdr_refresh", loader))
    monkeypatch.setitem(sys.modules, "herdr_refresh", module)
    loader.exec_module(module)
    return module


def executable(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(0o755)
    return path


@pytest.fixture
def home(tmp_path):
    for kind, text in (("claude", CLAUDE_HELP), ("pi", PI_HELP)):
        cli = executable(tmp_path / "bin" / kind, f"#!/bin/sh\ncat <<'END'\n{text}END\n")
        os.utime(cli, (INSTALLED, INSTALLED))
    return tmp_path


@pytest.fixture
def hr(monkeypatch, home):
    """The script as a module, with fake claude and pi executables as the installed versions."""
    return load(monkeypatch, home, f"{home}/bin:/usr/bin:/bin")


@pytest.fixture
def clock(hr, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(hr, "time", clock)
    return clock


@pytest.fixture
def herdr(hr, clock, monkeypatch):
    fake = FakeHerdr(clock)
    monkeypatch.setattr(hr, "herdr", fake)
    monkeypatch.setattr(hr, "ps", fake.ps)
    monkeypatch.setattr(hr, "has_background_shell", lambda pid: any(p["pid"] == pid and p["children"] for p in fake.panes.values()))
    monkeypatch.setattr(hr.os, "kill", fake.kill)
    monkeypatch.setattr(hr, "start_watcher", lambda: None)
    return fake


@pytest.fixture
def transcript(home):
    """Write a Claude transcript; entries are dicts, or strings to be written verbatim."""

    def write(*entries, session="s1"):
        path = home / f".claude/projects/-Users-me/{session}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [e if isinstance(e, str) else json.dumps(e, ensure_ascii=False) for e in entries]
        path.write_text("".join(line + "\n" for line in lines))

    return write


def wakeup(ago, **tool_input):
    stamp = datetime.fromtimestamp(NOW - ago, timezone.utc).isoformat().replace("+00:00", "Z")
    block = {"type": "tool_use", "name": "ScheduleWakeup", "input": tool_input}
    return {"type": "assistant", "timestamp": stamp, "message": {"content": [{"type": "text", "text": "ok"}, block]}}


def run(hr, monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["herdr-refresh", *argv])
    return hr.main()


def queued(hr):
    with hr.queue() as pending:
        return dict(pending)


def enqueue(hr, *panes, include_current=False):
    with hr.queue() as pending:
        pending.update(dict.fromkeys(panes, include_current))


# --- reading flags from --help ---


def test_flag_arity(hr):
    arity = hr.flag_arity("claude")
    assert arity["--model"] == "one"
    assert arity["-c"] == arity["--continue"] == ""
    assert arity["-r"] == arity["--resume"] == "optional"
    assert arity["--cloud"] == "optional"
    assert arity["--allowedTools"] == arity["--allowed-tools"] == arity["--add-dir"] == "many"
    assert not {"attach", "--debug='!hooks,!mcp')"} & arity.keys()


def test_flag_arity_pi_style(hr):
    arity = hr.flag_arity("pi")
    assert arity["--no-tools"] == arity["-nt"] == ""
    assert arity["--use-theme"] == "one"


@pytest.mark.parametrize(
    "argv, kept",
    [
        ([], []),
        (["--model", "haiku", "do the thing"], ["--model", "haiku"]),
        (["do the thing", "--model", "haiku"], ["--model", "haiku"]),
        (["--resume", "abc"], []),
        (["--resume"], []),
        (["--resume", "--model", "haiku"], ["--model", "haiku"]),
        (["--resume=abc", "--model=haiku"], ["--model=haiku"]),
        (["-c", "continue with this"], []),
        (["-n", "x", "--session-id", "u", "--fork-session", "--from-pr", "12"], []),
        (["--add-dir", "a", "b c", "--model", "haiku"], ["--add-dir", "a", "b c", "--model", "haiku"]),
        (["--allowed-tools", "A", "B", "--", "prompt", "--model", "x"], ["--allowed-tools", "A", "B"]),
        (["--debug", "--model", "haiku"], ["--debug", "--model", "haiku"]),
        (["--append-system-prompt", "--not a flag", "--debug"], ["--append-system-prompt", "--not a flag", "--debug"]),
        (["--model"], ["--model"]),
    ],
)
def test_kept_flags(hr, argv, kept):
    assert hr.kept_flags("claude", argv) == kept


@pytest.mark.parametrize("argv", [["-p", "hi"], ["--worktree"], ["-w=x"], ["--brand-new-flag"], ["-cr"], ["attach", "abc"]])
def test_kept_flags_refuses(hr, argv):
    with pytest.raises(hr.Skip):
        hr.kept_flags("claude", argv)


def test_prompt_that_mentions_a_subcommand_is_just_a_prompt(hr):
    assert hr.kept_flags("claude", ["--debug", "--model", "haiku", "attach the logs"]) == ["--debug", "--model", "haiku"]


def test_flags_are_refused_when_help_is_unreadable(hr, home):
    executable(home / "bin/claude", "#!/bin/sh\nexit 1\n")
    with pytest.raises(hr.Skip, match="unknown flag --model"):
        hr.kept_flags("claude", ["--model", "haiku"])


# --- the input box ---


@pytest.mark.parametrize(
    "screen, draft",
    [
        (claude_screen(), ""),
        (claude_screen("fix the bug"), "fix the bug"),
        (claude_screen("first\n  second"), "first second"),
        (claude_screen("x", rule="─" * 49 + " my label ─"), "x"),
        (claude_screen("x", rule="─" * 51 + " 日本語 ─"), "x"),
        (f"  ─────\n{RULE[:30]}\n" + claude_screen(), ""),
        (pi_screen(), ""),
        (pi_screen("fix the bug"), "fix the bug"),
        (claude_screen().replace("❯\xa0", "!"), "!"),
    ],
)
def test_draft(hr, herdr, screen, draft):
    herdr.add(screen=screen)
    assert hr.draft("w1:p1") == draft


@pytest.mark.parametrize("make_screen, indent", [(claude_screen, "  "), (pi_screen, "")])
def test_draft_that_ends_in_a_pasted_rule_is_not_empty(hr, herdr, make_screen, indent):
    herdr.add(screen=make_screen(f"keep me\n{indent}──────────\n{indent}──────────"))
    assert hr.draft("w1:p1").startswith("keep me")


@pytest.mark.parametrize("screen", ["", "Resume from summary?\n 1. Yes\n", f"{RULE}\n"])
def test_missing_input_box_is_busy(hr, herdr, screen):
    herdr.add(screen=screen)
    with pytest.raises(hr.Busy):
        hr.draft("w1:p1")


# --- self-paced loops ---

SESSION = {"kind": "id", "value": "s1"}


@pytest.mark.parametrize(
    "entries, waiting",
    [
        ([], False),
        ([wakeup(60, delaySeconds=1200)], True),
        ([wakeup(1200 + 89, delaySeconds=1200)], True),  # may fire up to a minute late
        ([wakeup(1200 + 91, delaySeconds=1200)], False),
        ([wakeup(60, delaySeconds=1200), wakeup(30, stop=True)], False),
        ([wakeup(60, stop=True), wakeup(30, delaySeconds=1200)], True),
        ([{"type": "user", "message": {"content": 'about "ScheduleWakeup"'}}], False),
        ([{"type": "system", "text": '"ScheduleWakeup"', "message": None}], False),
        ([wakeup(110, delaySeconds=5)], True),  # Claude raises delays to at least 60s...
        ([wakeup(4000, delaySeconds=86400)], False),  # ...and caps them at an hour
    ],
)
def test_waiting_loop(hr, herdr, transcript, entries, waiting):
    transcript(*entries)
    herdr.add()
    if waiting:
        with pytest.raises(hr.Busy, match="loop"):
            hr.plan("w1:p1", False)
    else:
        hr.plan("w1:p1", False)


def test_loop_from_before_the_process_started_is_already_dead(hr, herdr, transcript):
    transcript(wakeup(600, delaySeconds=3000))
    herdr.add(started=NOW - 300)
    hr.plan("w1:p1", True)


@pytest.mark.parametrize("separator", ["\u2028", "\u2029", "\x85"])
def test_transcript_with_unicode_line_separators(hr, herdr, transcript, separator):
    entry = wakeup(60, delaySeconds=1200)
    entry["message"]["content"][0]["text"] = f"pasted{separator}text"
    transcript(entry)
    herdr.add()
    with pytest.raises(hr.Busy, match="loop"):
        hr.plan("w1:p1", False)


def test_damaged_transcript_line_is_ignored(hr, herdr, transcript):
    transcript(wakeup(60, delaySeconds=1200), '{"type":"assistant","name":"ScheduleWakeup","mess')
    herdr.add()
    with pytest.raises(hr.Busy, match="loop"):
        hr.plan("w1:p1", False)


# --- deciding whether to restart ---


def test_plan_resumes_the_session(hr, herdr, transcript):
    transcript()
    pane = herdr.add(argv=["claude", "--settings", '{"a": "it\'s"}', "--resume", "s0", "old prompt"])
    pid, command, note = hr.plan("w1:p1", False)
    assert (pid, note) == (pane["pid"], "")
    assert hr.shlex.split(command) == ["claude", "--settings", '{"a": "it\'s"}', "--resume", "s1"]


def test_plan_starts_fresh_when_nothing_was_said_yet(hr, herdr):
    herdr.add()
    assert hr.plan("w1:p1", False)[1:] == ("claude", "nothing to resume, started fresh")


def test_plan_for_pi(hr, herdr, home):
    session = home / "a session.jsonl"
    session.touch()
    herdr.add(kind="pi", session=str(session))
    _, command, note = hr.plan("w1:p1", False)
    assert command == f"pi --session '{session}'"
    assert "not kept" in note


@pytest.mark.parametrize(
    "extra, include_current, error, reason",
    [
        ({"started": NEW}, False, "Skip", "up to date"),
        ({"started": INSTALLED}, False, "Skip", "up to date"),
        ({"kind": "codex"}, True, "Skip", "not supported"),
        ({"session": None}, False, "Skip", "doesn't know its session"),
        ({"argv": ["claude", "--print"]}, False, "Skip", "started with --print"),
        ({"status": "working"}, False, "Busy", "working"),
        ({"status": "blocked"}, False, "Busy", "blocked"),
        ({"status": "unknown"}, False, "Busy", "unknown"),
        ({"children": ["shell"]}, False, "Busy", "background shell"),
        ({"screen": claude_screen("hi")}, False, "Busy", "draft"),
        ({"foreground": "other"}, False, "Busy", "not in the foreground"),
        ({"foreground": "shell"}, False, "Busy", "not in the foreground"),
        ({"started": NEW, "status": "working"}, False, "Skip", "up to date"),
        ({"started": NEW, "status": "working"}, True, "Busy", "working"),
    ],
)
def test_plan_leaves_alone(hr, herdr, extra, include_current, error, reason):
    herdr.add(**extra)
    with pytest.raises(hr.Skip, match=reason) as caught:
        hr.plan("w1:p1", include_current)
    assert type(caught.value).__name__ == error


def test_plan_needs_a_shell_to_return_to(hr, herdr):
    pane = herdr.add()
    pane["shell"] = pane["pid"]
    with pytest.raises(hr.Skip, match="no shell"):
        hr.plan("w1:p1", False)


def test_plan_waits_for_the_agent_running_this_command(hr, herdr, monkeypatch):
    pane = herdr.add()
    monkeypatch.setattr(hr, "is_ancestor", lambda pid: pid == pane["pid"])
    with pytest.raises(hr.Busy, match="inside it"):
        hr.plan("w1:p1", False)


def test_plan_for_a_closed_pane(hr, herdr):
    with pytest.raises(hr.Skip, match="gone") as caught:
        hr.plan("w9:p9", False)
    assert not isinstance(caught.value, hr.Busy)


def test_herdr_failure_is_not_mistaken_for_a_closed_pane(hr, herdr):
    herdr.add()

    def down(args):
        raise RuntimeError("connection refused")

    herdr.on["agent get"] = down
    with pytest.raises(RuntimeError, match="connection refused"):
        hr.plan("w1:p1", False)


def test_agent_that_exits_while_being_checked(hr, herdr, monkeypatch):
    herdr.add()
    monkeypatch.setattr(hr, "ps", lambda field, pid: "")
    with pytest.raises(hr.Busy):
        hr.plan("w1:p1", False)


# --- which version is installed ---


def test_claude_install_time_is_that_of_the_symlink(hr, home):
    cli = home / "bin/claude"
    target = cli.rename(home / "claude-2.0")
    cli.symlink_to(target)
    os.utime(cli, (NOW, NOW), follow_symlinks=False)
    assert hr.installed_at("claude") == NOW


def test_pi_install_time(hr, home):
    assert hr.installed_at("pi") == INSTALLED  # not the managed install: the executable
    marker = home / ".pi/agent/install/current-version"
    marker.parent.mkdir(parents=True)
    marker.write_text("1.7.0")
    os.utime(marker, (NOW, NOW))
    assert hr.installed_at("pi") == NOW


def test_uninstalled_harness(hr, home, monkeypatch):
    monkeypatch.setenv("PATH", str(home / "empty"))
    with pytest.raises(hr.Skip, match="not on PATH"):
        hr.installed_at("claude")


@pytest.mark.parametrize(
    "target, command",
    [
        ("Caskroom/claude-code/2.1/claude", ["brew", "upgrade", "--cask", "claude-code"]),
        ("Caskroom/claude-code@latest/2.1/claude", ["brew", "upgrade", "--cask", "claude-code@latest"]),
        (".local/share/claude/versions/2.1", ["claude", "update"]),
    ],
)
def test_claude_upgrade_command(hr, home, target, command):
    (home / "bin/claude").unlink()
    (home / "bin/claude").symlink_to(executable(home / target, "#!/bin/sh\n"))
    assert hr.claude_upgrade() == command


# --- restarting ---


def test_restart(hr, herdr, transcript):
    transcript()
    herdr.add(argv=["claude", "--model", "haiku", "hi"], name="reviewer")
    assert hr.restart(herdr.record("w1:p1"), False, False) == "restarted"
    assert herdr.killed == ["w1:p1"]
    assert herdr.typed == [("w1:p1", "claude --model haiku --resume s1", "shell")]
    assert herdr.panes["w1:p1"]["name"] == "reviewer"


def test_dry_run_changes_nothing(hr, herdr):
    herdr.add()
    assert hr.restart(herdr.record("w1:p1"), False, True).startswith("would run: claude")
    assert not herdr.killed and not herdr.typed


def test_agent_that_will_not_exit_is_not_typed_into(hr, herdr, transcript):
    transcript()
    herdr.add(ignores_sigterm=True)
    with pytest.raises(hr.Failed, match="by hand: claude --resume s1"):
        hr.restart(herdr.record("w1:p1"), False, False)
    assert not herdr.typed


def test_failure_to_start_again_says_what_to_run(hr, herdr, transcript):
    transcript()
    herdr.add()

    def refuse(args):
        raise RuntimeError("command too long")

    herdr.on["pane run"] = refuse
    with pytest.raises(hr.Failed, match="command too long.*run: claude --resume s1"):
        hr.restart(herdr.record("w1:p1"), False, False)


@pytest.mark.parametrize("lingers", [False, True], ids=["agent gone", "herdr still lists the old agent"])
def test_new_process_that_never_starts(hr, herdr, lingers):
    herdr.add(lingers=lingers)
    herdr.next = {"fails": True}
    with pytest.raises(hr.Failed, match="not ready"):
        hr.restart(herdr.record("w1:p1"), False, False)


def test_restart_that_ends_in_a_question(hr, herdr):
    herdr.add()
    herdr.next = {"status": "blocked"}
    with pytest.raises(hr.Failed, match="asking you something"):
        hr.restart(herdr.record("w1:p1"), False, False)


def test_two_restarts_of_one_pane_do_not_type_into_the_new_agent(hr, herdr, monkeypatch):
    """The watcher and a second herdr-refresh can both find the same agent free."""
    herdr.add()
    agent, results = herdr.record("w1:p1"), []
    killing, typing = threading.Barrier(2), threading.Barrier(2)

    def in_step(barrier):  # let both restarts get here before either goes on, if both can
        try:
            barrier.wait(0.3)
        except threading.BrokenBarrierError:
            pass

    monkeypatch.setattr(hr.os, "kill", lambda pid, sig: (in_step(killing), herdr.kill(pid, sig)))
    herdr.on["pane run"] = lambda args: in_step(typing)

    def attempt():
        try:
            results.append(hr.restart(agent, False, False))
        except Exception as e:
            results.append(f"{type(e).__name__}: {e}")

    threads = [threading.Thread(target=attempt) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(herdr.typed) == 1
    assert sorted(results) == ["Skip: up to date", "restarted (nothing to resume, started fresh)"]


def test_agent_that_exits_just_before_it_is_stopped(hr, herdr, monkeypatch):
    herdr.add()

    def gone(pid, sig):
        raise ProcessLookupError

    monkeypatch.setattr(hr.os, "kill", gone)
    with pytest.raises(hr.Busy, match="just exited"):
        hr.restart(herdr.record("w1:p1"), False, False)
    assert not herdr.typed


# --- the queue ---


def test_queue_survives_concurrent_writers(hr):
    def add(n):
        with hr.queue() as pending:
            pending[f"p{n}"] = False

    threads = [threading.Thread(target=add, args=(n,)) for n in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(queued(hr)) == 20


def test_queue_is_unchanged_after_an_error(hr):
    enqueue(hr, "w1:p1")
    with pytest.raises(ZeroDivisionError), hr.queue() as pending:
        pending.clear()
        1 / 0
    assert queued(hr) == {"w1:p1": False}


def test_each_herdr_server_has_its_own_queue(hr, monkeypatch, home):
    monkeypatch.setenv("HERDR_SOCKET_PATH", "/other/herdr.sock")
    loader = importlib.machinery.SourceFileLoader("other", str(SCRIPT))
    other = importlib.util.module_from_spec(importlib.util.spec_from_loader("other", loader))
    monkeypatch.setitem(sys.modules, "other", other)
    loader.exec_module(other)
    enqueue(hr, "w1:p1")
    assert queued(other) == {}


# --- the watcher ---


def set_status(herdr, pane, status):
    return lambda: herdr.panes[pane].update(status=status)


def test_watcher_restarts_once_the_agent_is_done(hr, herdr, clock, capsys):
    herdr.add(status="working")
    clock.after(100, set_status(herdr, "w1:p1", "done"))
    clock.after(50, lambda: herdr.typed.append(herdr.labels["w1:p1"]))
    enqueue(hr, "w1:p1")
    hr.watch()
    assert herdr.typed[0] == "claude ↻ queued"
    assert herdr.killed == ["w1:p1"]
    assert 100 < clock.now - NOW < 110
    assert queued(hr) == {} and herdr.labels["w1:p1"] is None
    assert herdr.notifications == [("title w1:p1: finished", "Restarted on the new version")]
    assert "restarted" in capsys.readouterr().out


def test_watcher_ignores_a_short_pause(hr, herdr, clock):
    herdr.add(status="working")
    clock.after(10, set_status(herdr, "w1:p1", "idle"))
    clock.after(11.9, set_status(herdr, "w1:p1", "working"))
    clock.after(60, set_status(herdr, "w1:p1", "idle"))
    enqueue(hr, "w1:p1")
    hr.watch()
    assert clock.now - NOW > 60


def test_watcher_does_not_notify_about_agents_already_seen(hr, herdr):
    herdr.add(status="idle")
    enqueue(hr, "w1:p1")
    hr.watch()
    assert herdr.killed and not herdr.notifications


@pytest.mark.parametrize("change", [lambda h: h.panes.clear(), lambda h: h.panes["w1:p1"].update(started=NEW)], ids=["closed", "updated by hand"])
def test_watcher_drops_agents_that_no_longer_need_it(hr, herdr, clock, change):
    herdr.add(status="working")
    clock.after(10, lambda: change(herdr))
    enqueue(hr, "w1:p1")
    hr.watch()
    assert queued(hr) == {} and not herdr.killed


def test_watcher_survives_a_pane_closing_mid_check(hr, herdr, clock):
    herdr.add("w1:p1", status="working")
    herdr.add("w1:p2", status="working")

    def close(args):
        if args[2] == "w1:p1":
            herdr.panes.pop("w1:p1", None)

    herdr.on["pane report-metadata"] = close
    clock.after(10, set_status(herdr, "w1:p2", "idle"))
    enqueue(hr, "w1:p1", "w1:p2")
    hr.watch()
    assert herdr.killed == ["w1:p2"]


@pytest.mark.parametrize("status", ["done", "blocked"])
def test_watcher_survives_failing_notifications(hr, herdr, status):
    herdr.add("w1:p1", status="done")
    herdr.add("w1:p2")
    herdr.next = {"status": status}

    def fail(args):
        raise RuntimeError("no client attached")

    herdr.on["notification show"] = fail
    enqueue(hr, "w1:p1", "w1:p2")
    hr.watch()
    assert herdr.killed == ["w1:p1", "w1:p2"] and queued(hr) == {}


def test_watcher_reports_a_restart_that_needs_attention(hr, herdr, capsys):
    herdr.add(ignores_sigterm=True)
    enqueue(hr, "w1:p1")
    hr.watch()
    assert queued(hr) == {}
    assert "did not exit" in herdr.notifications[0][1]
    assert "failed" in capsys.readouterr().out


def test_cancel_applies_to_the_round_in_progress(hr, herdr, monkeypatch):
    herdr.add("w1:p1")
    herdr.add("w1:p2")
    herdr.on["pane run"] = lambda args: run(hr, monkeypatch, "--cancel")
    enqueue(hr, "w1:p1", "w1:p2")
    hr.watch()
    assert herdr.killed == ["w1:p1"]


def test_requeued_agent_must_be_free_twice_again(hr, herdr, clock):
    herdr.add("w1:p1")
    herdr.add("w1:p2", status="working")
    enqueue(hr, "w1:p1", include_current=True)
    enqueue(hr, "w1:p2")
    requeued_at = []

    def requeue():
        requeued_at.append(clock.now)
        enqueue(hr, "w1:p1", include_current=True)

    clock.after(30, requeue)
    herdr.on["pane run"] = lambda args: requeued_at and args[2] == "w1:p1" and requeued_at.append(clock.now)
    clock.after(60, set_status(herdr, "w1:p2", "idle"))
    hr.watch()
    assert herdr.killed.count("w1:p1") == 2
    assert requeued_at[1] - requeued_at[0] >= hr.POLL_INTERVAL


def test_watcher_rides_out_a_short_herdr_outage(hr, herdr, clock):
    herdr.add(status="working")

    def flaky(args):
        if 10 < clock.now - NOW < 40:
            raise RuntimeError("connection refused")

    herdr.on["agent get"] = flaky
    clock.after(50, set_status(herdr, "w1:p1", "idle"))
    enqueue(hr, "w1:p1")
    hr.watch()
    assert herdr.killed == ["w1:p1"]


def test_watcher_rides_out_an_outage_that_starts_mid_check(hr, herdr, clock):
    herdr.add(status="idle")

    def fail_once(args):
        del herdr.on["agent get"]
        raise RuntimeError("connection refused")

    herdr.on["agent get"] = fail_once
    enqueue(hr, "w1:p1")
    hr.watch()
    assert herdr.killed == ["w1:p1"]


def test_watcher_gives_up_when_herdr_stays_down(hr, herdr, clock):
    def down(args):
        raise RuntimeError("connection refused")

    herdr.on["agent get"] = down
    enqueue(hr, "w1:p1")
    hr.watch()
    assert clock.now - NOW < 120 and queued(hr) == {}


def test_second_watcher_waits_for_the_first(hr, herdr):
    herdr.add()
    enqueue(hr, "w1:p1")
    with hr.locked("watch"):
        second = threading.Thread(target=hr.watch)
        second.start()
        second.join(0.3)
        assert second.is_alive() and not herdr.killed
    second.join(5)
    assert not second.is_alive() and herdr.killed == ["w1:p1"]


# --- the command line ---


def test_main_restarts_outdated_agents_only(hr, herdr, monkeypatch, capsys):
    herdr.add("w1:p1")
    herdr.add("w1:p2", started=NEW)
    herdr.add("w1:p3", status="working")
    assert not run(hr, monkeypatch)
    assert herdr.killed == ["w1:p1"] and queued(hr) == {}
    lines = capsys.readouterr().out.splitlines()
    assert [line[0] for line in lines] == ["✓", "-", "-"]
    assert "skipped: up to date" in lines[1] and "skipped: working" in lines[2]


def test_main_queues_only_busy_outdated_agents(hr, herdr, monkeypatch, capsys):
    started = []
    monkeypatch.setattr(hr, "start_watcher", lambda: started.append(1))
    herdr.add("w1:p1", status="working")
    herdr.add("w1:p2", started=NEW, status="working")
    herdr.add("w1:p3", kind="codex")
    run(hr, monkeypatch, "-q")
    assert queued(hr) == {"w1:p1": False} and started
    assert "1 will restart when free" in capsys.readouterr().out


@pytest.mark.parametrize("flags", [("-n", "-q", "-a"), ("-n", "-u"), ("-nqau",)])
def test_dry_run_has_no_side_effects(hr, herdr, monkeypatch, flags):
    monkeypatch.setattr(hr, "start_watcher", lambda: pytest.fail("started a watcher"))
    hr.HARNESSES["claude"].upgrade = ["false"]
    herdr.add("w1:p1")
    herdr.add("w1:p2", status="working")
    assert not run(hr, monkeypatch, *flags)
    assert not herdr.killed and queued(hr) == {}


def test_main_limited_to_given_panes(hr, herdr, monkeypatch):
    herdr.add("w1:p1")
    herdr.add("w1:p2")
    run(hr, monkeypatch, "w1:p2")
    assert herdr.killed == ["w1:p2"]


def test_main_rejects_unknown_panes(hr, herdr, monkeypatch):
    herdr.add("w1:p1")
    with pytest.raises(SystemExit, match="no agent in w9:p9"):
        run(hr, monkeypatch, "w1:p1", "w9:p9")
    assert not herdr.killed


def test_main_without_agents(hr, herdr, monkeypatch):
    assert not run(hr, monkeypatch, "-u", "-q")


def test_main_when_herdr_is_not_running(hr, clock, monkeypatch):
    with pytest.raises(SystemExit, match="can't list agents"):  # /nonexistent/herdr
        run(hr, monkeypatch)


def test_one_failure_does_not_stop_the_others(hr, herdr, monkeypatch, capsys):
    herdr.add("w1:p1", ignores_sigterm=True)
    herdr.add("w1:p2")
    assert run(hr, monkeypatch)
    assert [line[0] for line in capsys.readouterr().out.splitlines()] == ["✗", "✓"]


def test_upgrade_runs_once_per_harness_in_use(hr, herdr, monkeypatch, home):
    for kind in hr.HARNESSES:
        hr.HARNESSES[kind].upgrade = ["sh", "-c", f"echo {kind} >> {home}/upgrades"]
    herdr.add("w1:p1", started=NEW)
    herdr.add("w1:p2", started=NEW)
    herdr.add("w1:p3", kind="codex")
    assert not run(hr, monkeypatch, "-u")
    assert (home / "upgrades").read_text() == "claude\n"


@pytest.mark.parametrize("command", [["false"], ["/nonexistent/brew", "upgrade"]], ids=["fails", "missing"])
def test_failed_upgrade_still_restarts_outdated_agents(hr, herdr, monkeypatch, capsys, command):
    hr.HARNESSES["claude"].upgrade = command
    herdr.add()
    assert run(hr, monkeypatch, "-u")
    assert "upgrading claude failed" in capsys.readouterr().out
    assert herdr.killed == ["w1:p1"]


def test_cancel(hr, herdr, monkeypatch, capsys):
    herdr.add(status="working")
    enqueue(hr, "w1:p1", "w1:closed")
    herdr.labels["w1:p1"] = "claude ↻ queued"
    assert not run(hr, monkeypatch, "--cancel")
    assert queued(hr) == {} and herdr.labels["w1:p1"] is None
    assert "cancelled 2" in capsys.readouterr().out


# --- real processes ---


def test_start_time_and_ancestry_of_real_processes(hr):
    child = subprocess.Popen(["sleep", "30"])
    try:
        assert abs(hr.started_at(child.pid) - time.time()) < 5
        assert hr.is_ancestor(os.getpid()) and hr.is_ancestor(os.getppid())
        assert not hr.is_ancestor(child.pid)
    finally:
        child.kill()
        child.wait()


def test_background_shell_is_recognised(hr):
    def agent(child):
        return subprocess.Popen(["sh", "-c", f"{child} & echo; wait"], stdout=subprocess.PIPE, start_new_session=True)

    busy = agent("sh -c ': /home/me/.claude/shell-snapshots/snapshot-zsh-1.sh; sleep 30; :'")
    calm = agent("sleep 30")
    try:
        busy.stdout.readline(), calm.stdout.readline()
        assert hr.has_background_shell(busy.pid)
        assert not hr.has_background_shell(calm.pid)
    finally:
        for process in (busy, calm):
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()


FAKE_HERDR = """\
#!{python}
# One pane, w1:p1, whose agent is a real `sleep` process named claude.
import json, os, subprocess, sys
state_file = {state!r}
state = json.load(open(state_file))
command = " ".join(sys.argv[1:3])
alive = subprocess.run(["ps", "-o", "stat=", "-p", str(state["pid"])], capture_output=True, text=True).stdout.strip()
alive = alive and not alive.startswith("Z")
agent = {{"agent": "claude", "agent_status": state["status"], "pane_id": "w1:p1", "agent_session": {{"kind": "id", "value": "s1"}}}}
if command == "agent list":
    result = {{"agents": [agent] if alive else []}}
elif command == "agent get" and alive:
    result = {{"agent": agent}}
elif command == "agent read":
    sys.exit(print({screen!r}))
elif command == "pane process-info":
    process = {{"pid": state["pid"], "argv0": "claude", "argv": ["claude", "--model", "haiku"]}}
    result = {{"process_info": {{"foreground_process_group_id": state["pid"] if alive else 1, "foreground_processes": [process] if alive else [], "shell_pid": 1}}}}
elif command == "pane run":
    new = subprocess.Popen(["claude", "60"], executable="/bin/sleep", start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    state.update(pid=new.pid, ran=sys.argv[4])
    json.dump(state, open(state_file, "w"))
    result = {{}}
elif command in ("pane report-metadata", "notification show"):
    result = {{}}
else:
    sys.exit(json.dumps({{"error": {{"code": "agent_not_found", "message": "not found"}}}}))
print(json.dumps({{"result": result}}))
"""


def test_queueing_end_to_end(home, transcript):
    """The real command and its detached watcher, with a fake herdr executable and real signals."""
    transcript()
    state_file = home / "state.json"
    fake = executable(home / "bin/herdr", FAKE_HERDR.format(python=sys.executable, state=str(state_file), screen=claude_screen()))
    os.utime(home / "bin/claude", (time.time() + 5,) * 2)  # so the agent below predates the install
    old = subprocess.Popen(["claude", "60"], executable="/bin/sleep")
    threading.Thread(target=old.wait, daemon=True).start()
    env = {"HOME": str(home), "PATH": f"{home}/bin:/usr/bin:/bin", "HERDR_BIN_PATH": str(fake), "HERDR_SOCKET_PATH": "/test/herdr.sock"}

    def state(**changes):
        data = json.loads(state_file.read_text()) | changes if state_file.exists() else changes
        if changes:
            state_file.write_text(json.dumps(data))
        return data

    def command(*args):
        return subprocess.run([sys.executable, "-B", str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=20)

    state(pid=old.pid, status="working")
    try:
        result = command("-q")
        assert result.returncode == 0, result.stderr
        assert "queued: working" in result.stdout
        time.sleep(1)
        assert old.poll() is None
        state(status="idle")
        deadline = time.time() + 15
        while "ran" not in state() and time.time() < deadline:
            time.sleep(0.2)
        log = (home / ".local/state/herdr-refresh/test-herdr-sock.log").read_text()
        assert state().get("ran") == "claude --model haiku --resume s1", log
        assert old.poll() == -signal.SIGTERM
    finally:
        command("--cancel")
        for pid in {old.pid, state()["pid"]}:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


# --- the installed harnesses still look the way the script expects ---


@pytest.mark.parametrize("kind", ["claude", "pi"])
def test_flags_named_in_the_script_exist(monkeypatch, kind):
    if not shutil.which(kind):
        pytest.skip(f"{kind} is not installed")
    hr = load(monkeypatch, Path.home(), REAL_PATH)
    harness, arity = hr.HARNESSES[kind], hr.flag_arity(kind)
    assert arity[harness.resume] in ("one", "optional")
    assert {f for f in harness.drop | harness.refuse if f.startswith("-")} <= arity.keys()
