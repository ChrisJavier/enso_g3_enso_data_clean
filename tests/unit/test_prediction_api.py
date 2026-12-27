import json
import sqlite3
import tempfile
import unittest
from configparser import ConfigParser
from contextlib import redirect_stdout
from importlib.util import find_spec
from io import StringIO
from pathlib import Path

from enso_g3_enso_data_clean.domain.forecasting import month_end, month_position, time_id


@unittest.skipUnless(all(find_spec(p) for p in ("flask", "sklearn", "xgboost")), "Requiere api")
class PredictionApiTests(unittest.TestCase):
    def test_documented_operations_match_flask_and_catalog_outage(self):
        from unittest.mock import patch
        from enso_prediction_service.api import create_app

        paths = json.loads(Path("docs/openapi.json").read_text(encoding="utf-8"))["paths"]
        app = create_app()
        actual = {(rule.rule, method.lower()) for rule in app.url_map.iter_rules()
                  if rule.endpoint != "static" for method in rule.methods - {"HEAD", "OPTIONS"}}
        self.assertEqual(actual, {(path, method) for path, operations in paths.items() for method in operations})
        client = app.test_client()
        self.assertEqual(client.get("/healthz").json, {"status": "ok"})
        with patch("enso_prediction_service.prediction_registry.PredictionRegistry.database_version", "test"), \
             patch("enso_prediction_service.prediction_registry.SQLiteForecastData.products",
                   side_effect=sqlite3.OperationalError("test")), self.assertLogs(app.logger, "ERROR"):
            response = client.get("/api/v1/products")
        self.assertEqual((response.status_code, response.json["code"]), (503, "data_unavailable"))

    def test_routing_uses_independently_fitted_models_at_the_requested_cutoff(self):
        from enso_prediction_service.api import create_app
        from enso_prediction_service.prediction_registry import PredictionRegistry

        # Evita que el directorio temporal de Windows supere MAX_PATH al limpiar los modelos.
        with tempfile.TemporaryDirectory(dir=".") as folder:
            root = Path(folder)
            cfg = ConfigParser(interpolation=None)
            cfg.read("config/modeling.ini", encoding="utf-8")
            cfg["sqlite"]["path"] = str(root / "prices.sqlite")
            cfg["pilot"]["artifact_dir"] = str(root / "model")
            for selector in ("enso:nino12", "enso:nino34"):
                cfg[selector]["version"] = "test"
            for name in ("random_forest", "xgboost"):
                cfg[f"model:{name}"]["trees"] = "4"
            path = root / "config.ini"
            with path.open("w", encoding="utf-8") as stream:
                cfg.write(stream)
            target = month_position(202611)
            db = sqlite3.connect(cfg["sqlite"]["path"])
            with db:
                db.execute("CREATE TABLE dom_market_prices (time_id,avg_price_usd_per_kg,prefix,"
                           "market_type,market_name,canton_code,prod_name,packaging,quantity,unit_of_measure)")
                db.execute("CREATE TABLE dom_dim_enso (time_id,anomaly_celsius,window_end,available_on,"
                           "series_version,source,index_name,region)")
                for m in range(target - 54, target + 1):
                    db.execute("INSERT INTO dom_market_prices VALUES(?,?,?,?,?,?,?,?,?,?)",
                               (time_id(m), 1 + m % 5, "SIPA", "MAYORISTA", "QUITO MMQ-EP",
                                "1701", "Papa superchola", "QUINTAL", 100, "LIBRA"))
                    db.execute("INSERT INTO dom_market_prices VALUES(?,?,?,?,?,?,?,?,?,?)",
                               (time_id(m), 7 + m % 5, "SIPA", "PROVINCIAL", "OTAVALO",
                                "1004", "Col", "BULTO", 50, "LIBRA"))
                    for idx in ("NIÑO 1+2", "NIÑO 3.4"):
                        db.execute("INSERT INTO dom_dim_enso VALUES(?,?,?,?,?,?,?,?)",
                                   (time_id(m), m % 4, month_end(m).isoformat(),
                                    month_end(m + 1).isoformat(), "test", "NOAA CPC", idx, idx))
            db.close()
            with redirect_stdout(StringIO()):
                registry = PredictionRegistry(path)
                registry.prepare(target)
                self.assertEqual(registry.series_at(time_id(target - 55)), {})
            client = create_app(path).test_client()
            query = dict(target_date="2026-11-15", province_code="17", canton_code="1701",
                         product="Papa superchola")
            payload = {f"lag_{lag}": dict(month=month_end(target-1-lag).isoformat()[:7],
                                          nino_1_2_c=1, nino_3_4_c=2, available_on="2026-10-31")
                       for lag in (1, 2)}
            base = "/api/v1/predictions/"
            self.assertEqual(client.get("/api/v1/products").json["products"], ["Col", "Papa superchola"])
            other = client.get(base + "without-enso", query_string=dict(
                query, product="Col", province_code="10", canton_code="1004"))
            self.assertEqual(other.status_code, 200, other.json)
            self.assertEqual(other.json["observed_price"], 7 + target % 5)
            for algorithm in ("random_forest", "xgboost"):
                query["algorithm"] = algorithm
                versions = set()
                for variant in ("without-enso", "with-enso"):
                    params = dict(query)
                    if variant == "with-enso":
                        params["enso"] = json.dumps(payload)
                    response = client.get(base + variant, query_string=params)
                    self.assertEqual(response.status_code, 200, response.json)
                    self.assertEqual(response.json["variant"], variant.replace("-", "_"))
                    self.assertEqual(response.json["algorithm"], algorithm)
                    self.assertEqual(response.json["training_end_month"], "2026-10")
                    self.assertEqual(response.json["observed_price"], 1 + target % 5)
                    body = dict(query)
                    if variant == "with-enso":
                        body["enso"] = payload
                    posted = client.post(base.rstrip("/"), json=body)
                    self.assertEqual(posted.status_code, 200)
                    self.assertEqual(response.json, posted.json)
                    versions.add(response.json["model_version"])
                self.assertEqual(len(versions), 2)
            self.assertEqual(client.get(base+"without-enso", query_string=dict(
                query, target_date="2026-10-10")).status_code, 409)
            self.assertEqual(client.get(base+"without-enso", query_string=dict(
                query, enso=json.dumps(payload))).status_code, 422)
            payload["lag_1"]["available_on"] = "2026-11-01"
            self.assertEqual(client.get(base+"with-enso", query_string=dict(
                query, enso=json.dumps(payload))).status_code, 422)

            # Simula un archivo truncado solo en el registro temporal.
            registry = PredictionRegistry(path)
            series = registry.series_at(202610)["1701", "Papa superchola"]
            artifact = registry.path(series, "random_forest", "without_enso", target - 1)
            artifact.write_bytes(b"")
            failed = client.get(base+"without-enso", query_string=dict(query, algorithm="random_forest"))
            self.assertEqual((failed.status_code, failed.json["code"]), (503, "model_unavailable"))

            # Un mes aislado adelanta el calendario, pero carece de los rezagos necesarios.
            from scripts.prepare_render import prepare_models
            from contextlib import closing
            with closing(sqlite3.connect(cfg["sqlite"]["path"])) as db, db:
                db.execute("INSERT INTO dom_market_prices VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (202701, 3, "SIPA", "MAYORISTA", "QUITO MMQ-EP",
                            "1701", "Papa superchola", "QUINTAL", 100, "LIBRA"))
            self.assertNotIn(registry.database_version, artifact.parts)
            self.assertEqual(client.get("/api/v1/products").headers["X-Database-SHA256"],
                             registry.database_version)
            stale = client.get(base+"without-enso", query_string=dict(query, algorithm="xgboost"))
            self.assertEqual(stale.status_code, 409)
            with redirect_stdout(StringIO()):
                verified = prepare_models(PredictionRegistry(path), path)
            self.assertEqual((verified["origin_month"], verified["target_month"]), ("2026-11", "2026-12"))
            unavailable = client.get(base+"without-enso", query_string=dict(query, target_date="2027-02-28"))
            self.assertEqual(unavailable.status_code, 409)

    def test_invalid_requests_return_the_contract_error(self):
        from enso_prediction_service.api import create_app

        from unittest.mock import patch

        catalog = patch("enso_prediction_service.prediction_registry.SQLiteForecastData.prediction_series",
                        return_value={("1701", "Papa superchola"): object()})
        with catalog, patch("enso_prediction_service.prediction_registry.PredictionRegistry.database_version",
                            "test"):
            client = create_app().test_client()
            self._check_invalid_requests(client)

    def _check_invalid_requests(self, client):
        base = "/api/v1/predictions"
        common = dict(target_date="2026-11-01", province_code="17", canton_code="1701",
                      product="Papa superchola")
        cases = [
            ("post", base, {"data": "{", "content_type": "application/json"}, 400, "invalid_json"),
            ("post", base, {"data": "{}", "content_type": "text/plain"}, 415, "unsupported_media_type"),
            ("get", base+"/without-enso", {"query_string": dict(common, target_date="2026-02-30")},
             422, "invalid_request"),
            ("get", base+"/without-enso", {"query_string": dict(common, province_code="01")},
             422, "invalid_geography"),
            ("get", base+"/without-enso", {"query_string": dict(common, product="Otro")},
             404, "unsupported_series"),
            ("get", base+"/without-enso", {"query_string": [*common.items(), ("canton_code", "1701")]},
             422, "invalid_request"),
            ("get", base+"/with-enso", {"query_string": dict(common, enso="{")},
             422, "invalid_enso"),
            ("get", base+"/with-enso", {"query_string": dict(common, enso="{}")},
             422, "invalid_enso"),
        ]
        for method, url, args, status, code in cases:
            with self.subTest(code=code, args=args):
                result = getattr(client, method)(url, **args)
                self.assertEqual((result.status_code, result.json["code"]), (status, code))
                self.assertIsInstance(result.json["message"], str)
