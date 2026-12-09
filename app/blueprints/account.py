from flask import Blueprint, flash, redirect, render_template, url_for
from flask_login import current_user, login_required

from ..extensions import db
from ..forms import ChangePasswordForm, ProfileForm
from ..models import Payment, WishlistItem

bp = Blueprint("account", __name__)


@bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    form = ProfileForm(obj=current_user)
    if form.validate_on_submit():
        current_user.first_name = form.first_name.data.strip()
        current_user.last_name = form.last_name.data.strip()
        current_user.phone = (form.phone.data or "").strip() or None
        current_user.address = (form.address.data or "").strip() or None
        db.session.commit()
        flash("Profile updated.", "success")
        return redirect(url_for("account.profile"))
    stats = {
        "total_rentals": current_user.rentals.count(),
        "active": current_user.active_rental_count(),
        "reviews": current_user.reviews.count(),
        "balance": current_user.outstanding_balance(),
    }
    return render_template("account/profile.html", form=form, stats=stats)


@bp.route("/password", methods=["GET", "POST"])
@login_required
def change_password():
    form = ChangePasswordForm()
    if form.validate_on_submit():
        if not current_user.check_password(form.current_password.data):
            flash("Current password is incorrect.", "danger")
        else:
            current_user.set_password(form.new_password.data)
            db.session.commit()
            flash("Password changed.", "success")
            return redirect(url_for("account.profile"))
    return render_template("account/password.html", form=form)


@bp.route("/wishlist")
@login_required
def wishlist():
    items = current_user.wishlist.order_by(WishlistItem.created_at.desc()).all()
    return render_template("account/wishlist.html", items=items)


@bp.route("/payments")
@login_required
def payments():
    rows = current_user.payments.order_by(Payment.created_at.desc()).all()
    total = sum((p.amount for p in rows), 0)
    return render_template("account/payments.html", payments=rows, total=total)
