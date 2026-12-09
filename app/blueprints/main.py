from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func, or_, select

from ..extensions import db
from ..forms import RentForm, ReviewForm
from ..models import Actor, Director, Genre, Movie, MovieCast, Rental, Review, WishlistItem

bp = Blueprint("main", __name__)

SORTS = {
    "title": "Title (A–Z)",
    "newest": "Newest releases",
    "popular": "Most rented",
    "rating": "Top rated by customers",
    "score": "Highest IMDb rating",
    "price_asc": "Price: low to high",
    "price_desc": "Price: high to low",
}


def _rental_counts():
    return (select(Rental.movie_id, func.count(Rental.id).label("cnt"))
            .group_by(Rental.movie_id).subquery())


@bp.route("/")
def index():
    base = Movie.query.filter(Movie.is_active.is_(True))
    new_releases = base.order_by(Movie.release_year.desc(), Movie.created_at.desc()).limit(12).all()
    rc = _rental_counts()
    popular = (base.join(rc, rc.c.movie_id == Movie.id)
               .order_by(rc.c.cnt.desc()).limit(12).all())
    top_rated = (base.filter(Movie.imdb_rating.is_not(None))
                 .order_by(Movie.imdb_rating.desc(), Movie.title).limit(12).all())
    spotlight = (base.filter(Movie.is_featured.is_(True)).first()            # chosen in the admin
                 or next((m for m in top_rated if m.poster_url and m.is_available), top_rated[0] if top_rated else None))
    genres = Genre.query.order_by(Genre.name).all()
    return render_template("main/index.html", new_releases=new_releases, popular=popular, genres=genres,
                           top_rated=top_rated, spotlight=spotlight)


@bp.route("/movies")
def catalog():
    q = request.args.get("q", "").strip()
    genre_id = request.args.get("genre", type=int)
    year = request.args.get("year", type=int)
    rating = request.args.get("mpaa", "")
    sort = request.args.get("sort", "title")
    available_only = request.args.get("available") == "1"
    page = request.args.get("page", 1, type=int)

    query = Movie.query.filter(Movie.is_active.is_(True))
    if q:
        like = f"%{q}%"
        query = query.filter(or_(
            Movie.title.ilike(like),
            Movie.description.ilike(like),
            Movie.director.has(Director.name.ilike(like)),
            Movie.cast.any(MovieCast.actor.has(Actor.name.ilike(like))),
        ))
    if genre_id:
        query = query.filter(Movie.genres.any(Genre.id == genre_id))
    if year:
        query = query.filter(Movie.release_year == year)
    min_score = request.args.get("min_score", type=float)
    if min_score:
        query = query.filter(Movie.imdb_rating >= min_score)
    if rating in Movie.MPAA_RATINGS:
        query = query.filter(Movie.mpaa_rating == rating)
    if available_only:
        active = (select(Rental.movie_id, func.count(Rental.id).label("out"))
                  .where(Rental.returned_at.is_(None)).group_by(Rental.movie_id).subquery())
        query = (query.outerjoin(active, active.c.movie_id == Movie.id)
                 .filter(Movie.total_copies > func.coalesce(active.c.out, 0)))

    if sort == "newest":
        query = query.order_by(Movie.release_year.desc(), Movie.title)
    elif sort == "popular":
        rc = _rental_counts()
        query = query.outerjoin(rc, rc.c.movie_id == Movie.id).order_by(func.coalesce(rc.c.cnt, 0).desc(), Movie.title)
    elif sort == "rating":
        rv = (select(Review.movie_id, func.avg(Review.rating).label("avg"))
              .group_by(Review.movie_id).subquery())
        query = query.outerjoin(rv, rv.c.movie_id == Movie.id).order_by(func.coalesce(rv.c.avg, 0).desc(), Movie.title)
    elif sort == "score":
        query = query.order_by(Movie.imdb_rating.is_(None), Movie.imdb_rating.desc(), Movie.title)
    elif sort == "price_asc":
        query = query.order_by(Movie.daily_rate, Movie.title)
    elif sort == "price_desc":
        query = query.order_by(Movie.daily_rate.desc(), Movie.title)
    else:
        sort = "title"
        query = query.order_by(Movie.title)

    pagination = query.paginate(page=page, per_page=current_app.config["MOVIES_PER_PAGE"], error_out=False)
    years = [y for (y,) in db.session.execute(
        select(Movie.release_year).where(Movie.release_year.is_not(None)).distinct()
        .order_by(Movie.release_year.desc())).all()]
    return render_template(
        "main/catalog.html", pagination=pagination, movies=pagination.items,
        genres=Genre.query.order_by(Genre.name).all(), years=years, sorts=SORTS,
        ratings=Movie.MPAA_RATINGS,
        filters=dict(q=q, genre=genre_id, year=year, mpaa=rating, sort=sort, available=available_only,
                     min_score=min_score),
    )


@bp.route("/movies/<int:movie_id>")
def movie_detail(movie_id):
    movie = db.get_or_404(Movie, movie_id)
    if not movie.is_active and not (current_user.is_authenticated and current_user.is_staff):
        abort(404)
    reviews = movie.reviews.order_by(Review.created_at.desc()).all()
    rent_form = RentForm(days=current_app.config["RENTAL_DEFAULT_DAYS"])
    review_form = ReviewForm()
    my_review = my_rental = None
    has_rented = False
    if current_user.is_authenticated:
        my_review = movie.reviews.filter_by(user_id=current_user.id).first()
        if my_review:
            review_form = ReviewForm(rating=my_review.rating, comment=my_review.comment)
        my_rental = current_user.active_rentals.filter(Rental.movie_id == movie.id).first()
        has_rented = current_user.rentals.filter(Rental.movie_id == movie.id).first() is not None
    related = []
    if movie.genres:
        related = (Movie.query.filter(Movie.is_active.is_(True), Movie.id != movie.id,
                                      Movie.genres.any(Genre.id.in_([g.id for g in movie.genres])))
                   .order_by(func.random() if db.engine.name == "sqlite" else func.rand()).limit(4).all())
    return render_template("main/movie_detail.html", movie=movie, reviews=reviews, rent_form=rent_form,
                           review_form=review_form, my_review=my_review, my_rental=my_rental,
                           has_rented=has_rented, related=related)


@bp.route("/movies/<int:movie_id>/review", methods=["POST"])
@login_required
def review(movie_id):
    movie = db.get_or_404(Movie, movie_id)
    if current_user.rentals.filter(Rental.movie_id == movie.id).first() is None:
        flash("You can only review movies you have rented.", "warning")
        return redirect(url_for("main.movie_detail", movie_id=movie.id))
    form = ReviewForm()
    if form.validate_on_submit():
        rev = movie.reviews.filter_by(user_id=current_user.id).first()
        if rev is None:
            rev = Review(user=current_user, movie=movie)
            db.session.add(rev)
        rev.rating = form.rating.data
        rev.comment = (form.comment.data or "").strip() or None
        db.session.commit()
        flash("Thanks for your review!", "success")
    else:
        flash("Please choose a rating between 1 and 5.", "danger")
    return redirect(url_for("main.movie_detail", movie_id=movie.id) + "#reviews")


@bp.route("/reviews/<int:review_id>/delete", methods=["POST"])
@login_required
def delete_review(review_id):
    rev = db.get_or_404(Review, review_id)
    if rev.user_id != current_user.id and not current_user.is_staff:
        abort(403)
    movie_id = rev.movie_id
    db.session.delete(rev)
    db.session.commit()
    flash("Review deleted.", "info")
    return redirect(url_for("main.movie_detail", movie_id=movie_id) + "#reviews")


@bp.route("/movies/<int:movie_id>/wishlist", methods=["POST"])
@login_required
def toggle_wishlist(movie_id):
    movie = db.get_or_404(Movie, movie_id)
    item = db.session.get(WishlistItem, (current_user.id, movie.id))
    if item:
        db.session.delete(item)
        flash(f"Removed “{movie.title}” from your wishlist.", "info")
    else:
        db.session.add(WishlistItem(user_id=current_user.id, movie_id=movie.id))
        flash(f"Added “{movie.title}” to your wishlist.", "success")
    db.session.commit()
    nxt = request.form.get("next", "")
    if nxt.startswith("/") and not nxt.startswith("//"):
        return redirect(nxt)
    return redirect(url_for("main.movie_detail", movie_id=movie.id))


@bp.route("/actors")
def actors():
    q = request.args.get("q", "").strip()
    page = request.args.get("page", 1, type=int)
    query = Actor.query
    if q:
        query = query.filter(Actor.name.ilike(f"%{q}%"))
    pagination = query.order_by(Actor.name).paginate(page=page, per_page=48, error_out=False)
    return render_template("main/actors.html", pagination=pagination, q=q)


@bp.route("/actors/<int:actor_id>")
def actor_detail(actor_id):
    actor = db.get_or_404(Actor, actor_id)
    credits = sorted((c for c in actor.credits if c.movie.is_active),
                     key=lambda c: c.movie.release_year or 0, reverse=True)
    return render_template("main/person.html", person=actor, kind="Actor", credits=credits)


@bp.route("/directors/<int:director_id>")
def director_detail(director_id):
    director = db.get_or_404(Director, director_id)
    movies = director.movies.filter(Movie.is_active.is_(True)).order_by(Movie.release_year.desc()).all()
    return render_template("main/person.html", person=director, kind="Director", movies=movies)
