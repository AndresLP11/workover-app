"""Compatibility entry point for one-off central-data synchronization."""

from .central_store import CentralStore
from .config import SQL_UID, SQL_PWD


def actualizar_fuente_central() -> dict[str, int]:
    store = CentralStore()
    store.bootstrap()
    if SQL_UID and SQL_PWD:
        from .database import cargar_produccion_sql

        production = cargar_produccion_sql()
        if production.empty:
            raise RuntimeError("La consulta SQL no devolvió datos; se conserva la producción existente.")
        store.replace_production(production, "SQL Ecopetrol")
    return store.counts()
