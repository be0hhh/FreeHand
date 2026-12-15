"""Slash commands that are messages: the person's own, the project's (when trusted), skills, /init and /review."""
from __future__ import annotations

import io
from rich.console import Console

from freehand import hooks, session, ui, usercommands
from freehand.runtime import agent as rt, auth


def test_commands_come_from_files_skills_and_freehand_and_expand_with_their_arguments(tmp_path, isolated_home):
    mine = auth.home() / "commands"
    mine.mkdir(parents=True)
    (mine / "fix-issue.md").write_text("---\ndescription: fix a GitHub issue\n---\nFix issue $ARGUMENTS, with a test.")
    (mine / "Bad Name.md").write_text("ignored")
    project = tmp_path / "proj"
    (project / ".freehand" / "commands").mkdir(parents=True)
    (project / ".freehand" / "commands" / "fix-issue.md").write_text("# The project's own\nFix it the project's way.")
    (project / ".agents" / "skills" / "deploy").mkdir(parents=True)
    (project / ".agents" / "skills" / "deploy" / "SKILL.md").write_text(
        "---\nname: deploy\ndescription: ship it\n---\nsteps")

    names = {c["name"]: c for c in usercommands.available(project, project=True, taken=["/review"])}
    assert set(names) == {"init", "fix-issue", "deploy"}                     # /review is taken; a bad name is not
    assert names["fix-issue"]["description"] == "The project's own"          # the project's replaces the person's
    expected = "# The project's own\nFix it the project's way.\n\n42"
    assert usercommands.expand(project, "/fix-issue 42", project=True) == expected
    assert usercommands.expand(project, "/fix-issue 42", project=False) == "Fix issue 42, with a test."
    assert "deploy/SKILL.md first" in usercommands.expand(project, "/deploy staging", project=True)
    assert usercommands.expand(project, "/deploy", project=False) is None   # an untrusted folder's skills stay out
    assert usercommands.expand(project, "/init", project=False).startswith("Look through this repository")
    assert "Do not change any file." in usercommands.expand(project, "/review", project=False)
    assert usercommands.expand(project, "/nothing here", project=False) is None


def test_run_headless_uses_session_workdir_for_hooks_renderer_and_commands(tmp_path, isolated_home, monkeypatch):
    project = tmp_path / "proj"
    (project / ".freehand" / "commands").mkdir(parents=True)
    (project / ".freehand" / "commands" / "greet.md").write_text("Say hello to $ARGUMENTS", encoding="utf-8")
    session.set_trust(project, True)
    session_dir = session.create(project, interactive=False)
    seen: dict[str, object] = {}
    monkeypatch.setattr(hooks, "attach", lambda ag, sdir, wd: seen.setdefault("hook_cwd", wd))
    monkeypatch.setattr(session, "credentials_problem", lambda cfg: None)
    monkeypatch.setattr(
        rt.Agent,
        "submit",
        lambda self, text, images=None, **_: (seen.setdefault("submitted", text), ("replied", "ok"))[1],
    )
    rc, summary = ui.run_headless(session_dir, console=Console(file=io.StringIO()), message="/greet world")
    assert rc == 0 and summary == "ok"
    assert seen["hook_cwd"] == project
    assert seen["submitted"] == "Say hello to world"


def test_shortcut_respects_trust_and_never_chooses_between_conflicting_files(tmp_path, isolated_home):
    from types import SimpleNamespace
    project = tmp_path / "project"
    commands = project / ".freehand" / "commands"
    commands.mkdir(parents=True)
    body = "---\nshortcut: shift-tab\n---\nExplain $ARGUMENTS"
    (commands / "explain.md").write_text(body)
    (commands / "clear.md").write_text(body)  # /clear is already an alias for /new
    app = SimpleNamespace(cwd=project, trusted=lambda: False)
    assert ui.Interactive.shortcut(app) is None
    app.trusted = lambda: True
    assert ui.Interactive.shortcut(app)["name"] == "explain"
    (commands / "another.md").write_text(body)
    assert ui.Interactive.shortcut(app) is None


def test_shortcut_on_cli_resume_uses_the_session_folder_not_the_launch_folder(tmp_path, monkeypatch):
    launch, saved = tmp_path / "launch", tmp_path / "saved"
    for folder in (launch, saved):
        commands = folder / ".freehand" / "commands"
        commands.mkdir(parents=True)
        (commands / "explain.md").write_text("---\nshortcut: shift-tab\n---\n" + folder.name)
    session.set_trust(saved, True)
    d = session.create(saved, interactive=True)
    attached = []
    monkeypatch.setattr(hooks, "attach", lambda ag, sdir, wd: attached.append(wd))
    app = ui.Interactive(d, launch, console=Console(file=io.StringIO()))
    assert app.cwd == saved and attached == [saved]
    assert app.shortcut()["path"] == str(saved / ".freehand" / "commands" / "explain.md")
    saved.rename(tmp_path / "moved")
    app = ui.Interactive(d, launch, console=Console(file=io.StringIO()))
    assert app.cwd == saved and app.shortcut() is None


def test_shortcut_resume_missing_trusted_folder_does_not_switch_chat(tmp_path, monkeypatch):
    current, missing = tmp_path / "current", tmp_path / "gone"
    commands = current / ".freehand" / "commands"
    commands.mkdir(parents=True)
    (commands / "explain.md").write_text("---\nshortcut: shift-tab\n---\nNot trusted")
    missing.mkdir()
    session.set_trust(missing, True)
    other = session.create(missing, interactive=True)
    missing.rmdir()
    here = session.create(current, interactive=True)
    buf = io.StringIO()
    app = ui.Interactive(here, current, console=Console(file=buf))
    monkeypatch.setattr(session, "all_sessions", lambda: [session.info(other)])
    picks = iter([("all", None), 0])
    monkeypatch.setattr(app, "select", lambda *a, **kw: next(picks))
    app.resume()
    assert "session folder is unavailable" in buf.getvalue()
    assert app.dir == here and app.cwd == current and not app.trusted() and app.shortcut() is None
