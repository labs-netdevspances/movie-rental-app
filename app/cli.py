import getpass
import re
from pathlib import Path
from datetime import timedelta
from decimal import Decimal

import click
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from .extensions import db
from .models import (Actor, Director, Genre, Movie, MovieCast, Payment, Rental, Review, User,
                     WishlistItem, utcnow)

# (title, year, director, mpaa, runtime, imdb, language, country, genres, cast, tagline, description)
SAMPLE_MOVIES = [
    ("The Shawshank Redemption", 1994, "Frank Darabont", "R", 142, "9.3", "English", "USA", ["Drama"],
     [("Tim Robbins", "Andy Dufresne"), ("Morgan Freeman", "Ellis 'Red' Redding"), ("Bob Gunton", "Warden Norton")],
     "Fear can hold you prisoner. Hope can set you free.",
     "A banker sentenced to life in prison forms an enduring friendship and quietly works toward redemption."),
    ("The Godfather", 1972, "Francis Ford Coppola", "R", 175, "9.2", "English", "USA", ["Crime", "Drama"],
     [("Marlon Brando", "Vito Corleone"), ("Al Pacino", "Michael Corleone"), ("James Caan", "Sonny Corleone")],
     "An offer you can't refuse.",
     "The aging patriarch of a crime dynasty hands control of his empire to his reluctant youngest son."),
    ("The Dark Knight", 2008, "Christopher Nolan", "PG-13", 152, "9.0", "English", "USA", ["Action", "Crime", "Drama"],
     [("Christian Bale", "Bruce Wayne / Batman"), ("Heath Ledger", "The Joker"), ("Aaron Eckhart", "Harvey Dent")],
     "Why so serious?",
     "Batman faces a criminal mastermind who pushes Gotham City into chaos."),
    ("Pulp Fiction", 1994, "Quentin Tarantino", "R", 154, "8.9", "English", "USA", ["Crime", "Drama"],
     [("John Travolta", "Vincent Vega"), ("Samuel L. Jackson", "Jules Winnfield"), ("Uma Thurman", "Mia Wallace")],
     "Just because you are a character doesn't mean you have character.",
     "Interlocking stories of mobsters, boxers and small-time crooks in Los Angeles."),
    ("Inception", 2010, "Christopher Nolan", "PG-13", 148, "8.8", "English", "USA", ["Action", "Sci-Fi", "Thriller"],
     [("Leonardo DiCaprio", "Dom Cobb"), ("Joseph Gordon-Levitt", "Arthur"), ("Elliot Page", "Ariadne")],
     "Your mind is the scene of the crime.",
     "A thief who steals secrets through shared dreams is offered a chance to plant an idea instead."),
    ("The Matrix", 1999, "The Wachowskis", "R", 136, "8.7", "English", "USA", ["Action", "Sci-Fi"],
     [("Keanu Reeves", "Neo"), ("Laurence Fishburne", "Morpheus"), ("Carrie-Anne Moss", "Trinity")],
     "Welcome to the Real World.",
     "A hacker discovers that reality is a simulation and joins the rebellion against its machine overlords."),
    ("Forrest Gump", 1994, "Robert Zemeckis", "PG-13", 142, "8.8", "English", "USA", ["Drama", "Romance"],
     [("Tom Hanks", "Forrest Gump"), ("Robin Wright", "Jenny Curran"), ("Gary Sinise", "Lt. Dan Taylor")],
     "The world will never be the same once you've seen it through the eyes of Forrest Gump.",
     "A kind-hearted man from Alabama witnesses and shapes decades of American history."),
    ("Spirited Away", 2001, "Hayao Miyazaki", "PG", 125, "8.6", "Japanese", "Japan", ["Animation", "Fantasy", "Family"],
     [("Rumi Hiiragi", "Chihiro (voice)"), ("Miyu Irino", "Haku (voice)")],
     None,
     "A young girl wanders into a world of spirits and must work in a bathhouse to free her parents."),
    ("Parasite", 2019, "Bong Joon Ho", "R", 132, "8.5", "Korean", "South Korea", ["Drama", "Thriller"],
     [("Song Kang-ho", "Kim Ki-taek"), ("Choi Woo-shik", "Kim Ki-woo"), ("Park So-dam", "Kim Ki-jung")],
     "Act like you own the place.",
     "A poor family schemes its way into the household of a wealthy one, with unexpected consequences."),
    ("Interstellar", 2014, "Christopher Nolan", "PG-13", 169, "8.7", "English", "USA", ["Adventure", "Drama", "Sci-Fi"],
     [("Matthew McConaughey", "Cooper"), ("Anne Hathaway", "Brand"), ("Jessica Chastain", "Murph")],
     "Mankind was born on Earth. It was never meant to die here.",
     "Explorers travel through a wormhole in search of a new home for humanity."),
    ("Toy Story", 1995, "John Lasseter", "G", 81, "8.3", "English", "USA", ["Animation", "Comedy", "Family"],
     [("Tom Hanks", "Woody (voice)"), ("Tim Allen", "Buzz Lightyear (voice)")],
     "The adventure takes off!",
     "A cowboy doll feels threatened when a flashy space-ranger toy becomes his owner's favourite."),
    ("Jurassic Park", 1993, "Steven Spielberg", "PG-13", 127, "8.2", "English", "USA", ["Adventure", "Sci-Fi"],
     [("Sam Neill", "Dr. Alan Grant"), ("Laura Dern", "Dr. Ellie Sattler"), ("Jeff Goldblum", "Dr. Ian Malcolm")],
     "An adventure 65 million years in the making.",
     "A theme park of cloned dinosaurs goes catastrophically wrong during a preview tour."),
    ("Titanic", 1997, "James Cameron", "PG-13", 194, "7.9", "English", "USA", ["Drama", "Romance"],
     [("Leonardo DiCaprio", "Jack Dawson"), ("Kate Winslet", "Rose DeWitt Bukater")],
     "Nothing on Earth could come between them.",
     "Two young people from different classes fall in love aboard the ill-fated ocean liner."),
    ("The Silence of the Lambs", 1991, "Jonathan Demme", "R", 118, "8.6", "English", "USA", ["Crime", "Thriller"],
     [("Jodie Foster", "Clarice Starling"), ("Anthony Hopkins", "Dr. Hannibal Lecter")],
     "To enter the mind of a killer she must challenge the mind of a madman.",
     "An FBI trainee seeks the help of an imprisoned psychiatrist to catch a serial killer."),
    ("Get Out", 2017, "Jordan Peele", "R", 104, "7.8", "English", "USA", ["Horror", "Thriller"],
     [("Daniel Kaluuya", "Chris Washington"), ("Allison Williams", "Rose Armitage")],
     "Just because you're invited, doesn't mean you're welcome.",
     "A young man's weekend visit to his girlfriend's family estate turns increasingly sinister."),
    ("Mad Max: Fury Road", 2015, "George Miller", "R", 120, "8.1", "English", "Australia", ["Action", "Adventure", "Sci-Fi"],
     [("Tom Hardy", "Max Rockatansky"), ("Charlize Theron", "Imperator Furiosa")],
     "What a lovely day.",
     "In a post-apocalyptic wasteland, a drifter and a rebel warrior flee a tyrant across the desert."),
    ("La La Land", 2016, "Damien Chazelle", "PG-13", 128, "8.0", "English", "USA", ["Drama", "Musical", "Romance"],
     [("Ryan Gosling", "Sebastian"), ("Emma Stone", "Mia")],
     "Here's to the fools who dream.",
     "A jazz pianist and an aspiring actress fall in love while chasing their dreams in Los Angeles."),
    ("The Grand Budapest Hotel", 2014, "Wes Anderson", "R", 99, "8.1", "English", "USA", ["Comedy"],
     [("Ralph Fiennes", "M. Gustave"), ("Tony Revolori", "Zero Moustafa")],
     None,
     "A legendary concierge and his lobby boy are caught up in the theft of a priceless painting."),
    ("Gladiator", 2000, "Ridley Scott", "R", 155, "8.5", "English", "USA", ["Action", "Drama"],
     [("Russell Crowe", "Maximus"), ("Joaquin Phoenix", "Commodus")],
     "A hero will rise.",
     "A betrayed Roman general fights his way through the arena to avenge his family."),
    ("Finding Nemo", 2003, "Andrew Stanton", "G", 100, "8.2", "English", "USA", ["Animation", "Family", "Adventure"],
     [("Albert Brooks", "Marlin (voice)"), ("Ellen DeGeneres", "Dory (voice)")],
     None,
     "An overprotective clownfish crosses the ocean to find his captured son."),
    ("Superbad", 2007, "Greg Mottola", "R", 113, "7.6", "English", "USA", ["Comedy"],
     [("Jonah Hill", "Seth"), ("Michael Cera", "Evan")],
     None,
     "Two inseparable high-school friends try to make the most of their last weeks before graduation."),
    ("The Conjuring", 2013, "James Wan", "R", 112, "7.5", "English", "USA", ["Horror"],
     [("Vera Farmiga", "Lorraine Warren"), ("Patrick Wilson", "Ed Warren")],
     None,
     "Paranormal investigators help a family terrorized by a dark presence in their farmhouse."),
]


FEATURED_TITLE = "Forrest Gump"   # home-page spotlight for a freshly seeded catalog
POSTER_DIR = Path(__file__).parent / "static" / "posters"


def poster_for(title):
    """URL of the bundled poster for a sample movie, if one ships with the app."""
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    for ext in ("jpg", "png", "webp"):
        if (POSTER_DIR / f"{slug}.{ext}").exists():
            return f"/static/posters/{slug}.{ext}"
    return None


def _rate_for(year):
    if year >= 2015:
        return Decimal("3.99")
    if year >= 2005:
        return Decimal("2.99")
    return Decimal("1.99")


def register(app):
    @app.cli.command("create-db")
    def create_db():
        """Create the MySQL database itself (CREATE DATABASE IF NOT EXISTS)."""
        url = make_url(app.config["SQLALCHEMY_DATABASE_URI"])
        if not url.drivername.startswith("mysql"):
            click.echo("Not a MySQL URL; nothing to do.")
            return
        name = url.database
        engine = create_engine(url.set(database=""))
        with engine.connect() as conn:
            conn.execute(text(f"CREATE DATABASE IF NOT EXISTS `{name}` "
                              "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"))
        click.echo(f"Database `{name}` is ready.")

    @app.cli.command("init-db")
    @click.option("--drop", is_flag=True, help="Drop all tables first (DESTROYS DATA).")
    def init_db(drop):
        """Create all tables."""
        if drop:
            click.confirm("This will delete ALL data. Continue?", abort=True)
            db.drop_all()
        db.create_all()
        click.echo("Tables created.")

    @app.cli.command("create-admin")
    @click.option("--email", prompt=True)
    @click.option("--first-name", default="Site", show_default=True)
    @click.option("--last-name", default="Admin", show_default=True)
    def create_admin(email, first_name, last_name):
        """Create (or promote) an admin account."""
        email = email.strip().lower()
        user = User.query.filter_by(email=email).first()
        if user:
            user.role = "admin"
            click.echo(f"{email} promoted to admin.")
        else:
            password = getpass.getpass("Password (min 8 chars): ")
            if len(password) < 8:
                raise click.ClickException("Password too short.")
            user = User(email=email, first_name=first_name, last_name=last_name, role="admin")
            user.set_password(password)
            db.session.add(user)
            click.echo(f"Admin {email} created.")
        db.session.commit()

    @app.cli.command("seed")
    @click.option("--demo-data/--no-demo-data", default=True, show_default=True,
                  help="Also create demo users, rentals, payments and reviews.")
    def seed(demo_data):
        """Load sample genres, directors, actors and movies (idempotent)."""
        seed_catalog()
        click.echo(f"Catalog: {Movie.query.count()} movies, {Actor.query.count()} actors, "
                   f"{Director.query.count()} directors, {Genre.query.count()} genres.")
        if demo_data:
            seed_demo()
            click.echo("Demo accounts (password shown):")
            click.echo("  admin@example.com    / Admin123!")
            click.echo("  staff@example.com    / Staff123!")
            click.echo("  jane@example.com     / Customer123!")
            click.echo("  john@example.com     / Customer123!")


def _get(model, name, cache):
    if name not in cache:
        obj = model.query.filter_by(name=name).first()
        if obj is None:
            obj = model(name=name)
            db.session.add(obj)
        cache[name] = obj
    return cache[name]


def seed_catalog():
    genres, directors, actors = {}, {}, {}
    with db.session.no_autoflush:
        _seed_movies(genres, directors, actors)
    if not Movie.query.filter_by(is_featured=True).first():
        featured = Movie.query.filter_by(title=FEATURED_TITLE).first()
        if featured:
            featured.is_featured = True
    db.session.commit()


def _seed_movies(genres, directors, actors):
    for (title, year, director, mpaa, runtime, imdb, lang, country, g_names, cast, tagline, desc) in SAMPLE_MOVIES:
        existing = Movie.query.filter_by(title=title, release_year=year).first()
        if existing:
            if not existing.poster_url:          # backfill posters on databases seeded earlier
                existing.poster_url = poster_for(title)
            continue
        movie = Movie(title=title, release_year=year, mpaa_rating=mpaa, runtime_minutes=runtime,
                      imdb_rating=Decimal(imdb), language=lang, country=country, tagline=tagline,
                      description=desc, daily_rate=_rate_for(year), total_copies=3, poster_url=poster_for(title),
                      director=_get(Director, director, directors))
        movie.genres = [_get(Genre, g, genres) for g in g_names]
        movie.cast = [MovieCast(actor=_get(Actor, a, actors), character_name=c, billing_order=i)
                      for i, (a, c) in enumerate(cast)]
        db.session.add(movie)


def seed_demo():
    def user(email, first, last, role, pw):
        u = User.query.filter_by(email=email).first()
        if u is None:
            u = User(email=email, first_name=first, last_name=last, role=role)
            u.set_password(pw)
            db.session.add(u)
        return u

    user("admin@example.com", "Ada", "Admin", "admin", "Admin123!")
    user("staff@example.com", "Sam", "Staff", "staff", "Staff123!")
    jane = user("jane@example.com", "Jane", "Doe", "customer", "Customer123!")
    john = user("john@example.com", "John", "Smith", "customer", "Customer123!")
    db.session.commit()

    if Rental.query.count():
        return  # demo rentals already exist

    movies = {m.title: m for m in Movie.query.all()}
    now = utcnow()
    n = 0

    def rental(u, title, days_ago, days, returned_after=None, paid_fee=True):
        nonlocal n
        n += 1
        m = movies[title]
        rented = now - timedelta(days=days_ago)
        r = Rental(user=u, movie=m, rented_at=rented, due_at=rented + timedelta(days=days),
                   rental_days=days, daily_rate=m.daily_rate, rental_fee=m.daily_rate * days)
        if returned_after is not None:
            r.returned_at = rented + timedelta(days=returned_after)
            r.late_fee = r.compute_late_fee()
            r.late_fee_paid = paid_fee or r.late_fee == 0
        db.session.add(r)
        db.session.add(Payment(user=u, rental=r, amount=r.rental_fee, kind="rental", method="card",
                               reference=f"RNT-DEMO-{n:04d}", created_at=rented))
        if r.returned_at and r.late_fee > 0 and r.late_fee_paid:
            db.session.add(Payment(user=u, rental=r, amount=r.late_fee, kind="late_fee", method="card",
                                   reference=f"FEE-DEMO-{n:04d}", created_at=r.returned_at))
        return r

    # history spread over several months for the revenue chart
    rental(jane, "Inception", 120, 3, returned_after=2)
    rental(jane, "The Matrix", 90, 3, returned_after=5)            # late, paid
    rental(jane, "Parasite", 60, 5, returned_after=4)
    rental(john, "The Dark Knight", 75, 3, returned_after=3)
    rental(john, "Toy Story", 40, 2, returned_after=2)
    rental(john, "Gladiator", 20, 3, returned_after=6, paid_fee=False)  # late, fee unpaid
    rental(jane, "Interstellar", 2, 7)                              # active
    rental(jane, "La La Land", 1, 3)                                # active
    rental(john, "Get Out", 10, 3)                                  # overdue

    for u, title, stars, text_ in [
        (jane, "Inception", 5, "Mind-bending. Watched it twice in one rental!"),
        (jane, "The Matrix", 4, "Still holds up."),
        (john, "The Dark Knight", 5, "Best superhero movie ever made."),
        (john, "Toy Story", 4, "A classic for the whole family."),
    ]:
        db.session.add(Review(user=u, movie=movies[title], rating=stars, comment=text_))
    db.session.add(WishlistItem(user=jane, movie=movies["Spirited Away"]))
    db.session.commit()
