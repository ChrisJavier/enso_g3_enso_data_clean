"""CLI Flask del servicio de predicción."""

from flask.cli import FlaskGroup

from enso_prediction_service.api import create_app


main = FlaskGroup(create_app=create_app)


if __name__ == "__main__":
    main()
