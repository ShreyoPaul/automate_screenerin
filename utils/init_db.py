import os
from dotenv import load_dotenv
import sqlalchemy
from sqlalchemy import text
from .logger import logger


def init_db():
    """Initialize database engine and ensure schema exists.

    Reads connection settings from environment variables (via
    ``dotenv``). The expected variables are ``PGHOST``, ``PGDATABASE``,
    ``PGUSER``, ``PGPASSWORD``, ``PGPORT`` (optional) and ``PGSCHEMA``.

    The first five are used to build a normal SQLAlchemy URL. ``PGSCHEMA``
    defaults to ``public`` if not provided.  The function guarantees the
    schema is created on the server before returning.  It returns a tuple
    ``(engine, schema_name)`` that callers can use to open connections and
    qualify tables.
    """
    logger.info("Loading environment variables...")
    load_dotenv()

    host = os.getenv("PGHOST")
    name = os.getenv("PGDATABASE")
    user = os.getenv("PGUSER")
    password = os.getenv("PGPASSWORD")
    port = os.getenv("PGPORT")
    schema = os.getenv("PGSCHEMA", "screener_stocks")

    if not all([host, name, user, password]):
        logger.error("Database credentials are not fully set in environment.")
        raise EnvironmentError("Database credentials are not fully set in environment.")

    logger.info(f"Connecting to database: {name} at {host}:{port}")
    url = f"postgresql://{user}:{password}@{host}:{port}/{name}"

    engine = sqlalchemy.create_engine(url)
    logger.info("SQLAlchemy engine created")

    # ensure the schema exists
    try:
        with engine.connect() as conn:
            logger.info(f"Creating schema '{schema}' if not exists...")
            # SQLAlchemy 2.x requires using text() or exec_driver_sql for literal SQL
            conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {schema};"))
            conn.commit()
        logger.info(f"Schema '{schema}' verified/created")
    except Exception as e:
        logger.error(f"Error creating schema: {e}")
        raise

    return engine, schema
