"""Seller platform application package."""
import logging

from flask import Flask, jsonify
from flask_cors import CORS

from .config import Config
from .extensions import db, jwt, limiter, migrate
from . import models  # noqa: F401  (registers the tables with SQLAlchemy)


def create_app(config_object=Config):
    app = Flask(__name__)
    app.config.from_object(config_object)
    configured_origins = app.config.get("FRONTEND_ORIGINS", [])
    if isinstance(configured_origins, str):
        configured_origins = configured_origins.split(",")
    # Origins never include a path. Trimming a trailing slash here avoids an
    # easy-to-miss mismatch when FRONTEND_ORIGINS is copied from a browser URL.
    frontend_origins = [origin.strip().rstrip("/") for origin in configured_origins if origin.strip()]
    if app.config.get("DEBUG"):
        for origin in ("http://localhost:3000", "http://127.0.0.1:3000"):
            if origin not in frontend_origins:
                frontend_origins.append(origin)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )

    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)
    limiter.init_app(app)

    # The frontend runs on another origin and needs the httpOnly refresh cookie.
    CORS(
        app,
        resources={r"/*": {"origins": frontend_origins}},
        supports_credentials=True,
        methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        # X-Store-Id is sent by the frontend on authenticated API calls; omitting it
        # makes the browser treat the request as a network failure after preflight.
        allow_headers=["Accept", "Authorization", "Content-Type", "X-Store-Id"],
    )

    from .routes import register_blueprints
    register_blueprints(app)

    _register_error_handlers(app)
    _register_cli(app)

    @app.get("/health")
    @limiter.exempt
    def health():
        return jsonify(status="ok")

    return app


def _register_error_handlers(app):
    """Always answer with JSON so the frontend can show a message."""

    @app.errorhandler(404)
    def not_found(_e):
        return jsonify(error="Not found"), 404

    @app.errorhandler(405)
    def method_not_allowed(_e):
        return jsonify(error="Method not allowed"), 405

    @app.errorhandler(429)
    def rate_limited(_e):
        return jsonify(error="Too many requests. Please slow down and try again later."), 429

    @jwt.unauthorized_loader
    def missing_token(_reason):
        return jsonify(error="Authentication required"), 401

    @jwt.invalid_token_loader
    def invalid_token(_reason):
        return jsonify(error="Invalid token"), 401

    @jwt.expired_token_loader
    def expired_token(_header, _payload):
        return jsonify(error="Token expired", token_expired=True), 401


def _register_cli(app):
    import click

    @app.cli.command("product-suggestions-warmup")
    def product_suggestions_warmup():
        """Download/load and verify the configured Sentence Transformers model."""
        from .services.product_suggestions import (
            ProductSuggestionUnavailable,
            warm_up_product_suggestions,
        )
        try:
            warm_up_product_suggestions()
        except ProductSuggestionUnavailable as exc:
            raise click.ClickException(str(exc)) from exc
        click.echo("Product suggestion model is ready.")

    @app.cli.command("seed")
    def seed():
        """Insert starter store types and subscription plans (safe to re-run)."""
        from .seed import seed_all
        added = seed_all()
        print(f"Seed complete: {added} new rows.")

    @app.cli.command("seed-demo")
    @click.option(
        "--email",
        default="fasalmuhammed386@gmail.com",
        show_default=True,
        help="Seller email to attach demo catalogue / orders to.",
    )
    def seed_demo(email):
        """Insert demo products, customers, orders and expenses for a seller."""
        from .demo_seed import seed_demo_for_email
        try:
            result = seed_demo_for_email(email)
        except ValueError as exc:
            raise click.ClickException(str(exc)) from exc
        print(
            "Demo seed complete for {email} (store {store_name} #{store_id}): "
            "{product_count} products, {customer_count} customers, "
            "{order_count} orders (+{orders_added} new), "
            "{expense_count} expenses (+{expenses_added} new).".format(**result)
        )

    @app.cli.command("whatsapp-process")
    def whatsapp_process():
        """Process one batch of queued WhatsApp messages."""
        from .services.whatsapp import process_queued_messages
        processed = process_queued_messages()
        print(f"Processed {processed} WhatsApp message(s).")

    @app.cli.command("whatsapp-worker")
    def whatsapp_worker():
        """Poll the database-backed WhatsApp queue until stopped."""
        import time
        from .services.whatsapp import process_queued_messages
        while True:
            process_queued_messages()
            time.sleep(2)
