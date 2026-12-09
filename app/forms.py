from datetime import date

from flask_wtf import FlaskForm
from wtforms import (BooleanField, DateField, DecimalField, IntegerField, PasswordField, SelectField,
                     SelectMultipleField, StringField, SubmitField, TextAreaField, widgets)
from wtforms.validators import (DataRequired, Email, EqualTo, Length, NumberRange, Optional, Regexp,
                                ValidationError)

IMAGE_URL = Regexp(r"^(https?://\S+|/static/\S+)$",
                   message="Enter a full http(s):// URL or a /static/... path.")

from .models import Movie, Payment, User

PAYMENT_CHOICES = [("card", "Credit / debit card"), ("paypal", "PayPal"), ("cash", "Cash at counter")]


class MultiCheckboxField(SelectMultipleField):
    widget = widgets.ListWidget(prefix_label=False)
    option_widget = widgets.CheckboxInput()


class LoginForm(FlaskForm):
    email = StringField("Email", validators=[DataRequired(), Email()])
    password = PasswordField("Password", validators=[DataRequired()])
    remember = BooleanField("Remember me")
    submit = SubmitField("Log in")


class RegisterForm(FlaskForm):
    first_name = StringField("First name", validators=[DataRequired(), Length(max=60)])
    last_name = StringField("Last name", validators=[DataRequired(), Length(max=60)])
    email = StringField("Email", validators=[DataRequired(), Email(), Length(max=120)])
    phone = StringField("Phone", validators=[Optional(), Length(max=30)])
    password = PasswordField("Password", validators=[DataRequired(), Length(min=8, max=128)])
    confirm = PasswordField("Confirm password", validators=[DataRequired(), EqualTo("password", "Passwords must match.")])
    submit = SubmitField("Create account")

    def validate_email(self, field):
        if User.query.filter_by(email=field.data.strip().lower()).first():
            raise ValidationError("An account with this email already exists.")


class ProfileForm(FlaskForm):
    first_name = StringField("First name", validators=[DataRequired(), Length(max=60)])
    last_name = StringField("Last name", validators=[DataRequired(), Length(max=60)])
    phone = StringField("Phone", validators=[Optional(), Length(max=30)])
    address = StringField("Address", validators=[Optional(), Length(max=255)])
    submit = SubmitField("Save changes")


class ChangePasswordForm(FlaskForm):
    current_password = PasswordField("Current password", validators=[DataRequired()])
    new_password = PasswordField("New password", validators=[DataRequired(), Length(min=8, max=128)])
    confirm = PasswordField("Confirm new password", validators=[DataRequired(), EqualTo("new_password", "Passwords must match.")])
    submit = SubmitField("Change password")


class RentForm(FlaskForm):
    days = IntegerField("Rental days", validators=[DataRequired(), NumberRange(min=1)])
    method = SelectField("Payment method", choices=PAYMENT_CHOICES)
    submit = SubmitField("Confirm & pay")


class PayFeeForm(FlaskForm):
    method = SelectField("Payment method", choices=PAYMENT_CHOICES)
    submit = SubmitField("Pay late fee")


class ReviewForm(FlaskForm):
    rating = SelectField("Rating", coerce=int, choices=[(i, f"{i} ★") for i in range(5, 0, -1)])
    comment = TextAreaField("Comment", validators=[Optional(), Length(max=2000)])
    submit = SubmitField("Submit review")


class MovieForm(FlaskForm):
    title = StringField("Title", validators=[DataRequired(), Length(max=200)])
    release_year = IntegerField("Release year", validators=[Optional(), NumberRange(min=1888, max=date.today().year + 2)])
    release_date = DateField("Release date", validators=[Optional()])
    director_id = SelectField("Director", coerce=int)
    new_director = StringField("…or add a new director", validators=[Optional(), Length(max=120)])
    cast_text = TextAreaField(
        "Cast (one per line: Actor Name | Character)", validators=[Optional(), Length(max=5000)],
        render_kw={"rows": 6, "placeholder": "Keanu Reeves | Neo\nCarrie-Anne Moss | Trinity"})
    tagline = StringField("Tagline", validators=[Optional(), Length(max=255)])
    description = TextAreaField("Description", validators=[Optional()], render_kw={"rows": 5})
    runtime_minutes = IntegerField("Runtime (minutes)", validators=[Optional(), NumberRange(min=1, max=1000)])
    mpaa_rating = SelectField("MPAA rating", choices=[(r, r) for r in Movie.MPAA_RATINGS])
    imdb_rating = DecimalField("IMDb rating (0–10)", places=1, validators=[Optional(), NumberRange(min=0, max=10)])
    language = StringField("Language", validators=[Optional(), Length(max=40)])
    country = StringField("Country", validators=[Optional(), Length(max=60)])
    poster_url = StringField("Poster image URL", validators=[Optional(), IMAGE_URL, Length(max=500)])
    daily_rate = DecimalField("Daily rate ($)", places=2, validators=[DataRequired(), NumberRange(min=0)])
    total_copies = IntegerField("Total copies", validators=[DataRequired(), NumberRange(min=0, max=10000)])
    is_active = BooleanField("Active (visible in catalog)", default=True)
    is_featured = BooleanField("Feature on home page")
    genres = MultiCheckboxField("Genres", coerce=int)
    submit = SubmitField("Save movie")


def parse_cast(text: str) -> list[tuple[str, str | None]]:
    """'Actor | Character' lines -> [(actor, character)], de-duplicated, order kept."""
    out, seen = [], set()
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        name, _, character = line.partition("|")
        name = " ".join(name.split())[:120]
        if name and name.lower() not in seen:
            seen.add(name.lower())
            out.append((name, character.strip()[:120] or None))
    return out


class PersonForm(FlaskForm):
    """Used for both actors and directors."""
    name = StringField("Full name", validators=[DataRequired(), Length(max=120)])
    birth_date = DateField("Birth date", validators=[Optional()])
    nationality = StringField("Nationality", validators=[Optional(), Length(max=60)])
    photo_url = StringField("Photo URL", validators=[Optional(), IMAGE_URL, Length(max=500)])
    bio = TextAreaField("Biography", validators=[Optional()], render_kw={"rows": 5})
    submit = SubmitField("Save")


class GenreForm(FlaskForm):
    name = StringField("Genre name", validators=[DataRequired(), Length(max=50)])
    submit = SubmitField("Save")


class UserAdminForm(FlaskForm):
    first_name = StringField("First name", validators=[DataRequired(), Length(max=60)])
    last_name = StringField("Last name", validators=[DataRequired(), Length(max=60)])
    phone = StringField("Phone", validators=[Optional(), Length(max=30)])
    address = StringField("Address", validators=[Optional(), Length(max=255)])
    role = SelectField("Role", choices=[(r, r.title()) for r in User.ROLES])
    active = BooleanField("Account active")
    submit = SubmitField("Save user")
