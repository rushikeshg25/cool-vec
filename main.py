import os
from vec_db import GeminiEmbeddingProvider, SimpleWordEmbedder, tokenize

def main():
    print("--- Simple Vector DB v1: Gemini Embedding ---")
    
    # Check if API key is set
    api_key = os.getenv("GOOGLE_API_KEY")
    
    if not api_key:
        print("Warning: GOOGLE_API_KEY not found in .env. Falling back to SimpleWordEmbedder.")
        embedder = SimpleWordEmbedder(dimension=8)
    else:
        print("Using Gemini (gemini-embedding-001) for embeddings.")
        embedder = GeminiEmbeddingProvider()
    
    # Sample sentence
    sentence = "Hello world of vectors"
    tokens = tokenize(sentence)
    
    print(f"Original sentence: '{sentence}'")
    print(f"Tokens: {tokens}")
    
    print("\nGenerated Embeddings:")
    for token in tokens[:3]:  # Limit to 3 for brevity
        try:
            vector = embedder.embed_text(token)
            # Show first 5 dimensions
            vector_preview = vector[:5]
            vector_str = "[" + ", ".join([f"{v:.4f}" for v in vector_preview]) + ", ...]"
            print(f"  '{token}' (dim={len(vector)}): {vector_str}")
        except Exception as e:
            print(f"  Error embedding '{token}': {e}")

if __name__ == "__main__":
    main()
