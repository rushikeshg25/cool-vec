"""Database connection and session management."""
import os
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
            uri = os.getenv("DB_URI")
            if not uri:
                raise ValueError("DB_URI not set")
            cls._instance.engine = create_engine(uri)
            cls._instance.SessionFactory = sessionmaker(bind=cls._instance.engine)
        return cls._instance

    def init_db(self):
        """Create all tables in the database."""
        Base.metadata.create_all(self.engine)

    def get_session(self):
        """Return a new database session."""
        session_factory = self.SessionFactory
        return session_factory()  # pylint: disable=not-callable

db = Database()
