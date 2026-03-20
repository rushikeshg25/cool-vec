import os
from vec_db import GeminiEmbeddingProvider, SimpleWordEmbedder, tokenize, init_db, get_db, User, VectorStore, Metadata, DistanceMetric

def main():
    print("--- Vector DB v1 (Schema Expanded) ---")
    
    # Init DB tables (this will create new ones, and might fail if existing ones conflict,
    # but SQLAlchemy handle this usually)
    init_db()
    print("Database tables initialized.")
    
    # Setup embedder
    api_key = os.getenv("GOOGLE_API_KEY")
    embedder = GeminiEmbeddingProvider() if api_key else SimpleWordEmbedder(dimension=8)
    
    # insert a sample user and vector
    db = get_db()
    
    try:
        # 1. Create a User (if not exist)
        username = "test_user_1"
        user = db.query(User).filter_by(username=username).first()
        if not user:
            user = User(username=username, hashed_password="fake_hash", distance_algo=DistanceMetric.COSINE)
            db.add(user)
            db.commit()
            db.refresh(user)
            print(f"Created user: {user.username}")
        else:
            print(f"User {user.username} already exists.")

        # 2. Create a VectorStore entry
        text = "This is a test vector."
        vec = embedder.embed_text(text)
        vector_entry = VectorStore(user_id=user.id, vector_value=vec)
        db.add(vector_entry)
        db.commit()
        db.refresh(vector_entry)
        print(f"Inserted vector with ID: {vector_entry.id}")

        # 3. Create Metadata entry
        metadata_entry = Metadata(vector_id=vector_entry.id, text=text)
        db.add(metadata_entry)
        db.commit()
        print(f"Created metadata entry for vector {vector_entry.id}")
        
    except Exception as e:
        print(f"Error: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    main()
