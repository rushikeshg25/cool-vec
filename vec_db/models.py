from sqlalchemy import Column, Integer, String, ForeignKey, DateTime, Enum as SAEnum
from sqlalchemy.orm import relationship
from datetime import datetime
from .database import Base
from .types import DistanceMetric

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String, unique=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    distance_algo = Column(SAEnum(DistanceMetric), default=DistanceMetric.COSINE)

    metadata_entries = relationship("Metadata", back_populates="user", cascade="all, delete-orphan")

class Metadata(Base):
    __tablename__ = "metadata"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    vec_id = Column(Integer, nullable=False)  # index into vectors.bin
    text = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="metadata_entries")
