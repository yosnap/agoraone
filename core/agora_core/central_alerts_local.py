"""Alert of Central handed by hand to something that lives on this Mac, without Orca: an issue of the project's repository
(the user's own `gh`) or the project's folder in VS Code. Both run only after the user pressed the button on the screen, over
the errand frozen with its fingerprint; the phone never takes part. Nothing here starts an agent."""

import os
import shutil
import sqlite3
import subprocess

from . import central_alerts_approve as approve, github_issues, repo_folders

NO_CODE = "No encuentro «code» (VS Code) en este equipo: instálalo o actívalo desde la paleta con «Shell Command: Install 'code' command»."


def code_binary() -> str | None:
    windows = [os.path.join(os.environ.get(k, ""), "Programs", "Microsoft VS Code", "bin", "code.cmd") for k in ("LOCALAPPDATA",) if os.environ.get(k)]
    return shutil.which("code") or next((p for p in ("/opt/homebrew/bin/code", "/usr/local/bin/code", "/usr/bin/code",
                                                      "/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code", *windows) if os.path.exists(p)), None)


def _copy(text: str, runner) -> bool:
    """The errand to the clipboard with the system's own tool, never through a shell; False when there is none."""
    for argv in (["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"], ["clip"]):
        found = shutil.which(argv[0])
        if not found:
            continue
        try:
            return runner([found, *argv[1:]], input=text, encoding="utf-8", capture_output=True, timeout=10).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False
    return False


def _issue(errand: dict, runner) -> dict:
    url = github_issues.create({"repo": errand["repo"], "title": errand["subject"][:github_issues.TITLE_CHARS], "body": errand["body"][:github_issues.BODY_CHARS]}, runner)
    return {"mode": "issue", "bot": "Crear issue", "project": errand["project"], "url": url, "message": f"Issue creada en {errand['repo']}."}


def _vscode(connection: sqlite3.Connection, errand: dict, runner) -> dict:
    code = code_binary()
    if not code:
        raise approve.ApprovalError(NO_CODE)
    _, folder = _folder(connection, errand, runner)
    copied = _copy(errand["body"], runner)
    try:
        opened = runner([code, folder], capture_output=True, timeout=20)  # argument list, no shell
    except (OSError, subprocess.SubprocessError):
        raise approve.ApprovalError("VS Code no se pudo abrir.") from None
    if getattr(opened, "returncode", 0) != 0:
        raise approve.ApprovalError("VS Code no se pudo abrir: «code» terminó con error.")
    return {"mode": "vscode", "bot": "VS Code", "project": errand["project"], "copied": copied,
            "message": "Abierto en VS Code; el encargo está en el portapapeles." if copied else "Abierto en VS Code; no pude copiar el encargo: cópialo desde la vista previa."}


def _folder(connection: sqlite3.Connection, errand: dict, runner) -> tuple[str, str]:
    """The project's real local copy: the folder chosen in Ajustes, or the one Orca has as a fallback."""
    try:
        return errand["repo"], repo_folders.resolve(connection, errand["repo"], runner)
    except repo_folders.FolderError as error:
        raise approve.ApprovalError(str(error)) from None


def run(connection: sqlite3.Connection, key: str, kind: str, errand: dict, runner) -> dict:
    """Runs the frozen local way once. Nothing started before a failure can be retried blindly: a failed issue is marked, a
    missing `code` or folder leaves it ready."""
    try:
        done = _issue(errand, runner) if errand["mode"] == "issue" else _vscode(connection, errand, runner)
    except github_issues.IssueError as error:
        approve._finish(connection, key, kind, "failed", str(error)[:200], "failed")
        raise approve.ApprovalError(str(error)) from None
    except approve.ApprovalError as error:
        approve._finish(connection, key, kind, "ready", str(error)[:200], "failed")
        raise
    approve._finish(connection, key, kind, "sent", None, "done")
    return done
