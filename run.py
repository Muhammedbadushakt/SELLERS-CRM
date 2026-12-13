"""Application entry point.

    python run.py              # create tables (dev), seed starter data, start the server
    flask --app run db ...     # Flask-Migrate commands
"""
import os

from app import create_app
from app.config import Config
from app.extensions import db
from app.seed import seed_all

app = create_app()


def init_dev_database():
    """Dev convenience: create missing tables and seed store types / plans.
    In production use `flask --app run db upgrade` instead."""
    with app.app_context():
        db.create_all()
        added = seed_all()
        if added:
            app.logger.info("Seeded %s starter rows", added)


if __name__ == "__main__":
    init_dev_database()
    app.run(
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "5000")),
        debug=Config.DEBUG,
    )
