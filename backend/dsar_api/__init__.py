"""Application factory del backend DSAR (ISO/IEC 27701)."""
from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, request

from .errors import register_error_handlers
from .extensions import cors, db


def create_app(config_name: str | None = None) -> Flask:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    # La configuración lee el entorno al importar: cargar .env antes.
    from .config import ProductionConfig, get_config, environment_overrides, schema_engine_options

    # Directorio real: funciona también en Windows y en ZIP sin symlinks.
    static_dir = Path(__file__).resolve().parents[2] / 'frontend'
    app = Flask(__name__, instance_relative_config=False,
                static_folder=str(static_dir), static_url_path='/static')
    config = get_config(config_name)
    if config is ProductionConfig:
        ProductionConfig.validate()
    app.config.from_object(config)
    if not app.config.get("TESTING"):
        app.config.update(environment_overrides())
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = schema_engine_options(
        app.config["SQLALCHEMY_DATABASE_URI"], app.config["DB_SCHEMA"]
    )
    if app.config["DSAR_INTAKE_MODE"] not in ("direct", "n8n"):
        raise RuntimeError("DSAR_INTAKE_MODE debe ser direct o n8n.")
    if not 1 <= app.config["N8N_TIMEOUT_SECONDS"] <= 30:
        raise RuntimeError("N8N_TIMEOUT_SECONDS debe estar entre 1 y 30.")
    if not 5 <= app.config["OLLAMA_TIMEOUT_SECONDS"] <= 600:
        raise RuntimeError("OLLAMA_TIMEOUT_SECONDS debe estar entre 5 y 600.")
    if not 1000 <= app.config["LLM_CONTEXT_MAX_CHARS"] <= 50000:
        raise RuntimeError("LLM_CONTEXT_MAX_CHARS debe estar entre 1000 y 50000.")
    if not 1 <= app.config["LLM_EVIDENCE_LIMIT"] <= 12:
        raise RuntimeError("LLM_EVIDENCE_LIMIT debe estar entre 1 y 12.")
    if not 0 <= app.config["LLM_GUIDE_LIMIT"] <= 5:
        raise RuntimeError("LLM_GUIDE_LIMIT debe estar entre 0 y 5.")
    if not 100 <= app.config["LLM_MAX_OUTPUT_TOKENS"] <= 1200:
        raise RuntimeError("LLM_MAX_OUTPUT_TOKENS debe estar entre 100 y 1200.")

    # Carpeta para la BD SQLite local (ignorada por git).
    (Path(__file__).resolve().parent.parent / "instance").mkdir(exist_ok=True)

    db.init_app(app)
    cors.init_app(
        app,
        resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}},
        allow_headers=["Content-Type", "X-API-Key", "Authorization", "Idempotency-Key"],
    )

    from . import models  # noqa: F401  (registra tablas en el metadata)
    from .api import register_blueprints
    from .cli import register_cli

    register_blueprints(app)
    register_error_handlers(app)
    register_cli(app)

    @app.after_request
    def private_responses(response):
        if request.path.startswith('/api/'):
            response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    @app.get('/')
    @app.get('/agente')
    def agent_panel():
        return app.send_static_file('agent.html')

    @app.get('/solicitudes')
    def portal():
        return app.send_static_file('index.html')

    @app.get('/dpo')
    def dpo_panel():
        return app.send_static_file('dpo.html')

    if app.config.get("TESTING"):
        with app.app_context():
            db.create_all()

    return app
