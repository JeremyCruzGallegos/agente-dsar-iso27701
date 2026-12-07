"""Comprueba conexión y permisos PostgreSQL sin imprimir credenciales ni modificar datos."""
import json
import sys
from pathlib import Path

from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from dsar_api import create_app  # noqa: E402
from dsar_api.extensions import db  # noqa: E402


def main() -> int:
    app = create_app()
    with app.app_context():
        if db.engine.dialect.name != "postgresql":
            raise RuntimeError("Esta comprobación requiere PostgreSQL.")
        row = db.session.execute(text("""
            SELECT current_database(), current_user, current_schema(),
                   has_schema_privilege(current_user, current_schema(), 'USAGE'),
                   has_schema_privilege(current_user, current_schema(), 'CREATE')
        """)).one()
        result = dict(zip(("database", "user", "schema", "usage", "create"), row))
        result["expected_schema"] = app.config["DB_SCHEMA"]
        result["schema_matches"] = bool(result["schema"] == result["expected_schema"])
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["schema_matches"] and result["usage"] and result["create"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
