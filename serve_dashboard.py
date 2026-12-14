from __future__ import annotations

from email.parser import BytesParser
from email.policy import default
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import os
import secrets
import socket
import threading
import time
from urllib.parse import urlsplit
from io import BytesIO

import pandas as pd

from src.central_store import CentralStore, form_schema, workover_template
from src.config import SQL_UID, SQL_PWD

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
STORE = CentralStore()
DEMO_MODE = os.getenv("WO_DEMO_MODE", "0") == "1"
if DEMO_MODE:
    STORE.seed_demo()
else:
    STORE.bootstrap()
ADMIN_USER = os.getenv("WO_ADMIN_USER", "admin").strip().lower()
ADMIN_PASSWORD = os.getenv("WO_ADMIN_PASSWORD") or os.getenv("WO_ACCESS_PASSWORD") or secrets.token_urlsafe(12)
if os.getenv("WO_RESET_ADMIN") == "1":
    STORE.reset_user_password_by_username(ADMIN_USER, ADMIN_PASSWORD)
ADMIN_NAME, ADMIN_GENERATED = STORE.ensure_admin(ADMIN_USER, ADMIN_PASSWORD)
SESSION_TTL = 8 * 60 * 60
SESSIONS: dict[str, tuple[float, dict]] = {}
DASHBOARD_CACHE = None
DASHBOARD_CACHE_LOCK = threading.Lock()
MAX_UPLOAD_BYTES = 30 * 1024 * 1024

if ADMIN_GENERATED:
    print(f"Usuario administrador inicial: {ADMIN_NAME}")
    print(f"Contraseña administrador inicial: {ADMIN_PASSWORD}")


def refresh_production() -> None:
    """Refresh the SQLite production table using the configured SQL Server connection."""
    try:
        from src.database import cargar_produccion_sql

        production = cargar_produccion_sql()
        if production.empty:
            raise RuntimeError("La consulta SQL no devolvió datos; se conserva la última producción disponible.")
        rows = STORE.replace_production(production, "SQL Ecopetrol")
        invalidate_dashboard_cache()
        STORE.set_metadata("sql_sync", {"ok": True, "rows": rows, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "error": None})
        print(f"Producción SQL actualizada: {rows:,} filas.")
    except Exception as exc:
        STORE.set_metadata("sql_sync", {"ok": False, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "error": str(exc)})
        print(f"No fue posible actualizar producción SQL: {exc}")


def invalidate_dashboard_cache() -> None:
    global DASHBOARD_CACHE
    with DASHBOARD_CACHE_LOCK:
        DASHBOARD_CACHE = None


def dashboard_payload() -> dict:
    global DASHBOARD_CACHE
    with DASHBOARD_CACHE_LOCK:
        if DASHBOARD_CACHE is None:
            data = STORE.dashboard_data()
            data["calibrations"] = STORE.list_projections()
            data.update(STORE.get_p50_data())
            data["production_loading"] = STORE.get_metadata("production_loading", {})
            data["p50_updated"] = STORE.get_metadata("p50_data", {}).get("updated_at")
            DASHBOARD_CACHE = data
        return DASHBOARD_CACHE


def _load_workover_production(well: str | None) -> None:
    try:
        STORE.set_metadata("production_loading", {"well": well, "at": time.time()})
        added = STORE.ensure_snapshot_production([well] if well else [])
        if added:
            invalidate_dashboard_cache()
        STORE.set_metadata("production_loading", {})
        invalidate_dashboard_cache()
    except Exception as exc:
        STORE.set_metadata("production_loading", {"well": well, "error": str(exc)})
        invalidate_dashboard_cache()
        print(f"No se pudo cargar producción local para {well}: {exc}")


def start_sql_scheduler() -> None:
    if not (SQL_UID and SQL_PWD):
        print("Actualización SQL automática desactivada: configure WO_SQL_UID y WO_SQL_PWD para habilitarla.")
        return
    try:
        interval = max(300, int(os.getenv("WO_SQL_REFRESH_SECONDS", "86400")))
    except ValueError:
        interval = 86400

    def run() -> None:
        while True:
            refresh_production()
            time.sleep(interval)

    threading.Thread(target=run, name="sql-production-refresh", daemon=True).start()
    print(f"Actualización SQL automática habilitada cada {interval} segundos.")


class Handler(SimpleHTTPRequestHandler):
    server_version = "CampanaWorkover/1.0"

    def _current_user(self) -> dict | None:
        cookie = self.headers.get("Cookie", "")
        token = next((part.split("=", 1)[1] for part in cookie.split("; ") if part.startswith("access_session=")), "")
        session = SESSIONS.get(token)
        if session and session[0] > time.time():
            if not STORE.is_user_active(int(session[1]["id"])):
                SESSIONS.pop(token, None)
                return None
            SESSIONS[token] = (time.time() + SESSION_TTL, session[1])
            return session[1]
        if token:
            SESSIONS.pop(token, None)
        return None

    def _authorized(self) -> bool:
        return self._current_user() is not None

    def _require_auth(self) -> bool:
        if self._authorized():
            return True
        self._send_json({"error": "Se requiere la clave del dashboard."}, 401)
        return False

    def _same_host_origin(self) -> str | None:
        origin = self.headers.get("Origin")
        if not origin:
            return None
        origin_host = urlsplit(origin).hostname
        request_host = urlsplit("//" + self.headers.get("Host", "")).hostname
        return origin if origin_host and origin_host == request_host else None

    def end_headers(self) -> None:
        origin = self._same_host_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.send_header("Access-Control-Allow-Credentials", "true")
            self.send_header("Access-Control-Max-Age", "600")
            self.send_header("Vary", "Origin")
        super().end_headers()

    def _send_json(self, data: object, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        if not self._same_host_origin():
            return self._send_json({"error": "Origen no permitido."}, 403)
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _read_body(self) -> bytes:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("Tamaño de solicitud inválido.")
        if length <= 0:
            raise ValueError("La solicitud está vacía.")
        if length > MAX_UPLOAD_BYTES:
            raise OverflowError("El archivo supera el límite de 30 MB.")
        return self.rfile.read(length)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/login-status":
            return self._send_json({"authenticated": self._authorized(), "user": self._current_user()})
        if path == "/api/workovers/template":
            body = workover_template()
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            self.send_header("Content-Disposition", 'attachment; filename="Plantilla_Workovers.xlsx"')
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        protected_get = False
        if protected_get and not self._require_auth():
            return
        if path == "/api/dashboard":
            return self._send_json(dashboard_payload())
        if path == "/api/workovers/schema":
            schema = form_schema()
            schema["wells"] = STORE.known_wells()
            return self._send_json(schema)
        if path == "/api/status":
            p50 = STORE.get_metadata("p50_data", {})
            return self._send_json({"counts": STORE.counts(), "production_source": STORE.get_metadata("production_source"), "production_loading": STORE.get_metadata("production_loading", {}), "workover_updated": STORE.get_metadata("workover_modified"), "p50_updated": p50.get("updated_at"), "sql_sync": STORE.get_metadata("sql_sync"), "workover_import": STORE.get_metadata("workover_import"), "sql_configured": bool(SQL_UID and SQL_PWD)})
        if path == "/api/users":
            current_user = self._current_user()
            if not current_user or not current_user["is_admin"]:
                return self._send_json({"error": "Solo un administrador puede consultar usuarios."}, 403)
            return self._send_json({"users": STORE.list_users()})
        if path == "/api/audit":
            current_user = self._current_user()
            if not current_user or not current_user["is_admin"]:
                return self._send_json({"error": "Solo un administrador puede consultar auditoría."}, 403)
            return self._send_json({"entries": STORE.list_audit()})
        if path in {"/", ""}:
            self.path = "/app/Campana_WO_v29.html"
        return super().do_GET()

    def do_POST(self):
        path = urlsplit(self.path).path
        try:
            if path == "/api/logout":
                cookie = self.headers.get("Cookie", "")
                token = next((part.split("=", 1)[1] for part in cookie.split("; ") if part.startswith("access_session=")), "")
                SESSIONS.pop(token, None)
                self.send_response(204)
                self.send_header("Set-Cookie", "access_session=; Max-Age=0; Path=/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if path in {"/api/import-workovers", "/api/workovers", "/api/p50", "/api/workovers-with-p50"} and not self._require_auth():
                return
            body = self._read_body()
            if path == "/api/login":
                payload = json.loads(body.decode("utf-8"))
                user = STORE.authenticate_user(str(payload.get("username", "")), str(payload.get("password", "")))
                if not user:
                    return self._send_json({"error": "Usuario o contraseña incorrectos."}, 401)
                token = secrets.token_urlsafe(32)
                SESSIONS[token] = (time.time() + SESSION_TTL, user)
                self.send_response(200)
                self.send_header("Set-Cookie", f"access_session={token}; HttpOnly; SameSite=Lax; Max-Age={SESSION_TTL}; Path=/")
                self.send_header("Content-Type", "application/json; charset=utf-8")
                login_body = json.dumps({"user": user}, ensure_ascii=False).encode("utf-8")
                self.send_header("Content-Length", str(len(login_body)))
                self.end_headers()
                self.wfile.write(login_body)
                return
            if path == "/api/password":
                if not self._require_auth():
                    return
                payload = json.loads(body.decode("utf-8"))
                new_password = str(payload.get("new_password", ""))
                current_user = self._current_user()
                if not current_user or not current_user["is_admin"]:
                    return self._send_json({"error": "Solo un administrador puede cambiar contraseñas."}, 403)
                if len(new_password) < 8:
                    return self._send_json({"error": "La nueva clave debe tener al menos 8 caracteres."}, 400)
                user_id = int(payload.get("user_id", current_user["id"]))
                with STORE.connect() as conn:
                    row = conn.execute("SELECT username FROM users WHERE id=?", (user_id,)).fetchone()
                if not row:
                    return self._send_json({"error": "Usuario no encontrado."}, 404)
                STORE.reset_user_password(user_id, new_password)
                STORE.audit(current_user["username"], "RESET_PASSWORD", "user", str(user_id), {"target": row["username"]})
                return self._send_json({"message": "Contraseña actualizada."})
            if path == "/api/projections":
                current_user = self._current_user()
                if not current_user:
                    return self._send_json({"error": "Debes iniciar sesión para modificar proyecciones."}, 401)
                payload = json.loads(body.decode("utf-8"))
                well = str(payload.get("well", "")).strip()
                q0 = float(payload.get("q0"))
                reference_date = str(payload.get("reference_date", ""))
                decline_daily = float(payload.get("decline_daily"))
                if not well or not reference_date or q0 <= 0 or decline_daily <= 0:
                    return self._send_json({"error": "Los datos de la proyección no son válidos."}, 400)
                STORE.save_projection(well, q0, reference_date, decline_daily, current_user["username"])
                STORE.audit(current_user["username"], "SAVE_PROJECTION", "projection", well)
                invalidate_dashboard_cache()
                return self._send_json({"message": "Proyección guardada."})
            if path == "/api/projections/delete":
                current_user = self._current_user()
                if not current_user:
                    return self._send_json({"error": "Debes iniciar sesión para modificar proyecciones."}, 401)
                payload = json.loads(body.decode("utf-8"))
                well = str(payload.get("well", "")).strip()
                STORE.delete_projection(well)
                STORE.audit(current_user["username"], "DELETE_PROJECTION", "projection", well)
                invalidate_dashboard_cache()
                return self._send_json({"message": "Proyección restablecida."})
            if path == "/api/users":
                current_user = self._current_user()
                if not current_user or not current_user["is_admin"]:
                    return self._send_json({"error": "Solo un administrador puede gestionar usuarios."}, 403)
                payload = json.loads(body.decode("utf-8"))
                STORE.create_user(str(payload.get("username", "")), str(payload.get("password", "")), bool(payload.get("is_admin", False)))
                STORE.audit(current_user["username"], "CREATE_USER", "user", str(payload.get("username", "")).strip().lower(), {"is_admin": bool(payload.get("is_admin", False))})
                return self._send_json({"message": "Usuario creado."}, 201)
            if path == "/api/users/deactivate":
                current_user = self._current_user()
                if not current_user or not current_user["is_admin"]:
                    return self._send_json({"error": "Solo un administrador puede desactivar usuarios."}, 403)
                payload = json.loads(body.decode("utf-8"))
                user_id = int(payload.get("user_id"))
                if user_id == current_user["id"]:
                    return self._send_json({"error": "No puedes desactivar tu propio usuario."}, 400)
                STORE.deactivate_user(user_id)
                STORE.audit(current_user["username"], "DEACTIVATE_USER", "user", str(user_id))
                return self._send_json({"message": "Usuario desactivado."})
            if path == "/api/workovers":
                try:
                    payload = json.loads(body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    return self._send_json({"error": f"JSON inválido: {exc}"}, 400)
                result = STORE.register_workover(payload)
                current_user = self._current_user()
                STORE.audit(current_user["username"], "REGISTER_WORKOVER", "workover", str(result.get("number")), {"source": "formulario", "pozo": payload.get("POZO")})
                invalidate_dashboard_cache()
                threading.Thread(target=_load_workover_production, args=(payload.get("POZO"),), daemon=True).start()
                return self._send_json({"message": "Workover guardado correctamente.", **result}, 201)
            if path == "/api/workovers-with-p50":
                content_type = self.headers.get("Content-Type", "")
                if "multipart/form-data" not in content_type.lower():
                    return self._send_json({"error": "El Workover con P50 debe enviarse como multipart/form-data."}, 400)
                mime = BytesParser(policy=default).parsebytes(b"Content-Type: " + content_type.encode("ascii", "replace") + b"\r\nMIME-Version: 1.0\r\n\r\n" + body)
                payload_part = next((part for part in mime.iter_parts() if part.get_param("name", header="content-disposition") == "payload"), None)
                p50_part = next((part for part in mime.iter_parts() if part.get_param("name", header="content-disposition") == "p50_file"), None)
                if payload_part is None or p50_part is None:
                    return self._send_json({"error": "Faltan los datos del Workover o el archivo P50."}, 400)
                payload = json.loads(payload_part.get_payload(decode=True).decode("utf-8"))
                result = STORE.register_workover(payload)
                p50_content = p50_part.get_payload(decode=True) or b""
                book = pd.ExcelFile(BytesIO(p50_content))
                p50_sheet = next((name for name in book.sheet_names if "P50" in name.upper()), None)
                map_sheet = next((name for name in book.sheet_names if "MAPEO" in name.upper()), None)
                if not p50_sheet:
                    return self._send_json({"error": "El Excel P50 no contiene una hoja P50."}, 400)
                p50_rows = pd.read_excel(book, sheet_name=p50_sheet).where(lambda frame: frame.notna(), None).to_dict("records")
                map_rows = pd.read_excel(book, sheet_name=map_sheet).where(lambda frame: frame.notna(), None).to_dict("records") if map_sheet else []
                current_user = self._current_user()
                STORE.save_p50_data(p50_rows, map_rows, Path(p50_part.get_filename() or "p50.xlsx").name, current_user["username"])
                STORE.audit(current_user["username"], "REGISTER_WORKOVER_WITH_P50", "workover", str(result.get("number")), {"pozo": payload.get("POZO"), "p50_rows": len(p50_rows)})
                invalidate_dashboard_cache()
                threading.Thread(target=_load_workover_production, args=(payload.get("POZO"),), daemon=True).start()
                return self._send_json({"message": "Workover y P50 guardados correctamente.", **result, "p50_rows": len(p50_rows)}, 201)
            if path == "/api/import-workovers":
                content_type = self.headers.get("Content-Type", "")
                if "multipart/form-data" not in content_type.lower():
                    return self._send_json({"error": "Envía el archivo como multipart/form-data."}, 400)
                mime = BytesParser(policy=default).parsebytes(
                    b"Content-Type: " + content_type.encode("ascii", "replace") + b"\r\nMIME-Version: 1.0\r\n\r\n" + body
                )
                upload = next((part for part in mime.iter_parts() if part.get_content_disposition() == "form-data" and part.get_param("name", header="content-disposition") == "file"), None)
                if upload is None:
                    return self._send_json({"error": "No se recibió el Excel."}, 400)
                filename = Path(upload.get_filename() or "workovers.xlsx").name
                if Path(filename).suffix.lower() not in {".xlsx", ".xlsm", ".xls"}:
                    return self._send_json({"error": "Selecciona un archivo Excel (.xlsx, .xlsm o .xls)."}, 400)
                summary = STORE.import_workbook(upload.get_payload(decode=True) or b"", filename)
                invalidate_dashboard_cache()
                current_user = self._current_user()
                STORE.audit(current_user["username"], "IMPORT_WORKOVERS", "excel", filename, {"inserted": summary["inserted"], "updated": summary["updated"], "invalid": summary["invalid"]})
                return self._send_json({"message": "Importación procesada.", **summary})
            if path == "/api/p50":
                content_type = self.headers.get("Content-Type", "")
                if "multipart/form-data" not in content_type.lower():
                    return self._send_json({"error": "Envía el archivo P50 como multipart/form-data."}, 400)
                mime = BytesParser(policy=default).parsebytes(b"Content-Type: " + content_type.encode("ascii", "replace") + b"\r\nMIME-Version: 1.0\r\n\r\n" + body)
                upload = next((part for part in mime.iter_parts() if part.get_content_disposition() == "form-data" and part.get_param("name", header="content-disposition") == "file"), None)
                if upload is None:
                    return self._send_json({"error": "No se recibió el archivo P50."}, 400)
                content = upload.get_payload(decode=True) or b""
                book = pd.ExcelFile(BytesIO(content))
                sheet_names = book.sheet_names
                p50_sheet = next((name for name in sheet_names if "P50" in name.upper()), None)
                map_sheet = next((name for name in sheet_names if "MAPEO" in name.upper()), None)
                if not p50_sheet:
                    return self._send_json({"error": "El Excel debe tener una hoja P50."}, 400)
                p50_rows = pd.read_excel(book, sheet_name=p50_sheet).where(lambda frame: frame.notna(), None).to_dict("records")
                map_rows = pd.read_excel(book, sheet_name=map_sheet).where(lambda frame: frame.notna(), None).to_dict("records") if map_sheet else []
                current_user = self._current_user()
                filename = Path(upload.get_filename() or "p50.xlsx").name
                STORE.save_p50_data(p50_rows, map_rows, filename, current_user["username"])
                STORE.audit(current_user["username"], "IMPORT_P50", "p50", filename, {"rows": len(p50_rows), "mapping_rows": len(map_rows)})
                invalidate_dashboard_cache()
                return self._send_json({"message": "P50 cargado en la fuente central.", "rows": len(p50_rows), "mapping_rows": len(map_rows)})
            return self._send_json({"error": "Ruta no encontrada."}, 404)
        except FileExistsError as exc:
            return self._send_json({"error": str(exc)}, 409)
        except OverflowError as exc:
            return self._send_json({"error": str(exc)}, 413)
        except ValueError as exc:
            return self._send_json({"error": str(exc)}, 400)
        except Exception as exc:
            return self._send_json({"error": f"No se pudo procesar la solicitud: {exc}"}, 500)


if __name__ == "__main__":
    start_sql_scheduler()
    hostname = socket.gethostname()
    server = ThreadingHTTPServer(("0.0.0.0", int(os.getenv("WO_PORT", "8053"))), Handler)
    print(f"Dashboard y registro Workover: http://{hostname}:{server.server_port}")
    print(f"Base central SQLite: {STORE.database}")
    server.serve_forever()
