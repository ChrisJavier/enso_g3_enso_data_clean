"""Adaptador HTTP de la API de predicción."""

import json
import sqlite3

from flask import Flask, g, request
from werkzeug.exceptions import BadRequest

from enso_prediction_service.prediction_registry import PredictionRegistry
from enso_prediction_service.predictions import RequestError, predict


def create_app(config_path="config/modeling.ini"):
    app = Flask(__name__)
    registry = PredictionRegistry(config_path)

    @app.before_request
    def identify_database():
        if request.endpoint in {"products", "with_enso", "without_enso", "by_body"}:
            g.database_version = registry.database_version

    @app.after_request
    def report_database(response):
        if response.status_code == 200 and "database_version" in g:
            try:
                if registry.database_version == g.database_version:
                    response.headers["X-Database-SHA256"] = g.database_version
                    return response
            except sqlite3.Error:
                app.logger.exception("No se pudo verificar la versión de la base.")
            return app.make_response(({"code": "data_unavailable",
                                       "message": "La base cambió. Repite la consulta."}, 503))
        return response

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    @app.get("/api/v1/products")
    def products():
        return {"products": registry.data.products()}

    @app.errorhandler(RequestError)
    def invalid(error):
        return {"code": error.code, "message": str(error)}, error.status

    @app.errorhandler(sqlite3.Error)
    def database_unavailable(error):
        app.logger.exception("Error al consultar la base de predicciones.")
        return {"code": "data_unavailable", "message": "No se pudo consultar la base de datos."}, 503

    def query(climate):
        if any(len(values) != 1 for _, values in request.args.lists()):
            raise RequestError("invalid_request", "Se recibió un parámetro repetido.")
        params = request.args.to_dict()
        if climate and "enso" in params:
            try:
                params["enso"] = json.loads(params["enso"])
            except (ValueError, RecursionError):
                raise RequestError("invalid_enso", "enso debe contener un objeto JSON válido.")
        return predict(registry, params, climate)

    @app.get("/api/v1/predictions/with-enso")
    def with_enso():
        return query(True)

    @app.get("/api/v1/predictions/without-enso")
    def without_enso():
        return query(False)

    @app.post("/api/v1/predictions")
    def by_body():
        if request.mimetype != "application/json":
            raise RequestError("unsupported_media_type", "Usa application/json.", 415)
        try:
            params = request.get_json()
        except BadRequest:
            raise RequestError("invalid_json", "Cuerpo JSON inválido.", 400)
        return predict(registry, params, isinstance(params, dict) and "enso" in params)

    return app
