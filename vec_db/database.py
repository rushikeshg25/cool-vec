"""Database connection and session management."""
import os
from dotenv import load_dotenv
from sqlalchemy.exc import ArgumentError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

Base = declarative_base()


class Database:
    """Singleton class to manage the database engine and sessions."""
    _instance = None
    engine = None
    SessionFactory = None

    def __new__(cls):
        if not cls._instance:
            cls._instance = super().__new__(cls)
            load_dotenv(".env", override=False)
            uri = os.getenv("DB_URI")
            if not uri:
                raise ValueError("DB_URI not set")
            try:
                cls._instance.engine = create_engine(uri)
            except (ArgumentError, ValueError):
                raise ValueError("Invalid DB_URI configuration") from None
            cls._instance.SessionFactory = sessionmaker(bind=cls._instance.engine)
        return cls._instance

    def init_db(self):
        """Create all tables in the database."""
        Base.metadata.create_all(self.engine)

    def get_session(self):
        """Return a new database session."""
        session_factory = self.SessionFactory
        # Closing the request session rolls back any uncommitted transaction.
        with session_factory() as session:  # pylint: disable=not-callable
            yield session

db = Database()
