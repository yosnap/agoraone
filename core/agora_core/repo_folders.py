"""Local folder of a GitHub repository («owner/name»), one place for everything that needs the real copy on this computer
(«Notas en repositorios», «Abrir en VS Code» of an alert of Central). The user may choose it in Ajustes (kept in AgoraOne's own
settings, never in Hermes); without that choice the copy Orca already has is the fallback. A folder is validated when it is
saved (absolute, a git repository whose `origin` is that very repository) and again each time it is used."""

import json
import os
import re
import sqlite3
import subprocess

from . import orca_launch, system_words
from .central import github_repo
from .github_issues import REPO

SETTING = "central.repo_folders"
WHERE = "Ajustes › Alertas de Central"
_SSH_URL = re.compile(r"ssh://(?:[^@/]+@)?(?:www\.)?github\.com(?::\d+)?/(.+)")
_HTTPS_URL = re.compile(r"https://(?:[^@/]+@)?(?:www\.)?github\.com/(.+)")


class FolderError(ValueError):
    pass


def _key(repo: str) -> str:
    return repo.casefold()


def saved(connection: sqlite3.Connection) -> dict[str, str]:
    """{«owner/name» in lower case: folder} as the user chose them."""
    row = connection.execute("SELECT value FROM setting WHERE key = ?", (SETTING,)).fetchone()
    try:
        found = json.loads(row["value"]) if row else {}
    except ValueError:
        found = {}
    return {k: v for k, v in found.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(found, dict) else {}


def _store(connection: sqlite3.Connection, folders: dict[str, str]) -> None:
    connection.execute("INSERT INTO setting (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (SETTING, json.dumps(folders)))
    connection.commit()


def _origin(url: str) -> str | None:
    """«owner/name» of a GitHub remote (https, ssh:// or git@github.com:), or None for any other server."""
    url = url.strip()
    for pattern in (_SSH_URL, _HTTPS_URL):
        found = pattern.fullmatch(url)
        if found:
            url = f"https://github.com/{found[1]}"
            break
    return github_repo(url)


def _repository(path: str) -> str:
    """The real path when it is an absolute folder that holds a git repository; FolderError otherwise."""
    if not isinstance(path, str) or not os.path.isabs(path):
        raise FolderError("La ruta tiene que ser absoluta.")
    real = os.path.realpath(path)
    if not os.path.isdir(real):
        raise FolderError("La carpeta no existe o no es una carpeta.")
    if not os.path.exists(os.path.join(real, ".git")):
        raise FolderError("La carpeta no es un repositorio de git (no tiene .git).")
    return real


def _check_origin(repo: str, real: str, runner) -> None:
    """`origin` of the repository at `real` must be `repo`. `git` runs without a shell, with a list of arguments and a timeout."""
    try:
        done = runner(["git", "-C", real, "config", "--get", "remote.origin.url"], encoding="utf-8", capture_output=True, timeout=15, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        raise FolderError("No pude ejecutar git para comprobar la carpeta.") from None
    remote = (done.stdout or "").strip()
    if done.returncode != 0 or not remote:
        raise FolderError("La carpeta no tiene un remoto «origin»: no puedo saber de qué repositorio es.")
    if (_origin(remote) or "").casefold() != repo.casefold():
        raise FolderError(f"El remoto «origin» de esa carpeta no es {repo}.")


def validate(repo: str, path: str, runner=subprocess.run) -> str:
    """The real path of `path` once it is proven to be the local copy of `repo`: absolute, existing, with `.git` and with
    `origin` pointing at that repository (https or ssh)."""
    if not REPO.fullmatch(repo or ""):
        raise FolderError("Repositorio no válido.")
    real = _repository(path)
    _check_origin(repo, real, runner)
    return real


def save(connection: sqlite3.Connection, repo: str, path: str, runner=subprocess.run) -> str:
    real = validate(repo, path, runner)
    _store(connection, {**saved(connection), _key(repo): real})
    return real


def remove(connection: sqlite3.Connection, repo: str) -> None:
    folders = saved(connection)
    if folders.pop(_key(repo or ""), None) is not None:
        _store(connection, folders)


def _from_orca(repo: str, runner, git) -> str | None:
    found = orca_launch.projects(runner).get(_key(repo))
    paths = orca_launch.repo_paths(runner) if found else {}
    for ident in (found or {}).get("repoIds") or []:
        try:
            return validate(repo, paths.get(ident) or "", git)
        except FolderError:
            continue
    return None


def resolve(connection: sqlite3.Connection, repo: str, runner=subprocess.run, git=subprocess.run) -> str:
    """The real folder of the local copy of `repo`: the one chosen in Ajustes first, Orca's as a fallback. The folder is checked
    again here, whichever of the two it comes from (it exists, has `.git` and its `origin` is still `repo`); one that no longer
    matches is not used (`runner` talks to Orca, `git` checks the remote). FolderError says what to do when there is none."""
    chosen = saved(connection).get(_key(repo))
    stale = False
    if chosen:
        try:
            return validate(repo, chosen, git)
        except FolderError:
            stale = True
    try:
        found = _from_orca(repo, runner, git)
    except orca_launch.OrcaError as error:
        found, problem = None, str(error)
    else:
        problem = f"El repositorio {repo} aún no está en Orca."
    if found:
        return found
    if stale:
        raise FolderError(f"La carpeta que elegiste para {repo} ya no existe o ya no es un repositorio en {system_words.HERE}: elígela de nuevo en {WHERE}.")
    raise FolderError(f"{problem} Elige la carpeta de {repo} en {WHERE}.")


def listing(connection: sqlite3.Connection, repos: dict) -> list[dict]:
    """For the settings screen: each repository of the Central projects, its projects and the folder chosen (None when none)."""
    by_repo: dict[str, dict] = {}
    for (client, project), repo in sorted(repos.items(), key=lambda item: (item[1].casefold(), item[0])):
        by_repo.setdefault(_key(repo), {"repo": repo, "projects": []})["projects"].append(f"{client} · {project}" if client else project)
    folders = saved(connection)
    return [{**entry, "path": folders.get(key)} for key, entry in by_repo.items()]
