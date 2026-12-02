"""The local folder of a repository chosen in Ajustes: validated when saved and when used, ahead of Orca, and shared by
«Abrir en VS Code» and «Notas en repositorios»."""

import subprocess

import pytest
from alerts_support import Central, Orca, alert, prepare
from fastapi.testclient import TestClient

from agora_core import central_alerts_approve as approval, central_alerts_assign as assigning, central_alerts_local as local, central_alerts_watch as watch
from agora_core import fiscal, github_issues, orca_launch, repo_folders, repo_notes
from agora_core.app import SECRET_HEADER, create_app
from agora_core.db import DB_NAME, connect, migrate
from agora_core.keystore import MemoryStore
from agora_core.settings import load_settings
from test_orca_launch import SNAPSHOT

TOKEN = "a" * 64


def make_repo(path, remote: str | None):
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    if remote:
        subprocess.run(["git", "-C", str(path), "remote", "add", "origin", remote], check=True)
    return path


@pytest.fixture
def database(tmp_path):
    connection = connect(tmp_path / DB_NAME)
    migrate(connection)
    yield connection
    connection.close()


@pytest.mark.parametrize("remote", ["https://github.com/ejemplo/web.git", "https://github.com/Ejemplo/Web", "git@github.com:ejemplo/web.git",
                                    "ssh://git@github.com/ejemplo/web.git", "https://usuario@github.com/ejemplo/web.git"])
def test_a_folder_whose_origin_is_that_repository_is_valid_over_https_and_ssh(tmp_path, remote):
    folder = make_repo(tmp_path / "web", remote)
    assert repo_folders.validate("ejemplo/web", str(folder)) == str(folder.resolve())


def test_invalid_folders_are_refused_with_a_clear_error(tmp_path):
    folder = make_repo(tmp_path / "web", "https://github.com/ejemplo/web.git")
    with pytest.raises(repo_folders.FolderError, match="absoluta"):
        repo_folders.validate("ejemplo/web", "web")
    with pytest.raises(repo_folders.FolderError, match="no existe"):
        repo_folders.validate("ejemplo/web", str(tmp_path / "nada"))
    plain = tmp_path / "plana"
    plain.mkdir()
    with pytest.raises(repo_folders.FolderError, match=r"\.git"):
        repo_folders.validate("ejemplo/web", str(plain))
    with pytest.raises(repo_folders.FolderError, match="no es ejemplo/otra"):
        repo_folders.validate("ejemplo/otra", str(folder))
    other = make_repo(tmp_path / "otro", "https://gitlab.com/ejemplo/web.git")
    with pytest.raises(repo_folders.FolderError, match="no es ejemplo/web"):
        repo_folders.validate("ejemplo/web", str(other))
    without = make_repo(tmp_path / "sin", None)
    with pytest.raises(repo_folders.FolderError, match="origin"):
        repo_folders.validate("ejemplo/web", str(without))


def test_git_runs_with_an_argument_list_and_no_shell(tmp_path):
    folder = make_repo(tmp_path / "web", "https://github.com/ejemplo/web.git")
    calls = []

    def runner(argv, **kwargs):
        calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, "git@github.com:ejemplo/web.git\n", "")

    repo_folders.validate("ejemplo/web", str(folder), runner)
    assert calls[0][0] == ["git", "-C", str(folder.resolve()), "config", "--get", "remote.origin.url"] and not calls[0][1].get("shell")


def test_nothing_is_saved_when_the_folder_is_refused_and_it_can_be_removed(database, tmp_path):
    folder = make_repo(tmp_path / "web", "https://github.com/ejemplo/web.git")
    with pytest.raises(repo_folders.FolderError):
        repo_folders.save(database, "ejemplo/otra", str(folder))
    assert repo_folders.saved(database) == {}
    repo_folders.save(database, "Ejemplo/Web", str(folder))
    assert repo_folders.saved(database) == {"ejemplo/web": str(folder.resolve())}
    repo_folders.remove(database, "ejemplo/WEB")
    assert repo_folders.saved(database) == {}


def orca_with(monkeypatch, path):
    monkeypatch.setattr(orca_launch, "projects", lambda runner=None, fresh=False: {"ejemplo/web": {"id": "github:ejemplo/web", "name": "Web", "repoIds": ["r1"]}})
    monkeypatch.setattr(orca_launch, "repo_paths", lambda runner=None: {"r1": str(path)})


def no_orca(monkeypatch):
    def fail(runner=None, fresh=False):
        raise orca_launch.OrcaError("Orca no está instalado.")
    monkeypatch.setattr(orca_launch, "projects", fail)


def test_the_setting_wins_over_orca_and_orca_is_the_fallback(database, tmp_path, monkeypatch):
    chosen = make_repo(tmp_path / "elegida", "https://github.com/ejemplo/web.git")
    from_orca = make_repo(tmp_path / "orca", "https://github.com/ejemplo/web.git")
    orca_with(monkeypatch, from_orca)
    assert repo_folders.resolve(database, "ejemplo/web") == str(from_orca.resolve())
    repo_folders.save(database, "ejemplo/web", str(chosen))
    assert repo_folders.resolve(database, "ejemplo/web") == str(chosen.resolve())


def test_the_folder_is_checked_again_each_time_it_is_used(database, tmp_path, monkeypatch):
    chosen = make_repo(tmp_path / "elegida", "https://github.com/ejemplo/web.git")
    repo_folders.save(database, "ejemplo/web", str(chosen))
    no_orca(monkeypatch)
    subprocess.run(["rm", "-rf", str(chosen / ".git")], check=True)
    with pytest.raises(repo_folders.FolderError, match="elígela de nuevo"):
        repo_folders.resolve(database, "ejemplo/web")


def test_a_remote_changed_after_saving_stops_the_folder_from_being_used(database, tmp_path, monkeypatch):
    chosen = make_repo(tmp_path / "elegida", "https://github.com/ejemplo/web.git")
    repo_folders.save(database, "ejemplo/web", str(chosen))
    no_orca(monkeypatch)
    subprocess.run(["git", "-C", str(chosen), "remote", "set-url", "origin", "https://github.com/ejemplo/otra.git"], check=True)
    with pytest.raises(repo_folders.FolderError, match="elígela de nuevo"):
        repo_folders.resolve(database, "ejemplo/web")
    from_orca = make_repo(tmp_path / "orca", "https://github.com/ejemplo/web.git")
    orca_with(monkeypatch, from_orca)
    assert repo_folders.resolve(database, "ejemplo/web") == str(from_orca.resolve())


def test_orca_folder_with_a_different_remote_is_not_used(database, tmp_path, monkeypatch):
    from_orca = make_repo(tmp_path / "orca", "https://github.com/ejemplo/otra.git")
    orca_with(monkeypatch, from_orca)
    with pytest.raises(repo_folders.FolderError, match="Ajustes"):
        repo_folders.resolve(database, "ejemplo/web")


def test_without_setting_or_orca_the_error_says_to_choose_it_in_ajustes(database, monkeypatch):
    no_orca(monkeypatch)
    with pytest.raises(repo_folders.FolderError, match="Ajustes"):
        repo_folders.resolve(database, "ejemplo/web")


def test_vscode_opens_the_chosen_folder_without_orca_and_without_a_shell(database, tmp_path, monkeypatch):
    orca = prepare(database, monkeypatch, Central([alert(key="ssl-soon-x", kind="ssl", level="warning")]), bots={})
    shown = assigning.assign(database, object(), "ssl-soon-x", "vscode", orca)
    chosen = make_repo(tmp_path / "elegida", "https://github.com/ejemplo/web.git")
    repo_folders.save(database, "ejemplo/web", str(chosen))
    no_orca(monkeypatch)
    monkeypatch.setattr(local, "code_binary", lambda: "/usr/bin/code")
    monkeypatch.setattr(local, "_copy", lambda text, runner: True)
    calls = []

    def runner(argv, **kwargs):
        calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, "", "")

    approval.approve(database, "ssl-soon-x", None, "screen", runner, seen=shown["fingerprint"])
    assert calls[0][0] == ["/usr/bin/code", str(chosen.resolve())] and not calls[0][1].get("shell")


def test_vscode_without_any_folder_tells_to_choose_it_in_ajustes(database, monkeypatch):
    orca = prepare(database, monkeypatch, Central([alert(key="ssl-soon-x", kind="ssl", level="warning")]), bots={})
    shown = assigning.assign(database, object(), "ssl-soon-x", "vscode", orca)
    no_orca(monkeypatch)
    monkeypatch.setattr(local, "code_binary", lambda: "/usr/bin/code")
    with pytest.raises(approval.ApprovalError, match="Ajustes"):
        approval.approve(database, "ssl-soon-x", None, "screen", lambda *a, **k: None, seen=shown["fingerprint"])
    assert database.execute("SELECT state FROM central_alert_watch WHERE key = 'ssl-soon-x'").fetchone()[0] == "ready"


def test_the_notes_use_the_chosen_folder_and_keep_working_with_orca(database, tmp_path, monkeypatch):
    import json

    database.execute("INSERT INTO setting (key, value) VALUES ('central.snapshot', ?)", (json.dumps(SNAPSHOT),))
    from_orca = make_repo(tmp_path / "orca", "https://github.com/acme/web.git")
    orca_with(monkeypatch, from_orca)
    monkeypatch.setattr(orca_launch, "projects", lambda runner=None, fresh=False: {"acme/web": {"id": "github:acme/web", "name": "Web", "repoIds": ["r1"]}})
    assert repo_notes.local_root(database, "Acme", "Web") == ("Acme/Web", str(from_orca.resolve()))
    chosen = make_repo(tmp_path / "elegida", "https://github.com/acme/web.git")
    repo_folders.save(database, "Acme/Web", str(chosen))
    no_orca(monkeypatch)
    assert repo_notes.local_root(database, "Acme", "Web") == ("Acme/Web", str(chosen.resolve()))
    with pytest.raises(repo_notes.RepoNoteError, match="Ajustes"):
        repo_notes.local_root(database, "Acme", "Tienda")


@pytest.fixture
def client(tmp_path):
    settings = load_settings({"AGORA_CORE_SECRET": TOKEN, "AGORA_CORE_DATA": str(tmp_path / "data")})
    app = create_app(settings, MemoryStore(), scheduler=False, embedder=None)
    with TestClient(app, base_url=f"http://{settings.authority}", raise_server_exceptions=False) as found:
        connection = connect(settings.data_dir / DB_NAME)
        yield found, connection
        connection.close()


HEADERS = {SECRET_HEADER: TOKEN}


@pytest.fixture(autouse=True)
def fresh_visibility():
    github_issues._visibility_cache.clear()


def test_the_visibility_is_cached_per_repository_and_unknown_is_not(client, monkeypatch):
    found, connection = client
    orca = prepare(connection, monkeypatch, Central([alert()]), bots={})
    watch.poll(connection, None, orca)
    assigning.assign(connection, object(), "web-down-x", "issue", orca)
    connection.commit()
    answers = iter([None, "public", "private"])
    asked = []
    monkeypatch.setattr(github_issues, "visibility", lambda repo, runner=None: asked.append(repo) or next(answers))
    url = "/central/alerts-watch/web-down-x/issue-visibility"
    seen = [found.get(url, headers=HEADERS).json()["visibility"] for _ in range(3)]
    assert seen == [None, "public", "public"] and len(asked) == 2


def test_choosing_a_folder_for_an_invalid_repository_name_is_a_400(client, monkeypatch):
    from agora_core import modules

    found, _ = client
    monkeypatch.setattr(modules, "state", lambda c: {"central": True, "crmdev": False})
    monkeypatch.setattr(fiscal, "choose_with_finder", lambda **kwargs: pytest.fail("no se abre el selector"))
    response = found.post("/central/alerts-watch/repo-folders/choose", headers=HEADERS, json={"repo": 'a/b" & do shell script "x'})
    assert response.status_code == 400


@pytest.mark.parametrize("seen, expected", [("public", "public"), ("private", "private"), ("internal", "internal"), (None, None)])
def test_the_issue_preview_tells_who_will_see_it(client, monkeypatch, seen, expected):
    found, connection = client
    orca = prepare(connection, monkeypatch, Central([alert()]), bots={})
    watch.poll(connection, None, orca)
    assigning.assign(connection, object(), "web-down-x", "issue", orca)
    connection.commit()
    asked = []
    monkeypatch.setattr(github_issues, "visibility", lambda repo, runner=None: asked.append(repo) or seen)
    response = found.get("/central/alerts-watch/web-down-x/issue-visibility", headers=HEADERS)
    assert response.status_code == 200 and response.json() == {"repo": "ejemplo/web", "visibility": expected} and asked == ["ejemplo/web"]


def test_the_visibility_is_only_for_alerts_that_create_an_issue(client, monkeypatch):
    found, connection = client
    orca = prepare(connection, monkeypatch, Central([alert()]), bots={})
    watch.poll(connection, None, orca)
    assigning.assign(connection, object(), "web-down-x", "vscode", orca)
    connection.commit()
    monkeypatch.setattr(github_issues, "visibility", lambda repo, runner=None: pytest.fail("no se consulta"))
    assert found.get("/central/alerts-watch/web-down-x/issue-visibility", headers=HEADERS).status_code == 404
    assert found.get("/central/alerts-watch/../issue-visibility", headers=HEADERS).status_code == 404


def test_the_routes_choose_validate_list_and_remove(client, tmp_path, monkeypatch):
    found, connection = client
    from agora_core import modules
    import json

    monkeypatch.setattr(modules, "state", lambda c: {"central": True, "crmdev": False})

    connection.execute("INSERT INTO setting (key, value) VALUES ('central.snapshot', ?)", (json.dumps(SNAPSHOT),))
    connection.commit()
    chosen = make_repo(tmp_path / "elegida", "https://github.com/acme/web.git")
    pick = {"path": str(chosen)}
    monkeypatch.setattr(fiscal, "choose_with_finder", lambda runner=None, prompt="": pick["path"])
    listed = found.get("/central/alerts-watch/repo-folders", headers=HEADERS).json()["repos"]
    assert {r["repo"] for r in listed} == {"Acme/Web", "acme/tienda"} and all(r["path"] is None for r in listed)
    saved = found.post("/central/alerts-watch/repo-folders/choose", json={"repo": "Acme/Web"}, headers=HEADERS)
    assert saved.status_code == 200 and saved.json()["chosen"] and next(r for r in saved.json()["repos"] if r["repo"] == "Acme/Web")["path"] == str(chosen.resolve())
    wrong = found.post("/central/alerts-watch/repo-folders/choose", json={"repo": "acme/tienda"}, headers=HEADERS)
    assert wrong.status_code == 422 and "no es acme/tienda" in wrong.json()["error"]
    assert found.post("/central/alerts-watch/repo-folders/choose", json={"repo": "otro/repo"}, headers=HEADERS).status_code == 404
    pick["path"] = None  # cancelled: nothing changes
    assert found.post("/central/alerts-watch/repo-folders/choose", json={"repo": "acme/tienda"}, headers=HEADERS).json()["chosen"] is False
    removed = found.post("/central/alerts-watch/repo-folders/remove", json={"repo": "acme/web"}, headers=HEADERS)
    assert all(r["path"] is None for r in removed.json()["repos"])
    assert watch.settings(connection)["enabled"] is False  # the alert settings never change
