"""Create an isolated local SQLite database with a ready-to-use demo account.

Run from ``backend`` with ``python init_demo_db.py`` to seed the configured
PostgreSQL database. Pass ``--sqlite`` to use ``backend/instance/demo.db``.
"""
from pathlib import Path
import argparse

from werkzeug.security import generate_password_hash

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import Seller, Store, StoreType, User
from app.seed import seed_all


BASE_DIR = Path(__file__).resolve().parent
DEMO_DB = BASE_DIR / "instance" / "demo.db"
DEMO_EMAIL = "demo@example.com"
DEMO_PASSWORD = "DemoPass123!"


class DemoConfig(Config):
    SQLALCHEMY_DATABASE_URI = f"sqlite:///{DEMO_DB.as_posix()}"
    DEBUG = True
    RATELIMIT_ENABLED = False


def main(use_postgres=False):
    DEMO_DB.parent.mkdir(parents=True, exist_ok=True)
    app = create_app(Config if use_postgres else DemoConfig)
    database_name = None
    with app.app_context():
        database_name = db.engine.url.database
        if use_postgres:
            if not db.engine.url.drivername.startswith("postgresql"):
                raise RuntimeError(
                    "The configured DATABASE_URL is not PostgreSQL; refusing to seed the wrong database."
                )
            from sqlalchemy import inspect

            required = {"sellers", "users", "stores", "store_types"}
            missing = required - set(inspect(db.engine).get_table_names())
            if missing:
                raise RuntimeError(
                    "The PostgreSQL schema is incomplete. Apply the project's migrations first; "
                    f"missing tables: {', '.join(sorted(missing))}"
                )
        else:
            db.create_all()
        seed_all()

        seller = Seller.query.filter_by(email=DEMO_EMAIL).first()
        if seller is None:
            seller = Seller(
                name="Demo Seller",
                number="919999000001",
                email=DEMO_EMAIL,
                phone_verified=True,
            )
            db.session.add(seller)
            db.session.flush()

        if seller.user is None:
            seller.user = User(password=generate_password_hash(DEMO_PASSWORD))

        if not seller.stores:
            pharmacy = StoreType.query.filter_by(name="Pharmacy").first()
            if pharmacy is None:
                raise RuntimeError("Pharmacy store type was not created")
            db.session.add(Store(
                seller_id=seller.id,
                name="Sulaikka Demo Pharmacy",
                type_id=pharmacy.id,
                address="Near Medical College, Kozhikode, Kerala 673008",
                owner_name=seller.name,
                contact_number=seller.number,
                timezone="Asia/Kolkata",
            ))
        db.session.commit()

        from app.demo_seed import seed_demo_for_email

        seed_demo_for_email(DEMO_EMAIL)

    if use_postgres:
        print(f"Demo account and business data added to PostgreSQL database: {database_name}")
    else:
        print(f"Demo database ready: {DEMO_DB}")
    print(f"Login: {DEMO_EMAIL} / {DEMO_PASSWORD}")
    if not use_postgres:
        print("To run the API against it, set DATABASE_URL=sqlite:///instance/demo.db first.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sqlite",
        action="store_true",
        help="Use the isolated SQLite demo DB instead of the configured PostgreSQL database.",
    )
    main(use_postgres=not parser.parse_args().sqlite)
