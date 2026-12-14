"""SQLite-backed source of truth for Workover and production data."""

from __future__ import annotations

import json
import hashlib
import math
import os
import re
import secrets
import sqlite3
from datetime import date, datetime, time as time_value, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any

import pandas as pd

from .config import INPUT_EXCEL, OUTPUT_EXCEL, SQL_SNAPSHOT, DATA_DIR

DB_FILE = Path(os.getenv("WO_DATA_DB", str(DATA_DIR / "campana_workover.sqlite3"))).expanduser().resolve()

WORKOVER_COLUMNS = [
    "N°", "POZO", "ÁREA", "PROYECTO", "TIPO WO", "ALCANCE", "ESTADO",
    "FECHA FIN EJECUCIÓN", "FECHA PRUEBA", "Qo PRE WO (BOPD)",
    "Qw PRE WO (BWPD)", "BSW PRE WO (%)", "Qi PRE WO (BWPD)", "WOR PRE WO",
    "Qo PROMESA (BOPD)", "Qw PROMESA (BWPD)", "BSW PROMESA (%)",
    "Qi PROMESA (BWPD)", "INCREMENTAL Qo (BOPD)", "BOPD Habilitado",
    "RESERVAS ASOCIADAS (BLS)", "DECLINACIÓN PRE WO (%, Nom.Mens)",
    "DECLINACIÓN POST WO (%, Nom.Mens)", "QO Lim.Econ. (BOPD)",
    "RESERVAS (BLS) INC", "RESERVAS TOTALES (BLS)", "AFE SUBSUELO (USD)",
    "AFE SUPERFICIE (USD)", "COSTO DESARROLLO (USD/BBL)", "PROBAB. DE ÉXITO (%)",
    "ONE PAGE ✓", "MATRIZ ✓", "FECHA EN RUTA", "CREADO EN GOP",
    "JUSTIFICACIÓN APROBADA", "F-7 ✓", "F-10 ✓", "F-13 ✓", "AFE",
    "OBSERVACIONES DOCUMENTALES", "Qo POST-WO (BOPD)", "Qw POST-WO (BWPD)",
    "BSW POST-WO (%)", "% CUMPL. PROMESA Qo", "INCREMENTAL REAL", "COSTO REAL",
    "OBSERVACIONES POST-WO", "CAMPO",
]

DATE_FIELDS = {"FECHA FIN EJECUCIÓN", "FECHA PRUEBA", "FECHA EN RUTA"}
NUMERIC_FIELDS = {
    "N°", "Qo PRE WO (BOPD)", "Qw PRE WO (BWPD)", "BSW PRE WO (%)",
    "Qi PRE WO (BWPD)", "WOR PRE WO", "Qo PROMESA (BOPD)",
    "Qw PROMESA (BWPD)", "BSW PROMESA (%)", "Qi PROMESA (BWPD)",
    "INCREMENTAL Qo (BOPD)", "BOPD Habilitado", "RESERVAS ASOCIADAS (BLS)",
    "DECLINACIÓN PRE WO (%, Nom.Mens)", "DECLINACIÓN POST WO (%, Nom.Mens)",
    "QO Lim.Econ. (BOPD)", "RESERVAS (BLS) INC", "RESERVAS TOTALES (BLS)",
    "AFE SUBSUELO (USD)", "AFE SUPERFICIE (USD)", "COSTO DESARROLLO (USD/BBL)",
    "PROBAB. DE ÉXITO (%)", "Qo POST-WO (BOPD)", "Qw POST-WO (BWPD)",
    "BSW POST-WO (%)", "% CUMPL. PROMESA Qo", "INCREMENTAL REAL", "COSTO REAL",
}

SELECT_OPTIONS = {
    "TIPO WO": ["WOP", "WOI", "ABA", "CONV", "EST", "REP", "RED", "WS", "REGISTRO"],
    "ESTADO": ["PLANEADO", "EN GESTIÓN", "PROGRAMADO", "EN EJECUCIÓN", "EJECUTADO", "SUSPENDIDO", "CANCELADO"],
    "ONE PAGE ✓": ["SÍ", "NO", "N/A", "PENDIENTE"],
    "MATRIZ ✓": ["SÍ", "NO", "N/A", "PENDIENTE"],
    "CREADO EN GOP": ["SÍ", "NO", "N/A", "PENDIENTE"],
    "JUSTIFICACIÓN APROBADA": ["SÍ", "NO", "N/A", "PENDIENTE"],
    "F-7 ✓": ["SÍ", "NO", "N/A", "PENDIENTE"],
    "F-10 ✓": ["SÍ", "NO", "N/A", "PENDIENTE"],
    "F-13 ✓": ["SÍ", "NO", "N/A", "PENDIENTE"],
}
LIST_OPTIONS = {
    "CAMPO": ["CASTILLA", "APIAY", "CHICHIMENE", "AKACIAS"],
    "ÁREA": ["SUR", "CENTRO NORTE", "CENTRO SUR", "NORTE", "NORESTE", "ESTE", "CLIA"],
    "PROYECTO": [
        "INTERVENCIÓN DE POZOS 2025-2027", "MÓDULO INTEGRAL", "WO SECUNDARIA",
        "EXPANSIÓN RECOBRO MEJORADO", "ETAPA 4", "WORKOVER REGIONAL GDT",
        "GARANTIA POR PARTE ALIADO", "ABANDONO", "SIN PROYECTO",
    ],
}

SECTIONS = {
    "Datos generales del pozo": ["N°", "POZO", "CAMPO", "ÁREA", "PROYECTO", "TIPO WO", "ALCANCE", "ESTADO", "FECHA FIN EJECUCIÓN", "FECHA PRUEBA"],
    "Producción e inyección PRE WO": ["Qo PRE WO (BOPD)", "Qw PRE WO (BWPD)", "BSW PRE WO (%)", "Qi PRE WO (BWPD)", "WOR PRE WO"],
    "Promesa de producción": ["Qo PROMESA (BOPD)", "Qw PROMESA (BWPD)", "BSW PROMESA (%)", "Qi PROMESA (BWPD)", "INCREMENTAL Qo (BOPD)"],
    "Reservas y económicos": ["BOPD Habilitado", "RESERVAS ASOCIADAS (BLS)", "DECLINACIÓN PRE WO (%, Nom.Mens)", "DECLINACIÓN POST WO (%, Nom.Mens)", "QO Lim.Econ. (BOPD)", "RESERVAS (BLS) INC", "RESERVAS TOTALES (BLS)", "AFE SUBSUELO (USD)", "AFE SUPERFICIE (USD)", "COSTO DESARROLLO (USD/BBL)", "PROBAB. DE ÉXITO (%)"],
    "Documentos de campo y GOP": ["ONE PAGE ✓", "MATRIZ ✓", "FECHA EN RUTA", "CREADO EN GOP", "JUSTIFICACIÓN APROBADA", "F-7 ✓", "F-10 ✓", "F-13 ✓", "AFE", "OBSERVACIONES DOCUMENTALES"],
    "Seguimiento post-Workover": ["Qo POST-WO (BOPD)", "Qw POST-WO (BWPD)", "BSW POST-WO (%)", "% CUMPL. PROMESA Qo", "INCREMENTAL REAL", "COSTO REAL", "OBSERVACIONES POST-WO"],
}


def _normalise_header(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "").replace("\n", " ")).strip().upper()


_HEADER_LOOKUP = {_normalise_header(name): name for name in WORKOVER_COLUMNS}
_HEADER_LOOKUP.update({"AREA": "ÁREA", "DECLINACION PRE WO (%, NOM.MENS)": "DECLINACIÓN PRE WO (%, Nom.Mens)", "DECLINACION POST WO (%, NOM.MENS)": "DECLINACIÓN POST WO (%, Nom.Mens)"})


def _clean(value: Any) -> Any:
    if value is None or pd.isna(value):
        return None
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.date().isoformat() if isinstance(value, pd.Timestamp) else value.isoformat()[:10]
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _date_value(value: Any) -> str | None:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, str) and not value.strip():
        return None
    if isinstance(value, (datetime, date, pd.Timestamp)):
        return value.strftime("%Y-%m-%d")
    if isinstance(value, time_value):
        return None
    text = str(value).strip()
    if not text or text.casefold() in {"sin dato", "pendiente", "pending", "n/a", "na", "-"} or re.fullmatch(r"\d{1,2}:\d{2}:\d{2}", text):
        return None
    iso_match = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", text)
    local_match = re.match(r"^(\d{1,2})[/-](\d{1,2})[/-](\d{4})", text)
    try:
        if iso_match:
            year, month, day = map(int, iso_match.groups())
            return date(year, month, day).isoformat()
        if local_match:
            day, month, year = map(int, local_match.groups())
            return date(year, month, day).isoformat()
    except ValueError:
        return None
    parsed = pd.to_datetime(text, errors="coerce", dayfirst=True)
    return None if pd.isna(parsed) else parsed.strftime("%Y-%m-%d")


def _well_key(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "").strip().upper())


def _number_key(value: Any) -> str | None:
    if value in (None, ""):
        return None
    try:
        number = float(str(value).replace(",", "."))
        return str(int(number)) if number.is_integer() else str(number)
    except (TypeError, ValueError):
        return str(value).strip()


class _ClosingConnection(sqlite3.Connection):
    """Commit/rollback like sqlite connections, and also release the file handle."""

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def _format_workover(raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    values: dict[str, Any] = {column: None for column in WORKOVER_COLUMNS}
    errors: list[str] = []
    for header, value in raw.items():
        column = _HEADER_LOOKUP.get(_normalise_header(header))
        if not column:
            continue
        value = _clean(value)
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        if column in DATE_FIELDS:
            parsed = _date_value(value)
            if parsed is None:
                if not isinstance(value, time_value) and str(value).strip().casefold() not in {"sin dato", "pendiente", "pending", "n/a", "na", "-"}:
                    errors.append(f"{column}: fecha inválida")
            else:
                values[column] = parsed
        elif column in NUMERIC_FIELDS:
            if isinstance(value, str) and value.strip().casefold() in {"-", "sin dato", "n/a", "na"}:
                continue
            try:
                number = float(str(value).replace(" ", "").replace(",", "."))
                if not math.isfinite(number):
                    raise ValueError
                values[column] = int(number) if number.is_integer() else number
            except (TypeError, ValueError):
                errors.append(f"{column}: debe ser numérico")
        else:
            values[column] = str(value).strip()
    values["N°"] = _number_key(values["N°"])
    values["POZO"] = str(values["POZO"] or "").strip() or None
    values["ESTADO"] = str(values["ESTADO"] or "").strip() or None
    if not values["POZO"]:
        errors.append("POZO: campo obligatorio")
    return values, errors


class CentralStore:
    def __init__(self, database: Path = DB_FILE):
        self.database = Path(database)
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self._initialise()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.database, timeout=30, factory=_ClosingConnection)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def _initialise(self) -> None:
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS workovers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    external_number TEXT,
                    well TEXT NOT NULL,
                    completion_date TEXT,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_workovers_well ON workovers(well);
                CREATE TABLE IF NOT EXISTS production (
                    production_date TEXT NOT NULL,
                    well TEXT NOT NULL,
                    oil REAL,
                    water REAL,
                    PRIMARY KEY (production_date, well)
                );
                CREATE TABLE IF NOT EXISTS well_catalog (
                    well_key TEXT PRIMARY KEY,
                    well_name TEXT NOT NULL,
                    source TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS metadata (
                    name TEXT PRIMARY KEY,
                    value TEXT
                );
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    is_admin INTEGER NOT NULL DEFAULT 0,
                    active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT,
                    action TEXT NOT NULL,
                    entity TEXT,
                    entity_id TEXT,
                    details TEXT,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at);
                CREATE TABLE IF NOT EXISTS projection_overrides (
                    well_key TEXT PRIMARY KEY,
                    well TEXT NOT NULL,
                    q0 REAL NOT NULL,
                    reference_date TEXT NOT NULL,
                    decline_daily REAL NOT NULL,
                    updated_by TEXT,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                """
            )

    def counts(self) -> dict[str, int]:
        with self.connect() as conn:
            return {
                "workovers": conn.execute("SELECT count(*) FROM workovers").fetchone()[0],
                "production": conn.execute("SELECT count(*) FROM production").fetchone()[0],
            }

    def refresh_well_catalog(self) -> int:
        wells: dict[str, tuple[str, str]] = {}
        snapshot_mtime = str(SQL_SNAPSHOT.stat().st_mtime_ns) if SQL_SNAPSHOT.exists() else ""
        saved_mtime = self.get_metadata("well_catalog_snapshot_mtime")
        with self.connect() as conn:
            existing_count = conn.execute("SELECT count(*) FROM well_catalog").fetchone()[0]
        if existing_count and saved_mtime == snapshot_mtime:
            return existing_count
        with self.connect() as conn:
            for row in conn.execute("SELECT DISTINCT well FROM production WHERE well IS NOT NULL AND well<>''"):
                wells[_well_key(row["well"])] = (row["well"], "produccion")
        if SQL_SNAPSHOT.exists():
            try:
                from openpyxl import load_workbook

                workbook = load_workbook(SQL_SNAPSHOT, read_only=True, data_only=True)
                sheet = workbook.active
                headers = next(sheet.iter_rows(min_row=1, max_row=1, values_only=True))
                sarta_index = next((index for index, value in enumerate(headers) if _normalise_header(value) == "SARTA"), None)
                if sarta_index is not None:
                    for row in sheet.iter_rows(min_col=sarta_index + 1, max_col=sarta_index + 1, min_row=2, values_only=True):
                        value = str(row[0]).strip() if row[0] is not None else ""
                        if value:
                            wells[_well_key(value)] = (value, "sql/ConsultaSQL.xlsx")
                workbook.close()
            except Exception as exc:
                self.set_metadata("catalog_warning", str(exc))
        with self.connect() as conn:
            conn.execute("DELETE FROM well_catalog")
            conn.executemany("INSERT INTO well_catalog(well_key,well_name,source) VALUES(?,?,?)", [(key, name, source) for key, (name, source) in wells.items()])
        self.set_metadata("well_catalog_snapshot_mtime", snapshot_mtime)
        return len(wells)

    def known_wells(self) -> list[str]:
        with self.connect() as conn:
            return [row["well_name"] for row in conn.execute("SELECT well_name FROM well_catalog ORDER BY well_name")]

    def set_metadata(self, name: str, value: Any) -> None:
        with self.connect() as conn:
            conn.execute("INSERT INTO metadata(name,value) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value", (name, json.dumps(value, ensure_ascii=False, default=str)))

    def get_metadata(self, name: str, default: Any = None) -> Any:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM metadata WHERE name=?", (name,)).fetchone()
        return default if row is None else json.loads(row["value"])

    def ensure_access_password(self, configured: str | None = None) -> tuple[str, bool]:
        saved = self.get_metadata("access_password_hash")
        if saved:
            return "", False
        password = configured or secrets.token_urlsafe(12)
        self.set_access_password(password)
        return password, True

    def set_access_password(self, password: str) -> None:
        salt = secrets.token_bytes(16)
        iterations = 240000
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        self.set_metadata("access_password_hash", {"salt": salt.hex(), "digest": digest.hex(), "iterations": iterations})

    def check_access_password(self, password: str) -> bool:
        saved = self.get_metadata("access_password_hash")
        if not saved:
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(saved["salt"]), int(saved["iterations"]))
        return secrets.compare_digest(digest.hex(), saved["digest"])

    def ensure_admin(self, username: str, password: str) -> tuple[str, bool]:
        with self.connect() as conn:
            row = conn.execute("SELECT username FROM users WHERE is_admin=1 LIMIT 1").fetchone()
        if row:
            return row["username"], False
        self.create_user(username, password, True)
        return username, True

    def create_user(self, username: str, password: str, is_admin: bool = False) -> None:
        username = username.strip().lower()
        if len(username) < 3 or len(password) < 8:
            raise ValueError("El usuario debe tener 3 caracteres y la contraseña al menos 8.")
        salt = secrets.token_bytes(16)
        iterations = 240000
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
        encoded = f"{salt.hex()}${iterations}${digest.hex()}"
        with self.connect() as conn:
            conn.execute("INSERT INTO users(username,password_hash,is_admin) VALUES(?,?,?)", (username, encoded, int(is_admin)))

    def reset_user_password(self, user_id: int, password: str) -> None:
        salt = secrets.token_bytes(16)
        iterations = 240000
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
        encoded = f"{salt.hex()}${iterations}${digest.hex()}"
        with self.connect() as conn:
            conn.execute("UPDATE users SET password_hash=? WHERE id=?", (encoded, user_id))

    def reset_user_password_by_username(self, username: str, password: str) -> None:
        with self.connect() as conn:
            row = conn.execute("SELECT id FROM users WHERE username=?", (username.strip().lower(),)).fetchone()
        if not row:
            self.create_user(username, password, True)
        else:
            self.reset_user_password(row["id"], password)

    def authenticate_user(self, username: str, password: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM users WHERE username=? AND active=1", (username.strip().lower(),)).fetchone()
        if not row:
            return None
        salt, iterations, expected = row["password_hash"].split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations)).hex()
        if not secrets.compare_digest(digest, expected):
            return None
        return {"id": row["id"], "username": row["username"], "is_admin": bool(row["is_admin"])}

    def is_user_active(self, user_id: int) -> bool:
        with self.connect() as conn:
            row = conn.execute("SELECT active FROM users WHERE id=?", (user_id,)).fetchone()
        return bool(row and row["active"])

    def list_users(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return [dict(row) for row in conn.execute("SELECT id,username,is_admin,active,created_at FROM users ORDER BY username")]

    def deactivate_user(self, user_id: int) -> None:
        with self.connect() as conn:
            conn.execute("UPDATE users SET active=0 WHERE id=?", (user_id,))

    def audit(self, username: str | None, action: str, entity: str | None = None, entity_id: str | None = None, details: Any = None) -> None:
        with self.connect() as conn:
            conn.execute("INSERT INTO audit_log(username,action,entity,entity_id,details) VALUES(?,?,?,?,?)", (username, action, entity, entity_id, json.dumps(details, ensure_ascii=False, default=str) if details is not None else None))

    def list_audit(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT id,username,action,entity,entity_id,details,created_at FROM audit_log ORDER BY id DESC LIMIT ?", (max(1, min(limit, 500)),)).fetchall()
        return [dict(row) for row in rows]

    def list_projections(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            return [dict(row) for row in conn.execute("SELECT well,q0,reference_date,decline_daily,updated_by,updated_at FROM projection_overrides ORDER BY well")]

    def save_p50_data(self, p50_rows: list[dict[str, Any]], map_rows: list[dict[str, Any]], filename: str, username: str) -> None:
        self.set_metadata("p50_data", {"p50_rows": _json_safe(p50_rows), "map_rows": _json_safe(map_rows), "filename": filename, "updated_by": username, "updated_at": datetime.now().isoformat()})

    def get_p50_data(self) -> dict[str, Any]:
        return _json_safe(self.get_metadata("p50_data", {"p50_rows": [], "map_rows": []}))

    def save_projection(self, well: str, q0: float, reference_date: str, decline_daily: float, username: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO projection_overrides(well_key,well,q0,reference_date,decline_daily,updated_by,updated_at) VALUES(?,?,?,?,?,?,CURRENT_TIMESTAMP) ON CONFLICT(well_key) DO UPDATE SET well=excluded.well,q0=excluded.q0,reference_date=excluded.reference_date,decline_daily=excluded.decline_daily,updated_by=excluded.updated_by,updated_at=CURRENT_TIMESTAMP",
                (_well_key(well), well, q0, reference_date, decline_daily, username),
            )

    def delete_projection(self, well: str) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM projection_overrides WHERE well_key=?", (_well_key(well),))

    def list_workovers(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT id,payload FROM workovers ORDER BY id").fetchall()
        result = []
        for row in rows:
            item = json.loads(row["payload"])
            item["_id"] = row["id"]
            result.append(item)
        return result

    def _find_match(self, conn: sqlite3.Connection, values: dict[str, Any]) -> sqlite3.Row | None:
        number = _number_key(values.get("N°"))
        well = _well_key(values.get("POZO"))
        if number:
            match = conn.execute("SELECT * FROM workovers WHERE external_number=?", (number,)).fetchone()
            if match and _well_key(match["well"]) == well:
                return match
        completion = values.get("FECHA FIN EJECUCIÓN")
        if completion:
            candidates = conn.execute("SELECT * FROM workovers WHERE upper(replace(well,' ',''))=? AND completion_date=? ORDER BY id", (well, completion)).fetchall()
            if candidates:
                return candidates[-1]
        candidates = conn.execute("SELECT * FROM workovers WHERE upper(replace(well,' ',''))=? ORDER BY id", (well,)).fetchall()
        active = []
        for candidate in candidates:
            payload = json.loads(candidate["payload"])
            if not candidate["completion_date"] and str(payload.get("ESTADO") or "").upper() != "CANCELADO":
                active.append(candidate)
        if len(active) == 1:
            return active[0]
        return None

    def upsert_workover(self, values: dict[str, Any], *, update_blanks: bool) -> str:
        with self.connect() as conn:
            return self._upsert(conn, values, update_blanks=update_blanks)

    def _upsert(self, conn: sqlite3.Connection, values: dict[str, Any], *, update_blanks: bool) -> str:
        match = self._find_match(conn, values)
        number = _number_key(values.get("N°"))
        if match:
            old = json.loads(match["payload"])
            if number:
                collision = conn.execute("SELECT well FROM workovers WHERE external_number=? AND id<>?", (number, match["id"])).fetchone()
                if collision:
                    raise ValueError(f"El N° {number} ya está asignado al pozo {collision['well']}.")
            merged = {key: (value if update_blanks or value not in (None, "") else old.get(key)) for key, value in values.items()}
            if not number:
                number = match["external_number"]
            merged["N°"] = number
            well = str(merged["POZO"] or match["well"]).strip()
            completion = merged.get("FECHA FIN EJECUCIÓN")
            conn.execute(
                "UPDATE workovers SET external_number=?,well=?,completion_date=?,payload=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                (number, well, completion, json.dumps(merged, ensure_ascii=False, default=str), match["id"]),
            )
            return "updated"

        if number:
            conflict = conn.execute("SELECT well FROM workovers WHERE external_number=?", (number,)).fetchone()
            if conflict:
                raise ValueError(f"El N° {number} ya está asignado al pozo {conflict['well']}.")
        else:
            well = _well_key(values.get("POZO"))
            candidates = conn.execute("SELECT payload FROM workovers WHERE upper(replace(well,' ',''))=? AND completion_date IS NULL", (well,)).fetchall()
            unresolved = [row for row in candidates if str(json.loads(row["payload"]).get("ESTADO") or "").upper() != "CANCELADO"]
            if len(unresolved) > 1:
                raise ValueError(f"No se puede identificar de forma única el Workover de {values['POZO']}: falta N° o FECHA FIN EJECUCIÓN.")
        if not number:
            current = conn.execute("SELECT external_number FROM workovers").fetchall()
            nums = [int(float(row[0])) for row in current if row[0] and str(row[0]).replace(".", "", 1).isdigit()]
            number = str(max(nums, default=0) + 1)
        values["N°"] = number
        conn.execute(
            "INSERT INTO workovers(external_number,well,completion_date,payload) VALUES(?,?,?,?)",
            (number, str(values["POZO"]).strip(), values.get("FECHA FIN EJECUCIÓN"), json.dumps(values, ensure_ascii=False, default=str)),
        )
        return "inserted"

    def import_workbook(self, content: bytes, filename: str) -> dict[str, Any]:
        try:
            book = pd.ExcelFile(BytesIO(content))
            # Excel files from some exports contain a corrupted accented name.
            sheet = next((name for name in book.sheet_names if "CAMPA" in _normalise_header(name) and "WO" in _normalise_header(name)), None)
            if sheet is None:
                sheet = next((name for name in book.sheet_names if "MODULO INTEGRAL" in _normalise_header(name)), None)
            if sheet is None:
                raise ValueError('No se encontró la hoja "Campañas WO" (o "MODULO INTEGRAL").')
            frame = pd.read_excel(book, sheet_name=sheet, skiprows=3)
        except Exception as exc:
            raise ValueError(f"No se pudo leer el Excel: {exc}") from exc

        counts = {"inserted": 0, "updated": 0, "invalid": 0}
        errors: list[dict[str, Any]] = []
        accepted_wells: set[str] = set()
        with self.connect() as conn:
            try:
                conn.execute("BEGIN IMMEDIATE")
                for index, row in frame.iterrows():
                    if row.isna().all():
                        continue
                    values, row_errors = _format_workover(row.to_dict())
                    # Some rows in the provided workbook are formatted placeholders without a well.
                    if not values.get("POZO"):
                        continue
                    if row_errors:
                        counts["invalid"] += 1
                        if len(errors) < 100:
                            errors.append({"row": int(index) + 5, "errors": row_errors})
                        continue
                    try:
                        result = self._upsert(conn, values, update_blanks=False)
                        counts[result] += 1
                        accepted_wells.add(values["POZO"])
                    except ValueError as exc:
                        counts["invalid"] += 1
                        if len(errors) < 100:
                            errors.append({"row": int(index) + 5, "errors": [str(exc)]})
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        self.ensure_snapshot_production(list(accepted_wells))
        self.set_metadata("workover_import", {"filename": filename, "at": datetime.now().isoformat(timespec="seconds"), **counts})
        self.set_metadata("workover_modified", datetime.now().isoformat())
        return {**counts, "errors": errors, "error_count": len(errors), "truncated_errors": counts["invalid"] > len(errors)}

    def register_workover(self, raw: dict[str, Any]) -> dict[str, Any]:
        values, errors = _format_workover(raw)
        known = {_well_key(well) for well in self.known_wells()}
        if not known:
            errors.append("No hay catálogo de pozos disponible para validar el registro.")
        elif _well_key(values.get("POZO")) not in known:
            errors.append("POZO: no existe en la fuente de producción disponible (SARTA).")
        if not values.get("ESTADO"):
            errors.append("ESTADO: campo obligatorio")
        if errors:
            raise ValueError("; ".join(errors))
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = self._find_match(conn, values)
            if existing:
                existing_payload = json.loads(existing["payload"])
                raise FileExistsError(f"Ya existe un Workover para {values['POZO']} (N° {existing_payload.get('N°') or existing['id']}). Si es el mismo registro, cárgalo mediante el Excel para actualizarlo.")
            result = self._upsert(conn, values, update_blanks=True)
        self.set_metadata("workover_modified", datetime.now().isoformat())
        return {"result": result, "number": values["N°"]}

    def ensure_snapshot_production(self, wells: list[str]) -> int:
        """Add production for requested wells from the local SQL result without deleting existing rows."""
        if not SQL_SNAPSHOT.exists() or not wells:
            return 0
        wanted = {_well_key(well) for well in wells if well}
        if not wanted:
            return 0
        with self.connect() as conn:
            loaded = {_well_key(row["well"]) for row in conn.execute("SELECT DISTINCT well FROM production")}
        if wanted.issubset(loaded):
            return 0
        from openpyxl import load_workbook

        workbook = load_workbook(SQL_SNAPSHOT, read_only=True, data_only=True)
        sheet = workbook.active
        rows = sheet.iter_rows(values_only=True)
        headers = next(rows)
        index = {str(value).strip().upper(): position for position, value in enumerate(headers)}
        required = {"FECHA", "SARTA", "CRUDO_PRORR"}
        if not required.issubset(index):
            workbook.close()
            return 0
        water_index = index.get("AGUA_PRORR")
        production_rows = []
        for row in rows:
            well = str(row[index["SARTA"]] or "").strip()
            if _well_key(well) not in wanted:
                continue
            day = _date_value(row[index["FECHA"]])
            if not day:
                continue
            production_rows.append((day, well, _numeric_or_none(row[index["CRUDO_PRORR"]]), _numeric_or_none(row[water_index]) if water_index is not None else None))
        workbook.close()
        if not production_rows:
            return 0
        with self.connect() as conn:
            conn.executemany("INSERT OR REPLACE INTO production(production_date,well,oil,water) VALUES(?,?,?,?)", production_rows)
        self.set_metadata("production_source", {"source": "sql/ConsultaSQL.xlsx", "at": datetime.now().isoformat(timespec="seconds"), "rows_added": len(production_rows)})
        return len(production_rows)

    def replace_production(self, frame: pd.DataFrame, source: str) -> int:
        columns = {_normalise_header(c): c for c in frame.columns}
        well_column = columns.get("SARTA") or columns.get("POZO")
        date_column = columns.get("FECHA")
        oil_column = columns.get("CRUDO_PRORR") or columns.get("QO_REAL")
        water_column = columns.get("AGUA_PRORR") or columns.get("AGUA")
        if not all((well_column, date_column, oil_column)):
            raise ValueError("La fuente de producción requiere FECHA, SARTA/POZO y CRUDO_PRORR/QO_REAL.")
        selected = frame[[date_column, well_column, oil_column] + ([water_column] if water_column else [])]
        rows = []
        row_count = 0
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM production")
            for source_row in selected.itertuples(index=False, name=None):
                day = _date_value(source_row[0])
                well_value = _clean(source_row[1])
                well = str(well_value or "").strip()
                if not well or not day:
                    continue
                oil = _clean(source_row[2])
                water = _clean(source_row[3]) if water_column else None
                rows.append((day, well, _numeric_or_none(oil), _numeric_or_none(water)))
                if len(rows) >= 5000:
                    conn.executemany("INSERT OR REPLACE INTO production(production_date,well,oil,water) VALUES(?,?,?,?)", rows)
                    row_count += len(rows)
                    rows.clear()
            if rows:
                conn.executemany("INSERT OR REPLACE INTO production(production_date,well,oil,water) VALUES(?,?,?,?)", rows)
                row_count += len(rows)
            conn.commit()
        self.set_metadata("production_source", {"source": source, "at": datetime.now().isoformat(timespec="seconds"), "rows": row_count})
        self.refresh_well_catalog()
        return row_count

    def dashboard_data(self) -> dict[str, Any]:
        all_workovers = self.list_workovers()
        executed = [row for row in all_workovers if str(row.get("ESTADO") or "").strip().upper() == "EJECUTADO" and row.get("POZO") and row.get("FECHA FIN EJECUCIÓN")]
        executed.sort(key=lambda row: str(row.get("FECHA FIN EJECUCIÓN") or ""))
        latest: dict[str, dict[str, Any]] = {}
        for row in executed:
            latest[_well_key(row["POZO"])] = row
        chosen = list(latest.values())
        chosen_keys = set(latest)
        workovers = []
        for row in chosen:
            workovers.append({
                "POZO": row.get("POZO"), "CAMPO": row.get("CAMPO"), "AREA": row.get("ÁREA"), "PROYECTO": row.get("PROYECTO"),
                "TIPO WO": row.get("TIPO WO"), "ESTADO": row.get("ESTADO"),
                "FECHA_FIN_EJECUCION": row.get("FECHA FIN EJECUCIÓN"),
                "QO_PROMESA": row.get("Qo PROMESA (BOPD)"),
            })
        productions = []
        with self.connect() as conn:
            for chunk in _chunks(sorted(chosen_keys), 800):
                if not chunk:
                    continue
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(f"SELECT production_date,well,oil,water FROM production WHERE upper(replace(well,' ','')) IN ({placeholders}) ORDER BY well,production_date", chunk).fetchall()
                productions.extend({"FECHA": row["production_date"], "POZO": row["well"], "QO_REAL": row["oil"], "AGUA": row["water"]} for row in rows)
        pre_wo = _build_pre_wo(productions, workovers)
        return {
            "production": productions, "workovers": workovers, "pre_wo": pre_wo,
            "last_updated": self.get_metadata("production_source", {}).get("at"),
            "workover_updated": self.get_metadata("workover_modified"),
        }

    def bootstrap(self) -> None:
        counts = self.counts()
        if counts["workovers"] == 0 and INPUT_EXCEL.exists():
            self.import_workbook(INPUT_EXCEL.read_bytes(), INPUT_EXCEL.name)
        counts = self.counts()
        if counts["production"] == 0 and OUTPUT_EXCEL.exists():
            try:
                frame = pd.read_excel(OUTPUT_EXCEL, sheet_name="PRODUCCION")
                self.replace_production(frame, OUTPUT_EXCEL.name)
            except Exception as exc:
                self.set_metadata("bootstrap_warning", f"No se pudo importar la producción inicial: {exc}")
        elif counts["production"] == 0 and SQL_SNAPSHOT.exists():
            try:
                wells = {
                    _well_key(row.get("POZO"))
                    for row in self.list_workovers()
                    if str(row.get("ESTADO") or "").upper() == "EJECUTADO" and row.get("POZO")
                }
                frame = pd.read_excel(SQL_SNAPSHOT, sheet_name=0, usecols=lambda column: _normalise_header(column) in {"FECHA", "SARTA", "CRUDO_PRORR", "AGUA_PRORR"})
                if wells and "SARTA" in frame.columns:
                    frame = frame[frame["SARTA"].map(_well_key).isin(wells)]
                if not frame.empty:
                    self.replace_production(frame, SQL_SNAPSHOT.name)
            except Exception as exc:
                self.set_metadata("bootstrap_warning", f"No se pudo importar el extracto SQL inicial: {exc}")
        self.refresh_well_catalog()

    def seed_demo(self) -> None:
        """Create a small fictitious dataset for a password-protected external demo."""
        if self.counts()["workovers"] or self.counts()["production"]:
            return
        today = date.today()
        dates = pd.date_range(end=today, periods=91, freq="D")
        wells = [
            {"POZO": "DEMO-ALFA:1", "ÁREA": "SUR", "PROYECTO": "MÓDULO INTEGRAL", "TIPO WO": "WOP", "offset": 55, "promise": 82},
            {"POZO": "DEMO-BETA:1", "ÁREA": "CENTRO SUR", "PROYECTO": "INTERVENCIÓN DE POZOS 2025-2027", "TIPO WO": "WOI", "offset": 38, "promise": 104},
            {"POZO": "DEMO-GAMMA:1", "ÁREA": "NORTE", "PROYECTO": "WO SECUNDARIA", "TIPO WO": "WOP", "offset": 22, "promise": 65},
        ]
        production_rows = []
        for index, well in enumerate(wells):
            self.register_workover({
                "POZO": well["POZO"], "ÁREA": well["ÁREA"], "PROYECTO": well["PROYECTO"],
                "TIPO WO": well["TIPO WO"], "ALCANCE": "Intervención ficticia para probar el dashboard",
                "ESTADO": "EJECUTADO", "FECHA FIN EJECUCIÓN": (today - timedelta(days=well["offset"])).isoformat(),
                "Qo PROMESA (BOPD)": well["promise"], "OBSERVACIONES POST-WO": "Datos de demostración, no corresponden a pozos reales.",
            })
            for day_index, day in enumerate(dates):
                oil = 35 + index * 14 + day_index * (0.13 + index * 0.02)
                production_rows.append({"FECHA": day, "SARTA": well["POZO"], "CRUDO_PRORR": oil, "AGUA_PRORR": 420 + index * 80})
        self.replace_production(pd.DataFrame(production_rows), "Datos ficticios de demostración")
        self.set_metadata("demo_seeded", {"at": datetime.now().isoformat(), "wells": len(wells)})


def _numeric_or_none(value: Any) -> float | None:
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _json_safe(value: Any) -> Any:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if hasattr(value, "item"):
        return _json_safe(value.item())
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def _chunks(values: list[str], size: int):
    for start in range(0, len(values), size):
        yield values[start : start + size]


def _build_pre_wo(productions: list[dict[str, Any]], workovers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_well: dict[str, list[dict[str, Any]]] = {}
    for point in productions:
        by_well.setdefault(_well_key(point["POZO"]), []).append(point)
    result = []
    for wo in workovers:
        cutoff = wo.get("FECHA_FIN_EJECUCION")
        points = [p for p in by_well.get(_well_key(wo.get("POZO")), []) if p["FECHA"] < cutoff and (p.get("QO_REAL") or 0) > 0][-10:]
        if len(points) < 7:
            continue
        series = pd.Series([point["QO_REAL"] for point in points], dtype="float64")
        q1, q3 = series.quantile([0.25, 0.75])
        iqr = q3 - q1
        clean = [p for p in points if q1 - 1.5 * iqr <= p["QO_REAL"] <= q3 + 1.5 * iqr]
        if not clean:
            clean = points
        result.append({"POZO": wo["POZO"], "QO_PRE": sum(p["QO_REAL"] for p in clean) / len(clean), "FECHA_REF": max(p["FECHA"] for p in clean)})
    return result


def form_schema() -> dict[str, Any]:
    sections = []
    required = {"POZO", "ESTADO"}
    for section, fields in SECTIONS.items():
        definitions = []
        for name in fields:
            if name in NUMERIC_FIELDS:
                kind = "number"
            elif name in DATE_FIELDS:
                kind = "date"
            elif name in SELECT_OPTIONS:
                kind = "select"
            elif name in LIST_OPTIONS:
                kind = "list"
            elif name.startswith("OBSERVACIONES") or name == "ALCANCE":
                kind = "textarea"
            else:
                kind = "text"
            definitions.append({"name": name, "type": kind, "required": name in required, "options": SELECT_OPTIONS.get(name, LIST_OPTIONS.get(name, [])), "readonly": name == "N°"})
        sections.append({"name": section, "fields": definitions})
    return {"sections": sections, "required": sorted(required), "identity": ["N°", "POZO + FECHA FIN EJECUCIÓN"]}


def workover_template() -> bytes:
    from openpyxl import Workbook, load_workbook
    from copy import copy
    from openpyxl.utils import get_column_letter

    if INPUT_EXCEL.exists():
        workbook = load_workbook(INPUT_EXCEL)
        from openpyxl.cell.cell import MergedCell
        # Keep the real workbook structure, styles, validations and merged cells.
        keep_rows = {
            "Campañas WO": 4,
            "MODULO INTEGRAL": 4,
            "Estado Documental": 2,
            "Pruebas": 1,
            "Area": 1,
            "Resumen": 4,
            "Seguimiento": 5,
        }
        for sheet in workbook.worksheets:
            first_data_row = keep_rows.get(sheet.title, 4)
            for row in sheet.iter_rows(min_row=first_data_row + 1):
                for cell in row:
                    if not isinstance(cell, MergedCell):
                        cell.value = None
            if sheet.title in {"Campañas WO", "MODULO INTEGRAL"}:
                # Put CAMPO next to POZO so it is visible while filling the template.
                sheet.insert_cols(3, 1)
                sheet.cell(row=4, column=3, value="CAMPO")
                for row in range(1, sheet.max_row + 1):
                    source = sheet.cell(row=row, column=4)
                    target = sheet.cell(row=row, column=3)
                    if not isinstance(source, MergedCell):
                        target._style = copy(source._style)
                        target.number_format = source.number_format
                sheet.column_dimensions[get_column_letter(3)].width = 16
    else:
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Campañas WO"
        for index, name in enumerate(WORKOVER_COLUMNS, 1):
            sheet.cell(row=4, column=index, value=name)
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
