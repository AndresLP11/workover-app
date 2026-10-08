import pyodbc
import pandas as pd
from .config import QUERY_FILE, SQL_DRIVER, SQL_SERVER, SQL_DATABASE, SQL_UID, SQL_PWD

def cargar_produccion_sql() -> pd.DataFrame:
    if not SQL_UID or not SQL_PWD:
        raise RuntimeError("Faltan WO_SQL_UID y/o WO_SQL_PWD en las variables de entorno de la VM.")

    query = QUERY_FILE.read_text(encoding="utf-8")
    conn_str = (
        f"DRIVER={{{SQL_DRIVER}}};"
        f"SERVER={SQL_SERVER};"
        f"DATABASE={SQL_DATABASE};"
        f"UID={SQL_UID};"
        f"PWD={SQL_PWD};"
    )
    with pyodbc.connect(conn_str) as conn:
        cursor = conn.cursor()
        cursor.execute(query)
        rows = cursor.fetchall()
        if not rows:
            return pd.DataFrame()
        columns = [col[0] for col in cursor.description]
        return pd.DataFrame([list(r) for r in rows], columns=columns)
