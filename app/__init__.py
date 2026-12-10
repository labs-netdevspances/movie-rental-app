from flask import Flask, render_template, request, url_for

from config import Config

from .extensions import csrf, db, login_manager


def create_app(config_class=Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_class)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    from .blueprints.account import bp as account_bp
    from .blueprints.admin import bp as admin_bp
    from .blueprints.auth import bp as auth_bp
    from .blueprints.main import bp as main_bp
    from .blueprints.rentals import bp as rentals_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp, url_prefix="/auth")
    app.register_blueprint(rentals_bp, url_prefix="/rentals")
    app.register_blueprint(account_bp, url_prefix="/account")
    app.register_blueprint(admin_bp, url_prefix="/admin")

    from . import cli
    cli.register(app)

    @app.template_global()
    def url_with(**changes):
        """Current URL with some query args changed (None removes one); resets pagination."""
        args = request.args.to_dict()
        args.pop("page", None)
        for key, value in changes.items():
            if value is None or value == "":
                args.pop(key, None)
            else:
                args[key] = value
        return url_for(request.endpoint, **(request.view_args or {}), **args)

    @app.template_filter("money")
    def money(value):
        return f"${(value or 0):,.2f}"

    @app.template_filter("dt")
    def dt(value, fmt="%b %d, %Y %H:%M"):
        return value.strftime(fmt) + " UTC" if value else "—"

    @app.template_filter("d")
    def d(value):
        return value.strftime("%b %d, %Y") if value else "—"

    @app.get("/healthz")
    def healthz():
        """Health check for load balancers / Elastic Beanstalk: 200 only when the DB answers."""
        from sqlalchemy import text
        try:
            db.session.execute(text("SELECT 1"))
            return {"status": "ok"}
        except Exception:
            db.session.rollback()
            return {"status": "database unavailable"}, 503

    for code in (403, 404, 500):
        app.register_error_handler(
            code, lambda e, code=code: (render_template("errors/error.html", code=code), code)
        )

    return app
