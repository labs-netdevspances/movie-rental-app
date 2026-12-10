import os
from decimal import Decimal
from urllib.parse import quote_plus

from dotenv import load_dotenv

load_dotenv()


def _mysql_url(include_db: bool = True) -> str:
    """Build a SQLAlchemy MySQL URL from MYSQL_* environment variables."""
    user = quote_plus(os.getenv("MYSQL_USER", "root"))
    password = quote_plus(os.getenv("MYSQL_PASSWORD", ""))
    host = os.getenv("MYSQL_HOST", "localhost")
    port = os.getenv("MYSQL_PORT", "3306")
    db = os.getenv("MYSQL_DATABASE", "movie_rental") if include_db else ""
    auth = f"{user}:{password}" if password else user
    url = f"mysql+pymysql://{auth}@{host}:{port}/{db}?charset=utf8mb4"
    ssl_ca = os.getenv("MYSQL_SSL_CA")  # e.g. the Amazon RDS CA bundle: encrypts and verifies the connection
    if ssl_ca:
        url += f"&ssl_ca={quote_plus(ssl_ca)}"
    return url


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-insecure-key-change-me")

    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL") or _mysql_url()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,   # survive MySQL "server has gone away"
        "pool_recycle": 280,     # recycle before MySQL wait_timeout
    }

    # Business rules
    RENTAL_DEFAULT_DAYS = int(os.getenv("RENTAL_DEFAULT_DAYS", 3))
    RENTAL_MAX_DAYS = int(os.getenv("RENTAL_MAX_DAYS", 14))
    LATE_FEE_PER_DAY = Decimal(os.getenv("LATE_FEE_PER_DAY", "1.50"))
    MAX_ACTIVE_RENTALS = int(os.getenv("MAX_ACTIVE_RENTALS", 5))
    LATE_GRACE_HOURS = int(os.getenv("LATE_GRACE_HOURS", 1))  # returns within this window aren't late

    MOVIES_PER_PAGE = 12
    ADMIN_PER_PAGE = 20

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "0") == "1"  # set 1 when served over HTTPS


class TestConfig(Config):
    TESTING = True
    WTF_CSRF_ENABLED = False
    # Set TEST_DATABASE_URL to run the suite against a real (throwaway!) MySQL database
    SQLALCHEMY_DATABASE_URI = os.getenv("TEST_DATABASE_URL", "sqlite://")
    SQLALCHEMY_ENGINE_OPTIONS = {}
    SERVER_NAME = "localhost"
