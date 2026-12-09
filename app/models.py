from datetime import datetime, timedelta, timezone
from decimal import Decimal

from flask import current_app
from flask_login import UserMixin
from sqlalchemy import func, select
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db, login_manager


def utcnow() -> datetime:
    """Naive UTC timestamp (MySQL DATETIME has no timezone)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


movie_genres = db.Table(
    "movie_genres",
    db.Column("movie_id", db.Integer, db.ForeignKey("movies.id", ondelete="CASCADE"), primary_key=True),
    db.Column("genre_id", db.Integer, db.ForeignKey("genres.id", ondelete="CASCADE"), primary_key=True),
)


class User(UserMixin, db.Model):
    __tablename__ = "users"

    ROLES = ("customer", "staff", "admin")

    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    first_name = db.Column(db.String(60), nullable=False)
    last_name = db.Column(db.String(60), nullable=False)
    phone = db.Column(db.String(30))
    address = db.Column(db.String(255))
    role = db.Column(db.String(20), nullable=False, default="customer")
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    rentals = db.relationship("Rental", back_populates="user", lazy="dynamic")
    reviews = db.relationship("Review", back_populates="user", lazy="dynamic", cascade="all, delete-orphan")
    wishlist = db.relationship("WishlistItem", back_populates="user", lazy="dynamic", cascade="all, delete-orphan")
    payments = db.relationship("Payment", back_populates="user", lazy="dynamic")

    # --- auth helpers -------------------------------------------------
    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def is_active(self) -> bool:  # used by Flask-Login
        return bool(self.active)

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}"

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def is_staff(self) -> bool:
        return self.role in ("staff", "admin")

    # --- rental helpers -----------------------------------------------
    @property
    def active_rentals(self):
        return self.rentals.filter(Rental.returned_at.is_(None))

    def active_rental_count(self) -> int:
        return self.active_rentals.count()

    def overdue_rentals(self):
        return self.active_rentals.filter(Rental.due_at < utcnow()).all()

    def unpaid_fee_rentals(self):
        return self.rentals.filter(
            Rental.returned_at.is_not(None), Rental.late_fee > 0, Rental.late_fee_paid.is_(False)
        ).all()

    def outstanding_balance(self) -> Decimal:
        return sum((r.late_fee for r in self.unpaid_fee_rentals()), Decimal("0.00"))

    def has_in_wishlist(self, movie_id: int) -> bool:
        return self.wishlist.filter_by(movie_id=movie_id).first() is not None

    def __repr__(self):
        return f"<User {self.email}>"


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


class Genre(db.Model):
    __tablename__ = "genres"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), unique=True, nullable=False)

    movies = db.relationship("Movie", secondary=movie_genres, back_populates="genres", lazy="dynamic")

    def __repr__(self):
        return f"<Genre {self.name}>"


class Director(db.Model):
    __tablename__ = "directors"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), unique=True, nullable=False, index=True)
    birth_date = db.Column(db.Date)
    nationality = db.Column(db.String(60))
    bio = db.Column(db.Text)
    photo_url = db.Column(db.String(500))

    movies = db.relationship("Movie", back_populates="director", lazy="dynamic")

    def __repr__(self):
        return f"<Director {self.name}>"


class Actor(db.Model):
    __tablename__ = "actors"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), unique=True, nullable=False, index=True)
    birth_date = db.Column(db.Date)
    nationality = db.Column(db.String(60))
    bio = db.Column(db.Text)
    photo_url = db.Column(db.String(500))

    credits = db.relationship("MovieCast", back_populates="actor", cascade="all, delete-orphan",
                              order_by="MovieCast.movie_id")

    def __repr__(self):
        return f"<Actor {self.name}>"


class MovieCast(db.Model):
    """Association object: which actor plays which character in which movie."""
    __tablename__ = "movie_cast"

    movie_id = db.Column(db.Integer, db.ForeignKey("movies.id", ondelete="CASCADE"), primary_key=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("actors.id", ondelete="CASCADE"), primary_key=True)
    character_name = db.Column(db.String(120))
    billing_order = db.Column(db.Integer, nullable=False, default=0)

    movie = db.relationship("Movie", back_populates="cast")
    actor = db.relationship("Actor", back_populates="credits")


class Movie(db.Model):
    __tablename__ = "movies"

    MPAA_RATINGS = ("G", "PG", "PG-13", "R", "NC-17", "NR")

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False, index=True)
    release_year = db.Column(db.Integer, index=True)
    release_date = db.Column(db.Date)
    director_id = db.Column(db.Integer, db.ForeignKey("directors.id", ondelete="SET NULL"), index=True)
    tagline = db.Column(db.String(255))
    description = db.Column(db.Text)
    runtime_minutes = db.Column(db.Integer)
    mpaa_rating = db.Column(db.String(10))
    imdb_rating = db.Column(db.Numeric(3, 1))   # critic/IMDb-style score 0.0–10.0
    language = db.Column(db.String(40), default="English")
    country = db.Column(db.String(60))
    poster_url = db.Column(db.String(500))
    daily_rate = db.Column(db.Numeric(8, 2), nullable=False, default=Decimal("2.99"))
    total_copies = db.Column(db.Integer, nullable=False, default=1)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    is_featured = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())  # home-page spotlight
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    director = db.relationship("Director", back_populates="movies")
    genres = db.relationship("Genre", secondary=movie_genres, back_populates="movies")
    cast = db.relationship("MovieCast", back_populates="movie", cascade="all, delete-orphan",
                           order_by="MovieCast.billing_order")
    rentals = db.relationship("Rental", back_populates="movie", lazy="dynamic")
    reviews = db.relationship("Review", back_populates="movie", lazy="dynamic", cascade="all, delete-orphan")

    @property
    def rented_copies(self) -> int:
        return self.rentals.filter(Rental.returned_at.is_(None)).count()

    @property
    def available_copies(self) -> int:
        return max(self.total_copies - self.rented_copies, 0)

    @property
    def is_available(self) -> bool:
        return self.is_active and self.available_copies > 0

    @property
    def average_rating(self):
        avg = db.session.scalar(select(func.avg(Review.rating)).where(Review.movie_id == self.id))
        return round(float(avg), 1) if avg is not None else None

    @property
    def review_count(self) -> int:
        return self.reviews.count()

    @property
    def actor_names(self) -> str:
        return ", ".join(c.actor.name for c in self.cast)

    @property
    def genre_names(self) -> str:
        return ", ".join(g.name for g in sorted(self.genres, key=lambda g: g.name))

    def __repr__(self):
        return f"<Movie {self.title}>"


class Rental(db.Model):
    __tablename__ = "rentals"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    movie_id = db.Column(db.Integer, db.ForeignKey("movies.id"), nullable=False, index=True)
    rented_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    due_at = db.Column(db.DateTime, nullable=False, index=True)
    returned_at = db.Column(db.DateTime, index=True)
    rental_days = db.Column(db.Integer, nullable=False)
    daily_rate = db.Column(db.Numeric(8, 2), nullable=False)
    rental_fee = db.Column(db.Numeric(10, 2), nullable=False)
    late_fee = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    late_fee_paid = db.Column(db.Boolean, nullable=False, default=False)

    user = db.relationship("User", back_populates="rentals")
    movie = db.relationship("Movie", back_populates="rentals")
    payments = db.relationship("Payment", back_populates="rental", lazy="dynamic")

    @property
    def is_returned(self) -> bool:
        return self.returned_at is not None

    @property
    def is_overdue(self) -> bool:
        return not self.is_returned and utcnow() > self.due_at

    def days_late(self, as_of: datetime | None = None) -> int:
        end = self.returned_at or as_of or utcnow()
        grace = timedelta(hours=current_app.config.get("LATE_GRACE_HOURS", 0))
        delta = end - self.due_at - grace
        if delta <= timedelta(0):
            return 0
        # after the grace period, any part of a day counts as a full day
        return delta.days + (1 if delta.seconds or delta.microseconds else 0)

    def compute_late_fee(self, as_of: datetime | None = None) -> Decimal:
        rate = Decimal(str(current_app.config["LATE_FEE_PER_DAY"]))
        return (rate * self.days_late(as_of)).quantize(Decimal("0.01"))

    @property
    def accrued_late_fee(self) -> Decimal:
        """Late fee so far: final for returned rentals, running total for active ones."""
        return self.late_fee if self.is_returned else self.compute_late_fee()

    @property
    def fee_outstanding(self) -> bool:
        return self.is_returned and self.late_fee > 0 and not self.late_fee_paid

    @property
    def status(self) -> str:
        if self.is_returned:
            return "returned (fee due)" if self.fee_outstanding else "returned"
        return "overdue" if self.is_overdue else "active"

    @property
    def status_badge(self) -> str:
        return {
            "active": "primary",
            "overdue": "danger",
            "returned": "success",
            "returned (fee due)": "warning",
        }[self.status]


class Payment(db.Model):
    __tablename__ = "payments"

    KINDS = ("rental", "late_fee")
    METHODS = ("card", "cash", "paypal")

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    rental_id = db.Column(db.Integer, db.ForeignKey("rentals.id"), nullable=False, index=True)
    amount = db.Column(db.Numeric(10, 2), nullable=False)
    kind = db.Column(db.String(20), nullable=False)
    method = db.Column(db.String(20), nullable=False)
    reference = db.Column(db.String(40), nullable=False, unique=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    user = db.relationship("User", back_populates="payments")
    rental = db.relationship("Rental", back_populates="payments")


class Review(db.Model):
    __tablename__ = "reviews"
    __table_args__ = (db.UniqueConstraint("user_id", "movie_id", name="uq_review_user_movie"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    movie_id = db.Column(db.Integer, db.ForeignKey("movies.id", ondelete="CASCADE"), nullable=False, index=True)
    rating = db.Column(db.SmallInteger, nullable=False)
    comment = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User", back_populates="reviews")
    movie = db.relationship("Movie", back_populates="reviews")


class WishlistItem(db.Model):
    __tablename__ = "wishlist_items"

    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    movie_id = db.Column(db.Integer, db.ForeignKey("movies.id", ondelete="CASCADE"), primary_key=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    user = db.relationship("User", back_populates="wishlist")
    movie = db.relationship("Movie")
