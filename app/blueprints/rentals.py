from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..forms import PayFeeForm, RentForm
from ..models import Movie, Rental, utcnow
from ..services import RentalError, check_can_rent, pay_late_fee, quote_rental, rent_movie, return_rental

bp = Blueprint("rentals", __name__)


def _own_rental(rental_id) -> Rental:
    rental = db.get_or_404(Rental, rental_id)
    if rental.user_id != current_user.id:
        abort(404)
    return rental


@bp.route("/checkout/<int:movie_id>", methods=["GET", "POST"])
@login_required
def checkout(movie_id):
    movie = db.get_or_404(Movie, movie_id)
    cfg = current_app.config
    form = RentForm()
    if request.method == "GET":
        form.days.data = request.args.get("days", cfg["RENTAL_DEFAULT_DAYS"], type=int)
    days = max(1, min(form.days.data or cfg["RENTAL_DEFAULT_DAYS"], cfg["RENTAL_MAX_DAYS"]))

    blocker = None
    try:
        check_can_rent(current_user)
    except RentalError as e:
        blocker = str(e)

    if form.validate_on_submit():
        try:
            rental = rent_movie(current_user, movie.id, form.days.data, form.method.data)
        except RentalError as e:
            flash(str(e), "danger")
        else:
            flash(f"Enjoy “{movie.title}”! It's due back on {rental.due_at:%b %d, %Y}.", "success")
            return redirect(url_for("rentals.my_rentals"))

    return render_template("rentals/checkout.html", movie=movie, form=form, days=days,
                           total=quote_rental(movie, days), blocker=blocker)


@bp.route("/")
@login_required
def my_rentals():
    active = current_user.active_rentals.order_by(Rental.due_at).all()
    history = (current_user.rentals.filter(Rental.returned_at.is_not(None))
               .order_by(Rental.returned_at.desc()).limit(100).all())
    return render_template("rentals/my_rentals.html", active=active, history=history,
                           balance=current_user.outstanding_balance(), now=utcnow())


@bp.route("/<int:rental_id>/return", methods=["POST"])
@login_required
def return_movie(rental_id):
    rental = _own_rental(rental_id)
    try:
        return_rental(rental)
    except RentalError as e:
        flash(str(e), "warning")
    else:
        if rental.late_fee > 0:
            flash(f"“{rental.movie.title}” returned {rental.days_late()} day(s) late. "
                  f"A late fee of ${rental.late_fee:.2f} is due.", "warning")
            return redirect(url_for("rentals.pay_fee", rental_id=rental.id))
        flash(f"Thanks for returning “{rental.movie.title}” on time!", "success")
    return redirect(url_for("rentals.my_rentals"))


@bp.route("/<int:rental_id>/pay", methods=["GET", "POST"])
@login_required
def pay_fee(rental_id):
    rental = _own_rental(rental_id)
    if not rental.fee_outstanding:
        flash("Nothing to pay for this rental.", "info")
        return redirect(url_for("rentals.my_rentals"))
    form = PayFeeForm()
    if form.validate_on_submit():
        try:
            payment = pay_late_fee(rental, form.method.data)
        except RentalError as e:
            flash(str(e), "danger")
        else:
            flash(f"Payment received (ref {payment.reference}). Thank you!", "success")
            return redirect(url_for("rentals.my_rentals"))
    return render_template("rentals/pay.html", rental=rental, form=form)
