"""The user's fiscal folder and the invoices filed in it.

AgoraOne only touches the one folder the user chose in Settings (never the home folder or the root of
iCloud Drive), and every path is resolved and checked to stay inside it, so a link cannot lead elsewhere.
Received invoices go to `Facturas Entrantes/<year>/<N>T/`, named by date, supplier and total. Nothing is
ever overwritten or deleted: a name in use gets a suffix."""

import hashlib
import json
import os
import re
import sqlite3
import threading
import unicodedata
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .db import now

RECEIVED, ISSUED = "Facturas Entrantes", "Facturas Salientes"
ICLOUD = Path("Library") / "Mobile Documents" / "com~apple~CloudDocs"  # relative to the home folder
MAX_FILE = 15 * 1024 * 1024


class FiscalError(ValueError):
    pass


def check_folder(value: str, home: Path | None = None) -> Path:
    """A folder the user may choose: absolute, existing, inside the home folder, and neither the home folder,
    a folder that contains iCloud Drive or other personal folders, nor anything hidden or under ~/Library
    other than inside iCloud Drive."""
    home = (home or Path.home()).resolve()
    expanded = Path(os.path.expanduser(value.strip()))
    if not expanded.is_absolute():
        raise FiscalError("Escribe la ruta completa de la carpeta.")
    try:
        folder = expanded.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise FiscalError("Esa carpeta no existe.") from error
    if not folder.is_dir():
        raise FiscalError("Eso no es una carpeta.")
    icloud = home / ICLOUD
    protected = [home, icloud, home / "Documents", home / "Desktop", home / "Downloads"]
    # Windows' AppData plays the role of macOS' Library: program data, never the user's activity.
    system_data = ("Library", "AppData") if os.name == "nt" else ("Library",)
    if os.name == "nt":
        protected.append(home / "AppData")
    refuse = FiscalError("Elige la subcarpeta de tu actividad, no la carpeta personal, la raíz de iCloud Drive ni una carpeta que las contenga.")
    if os.name == "nt" and folder.drive.startswith(("\\\\?\\", "\\\\.\\")):
        # A device path (\\?\C:\…, \\.\…) would look like another drive and skip the checks of the home folder.
        raise FiscalError("Escribe la ruta normal de la carpeta (C:\\…, D:\\… o \\\\servidor\\recurso\\…).")
    if os.name == "nt" and folder.drive and home.drive and folder.drive.lower() != home.drive.lower():
        return _check_other_volume(folder, refuse)
    if home not in folder.parents or any(folder == p or folder in p.parents for p in protected):
        raise refuse
    relative = folder.relative_to(home)
    if any(part.startswith(".") for part in relative.parts):
        raise refuse
    if relative.parts[0] in system_data and icloud not in folder.parents:
        raise refuse
    return folder


# Top folders of a Windows drive that are never a fiscal folder: the system, programs, and the profiles of the
# people who use the computer (another drive can hold them too).
_SYSTEM_TOPS = {"windows", "program files", "program files (x86)", "programdata", "$recycle.bin", "system volume information", "users", "recovery", "perflogs"}


def _check_other_volume(folder: Path, refuse: FiscalError) -> Path:
    """Windows: a folder on another drive or on a network share (\\\\servidor\\recurso). macOS only takes folders
    inside the home folder; on Windows the activity's data often lives on a second drive or a share, so it is
    allowed, but never the drive or share itself or its first level, a system or profiles folder, a hidden one, or
    an administrative share (C$, D$…), which exposes a whole drive."""
    unc = folder.drive.startswith("\\\\")
    if unc and folder.drive.rstrip("\\").endswith("$"):
        raise FiscalError("Los recursos administrativos (C$, D$…) muestran un disco entero: comparte solo la carpeta fiscal.")
    if len(folder.parts) < 3 or folder.parts[1].lower() in _SYSTEM_TOPS or any(part.startswith(".") for part in folder.parts[1:]):
        raise refuse
    return folder


KINDS = ("autonomo", "empresa", "personal")
CATEGORIES = ("gastos", "compras")


def outside_home(path: str, home: Path | None = None) -> bool:
    """Windows: a folder on another drive or a network share, where other people may be able to write too."""
    if os.name != "nt":
        return False
    drive, home_drive = Path(path).drive, (home or Path.home()).drive
    return bool(drive) and drive.lower() != home_drive.lower()


def _folder_row(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "name": row["name"], "kind": row["kind"], "path": row["path"], "scopeId": row["scope_id"], "holder": row["holder"],
            "outsideHome": outside_home(row["path"])}


def folders(connection: sqlite3.Connection) -> list[dict]:
    return [_folder_row(r) for r in connection.execute("SELECT * FROM fiscal_folder ORDER BY id")]


def folder_root(connection: sqlite3.Connection, folder_id: int) -> tuple[dict, Path]:
    """A registered folder and its checked path (it may have been moved or deleted since)."""
    row = connection.execute("SELECT * FROM fiscal_folder WHERE id = ?", (folder_id,)).fetchone()
    if row is None:
        raise FiscalError("Esa carpeta fiscal no existe.")
    return _folder_row(row), check_folder(row["path"])


def add_folder(connection: sqlite3.Connection, name: str, kind: str, path: str, scope_id: int | None) -> int:
    if kind not in KINDS:
        raise FiscalError("Tipo de carpeta desconocido.")
    chosen = check_folder(path)
    name = re.sub(r"\s+", " ", name or "").strip()
    if not 1 <= len(name) <= 80:
        raise FiscalError("Ponle un nombre a la carpeta.")
    for other in connection.execute("SELECT name, path FROM fiscal_folder"):
        known = Path(other["path"])
        if other["name"].casefold() == name.casefold():
            raise FiscalError("Ya hay una carpeta fiscal con ese nombre.")
        if known == chosen or known in chosen.parents or chosen in known.parents:
            raise FiscalError(f"Esa carpeta coincide con «{other['name']}» o está dentro de ella.")
    if scope_id is not None and not connection.execute("SELECT 1 FROM scope WHERE id = ?", (scope_id,)).fetchone():
        raise FiscalError("Ese ámbito no existe.")
    return connection.execute("INSERT INTO fiscal_folder (name, kind, path, scope_id, created_at) VALUES (?, ?, ?, ?, ?)",
                              (name, kind, str(chosen), scope_id, now())).lastrowid


def change_folder(connection: sqlite3.Connection, folder_id: int, changes: dict) -> bool:
    values = {}
    if "name" in changes:
        name = re.sub(r"\s+", " ", changes["name"] or "").strip()
        if not 1 <= len(name) <= 80:
            raise FiscalError("Ponle un nombre a la carpeta.")
        values["name"] = name
    if "kind" in changes:
        if changes["kind"] not in KINDS:
            raise FiscalError("Tipo de carpeta desconocido.")
        values["kind"] = changes["kind"]
    if "scopeId" in changes:
        values["scope_id"] = changes["scopeId"]
    if "holder" in changes:
        values["holder"] = (changes["holder"] or "").strip()[:120] or None
    if not values:
        return bool(connection.execute("SELECT 1 FROM fiscal_folder WHERE id = ?", (folder_id,)).fetchone())
    try:
        return connection.execute(f"UPDATE fiscal_folder SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?",
                                  [*values.values(), folder_id]).rowcount > 0
    except sqlite3.IntegrityError as error:
        raise FiscalError("Ya hay una carpeta fiscal con ese nombre o ese ámbito no existe.") from error


def remove_folder(connection: sqlite3.Connection, folder_id: int) -> bool:
    """Forgets the folder in AgoraOne; nothing in it is touched."""
    return connection.execute("DELETE FROM fiscal_folder WHERE id = ?", (folder_id,)).rowcount > 0


def suggested_folder(connection: sqlite3.Connection, message_id: int | None) -> int | None:
    """The folder for a message: the one of its rule's scope, else of its account's scope. Only a message
    with no scope at all falls back to the only professional folder; a scope without a folder gets none, so
    nothing personal is ever proposed for a professional folder (or the other way round)."""
    scopes: list[int] = []
    if message_id is not None:
        row = connection.execute(
            """SELECT r.scope_id AS rule_scope, a.scope_id AS account_scope FROM mail_message m JOIN mail_account a ON a.id = m.account_id
               LEFT JOIN mail_summary s ON s.message_id = m.id LEFT JOIN mail_rule r ON r.id = s.rule_id WHERE m.id = ?""",
            (message_id,)).fetchone()
        if row:
            scopes = [s for s in (row["rule_scope"], row["account_scope"]) if s is not None]
    for scope in scopes:
        found = connection.execute("SELECT id FROM fiscal_folder WHERE scope_id = ? ORDER BY id LIMIT 1", (scope,)).fetchone()
        if found:
            return found["id"]
    if scopes:
        return None
    ids = [r["id"] for r in connection.execute("SELECT id FROM fiscal_folder WHERE kind != 'personal'")]
    return ids[0] if len(ids) == 1 else None


_CHOOSING = threading.Lock()


def choose_system_folder(prompt: str, runner=None) -> str | None:
    """Opens the OS native folder chooser (`prompt` must be a fixed literal) and returns the chosen path."""
    import subprocess
    import sys

    run = runner or subprocess.run
    if sys.platform == "darwin":
        script = f'POSIX path of (choose folder with prompt "{prompt}")'
        done = run(["/usr/bin/osascript", "-e", script], capture_output=True, text=True, timeout=110)
        return (done.stdout or "").strip().rstrip("/") or None if done.returncode == 0 else None
    if sys.platform == "win32":
        import os

        # The title goes in an environment variable, so no text can ever become part of the script.
        ps = (
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$d = New-Object System.Windows.Forms.FolderBrowserDialog; "
            "$d.Description = $env:AGORA_PICKER_PROMPT; $d.UseDescriptionForTitle = $true; "
            "if ($d.ShowDialog() -eq 'OK') { [Console]::Out.WriteLine($d.SelectedPath) }"
        )
        flags = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if runner is None else {}
        env = {**os.environ, "AGORA_PICKER_PROMPT": prompt}
        done = run(["powershell.exe", "-NoProfile", "-NonInteractive", "-STA", "-Command", ps],
                   capture_output=True, text=True, encoding="utf-8", timeout=110, env=env, **flags)
        chosen = (done.stdout or "").strip()
        if done.returncode != 0 or not chosen:
            return None
        root = Path(chosen).anchor
        return chosen if chosen == root else chosen.rstrip("/\\")
    return None


def choose_with_finder(runner=None, prompt: str = "Elige la carpeta fiscal") -> str | None:
    """Opens the system folder chooser and returns the chosen path (None if cancelled). `prompt` is always a fixed literal.
    Only one chooser at a time in the whole app."""
    import subprocess

    if not _CHOOSING.acquire(blocking=False):
        raise FiscalError("Ya hay un selector de carpetas abierto.")
    try:
        # Below the server's wait for the core, so a slow choice never comes back as «core unavailable».
        return choose_system_folder(prompt, runner=runner)
    except (OSError, subprocess.TimeoutExpired):
        return None
    finally:
        _CHOOSING.release()


def is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def inside(root: Path, relative: str) -> Path:
    """The absolute path of `relative` within the root, refusing anything that would leave it (.., links)."""
    if not relative or relative.startswith(("/", "\\", "~")) or "\x00" in relative or Path(relative).is_absolute():
        raise FiscalError("Ruta no válida.")
    target = (root / relative).resolve()
    if root != target and root not in target.parents:
        raise FiscalError("Esa ruta sale de la carpeta fiscal.")
    return target


def quarter_of(day: str) -> tuple[int, int]:
    parsed = date.fromisoformat(day)
    return parsed.year, (parsed.month - 1) // 3 + 1


def amount(value) -> str | None:
    """A decimal amount as text ("1234.50"), from "1.234,50", "1,234.50", "12,5 €" or a number."""
    if value is None or value == "":
        return None
    text = re.sub(r"[^\d,.\-]", "", str(value))
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+", text):  # «1.234» is a thousand separator in Spain
        text = text.replace(".", "")
    elif "," in text and "." in text:
        text = text.replace(".", "").replace(",", ".") if text.rfind(",") > text.rfind(".") else text.replace(",", "")
    elif "," in text:
        text = text.replace(".", "").replace(",", ".") if re.search(r",\d{1,2}$", text) else text.replace(",", "")
    try:
        return str(Decimal(text).quantize(Decimal("0.01")))
    except InvalidOperation:
        return None


def _safe_name(text: str) -> str:
    text = "".join(c for c in unicodedata.normalize("NFC", text) if unicodedata.category(c) not in ("Cf", "Cc"))
    text = re.sub(r"[/\\:*?\"<>|\x00-\x1f]+", " ", text)
    return re.sub(r"\s+", " ", text).strip(" .")[:60] or "Proveedor"


def destination(supplier: str, issued_on: str, total: str, kind: str = "autonomo", category: str | None = None, suffix: str = ".pdf") -> str:
    """Where a new document goes, relative to its folder: by quarter in professional folders, by year (and
    gastos or compras) in personal ones."""
    year, quarter = quarter_of(issued_on)
    name = f"{issued_on} {_safe_name(supplier)} {total.replace('.', ',')}{suffix}"
    if kind == "personal":
        return f"{'Compras' if category == 'compras' else 'Gastos'}/{year}/{name}"
    return f"{RECEIVED}/{year}/{quarter}T/{name}"


def _free(path: Path, taken: set[str] | None = None, root: Path | None = None) -> Path:
    """The first name not used on disk (nor by an invoice already filed, when `taken` is given)."""
    def used(candidate: Path) -> bool:
        return candidate.exists() or (taken is not None and root is not None and candidate.relative_to(root).as_posix() in taken)
    if not used(path):
        return path
    for n in range(2, 100):
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        if not used(candidate):
            return candidate
    raise FiscalError("Hay demasiados archivos con ese nombre.")


def move_exclusive(source: Path, target: Path) -> None:
    """Moves a file without ever replacing another: a hard link fails if the name appeared meanwhile."""
    os.link(source, target)
    source.unlink()


class Duplicate(FiscalError):
    pass


SUFFIXES = {"application/pdf": ".pdf", "image/jpeg": ".jpg", "image/png": ".png", "image/heic": ".heic"}


def media_type(data: bytes) -> str | None:
    """What a file really is, from its first bytes (never from its name)."""
    if data.startswith(b"%PDF-"):
        return "application/pdf" if b"%%EOF" in data[-2048:] else None
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1", b"ftyphevc"):
        return "image/heic"
    return None


def _money_text(value) -> str:
    """An amount the way the form shows it: two decimals and a comma."""
    shown = amount(value)
    return shown.replace(".", ",") if shown else ""


def _percent_text(rate) -> str:
    """A rate read as a fraction (0.10) in percent for the form (10)."""
    try:
        value = round(float(rate) * 100, 2)
    except (TypeError, ValueError):
        return ""
    return f"{value:g}".replace(".", ",")


def read_for_form(found: dict) -> dict:
    """What the model read from a receipt, as the review form shows it: texts with a comma, rates in percent."""
    return {"supplier": found.get("issuer") or "", "taxId": found.get("issuerTaxId"), "issuedOn": found.get("issuedOn"),
            "number": found.get("number") or "", "base": _money_text(found.get("base")), "vatRate": _percent_text(found.get("vatRate")),
            "vat": _money_text(found.get("vat")), "withholdingRate": _percent_text(found.get("withholdingRate")),
            "withholding": _money_text(found.get("withholding")), "total": _money_text(found.get("total")),
            "currency": found.get("currency") or "EUR",
            "vatLines": [{"rate": _percent_text(l["rate"]), "base": _money_text(l["base"]), "vat": _money_text(l["vat"])} for l in found.get("vatLines") or []],
            "warning": "Las líneas de IVA que aparecen en el documento no suman su total: revisa los importes." if found.get("vatMismatch") else None}


def _rate(value) -> float | None:
    """A rate typed in percent (21, 10,5) as a fraction; nothing typed is no rate."""
    if value in (None, ""):
        return None
    shown = amount(value)
    if shown is None or not 0 <= float(shown) <= 100:
        raise FiscalError("Los porcentajes van de 0 a 100.")
    return round(float(shown) / 100, 4)


def _vat_lines(raw) -> list[dict]:
    """Lines typed in the form [{rate (percent), base, vat}] checked and turned into {rate (fraction), base, vat}."""
    lines = []
    for item in raw or []:
        item = item if isinstance(item, dict) else item.model_dump()
        base, vat, rate = _optional_amount(item.get("base")), _optional_amount(item.get("vat")), _rate(item.get("rate"))
        if base is None and vat is None and rate is None:
            continue  # an empty line
        if base is None or rate is None:
            raise FiscalError("Cada tipo de IVA necesita su base y su porcentaje.")
        lines.append({"rate": rate, "base": base, "vat": vat if vat is not None else f"{float(base) * rate:.2f}"})
    return lines


def _optional_amount(value) -> str | None:
    if value in (None, ""):
        return None
    shown = amount(value)
    if shown is None:
        raise FiscalError("Hay un importe que no se entiende.")
    return shown


def file_invoice(connection: sqlite3.Connection, folder: dict, root: Path, data: bytes, fields: dict, message_id: int | None,
                 doubts: list[str], category: str | None = None, receipt_id: int | None = None) -> dict:
    """Writes the document in its folder (never over another file) and records it, once per message and once
    per file."""
    kind = media_type(data)
    if kind is None or len(data) > MAX_FILE:
        raise FiscalError("El archivo no es un PDF completo ni una foto, o es demasiado grande.")
    if folder["kind"] == "personal":
        if category not in CATEGORIES:
            raise FiscalError("Elige si es un gasto o una compra.")
    else:
        category = None
    total = amount(fields.get("total"))
    issued_on = fields.get("issuedOn") or ""
    supplier = (fields.get("supplier") or "").strip()
    if not supplier or not total or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", issued_on):
        raise FiscalError("Faltan el proveedor, la fecha o el total.")
    try:
        year, quarter = quarter_of(issued_on)
    except ValueError as error:
        raise FiscalError("La fecha no es válida.") from error
    digest = hashlib.sha256(data).hexdigest()
    clash = connection.execute("SELECT path FROM invoice WHERE sha256 = ? OR (message_id IS NOT NULL AND message_id = ?)",
                               (digest, message_id)).fetchone()
    if clash:
        raise Duplicate(f"Esta factura ya está archivada en {clash['path']}.")
    taken = {row["path"] for row in connection.execute("SELECT path FROM invoice WHERE folder_id = ?", (folder["id"],))}
    target = _free(inside(root, destination(supplier, issued_on, total, folder["kind"], category, SUFFIXES[kind])), taken, root)
    relative = target.relative_to(root).as_posix()
    created = False
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        inside(root, relative)  # the folders just made must still be inside
        with open(target, "xb") as handle:  # x: fails rather than replacing a file that appeared meanwhile
            created = True
            handle.write(data)
    except FileExistsError:
        raise
    except OSError as error:
        if created:
            target.unlink(missing_ok=True)  # only our own half-written file
        raise FiscalError("No se pudo escribir en la carpeta fiscal (¿disco lleno o iCloud sin conexión?).") from error
    tax_id = (fields.get("taxId") or "").strip().upper() or None
    currency = (fields.get("currency") or "EUR").upper()[:3]
    base, vat, withholding = (_optional_amount(fields.get(key)) for key in ("base", "vat", "withholding"))
    vat_rate, withholding_rate = _rate(fields.get("vatRate")), _rate(fields.get("withholdingRate"))
    if vat is None and base is not None and vat_rate is not None:
        vat = f"{float(base) * vat_rate:.2f}"  # the tax amount follows from base and rate when it was left empty
    if withholding is None and base is not None and withholding_rate is not None:
        withholding = f"{float(base) * withholding_rate:.2f}"
    number = (fields.get("number") or "").strip()[:40] or None
    lines = _vat_lines(fields.get("vatLines"))
    if len(lines) > 1:  # several rates in one document: the totals are the sums, and there is no single rate
        base = f"{sum(float(l['base']) for l in lines):.2f}"
        vat = f"{sum(float(l['vat']) for l in lines):.2f}"
        vat_rate = None
    else:
        lines = []
    try:
        cursor = connection.execute(
            """INSERT INTO invoice (folder_id, category, receipt_id, direction, message_id, supplier, tax_id, issued_on, base, vat, total,
                                    currency, notes, doubts, quarter, path, sha256, filed_at, number, vat_rate, withholding, withholding_rate, vat_lines)
               VALUES (?, ?, ?, 'received', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (folder["id"], category, receipt_id, message_id, supplier[:120], tax_id, issued_on, base, vat, total, currency,
             (fields.get("notes") or None), json.dumps([d[:300] for d in doubts][:10], ensure_ascii=False), f"{year}-{quarter}T", relative,
             digest, now(), number, vat_rate, withholding, withholding_rate, json.dumps(lines) if lines else None),
        )
    except sqlite3.Error as error:
        target.unlink(missing_ok=True)  # the file we just wrote, nothing else
        raise FiscalError("No se pudo registrar la factura; no se ha guardado nada.") from error
    return {"id": cursor.lastrowid, "path": relative, "quarter": f"{year}-{quarter}T"}


def client_named(known: list[dict], tax_id: str | None) -> str | None:
    """The name of the user's client (Central's or kept in AgoraOne) an issued invoice went to, by its exact tax id;
    only shown, it never changes a folder."""
    from .clients import find

    found = find(known, tax_id=tax_id) if tax_id else None
    return found["name"] if found else None


def with_clients(connection: sqlite3.Connection, income: list[dict]) -> list[dict]:
    """The issued invoices of a quarter, with `knownClient` when its tax id is one of the user's clients."""
    from .clients import directory

    known = directory(connection) if income else []
    named = [client_named(known, row.get("taxId")) for row in income]
    return [{**row, "knownClient": name} if name else row for row, name in zip(income, named, strict=True)]


def invoices(connection: sqlite3.Connection, quarter: str | None = None, folder_id: int | None = None) -> list[dict]:
    where, args = [], []
    if quarter:
        where.append("quarter = ?")
        args.append(quarter)
    if folder_id is not None:
        where.append("folder_id = ?")
        args.append(folder_id)
    rows = connection.execute(
        "SELECT * FROM invoice" + (f" WHERE {' AND '.join(where)}" if where else "") + " ORDER BY issued_on DESC, id DESC", args,
    ).fetchall()
    from .clients import directory

    known = directory(connection) if any(r["direction"] == "issued" for r in rows) else []
    return [{"id": r["id"], "folderId": r["folder_id"], "category": r["category"], "direction": r["direction"], "messageId": r["message_id"], "supplier": r["supplier"], "taxId": r["tax_id"],
             "client": client_named(known, r["tax_id"]) if r["direction"] == "issued" else None,
             "issuedOn": r["issued_on"], "number": r["number"] or "", "base": r["base"], "vatRate": r["vat_rate"], "vat": r["vat"],
             "vatLines": json.loads(r["vat_lines"]) if r["vat_lines"] else [], "withholdingRate": r["withholding_rate"], "withholding": r["withholding"], "total": r["total"], "currency": r["currency"],
             "notes": r["notes"], "doubts": json.loads(r["doubts"]), "quarter": r["quarter"], "path": r["path"]} for r in rows]


def open_in_finder(root: Path, relative: str | None, reveal: bool, runner=None) -> None:
    """Opens a file of the fiscal folder with its app (Excel, Numbers…), shows it selected in the Finder, or
    opens the folder itself. Only paths inside the folder, passed as an argument (never through a shell)."""
    import subprocess

    target = inside(root, relative) if relative else root
    if not target.exists():
        raise FiscalError("Ese archivo ya no está en la carpeta.")
    from .system_open import open_path

    try:
        open_path(target, reveal=bool(reveal and relative), runner=runner)
    except (OSError, subprocess.SubprocessError) as error:
        raise FiscalError("No se pudo abrir el archivo o su carpeta.") from error
