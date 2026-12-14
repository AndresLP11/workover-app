"""Reset the local dashboard administrator password interactively."""

from __future__ import annotations

import getpass
import sys

from src.central_store import CentralStore, DB_FILE


def main() -> int:
    if not DB_FILE.exists():
        print(
            f"No se encontró la base local: {DB_FILE}\n"
            "Primero copia data/campana_workover_transfer.sqlite3 como "
            "data/campana_workover.sqlite3.",
            file=sys.stderr,
        )
        return 1

    while True:
        password = getpass.getpass("Nueva contraseña para admin (mínimo 8 caracteres): ")
        if len(password) < 8:
            print("La contraseña debe tener al menos 8 caracteres.")
            continue
        confirmation = getpass.getpass("Confirma la nueva contraseña: ")
        if password != confirmation:
            print("Las contraseñas no coinciden. Inténtalo de nuevo.")
            continue
        break

    store = CentralStore()
    store.reset_user_password_by_username("admin", password)
    if not store.authenticate_user("admin", password):
        print("No fue posible verificar la nueva contraseña.", file=sys.stderr)
        return 1

    print(f"Contraseña de admin restablecida correctamente en {store.database}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
