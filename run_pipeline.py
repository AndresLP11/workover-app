"""Optional one-off refresh. The dashboard server also refreshes SQL automatically."""

from src.pipeline import actualizar_fuente_central


if __name__ == "__main__":
    counts = actualizar_fuente_central()
    print(f"Fuente central actualizada: {counts['workovers']:,} Workovers y {counts['production']:,} registros de producción.")
