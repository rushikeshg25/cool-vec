import os
from sqlalchemy import create_engine, Column, Integer, String, ARRAY, Float, JSON
from sqlalchemy.orm import sessionmaker, declarative_base
from sqlalchemy.exc import SQLAlchemyError

Base = declarative_base()


class Database:
    _instance = None

    def __new__(cls):
        if not cls._instance:
            cls._instance = super().__new__(cls)
            uri = os.getenv("DB_URI")
            if not uri: raise ValueError("DB_URI not set")
            cls._instance.engine = create_engine(uri)
            cls._instance.SessionFactory = sessionmaker(bind=cls._instance.engine)
        return cls._instance

    def init_db(self):
        Base.metadata.create_all(self.engine)

    def get_session(self):
        return self.SessionFactory()

db = Database()
