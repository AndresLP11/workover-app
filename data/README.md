# Datos locales

Este repositorio privado incluye los datos operativos autorizados para que el computador de destino pueda abrir el dashboard con la información disponible.

Antes de iniciar la aplicación por primera vez, copia la base transferida al nombre que utiliza el servidor:

```powershell
Copy-Item .\data\campana_workover_transfer.sqlite3 .\data\campana_workover.sqlite3
```

La copia contiene 128 Workovers, 54.534 registros de producción y los datos P50 vigentes al momento de prepararla. Se quitaron las cuentas y hashes de contraseñas; al iniciar, el servidor creará un administrador nuevo y mostrará la contraseña inicial en la consola si no se configura `WO_ADMIN_PASSWORD`.

También se incluyen el seguimiento fuente (`Seguimiento Workover Castilla.xlsx`), la semilla legado (`outputs/Datos_Campana_WO.xlsx`), los archivos de `p50/` y el extracto de producción `sql/ConsultaSQL.xlsx`. Los archivos demo permanecen como bases separadas.
