from sqlalchemy import Column, Integer, String, ARRAY, Float, ForeignKey, DateTime, Enum as SAEnum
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
    
    # Relationship to vectors
    vectors = relationship("VectorStore", back_populates="user", cascade="all, delete-orphan")

class VectorStore(Base):
    __tablename__ = "vector_store"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    vector_value = Column(ARRAY(Float), nullable=False)
    
    # Relationships
    user = relationship("User", back_populates="vectors")
    metadata_entries = relationship("Metadata", back_populates="vector", cascade="all, delete-orphan")

class Metadata(Base):
    __tablename__ = "metadata"
    id = Column(Integer, primary_key=True)
    vector_id = Column(Integer, ForeignKey("vector_store.id"), nullable=False)
    text = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Relationship to vector
    vector = relationship("VectorStore", back_populates="metadata_entries")
