# Campaña Workover Castilla

Dashboard web con registro por formulario y carga Excel conectados a una única base central SQLite. El dashboard consulta directamente esa base; no necesita generar ni volver a cargar un Excel intermedio.

## Probar localmente, sin VM ni permisos de administrador

1. Abre PowerShell normal en la carpeta del proyecto y comprueba Python: `python --version`.
2. Este proyecto incluye dependencias offline para Python 3.13 y 3.14. Si falta `pandas`, para Python 3.13 ejecuta `python -m pip install --user --no-index --find-links .\packages pandas openpyxl`; para Python 3.14 cambia la carpeta a `.\packages314`. Si la empresa no permite instalar paquetes de Python para tu usuario, solicita a TI que lo haga.
3. En una copia nueva, antes del primer arranque, instala la base transferida con `Copy-Item .\data\campana_workover_transfer.sqlite3 .\data\campana_workover.sqlite3`. No reemplaces una base local existente sin respaldarla. No uses el `.venv` copiado desde otro equipo: contiene una ruta al Python del equipo original. Inicia con `python .\serve_dashboard.py` (no requiere ejecutar un archivo PowerShell).
4. Mantén esa ventana abierta y abre **http://localhost:8053**. Para detenerlo, vuelve a PowerShell y presiona `Ctrl+C`.

El dashboard y las gráficas son visibles sin autenticación. Para registrar Workovers o cargar Excel se solicita login individual. Cada usuario tiene su propia cuenta; el administrador inicial puede crear usuarios y cambiar la contraseña del administrador. No se usan cuentas compartidas ni roles complejos. Para establecer el administrador inicial antes del primer arranque, define `$env:WO_ADMIN_USER="admin"` y `$env:WO_ADMIN_PASSWORD="UnaClaveSegura123"`; si no defines la contraseña, el servidor genera una y la imprime en la consola. No necesitas credenciales SQL ni `pyodbc` para probar el formulario y la carga de Workovers.

Para restablecer la clave local si la olvidaste, detén el servidor y ejecuta en PowerShell:

```powershell
$env:WO_ACCESS_PASSWORD="NuevaClaveSegura123"
$env:WO_RESET_PASSWORD="1"
python .\serve_dashboard.py
```

Después de iniciar, puedes eliminar la variable de restablecimiento con `$env:WO_RESET_PASSWORD=""` y mantener la ventana del servidor abierta.

Para restablecer específicamente el usuario administrador, detén el servidor, actualiza el repositorio y ejecuta `python .\reset_admin.py`. La herramienta pedirá la nueva clave sin mostrarla y la guardará en la base local; luego inicia normalmente con `python .\serve_dashboard.py` y entra como `admin`.

### Compartir una prueba sin modificar los datos locales

Inicia una segunda instancia con `& "$PWD\start_demo.ps1"` en otra ventana de PowerShell normal. Usa el enlace **http://<IP-de-tu-computador>:8054** para tu compañera. Esta instancia guarda los registros en `data/campana_workover_demo.sqlite3`, separada de `data/campana_workover.sqlite3`; lo que ella agregue o cargue no cambia la base principal. Mantén el computador y la ventana de prueba encendidos mientras ella la usa.

La base demo conserva sus cambios si reinicias esa instancia. Para empezar de cero, cierra la instancia demo y elimina `data/campana_workover_demo.sqlite3` y los archivos auxiliares con el mismo nombre. El acceso desde otro computador depende de que la red permita TCP 8054; si el enlace no abre, pide a TI que habilite ese puerto en la red interna.

Para compartir con alguien fuera de la red corporativa, inicia `& "$PWD\start_external_demo.ps1"` en otra ventana; usa datos ficticios y solicita autenticación Basic con una contraseña temporal que imprime la consola. En una segunda ventana ejecuta `npx --yes localtunnel --port 8055`; comparte con la persona el enlace HTTPS que imprime el túnel y el usuario/contraseña de la demo. El enlace dura mientras estén abiertos el servidor demo y el túnel; no uses esta modalidad para publicar la base local normal.

## Workovers

- **+ Registrar Workover**: formulario con las 47 columnas de la hoja `Campañas WO`. Las secciones siguen los grupos del libro.
- **Cargar Excel**: lee la hoja `Campañas WO` (o `MODULO INTEGRAL` si no existe la principal), valida filas, agrega nuevas y actualiza existentes. No requiere generar archivos intermedios.
- Junto a **Seleccionar Excel** está disponible **Descargar plantilla**. Genera `Plantilla_Workovers.xlsx` en blanco con las 47 columnas exactas y 200 filas preparadas para carga masiva. Complete una fila por Workover y no cambie los encabezados.
- Los únicos campos obligatorios del formulario son `POZO` y `ESTADO`. Fechas: `FECHA FIN EJECUCIÓN`, `FECHA PRUEBA` y `FECHA EN RUTA`. Métricas, producción, reservas y costos son numéricos; alcance y observaciones son texto. Tipo, estado e indicadores documentales ofrecen listas; área y proyecto muestran sugerencias.
- La identidad prioriza `N°`; si falta, usa `POZO + FECHA FIN EJECUCIÓN`. Para Workovers sin fecha intenta vincular un único registro abierto del pozo. `POZO` no basta como identificador: CASTILLA-24:1 aparece más de una vez en el Excel.
- El formulario valida `POZO` contra el catálogo de `SARTA` disponible en `sql/ConsultaSQL.xlsx` y en la producción central. Un pozo que no aparezca allí no se puede registrar; primero debe llegar en una actualización SQL o en un nuevo extracto autorizado.
- El dashboard sigue mostrando Workovers ejecutados con fecha y producción asociada, utilizando la intervención más reciente por pozo. Los cambios actualizan la página actual y otras páginas abiertas los detectan cada 30 segundos.

## Datos centrales y SQL

La base normal es `data/campana_workover.sqlite3`. En el primer arranque importa los Workovers desde `data/Seguimiento Workover Castilla.xlsx` y la producción inicial desde `outputs/Datos_Campana_WO.xlsx`; si este no existe, utiliza `sql/ConsultaSQL.xlsx` filtrado a los pozos ejecutados. Una vez inicializada la base, el dashboard consulta SQLite, no esos libros.

`src/query.sql` es la consulta SQL Server existente: usa cuatro `ITEM_ID`, consulta datos diarios desde `2025-01-01` y entrega, entre otras, las columnas `FECHA`, `SARTA`, `CRUDO_PRORR` y `AGUA_PRORR`. `sql/ConsultaSQL.xlsx` contiene un extracto de resultados (588.940 filas), no credenciales. La conexión está preparada en `src/database.py`; `WO_SQL_UID` y `WO_SQL_PWD` están vacías por defecto. Cuando se configuren en la VM, el servidor consultará SQL al iniciar y cada 24 horas (`WO_SQL_REFRESH_SECONDS` permite cambiar el intervalo; mínimo 300 segundos). Si SQL falla, conserva la última producción central.

## Despliegue permanente en una VM Windows

1. Instala Python y el controlador ODBC de SQL Server. Crea el entorno y sus dependencias:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

2. Cuando estén disponibles, configura `WO_SQL_UID` y `WO_SQL_PWD` como variables de entorno de máquina.
3. Abre PowerShell como administrador y ejecuta `& "$PWD\install_vm_task.ps1"`. Esto instala/inicia la tarea de Windows y abre TCP 8053 en el firewall local.
4. Comparte `http://<IP-o-nombre-de-la-VM>:8053` con usuarios autorizados de la red. Después de copiar una versión nueva, vuelve a ejecutar el instalador para reiniciar la tarea.

## Archivos principales

- `app/Campana_WO_v29.html`: dashboard, formulario y carga de Excel.
- `serve_dashboard.py`: servidor web, API y actualización SQL programada.
- `start_local.ps1`: servidor local sobre la base principal, puerto 8053.
- `start_demo.ps1`: servidor de prueba aislado, puerto 8054.
- `start_external_demo.ps1`: demo ficticia protegida con contraseña, puerto 8055.
- `install_vm_task.ps1`: instalación permanente en Windows.
- `src/central_store.py`: almacenamiento, validación, importación y consultas SQLite.
- `src/database.py` y `src/query.sql`: conexión y consulta de producción.
