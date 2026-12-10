# ReelBox — Movie Rental Web App

[![Tests](https://github.com/labs-netdevspances/movie-rental-app/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/labs-netdevspances/movie-rental-app/actions/workflows/tests.yml)

A full movie-rental web application built with **Python / Flask** and **MySQL**.

## Features

**Customers**
- Sign up, log in and out, edit your profile, change your password
- Browse the catalog: search by title, actor, director or description; filter by genre, year, MPAA rating, IMDb score or "available now"; sort by title, newest, most rented, customer rating, IMDb rating or price; results are paginated
- Movie pages show poster, tagline, director, cast (actor + character), genres, runtime, language, country, MPAA rating, IMDb score, customer star rating and copies available
- Actor and director pages with photo, bio and filmography
- Rent for 1–14 days with a checkout that shows the price; pay by card, PayPal or cash (simulated)
- My rentals: active rentals with due dates and the late fee so far; return a movie; rental history
- Late fees charged per day, paid online; you can't rent again while you have overdue rentals or unpaid fees
- Reviews and 1–5 star ratings (only for movies you have rented), wishlist, payment history

**Staff and admins** (`/admin`)
- Dashboard: KPIs, revenue chart for the last 6 months, most-rented movies, overdue list, recent rentals
- Movies: create, edit, archive or restore, delete (only movies never rented). Choose a director or add a new one inline. Enter the cast as `Actor | Character` lines; new actors are created automatically.
- Actors and directors: full create/edit/delete (birth date, nationality, photo, bio)
- Genres: add, rename, delete
- Rentals: filter by active, overdue, unpaid fees, returned or all; check movies in at the counter; waive late fees (admin only)
- Users: search, view rental and payment history; admins can change a user's role (customer, staff or admin) and enable or disable accounts
- Payments ledger, review moderation, CSV export of movies, rentals and payments

**Security**: password hashing, CSRF protection on every form, role-based access control, open-redirect-safe login, and a row lock (`SELECT … FOR UPDATE`) so two customers can't rent the last copy at the same moment.

## Database (MySQL)

| Table | Contents |
|---|---|
| `movies` | title, release year and date, tagline, description, runtime, MPAA rating, IMDb rating, language, country, poster, daily rate, copies, director |
| `directors` | name, birth date, nationality, bio, photo |
| `actors` | name, birth date, nationality, bio, photo |
| `movie_cast` | movie ↔ actor with **character name** and billing order |
| `genres`, `movie_genres` | genres (a movie can have several) |
| `users` | customers, staff and admins |
| `rentals` | who rented what, when it's due, return date, fees |
| `payments` | rental and late-fee payments with reference numbers |
| `reviews` | 1–5 star ratings and comments (one per user per movie) |
| `wishlist_items` | saved movies |

`schema.sql` holds the same schema as plain SQL for reference.

## Setup

Requirements: Python 3.10+ and MySQL 8 or newer.

```bash
cd movie-rental-app
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env               # then set MYSQL_USER / MYSQL_PASSWORD / SECRET_KEY

flask create-db                    # CREATE DATABASE movie_rental (utf8mb4)
flask init-db                      # create the tables
flask seed                         # 22 sample movies with cast and directors, plus demo users and rentals
flask run                          # http://127.0.0.1:5000
```

Demo accounts created by `flask seed`:

| Role | Email | Password |
|---|---|---|
| Admin | admin@example.com | Admin123! |
| Staff | staff@example.com | Staff123! |
| Customer | jane@example.com | Customer123! |
| Customer (has an overdue rental) | john@example.com | Customer123! |

Other commands:
- `flask seed --no-demo-data` loads the catalog only
- `flask create-admin --email you@company.com` creates your own admin account
- `flask init-db --drop` resets everything (**deletes all data**)

If you'd rather use a dedicated MySQL user than root:
```sql
CREATE USER 'movie_user'@'localhost' IDENTIFIED BY 'strong-password';
GRANT ALL PRIVILEGES ON movie_rental.* TO 'movie_user'@'localhost';
```

## Configuration (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `SECRET_KEY` | — | **Set this to a long random value in production** |
| `DATABASE_URL` | — | Full SQLAlchemy URL; overrides the `MYSQL_*` settings |
| `MYSQL_HOST` / `MYSQL_PORT` / `MYSQL_USER` / `MYSQL_PASSWORD` / `MYSQL_DATABASE` | localhost / 3306 / root / empty / movie_rental | Connection settings |
| `RENTAL_DEFAULT_DAYS` | 3 | Rental period selected by default at checkout |
| `RENTAL_MAX_DAYS` | 14 | Longest rental period allowed |
| `LATE_FEE_PER_DAY` | 1.50 | Fee per late day; any part of a day counts as a full day |
| `LATE_GRACE_HOURS` | 1 | A return within this window after the due time isn't late |
| `MAX_ACTIVE_RENTALS` | 5 | Most movies one customer can rent at once |

## Tests

Every push to `main` and every pull request runs the suite in GitHub Actions ([.github/workflows/tests.yml](.github/workflows/tests.yml)): on SQLite with Python 3.11, 3.12 and 3.13, and against a real MySQL 8.4 server. The MySQL job also checks that `schema.sql` loads cleanly.

To run it locally:

```bash
pytest                                      # fast, in-memory SQLite
TEST_DATABASE_URL="mysql+pymysql://root:pw@localhost/movie_rental_test" pytest   # against an EMPTY throwaway MySQL DB
```

## Production

```bash
FLASK_DEBUG=0 gunicorn -w 4 -b 0.0.0.0:8000 run:app
```
Put it behind a reverse proxy with HTTPS (nginx, Caddy and so on) and set `SESSION_COOKIE_SECURE=1` in `.env`.

### Deploying on AWS

[`deploy/aws/`](deploy/aws/README.md) holds three step-by-step labs with scripts:

1. [A single EC2 instance](deploy/aws/01-single-ec2.md) running nginx, gunicorn and MySQL
2. [A custom VPC with EC2 and RDS](deploy/aws/02-vpc-ec2-rds.md): subnets, IGW, route tables and security groups
3. [Elastic Beanstalk + RDS](deploy/aws/03-elastic-beanstalk-rds.md)

`GET /healthz` returns 200 when the app can reach its database, for load balancer health checks. Set `MYSQL_SSL_CA` to a CA bundle path to encrypt and verify the MySQL connection, for example to Amazon RDS.

## Project layout

```
run.py              entry point
config.py           settings (from .env)
schema.sql          MySQL DDL reference
app/
  __init__.py       app factory, template filters, error pages
  models.py         SQLAlchemy models
  services.py       rental, return and payment business rules
  forms.py          WTForms
  cli.py            create-db / init-db / seed / create-admin
  blueprints/       main (catalog, actors), auth, rentals, account, admin
  templates/        Jinja2 + Bootstrap 5 (dark theme)
tests/test_app.py   17 end-to-end tests
```

## Notes
- **Payments are simulated.** No card data is collected. To take real payments, replace `rent_movie()` and `pay_late_fee()` in `app/services.py` with a payment provider such as Stripe Checkout.
- Posters for the 22 sample movies are stored in `app/static/posters/` (small images from each film's Wikipedia article, for demo use only). For other movies, enter a full `https://` URL or a `/static/...` path in **Poster image URL**. A movie with no poster gets a coloured placeholder.
- **Upgrading a database created before the "featured movie" option:** run
  `ALTER TABLE movies ADD COLUMN is_featured TINYINT(1) NOT NULL DEFAULT 0;` then `flask seed --no-demo-data` (features Forrest Gump), or tick **Feature on home page** on any movie in the admin.
- Database migrations: the app creates its tables with `db.create_all()`. If you'll be changing the schema on a live database, add Flask-Migrate (Alembic).
