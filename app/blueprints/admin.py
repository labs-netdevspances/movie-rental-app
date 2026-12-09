import csv
import io
from datetime import timedelta
from decimal import Decimal

from flask import (Blueprint, Response, abort, current_app, flash, redirect, render_template, request,
                   url_for)
from flask_login import current_user
from sqlalchemy import func, or_, select, true

from ..decorators import admin_required, staff_required
from ..extensions import db
from ..forms import GenreForm, MovieForm, PersonForm, UserAdminForm, parse_cast
from ..models import (Actor, Director, Genre, Movie, MovieCast, Payment, Rental, Review, User,
                      utcnow)
from ..services import RentalError, return_rental, waive_late_fee

bp = Blueprint("admin", __name__)


def _per_page():
    return current_app.config["ADMIN_PER_PAGE"]


# ---------------------------------------------------------------- dashboard
@bp.route("/")
@staff_required
def dashboard():
    now = utcnow()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    stats = {
        "movies": Movie.query.filter_by(is_active=True).count(),
        "copies": db.session.scalar(select(func.coalesce(func.sum(Movie.total_copies), 0))
                                    .where(Movie.is_active.is_(True))),
        "customers": User.query.filter_by(role="customer").count(),
        "active_rentals": Rental.query.filter(Rental.returned_at.is_(None)).count(),
        "overdue": Rental.query.filter(Rental.returned_at.is_(None), Rental.due_at < now).count(),
        "revenue_total": db.session.scalar(select(func.coalesce(func.sum(Payment.amount), 0))),
        "revenue_month": db.session.scalar(select(func.coalesce(func.sum(Payment.amount), 0))
                                           .where(Payment.created_at >= month_start)),
        "unpaid_fees": db.session.scalar(select(func.coalesce(func.sum(Rental.late_fee), 0)).where(
            Rental.returned_at.is_not(None), Rental.late_fee_paid.is_(False))),
    }

    # revenue for the last 6 months (computed in Python: portable across MySQL/SQLite)
    since = (month_start - timedelta(days=155)).replace(day=1)
    buckets = {}
    cursor = since
    while cursor <= month_start:
        buckets[cursor.strftime("%Y-%m")] = Decimal("0")
        cursor = (cursor + timedelta(days=32)).replace(day=1)
    for amount, created in db.session.execute(
            select(Payment.amount, Payment.created_at).where(Payment.created_at >= since)):
        key = created.strftime("%Y-%m")
        if key in buckets:
            buckets[key] += amount
    revenue_chart = [{"month": k, "amount": float(v)} for k, v in buckets.items()]

    top_movies = db.session.execute(
        select(Movie, func.count(Rental.id).label("cnt")).join(Rental)
        .group_by(Movie.id).order_by(func.count(Rental.id).desc()).limit(5)).all()
    overdue = (Rental.query.filter(Rental.returned_at.is_(None), Rental.due_at < now)
               .order_by(Rental.due_at).limit(10).all())
    recent = Rental.query.order_by(Rental.rented_at.desc()).limit(10).all()
    return render_template("admin/dashboard.html", stats=stats, revenue_chart=revenue_chart,
                           top_movies=top_movies, overdue=overdue, recent=recent)


# ---------------------------------------------------------------- movies
def _get_or_create(model, name):
    name = " ".join(name.split())
    obj = model.query.filter(func.lower(model.name) == name.lower()).first()
    if obj is None:
        obj = model(name=name)
        db.session.add(obj)
        db.session.flush()
    return obj


def _movie_form(movie=None):
    form = MovieForm(obj=movie)
    form.genres.choices = [(g.id, g.name) for g in Genre.query.order_by(Genre.name)]
    form.director_id.choices = [(0, "— none —")] + [(d.id, d.name) for d in Director.query.order_by(Director.name)]
    if request.method == "GET":
        if movie:
            form.genres.data = [g.id for g in movie.genres]
            form.director_id.data = movie.director_id or 0
            form.cast_text.data = "\n".join(
                f"{c.actor.name} | {c.character_name}" if c.character_name else c.actor.name for c in movie.cast)
        else:
            form.is_active.data = True
            form.daily_rate.data = Decimal("2.99")
            form.total_copies.data = 3
            form.mpaa_rating.data = "PG-13"
            form.language.data = "English"
    return form


def _save_movie(form, movie):
    for field in ("title", "release_year", "release_date", "tagline", "description", "runtime_minutes",
                  "mpaa_rating", "imdb_rating", "language", "country", "poster_url", "daily_rate",
                  "total_copies", "is_active", "is_featured"):
        value = getattr(form, field).data
        if isinstance(value, str):
            value = value.strip() or None
        setattr(movie, field, value)
    if movie.is_featured:  # only one movie is featured at a time
        Movie.query.filter(Movie.is_featured.is_(True), Movie.id != movie.id).update({"is_featured": False})
    if movie.release_date and not movie.release_year:
        movie.release_year = movie.release_date.year

    if form.new_director.data and form.new_director.data.strip():
        movie.director = _get_or_create(Director, form.new_director.data)
    else:
        movie.director_id = form.director_id.data or None

    movie.genres = Genre.query.filter(Genre.id.in_(form.genres.data or [])).all()

    entries = parse_cast(form.cast_text.data)
    actors = [_get_or_create(Actor, name) for name, _ in entries]  # resolve first, then link
    with db.session.no_autoflush:
        movie.cast = [MovieCast(actor=actor, character_name=character, billing_order=i)
                      for i, (actor, (_, character)) in enumerate(zip(actors, entries))]


@bp.route("/movies")
@staff_required
def movies():
    q = request.args.get("q", "").strip()
    status = request.args.get("status", "all")
    page = request.args.get("page", 1, type=int)
    query = Movie.query
    if q:
        query = query.filter(or_(Movie.title.ilike(f"%{q}%"), Movie.director.has(Director.name.ilike(f"%{q}%"))))
    if status == "active":
        query = query.filter(Movie.is_active.is_(True))
    elif status == "archived":
        query = query.filter(Movie.is_active.is_(False))
    pagination = query.order_by(Movie.title).paginate(page=page, per_page=_per_page(), error_out=False)
    return render_template("admin/movies.html", pagination=pagination, q=q, status=status)


@bp.route("/movies/new", methods=["GET", "POST"])
@staff_required
def movie_new():
    form = _movie_form()
    if form.validate_on_submit():
        movie = Movie()
        db.session.add(movie)
        _save_movie(form, movie)
        db.session.commit()
        flash(f"Movie “{movie.title}” created.", "success")
        return redirect(url_for("admin.movies"))
    return render_template("admin/movie_form.html", form=form, movie=None)


@bp.route("/movies/<int:movie_id>/edit", methods=["GET", "POST"])
@staff_required
def movie_edit(movie_id):
    movie = db.get_or_404(Movie, movie_id)
    form = _movie_form(movie)
    if form.validate_on_submit():
        if form.total_copies.data < movie.rented_copies:
            flash(f"{movie.rented_copies} copies are currently rented; total copies can't be lower.", "danger")
        else:
            _save_movie(form, movie)
            db.session.commit()
            flash(f"Movie “{movie.title}” updated.", "success")
            return redirect(url_for("admin.movies"))
    return render_template("admin/movie_form.html", form=form, movie=movie)


@bp.route("/movies/<int:movie_id>/toggle", methods=["POST"])
@staff_required
def movie_toggle(movie_id):
    movie = db.get_or_404(Movie, movie_id)
    movie.is_active = not movie.is_active
    db.session.commit()
    flash(f"“{movie.title}” {'restored to' if movie.is_active else 'archived from'} the catalog.", "info")
    return redirect(request.referrer or url_for("admin.movies"))


@bp.route("/movies/<int:movie_id>/delete", methods=["POST"])
@admin_required
def movie_delete(movie_id):
    movie = db.get_or_404(Movie, movie_id)
    if movie.rentals.count():
        flash("This movie has rental history and can't be deleted. Archive it instead.", "warning")
    else:
        db.session.delete(movie)
        db.session.commit()
        flash(f"“{movie.title}” deleted.", "info")
    return redirect(url_for("admin.movies"))


# ---------------------------------------------------------------- actors & directors
PEOPLE = {"actors": (Actor, "Actor"), "directors": (Director, "Director")}


def _people_model(kind):
    if kind not in PEOPLE:
        abort(404)
    return PEOPLE[kind]


@bp.route("/<any(actors, directors):kind>")
@staff_required
def people(kind):
    model, label = _people_model(kind)
    q = request.args.get("q", "").strip()
    page = request.args.get("page", 1, type=int)
    query = model.query
    if q:
        query = query.filter(model.name.ilike(f"%{q}%"))
    pagination = query.order_by(model.name).paginate(page=page, per_page=_per_page(), error_out=False)
    return render_template("admin/people.html", pagination=pagination, q=q, kind=kind, label=label)


@bp.route("/<any(actors, directors):kind>/new", methods=["GET", "POST"])
@bp.route("/<any(actors, directors):kind>/<int:person_id>/edit", methods=["GET", "POST"])
@staff_required
def person_form(kind, person_id=None):
    model, label = _people_model(kind)
    person = db.get_or_404(model, person_id) if person_id else None
    form = PersonForm(obj=person)
    if form.validate_on_submit():
        name = " ".join(form.name.data.split())
        clash = model.query.filter(func.lower(model.name) == name.lower()).first()
        if clash and clash is not person:
            flash(f"A {label.lower()} named “{name}” already exists.", "danger")
        else:
            if person is None:
                person = model()
                db.session.add(person)
            form.populate_obj(person)
            person.name = name
            for f in ("nationality", "photo_url", "bio"):
                setattr(person, f, (getattr(person, f) or "").strip() or None)
            db.session.commit()
            flash(f"{label} “{person.name}” saved.", "success")
            return redirect(url_for("admin.people", kind=kind))
    return render_template("admin/person_form.html", form=form, person=person, kind=kind, label=label)


@bp.route("/<any(actors, directors):kind>/<int:person_id>/delete", methods=["POST"])
@staff_required
def person_delete(kind, person_id):
    model, label = _people_model(kind)
    person = db.get_or_404(model, person_id)
    in_use = len(person.credits) if model is Actor else person.movies.count()
    if in_use:
        flash(f"{person.name} is linked to {in_use} movie(s); remove them from those movies first.", "warning")
    else:
        db.session.delete(person)
        db.session.commit()
        flash(f"{label} deleted.", "info")
    return redirect(url_for("admin.people", kind=kind))


# ---------------------------------------------------------------- genres
@bp.route("/genres", methods=["GET", "POST"])
@staff_required
def genres():
    form = GenreForm()
    if form.validate_on_submit():
        name = form.name.data.strip()
        if Genre.query.filter(func.lower(Genre.name) == name.lower()).first():
            flash("That genre already exists.", "warning")
        else:
            db.session.add(Genre(name=name))
            db.session.commit()
            flash(f"Genre “{name}” added.", "success")
        return redirect(url_for("admin.genres"))
    rows = db.session.execute(
        select(Genre, func.count(Movie.id)).outerjoin(Genre.movies).group_by(Genre.id).order_by(Genre.name)).all()
    return render_template("admin/genres.html", form=form, rows=rows)


@bp.route("/genres/<int:genre_id>/edit", methods=["POST"])
@staff_required
def genre_edit(genre_id):
    genre = db.get_or_404(Genre, genre_id)
    name = (request.form.get("name") or "").strip()[:50]
    if not name:
        flash("Name can't be empty.", "danger")
    elif Genre.query.filter(func.lower(Genre.name) == name.lower(), Genre.id != genre.id).first():
        flash("That genre already exists.", "warning")
    else:
        genre.name = name
        db.session.commit()
        flash("Genre renamed.", "success")
    return redirect(url_for("admin.genres"))


@bp.route("/genres/<int:genre_id>/delete", methods=["POST"])
@staff_required
def genre_delete(genre_id):
    genre = db.get_or_404(Genre, genre_id)
    db.session.delete(genre)
    db.session.commit()
    flash(f"Genre “{genre.name}” deleted.", "info")
    return redirect(url_for("admin.genres"))


# ---------------------------------------------------------------- users
@bp.route("/users")
@staff_required
def users():
    q = request.args.get("q", "").strip()
    role = request.args.get("role", "")
    page = request.args.get("page", 1, type=int)
    query = User.query
    if q:
        like = f"%{q}%"
        query = query.filter(or_(User.email.ilike(like), User.first_name.ilike(like),
                                 User.last_name.ilike(like), User.phone.ilike(like)))
    if role in User.ROLES:
        query = query.filter(User.role == role)
    pagination = query.order_by(User.created_at.desc()).paginate(page=page, per_page=_per_page(), error_out=False)
    return render_template("admin/users.html", pagination=pagination, q=q, role=role, roles=User.ROLES)


@bp.route("/users/<int:user_id>", methods=["GET", "POST"])
@staff_required
def user_detail(user_id):
    user = db.get_or_404(User, user_id)
    form = UserAdminForm(obj=user)
    if form.validate_on_submit():
        if not current_user.is_admin:
            abort(403)
        if user.id == current_user.id and (form.role.data != "admin" or not form.active.data):
            flash("You can't demote or disable your own account.", "danger")
        else:
            form.populate_obj(user)
            db.session.commit()
            flash("User updated.", "success")
            return redirect(url_for("admin.user_detail", user_id=user.id))
    rentals = user.rentals.order_by(Rental.rented_at.desc()).all()
    payments = user.payments.order_by(Payment.created_at.desc()).all()
    return render_template("admin/user_detail.html", user=user, form=form, rentals=rentals,
                           payments=payments, balance=user.outstanding_balance())


# ---------------------------------------------------------------- rentals
@bp.route("/rentals")
@staff_required
def rentals():
    status = request.args.get("status", "active")
    q = request.args.get("q", "").strip()
    page = request.args.get("page", 1, type=int)
    now = utcnow()
    query = Rental.query.join(User).join(Movie)
    if status == "active":
        query = query.filter(Rental.returned_at.is_(None))
    elif status == "overdue":
        query = query.filter(Rental.returned_at.is_(None), Rental.due_at < now)
    elif status == "returned":
        query = query.filter(Rental.returned_at.is_not(None))
    elif status == "unpaid":
        query = query.filter(Rental.returned_at.is_not(None), Rental.late_fee > 0, Rental.late_fee_paid.is_(False))
    else:
        status = "all"
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Movie.title.ilike(like), User.email.ilike(like),
                                 User.first_name.ilike(like), User.last_name.ilike(like)))
    order = Rental.due_at if status in ("active", "overdue") else Rental.rented_at.desc()
    pagination = query.order_by(order).paginate(page=page, per_page=_per_page(), error_out=False)
    return render_template("admin/rentals.html", pagination=pagination, status=status, q=q)


@bp.route("/rentals/<int:rental_id>/return", methods=["POST"])
@staff_required
def rental_return(rental_id):
    rental = db.get_or_404(Rental, rental_id)
    try:
        return_rental(rental)
        msg = f"Rental #{rental.id} checked in."
        if rental.late_fee > 0:
            msg += f" Late fee: ${rental.late_fee:.2f}."
        flash(msg, "success")
    except RentalError as e:
        flash(str(e), "warning")
    return redirect(request.referrer or url_for("admin.rentals"))


@bp.route("/rentals/<int:rental_id>/waive", methods=["POST"])
@admin_required
def rental_waive(rental_id):
    rental = db.get_or_404(Rental, rental_id)
    try:
        waive_late_fee(rental)
        flash(f"Late fee on rental #{rental.id} waived.", "info")
    except RentalError as e:
        flash(str(e), "warning")
    return redirect(request.referrer or url_for("admin.rentals"))


# ---------------------------------------------------------------- payments & reports
@bp.route("/payments")
@staff_required
def payments():
    page = request.args.get("page", 1, type=int)
    kind = request.args.get("kind", "")
    query = Payment.query
    if kind in Payment.KINDS:
        query = query.filter(Payment.kind == kind)
    total = db.session.scalar(select(func.coalesce(func.sum(Payment.amount), 0))
                              .where(Payment.kind == kind if kind in Payment.KINDS else true()))
    pagination = query.order_by(Payment.created_at.desc()).paginate(page=page, per_page=_per_page(), error_out=False)
    return render_template("admin/payments.html", pagination=pagination, kind=kind, total=total)


@bp.route("/reviews")
@staff_required
def reviews():
    page = request.args.get("page", 1, type=int)
    pagination = Review.query.order_by(Review.created_at.desc()).paginate(page=page, per_page=_per_page(), error_out=False)
    return render_template("admin/reviews.html", pagination=pagination)


def _csv_response(filename, header, rows):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    writer.writerows(rows)
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={filename}"})


@bp.route("/export/<any(rentals, payments, movies):what>.csv")
@staff_required
def export(what):
    if what == "rentals":
        return _csv_response("rentals.csv",
            ["id", "customer", "email", "movie", "rented_at", "due_at", "returned_at", "days",
             "rental_fee", "late_fee", "late_fee_paid", "status"],
            ([r.id, r.user.full_name, r.user.email, r.movie.title, r.rented_at, r.due_at, r.returned_at,
              r.rental_days, r.rental_fee, r.late_fee, r.late_fee_paid, r.status]
             for r in Rental.query.order_by(Rental.id)))
    if what == "payments":
        return _csv_response("payments.csv",
            ["id", "reference", "date", "customer", "email", "rental_id", "kind", "method", "amount"],
            ([p.id, p.reference, p.created_at, p.user.full_name, p.user.email, p.rental_id, p.kind,
              p.method, p.amount] for p in Payment.query.order_by(Payment.id)))
    return _csv_response("movies.csv",
        ["id", "title", "year", "director", "cast", "genres", "mpaa", "imdb_rating", "runtime",
         "daily_rate", "total_copies", "available", "active"],
        ([m.id, m.title, m.release_year, m.director.name if m.director else "", m.actor_names, m.genre_names,
          m.mpaa_rating, m.imdb_rating, m.runtime_minutes, m.daily_rate, m.total_copies, m.available_copies,
          m.is_active] for m in Movie.query.order_by(Movie.title)))
