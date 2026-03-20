import os
from vec_db import GeminiEmbeddingProvider, SimpleWordEmbedder, tokenize, init_db, get_db, VectorEntry

def main():
    init_db()
    
    api_key = os.getenv("GOOGLE_API_KEY")
    embedder = GeminiEmbeddingProvider() if api_key else SimpleWordEmbedder(dimension=8)
    print(f"Using embedder: {embedder.__class__.__name__}")
    
    db = get_db()
    new_text = "Vector databases are powerful."
    
    try:
        vec = embedder.embed_text(new_text)
        entry = VectorEntry(text=new_text, embedding=vec, metadata_json={"type": "demo"})
        db.add(entry)
        db.commit()
        db.refresh(entry)
        print(f"Inserted entry ID: {entry.id}")
        
        # simple query check
        print(f"Total entries in DB: {db.query(VectorEntry).count()}")
        
    except Exception as e:
        print(f"Error during execution: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    main()
