from pathlib import Path
import os

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "outputs"
QUERY_FILE = BASE_DIR / "src" / "query.sql"
INPUT_EXCEL = DATA_DIR / "Seguimiento Workover Castilla.xlsx"
SQL_SNAPSHOT = BASE_DIR / "sql" / "ConsultaSQL.xlsx"
OUTPUT_EXCEL = OUTPUT_DIR / "Datos_Campana_WO.xlsx"

SQL_DRIVER = os.getenv("WO_SQL_DRIVER", "SQL Server")
SQL_SERVER = os.getenv("WO_SQL_SERVER", "miaeuecpprdavm.3835c682cbdd.database.windows.net")
SQL_DATABASE = os.getenv("WO_SQL_DATABASE", "dbmiaeuprdavm")
SQL_UID = os.getenv("WO_SQL_UID", "")
SQL_PWD = os.getenv("WO_SQL_PWD", "")
