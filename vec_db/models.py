"""SQLAlchemy models for User and Metadata."""
from datetime import datetime
from sqlalchemy import Column, Integer, String, ForeignKey, DateTime, Index, LargeBinary
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import relationship
from .database import Base
from .types import DistanceMetric

class User(Base):  # pylint: disable=too-few-public-methods
    """User model for authentication and preferences."""
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String, unique=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    distance_algo = Column(SAEnum(DistanceMetric), default=DistanceMetric.COSINE)

    metadata_entries = relationship("Metadata", back_populates="user", cascade="all, delete-orphan")

class Metadata(Base):  # pylint: disable=too-few-public-methods
    """Metadata model to store text associated with vectors."""
    __tablename__ = "metadata"
    __table_args__ = (
        Index("uq_metadata_vec", "vec_id", unique=True),
        Index("ix_metadata_owner_vec", "user_id", "vec_id"),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    vec_id = Column(Integer, nullable=False)  # index into vectors.bin
    text = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    user = relationship("User", back_populates="metadata_entries")


class Dataset(Base):  # pylint: disable=too-few-public-methods
    """One database-wide binding, including when there are no records."""
    __tablename__ = "vector_dataset"
    id = Column(Integer, primary_key=True)
    dataset_id = Column(String(32), nullable=False)


class Receipt(Base):  # pylint: disable=too-few-public-methods
    """A durable insert result scoped to the account and operation."""
    __tablename__ = "insert_receipts"
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    operation = Column(String(8), primary_key=True)
    key = Column(String(128), primary_key=True)
    fingerprint = Column(String(64), nullable=False)
    result = Column(String, nullable=False)


class BinaryRow(Base):  # pylint: disable=too-few-public-methods
    """Packed binary features live independently of the dense embedding space."""
    __tablename__ = "binary_vectors"
    __table_args__ = (Index("ix_binary_owner_dim", "user_id", "dim"),)
    id = Column(String(32), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    dim = Column(Integer, nullable=False)
    data = Column(LargeBinary, nullable=False)
