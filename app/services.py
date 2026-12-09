"""Business logic for renting, returning and paying. Routes stay thin."""
import secrets
from datetime import timedelta
from decimal import Decimal

from flask import current_app
from sqlalchemy import select

from .extensions import db
from .models import Movie, Payment, Rental, User, utcnow


class RentalError(Exception):
    """Raised when a rental action violates a business rule."""


def _reference(prefix: str) -> str:
    return f"{prefix}-{utcnow():%Y%m%d}-{secrets.token_hex(4).upper()}"


def quote_rental(movie: Movie, days: int) -> Decimal:
    return (Decimal(movie.daily_rate) * days).quantize(Decimal("0.01"))


def check_can_rent(user: User) -> None:
    cfg = current_app.config
    if not user.is_active:
        raise RentalError("Your account is disabled.")
    if user.overdue_rentals():
        raise RentalError("You have overdue rentals. Please return them before renting more.")
    if user.unpaid_fee_rentals():
        raise RentalError("You have unpaid late fees. Please settle them before renting more.")
    if user.active_rental_count() >= cfg["MAX_ACTIVE_RENTALS"]:
        raise RentalError(f"You can have at most {cfg['MAX_ACTIVE_RENTALS']} active rentals.")


def rent_movie(user: User, movie_id: int, days: int, method: str) -> Rental:
    cfg = current_app.config
    if not 1 <= days <= cfg["RENTAL_MAX_DAYS"]:
        raise RentalError(f"Rental period must be between 1 and {cfg['RENTAL_MAX_DAYS']} days.")
    if method not in Payment.METHODS:
        raise RentalError("Invalid payment method.")

    try:
        # Lock the movie row so two customers can't take the last copy at the same time
        movie = db.session.execute(
            select(Movie).where(Movie.id == movie_id).with_for_update()
        ).scalar_one_or_none()
        if movie is None or not movie.is_active:
            raise RentalError("This movie is not available for rent.")

        check_can_rent(user)

        already = user.active_rentals.filter(Rental.movie_id == movie.id).first()
        if already:
            raise RentalError("You are already renting this movie.")
        if movie.available_copies <= 0:
            raise RentalError("Sorry, all copies of this movie are currently rented out.")

        now = utcnow()
        fee = quote_rental(movie, days)
        rental = Rental(
            user=user, movie=movie, rented_at=now, due_at=now + timedelta(days=days),
            rental_days=days, daily_rate=movie.daily_rate, rental_fee=fee,
        )
        db.session.add(rental)
        db.session.add(Payment(user=user, rental=rental, amount=fee, kind="rental",
                               method=method, reference=_reference("RNT")))
        db.session.commit()
        return rental
    except Exception:
        db.session.rollback()
        raise


def return_rental(rental: Rental) -> Rental:
    if rental.is_returned:
        raise RentalError("This rental has already been returned.")
    now = utcnow()
    rental.late_fee = rental.compute_late_fee(as_of=now)
    rental.returned_at = now
    rental.late_fee_paid = rental.late_fee == 0
    db.session.commit()
    return rental


def pay_late_fee(rental: Rental, method: str) -> Payment:
    if method not in Payment.METHODS:
        raise RentalError("Invalid payment method.")
    if not rental.fee_outstanding:
        raise RentalError("There is no outstanding late fee on this rental.")
    payment = Payment(user_id=rental.user_id, rental=rental, amount=rental.late_fee,
                      kind="late_fee", method=method, reference=_reference("FEE"))
    rental.late_fee_paid = True
    db.session.add(payment)
    db.session.commit()
    return payment


def waive_late_fee(rental: Rental) -> None:
    if not rental.fee_outstanding:
        raise RentalError("There is no outstanding late fee on this rental.")
    rental.late_fee = Decimal("0.00")
    rental.late_fee_paid = True
    db.session.commit()
