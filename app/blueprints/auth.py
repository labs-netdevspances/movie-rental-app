from urllib.parse import urlsplit

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from ..extensions import db
from ..forms import LoginForm, RegisterForm
from ..models import Movie, User


def _backdrop_posters():
    """Poster URLs for the decorative collage on the auth pages."""
    rows = (Movie.query.filter(Movie.is_active.is_(True), Movie.poster_url.is_not(None))
            .order_by(Movie.imdb_rating.desc()).limit(12).all())
    return [m.poster_url for m in rows]


bp = Blueprint("auth", __name__)


def _safe_next(target):
    """Only allow relative redirects to prevent open-redirect attacks."""
    if not target:
        return None
    parts = urlsplit(target)
    if parts.scheme or parts.netloc or not target.startswith("/") or target.startswith("//"):
        return None
    return target


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(email=form.email.data.strip().lower()).first()
        if user is None or not user.check_password(form.password.data):
            flash("Invalid email or password.", "danger")
        elif not user.is_active:
            flash("Your account has been disabled. Please contact support.", "danger")
        else:
            login_user(user, remember=form.remember.data)
            flash(f"Welcome back, {user.first_name}!", "success")
            default = url_for("admin.dashboard") if user.is_staff else url_for("main.index")
            return redirect(_safe_next(request.args.get("next")) or default)
    return render_template("auth/login.html", form=form, posters=_backdrop_posters())


@bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))
    form = RegisterForm()
    if form.validate_on_submit():
        user = User(
            email=form.email.data.strip().lower(),
            first_name=form.first_name.data.strip(),
            last_name=form.last_name.data.strip(),
            phone=(form.phone.data or "").strip() or None,
            role="customer",
        )
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.commit()
        login_user(user)
        flash("Your account has been created. Happy watching!", "success")
        return redirect(url_for("main.catalog"))
    return render_template("auth/register.html", form=form, posters=_backdrop_posters())


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("main.index"))
