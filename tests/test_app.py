from datetime import timedelta
from decimal import Decimal

import pytest

from app import create_app
from app.cli import seed_catalog, seed_demo
from app.extensions import db
from app.models import Actor, Movie, Payment, Rental, User, utcnow
from app.services import RentalError, rent_movie, return_rental
from config import TestConfig


@pytest.fixture()
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        seed_catalog()
        seed_demo()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def login(client, email, password):
    return client.post("/auth/login", data={"email": email, "password": password}, follow_redirects=True)


def movie(title):
    return Movie.query.filter_by(title=title).one()


# ---------------------------------------------------------------- public pages
def test_public_pages_render(client):
    m = movie("Inception")
    actor = Actor.query.filter_by(name="Leonardo DiCaprio").one()
    for url in ["/", "/movies", "/movies?sort=popular", "/movies?sort=rating", "/movies?sort=score",
                "/movies?available=1&genre=1&min_score=8", f"/movies/{m.id}", "/actors",
                f"/actors/{actor.id}", f"/directors/{m.director_id}", "/auth/login", "/auth/register"]:
        assert client.get(url).status_code == 200, url


def test_search_by_actor_and_director(client):
    html = client.get("/movies?q=DiCaprio").get_data(as_text=True)
    assert "Inception" in html and "Titanic" in html and "Toy Story" not in html
    html = client.get("/movies?q=Nolan").get_data(as_text=True)
    assert "Interstellar" in html and "The Dark Knight" in html


def test_movie_detail_shows_cast_and_ratings(client):
    html = client.get(f"/movies/{movie('The Matrix').id}").get_data(as_text=True)
    assert "Keanu Reeves" in html and "Neo" in html and "The Wachowskis" in html and "8.7" in html


def test_sample_movies_have_posters(client):
    missing = [m.title for m in Movie.query.all() if not m.poster_url]
    assert missing == []
    r = client.get(movie("Inception").poster_url)
    assert r.status_code == 200 and r.mimetype.startswith("image/")
    r.close()


def test_poster_backfill_on_existing_db(app):
    m = movie("Inception")
    m.poster_url = None
    db.session.commit()
    seed_catalog()
    assert movie("Inception").poster_url == "/static/posters/inception.jpg"


def test_admin_edit_keeps_static_poster(client):
    login(client, "admin@example.com", "Admin123!")
    m = movie("Toy Story")
    r = client.post(f"/admin/movies/{m.id}/edit", data=dict(
        title=m.title, release_year=m.release_year, mpaa_rating=m.mpaa_rating, daily_rate=str(m.daily_rate),
        total_copies=m.total_copies, is_active="y", director_id=m.director_id, poster_url=m.poster_url,
        cast_text="Tom Hanks | Woody (voice)"), follow_redirects=True)
    assert b"updated" in r.data
    r = client.post(f"/admin/movies/{m.id}/edit", data=dict(
        title=m.title, mpaa_rating="G", daily_rate="1.99", total_copies=3, director_id=0,
        poster_url="javascript:alert(1)"), follow_redirects=True)
    assert b"full http(s)://" in r.data


def test_featured_movie_on_home(client):
    html = client.get("/").get_data(as_text=True)
    hero = html[html.index('class="hero-title'):][:200]
    assert "Forrest Gump" in hero


def test_admin_feature_switches_spotlight(client):
    login(client, "admin@example.com", "Admin123!")
    m = movie("Parasite")
    client.post(f"/admin/movies/{m.id}/edit", data=dict(
        title=m.title, release_year=m.release_year, mpaa_rating=m.mpaa_rating, daily_rate=str(m.daily_rate),
        total_copies=m.total_copies, is_active="y", is_featured="y", director_id=m.director_id,
        poster_url=m.poster_url), follow_redirects=True)
    assert [x.title for x in Movie.query.filter_by(is_featured=True)] == ["Parasite"]  # only one featured
    html = client.get("/").get_data(as_text=True)
    assert "Parasite" in html[html.index('class="hero-title'):][:200]


def test_404(client):
    assert client.get("/movies/99999").status_code == 404


# ---------------------------------------------------------------- auth
def test_register_and_login(client):
    r = client.post("/auth/register", data=dict(first_name="Al", last_name="B", email="al@x.com",
                                               password="password1", confirm="password1"), follow_redirects=True)
    assert r.status_code == 200 and b"account has been created" in r.data
    client.post("/auth/logout")
    assert b"Invalid email or password" in login(client, "al@x.com", "wrong").data
    assert b"Welcome back" in login(client, "al@x.com", "password1").data


def test_customer_cannot_access_admin(client):
    login(client, "jane@example.com", "Customer123!")
    assert client.get("/admin/").status_code == 403


def test_open_redirect_blocked(client):
    r = client.post("/auth/login?next=https://evil.com", data={"email": "jane@example.com", "password": "Customer123!"})
    assert "evil.com" not in r.headers["Location"]


# ---------------------------------------------------------------- rentals
def test_rent_return_flow(client, app):
    login(client, "al@x.com", "x")  # not logged in -> redirect
    assert client.get(f"/rentals/checkout/{movie('Superbad').id}").status_code == 302
    login(client, "jane@example.com", "Customer123!")
    m = movie("Superbad")
    before = m.available_copies
    r = client.post(f"/rentals/checkout/{m.id}", data={"days": 4, "method": "card"}, follow_redirects=True)
    assert b"Enjoy" in r.data
    assert m.available_copies == before - 1
    rental = Rental.query.filter_by(movie_id=m.id, user_id=User.query.filter_by(email="jane@example.com").one().id).one()
    assert rental.rental_fee == m.daily_rate * 4
    assert Payment.query.filter_by(rental_id=rental.id, kind="rental").count() == 1
    r = client.post(f"/rentals/{rental.id}/return", follow_redirects=True)
    assert b"on time" in r.data and rental.is_returned


def test_overdue_customer_blocked(client):
    login(client, "john@example.com", "Customer123!")  # john has an overdue rental in demo data
    r = client.post(f"/rentals/checkout/{movie('Superbad').id}", data={"days": 2, "method": "card"}, follow_redirects=True)
    assert b"overdue" in r.data


def test_late_fee_and_payment(client, app):
    jane = User.query.filter_by(email="jane@example.com").one()
    rental = rent_movie(jane, movie("Titanic").id, 2, "card")
    rental.rented_at -= timedelta(days=5)
    rental.due_at -= timedelta(days=5)  # due 3 days ago
    db.session.commit()
    return_rental(rental)
    assert rental.late_fee == Decimal("1.50") * 3 and rental.fee_outstanding
    with pytest.raises(RentalError):
        rent_movie(jane, movie("Superbad").id, 2, "card")  # unpaid fee blocks renting
    login(client, "jane@example.com", "Customer123!")
    r = client.post(f"/rentals/{rental.id}/pay", data={"method": "paypal"}, follow_redirects=True)
    assert b"Payment received" in r.data and not rental.fee_outstanding


def test_cannot_rent_when_out_of_stock(app):
    m = movie("Superbad")
    m.total_copies = 1
    db.session.commit()
    jane = User.query.filter_by(email="jane@example.com").one()
    rent_movie(jane, m.id, 1, "card")
    other = User(email="z@x.com", first_name="Z", last_name="Z")
    other.set_password("password1")
    db.session.add(other)
    db.session.commit()
    with pytest.raises(RentalError, match="rented out"):
        rent_movie(other, m.id, 1, "card")


def test_cannot_return_someone_elses_rental(client):
    john_rental = Rental.query.join(User).filter(User.email == "john@example.com", Rental.returned_at.is_(None)).first()
    login(client, "jane@example.com", "Customer123!")
    assert client.post(f"/rentals/{john_rental.id}/return").status_code == 404


def test_review_requires_rental(client):
    login(client, "jane@example.com", "Customer123!")
    r = client.post(f"/movies/{movie('Superbad').id}/review", data={"rating": 5}, follow_redirects=True)
    assert b"only review movies you have rented" in r.data
    r = client.post(f"/movies/{movie('Parasite').id}/review", data={"rating": 5, "comment": "wow"}, follow_redirects=True)
    assert b"Thanks for your review" in r.data


def test_account_pages(client):
    login(client, "jane@example.com", "Customer123!")
    for url in ["/rentals/", "/account/profile", "/account/password", "/account/wishlist", "/account/payments"]:
        assert client.get(url).status_code == 200, url
    r = client.post(f"/movies/{movie('Gladiator').id}/wishlist", follow_redirects=True)
    assert b"Added" in r.data


# ---------------------------------------------------------------- admin
def test_admin_pages_render(client):
    login(client, "admin@example.com", "Admin123!")
    m = movie("Inception")
    jane = User.query.filter_by(email="jane@example.com").one()
    urls = ["/admin/", "/admin/movies", "/admin/movies/new", f"/admin/movies/{m.id}/edit", "/admin/actors",
            "/admin/directors", "/admin/actors/new", "/admin/genres", "/admin/users", f"/admin/users/{jane.id}",
            "/admin/payments", "/admin/payments?kind=late_fee", "/admin/reviews"]
    urls += [f"/admin/rentals?status={s}" for s in ("active", "overdue", "unpaid", "returned", "all")]
    for url in urls:
        assert client.get(url).status_code == 200, url
    for what in ("movies", "rentals", "payments"):
        r = client.get(f"/admin/export/{what}.csv")
        assert r.status_code == 200 and r.mimetype == "text/csv"


def test_admin_create_movie_with_cast(client):
    login(client, "admin@example.com", "Admin123!")
    r = client.post("/admin/movies/new", data=dict(
        title="Test Film", release_year=2020, mpaa_rating="PG", daily_rate="2.50", total_copies=2,
        is_active="y", director_id=0, new_director="New Director", imdb_rating="7.2",
        cast_text="Brand New Actor | Hero\nKeanu Reeves | Sidekick", genres=[1]), follow_redirects=True)
    assert b"created" in r.data
    m = movie("Test Film")
    assert m.director.name == "New Director"
    assert [c.actor.name for c in m.cast] == ["Brand New Actor", "Keanu Reeves"]
    assert m.cast[1].character_name == "Sidekick"
    assert Actor.query.filter_by(name="Keanu Reeves").count() == 1  # reused, not duplicated


def test_admin_checkin_overdue(client):
    login(client, "staff@example.com", "Staff123!")
    overdue = Rental.query.filter(Rental.returned_at.is_(None), Rental.due_at < utcnow()).first()
    client.post(f"/admin/rentals/{overdue.id}/return")
    assert overdue.is_returned and overdue.late_fee > 0
    # staff can't waive fees, admins can
    assert client.post(f"/admin/rentals/{overdue.id}/waive").status_code == 403


def test_healthz(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ok"}


def test_mysql_ssl_ca_url(monkeypatch):
    from sqlalchemy.engine import make_url
    from sqlalchemy.dialects.mysql.pymysql import MySQLDialect_pymysql
    import config

    monkeypatch.setenv("MYSQL_HOST", "db.example.rds.amazonaws.com")
    monkeypatch.setenv("MYSQL_PASSWORD", "p@ss")
    monkeypatch.setenv("MYSQL_SSL_CA", "/opt/movie-rental/rds-ca.pem")
    _, kwargs = MySQLDialect_pymysql().create_connect_args(make_url(config._mysql_url()))
    assert kwargs["ssl"] == {"ca": "/opt/movie-rental/rds-ca.pem"}
    assert kwargs["password"] == "p@ss"
