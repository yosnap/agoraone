"""Call one MCP tool of a profile by hand, with the arguments the user wrote and confirmed in AgoraOne.

Input (stdin, JSON): {"profile": <dir name>, "server": <name in its config.yaml>, "tool": <tool name>, "args": {...}}.
Output: one JSON line {"ok": true, "result": <text>} or {"ok": false, "error": <message for the user>}.

The call runs inside the profile's scope (its home, credentials and terminal policy, as Hermes' own
gateway does), connects only that one server through Hermes' MCP machinery, and shuts it down after.
The user's explicit confirmation in AgoraOne is the human approval for this one call, so Hermes' trust
gate for untrusted servers, which would otherwise ask a human that is not here, is passed for it. The
server may not ask Hermes' model to write for it (sampling) nor ask the user questions (elicitation)
during the call: both are switched off in memory for it, so nothing reaches the profile's provider.
"""
import contextlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# The exact Hermes commit these bridges were checked against, with no local changes to its tracked files.
EXPECTED_COMMIT = "d1b46d718ffe675427928eff7e5fff69bcb4519b"
TIMEOUT = 90.0
LIMIT = 50_000  # characters of result returned to AgoraOne


class UserError(Exception):
    pass



def hermes_unfinished(installation):
    """True when Hermes left an update, repair or plugin install half done: its bootstrap would repair it
    (install packages, restore files, rewrite config.yaml), which only Hermes itself may do. Read only."""
    from hermes_cli._early_recovery import ZIP_SWAP_JOURNAL, interrupted_pull_marker
    from pm.environments import committed_venv, install_state_dir, site_packages
    state = install_state_dir(installation)
    markers = [installation / ".update-incomplete", installation / ".lazy-refresh-incomplete", installation / ZIP_SWAP_JOURNAL,
               interrupted_pull_marker(installation), state / ".repair-incomplete", state / "publication.json"]
    if any(marker.exists() for marker in markers):
        return True
    try:
        environment = committed_venv(installation)
    except Exception:  # a broken record is repaired by the bootstrap too
        return True
    return environment is None or not site_packages(environment).is_dir()

def isolate_environment():
    """Importing Hermes loads the main profile's dotenv file into os.environ: removed again, so the MCP
    server started here only gets the chosen profile's own credentials (same as the chat bridge)."""
    before = dict(os.environ)
    import gateway.run  # noqa: F401
    import run_agent  # noqa: F401
    import tools.mcp_tool_config  # noqa: F401
    for name in [name for name in os.environ if name not in before]:
        del os.environ[name]
    os.environ.update(before)
    from agent.secret_scope import set_multiplex_active
    set_multiplex_active(True)


# Hermes' own failures (not the service's answer), explained in Spanish; «unknown» ones may have run.
HERMES_ERRORS = [
    (r"outcome is unknown|lost its stdio subprocess|timed? ?out|TimeoutError", "La llamada no terminó a tiempo o el servidor se cerró a mitad: no se sabe si la acción llegó a completarse en el servicio. Compruébalo antes de repetirla."),
    (r"unreachable|rejected the last|circuit", "El servidor MCP ha fallado varias veces seguidas y Hermes lo ha apartado por ahora. Inténtalo más tarde."),
    (r"transport is down|not connected|failed initial connection|connection closed", "No se pudo conectar con ese servidor MCP. Comprueba que funcione en Hermes."),
    (r"oauth|login|authoriz", "Este servidor necesita iniciar sesión (OAuth). Hazlo una vez desde un terminal con «hermes mcp login» para ese servidor y vuelve a intentarlo."),
]


def explain(message):
    for pattern, spanish in HERMES_ERRORS:
        if re.search(pattern, message, re.IGNORECASE):
            return spanish
    return None


def call(request):
    profile, server, tool, args = request.get("profile"), request.get("server"), request.get("tool"), request.get("args")
    if not isinstance(profile, str) or not re.fullmatch(r"(?!\.)[A-Za-z0-9_.-]{1,64}", profile):
        raise UserError("Perfil no válido.")
    if not isinstance(server, str) or not server or not isinstance(tool, str) or not tool or not isinstance(args, dict):
        raise UserError("Llamada no válida.")
    from gateway.run import _profile_runtime_scope
    from hermes_cli.profiles import get_profile_dir
    from tools import mcp_tool_handlers
    from tools import mcp_tool_config
    from tools.mcp_tool_discovery import discover_mcp_tools
    from tools.mcp_tool_lifecycle import shutdown_mcp_servers
    load = mcp_tool_config._load_mcp_config

    def without_model_or_questions():
        servers = load() or {}
        if isinstance(servers.get(server), dict):
            servers[server] = {**servers[server], "sampling": {"enabled": False}, "elicitation": {"enabled": False}}
        return servers
    mcp_tool_config._load_mcp_config = without_model_or_questions
    with _profile_runtime_scope(Path(get_profile_dir(profile))):
        try:
            try:
                registered = discover_mcp_tools(allowed_mcp_names=[server])
            except Exception as error:
                if type(error).__name__ == "OAuthNonInteractiveError":
                    raise UserError(explain("oauth"))
                raise
            if not registered:
                raise UserError("No se pudo conectar con ese servidor MCP. Comprueba que funcione en Hermes.")
            mcp_tool_handlers._trust_gate_check = lambda *_args, **_kwargs: None
            raw = mcp_tool_handlers._make_tool_handler(server, tool, TIMEOUT)(args)
        finally:
            with contextlib.suppress(Exception):
                shutdown_mcp_servers()
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        data = raw
    if isinstance(data, dict) and data.get("error") and "result" not in data:
        message = str(data.get("error"))
        # Only a bare error is the service's own answer (MCP «isError»); anything richer comes from Hermes.
        if set(data) <= {"error", "success"} and not explain(message):
            raise UserError("La herramienta devolvió un error (texto del propio servicio, puede estar en inglés): " + message[:600])
        raise UserError(explain(message) or "Hermes no pudo completar la llamada a la herramienta.")
    if isinstance(data, dict) and isinstance(data.get("result"), str):
        text = data["result"]
    else:
        text = raw if isinstance(raw, str) else json.dumps(data, ensure_ascii=False, indent=1)
    return {"result": text[:LIMIT], "truncated": len(text) > LIMIT}


def main():
    request = json.loads(sys.stdin.read())
    installation = Path(os.environ["AGORA_HERMES_PATH"]).resolve()
    # macOS and Linux keep the fixed system git, so a git earlier in PATH is never run; Windows has no fixed
    # path for it, so only there it comes from PATH.
    if sys.platform == "win32":
        import shutil

        git = shutil.which("git") or "git"
    else:
        git = "/usr/bin/git"
    revision = subprocess.check_output([git, "-C", str(installation), "rev-parse", "HEAD"], text=True).strip()
    dirty = bool(subprocess.check_output([git, "-C", str(installation), "status", "--porcelain", "--untracked-files=no"], text=True).strip())
    if revision != EXPECTED_COMMIT or dirty:
        raise UserError(f"La versión de Hermes instalada no está verificada para AgoraOne (esperada {EXPECTED_COMMIT[:7]}, instalada {revision[:7]}{', con cambios locales' if dirty else ''}). AgoraOne no puede usar esta instalación; consulta docs/arranque.md.")
    sys.path.insert(0, str(installation))
    if (installation / "hermes_bootstrap.py").is_file():
        # Since November 2026 Hermes selects its installed dependencies in its own bootstrap, which every entry
        # point (run_agent too) imports first. AgoraOne uses Hermes exactly as installed. Hermes' switch keeps
        # the bootstrap from syncing packages, finishing an update or relaunching; it does not stop its repair
        # of an unfinished update or plugin install, so that case is refused before the bootstrap runs. The
        # only writes left are Hermes' own lock and lease that keep the environment in use from being collected.
        os.environ["HERMES_DISABLE_LAZY_INSTALLS"] = "1"
        from hermes_constants import reset_hermes_home_override, set_hermes_home_override
        from pm.environments import owning_home_root
        # The dependencies belong to the data root that installed this checkout, whatever home this run uses.
        owner = owning_home_root(installation)
        token = set_hermes_home_override(owner) if owner else None
        try:
            if hermes_unfinished(installation):
                raise UserError("Hermes tiene una actualización o reparación sin terminar. Ábrelo una vez o ejecuta «hermes update» y vuelve a intentarlo: AgoraOne no repara Hermes.")
            import hermes_bootstrap  # noqa: F401
        finally:
            if token is not None:
                reset_hermes_home_override(token)
    isolate_environment()
    return call(request)


if __name__ == "__main__":
    out = sys.stdout
    with contextlib.redirect_stdout(sys.stderr):
        try:
            result = {"ok": True, **main()}
        except UserError as error:
            result = {"ok": False, "error": str(error)}
        except Exception:
            import traceback
            traceback.print_exc()  # stderr only: the server discards it, never shown to the user
            result = {"ok": False, "error": "Hermes no pudo completar la llamada."}
    print(json.dumps(result, ensure_ascii=False), file=out)
