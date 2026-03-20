import re
from typing import List

def tokenize(text: str) -> List[str]:
    """Simple tokenizer that splits by whitespace and removes special characters."""
    text = text.lower()
    text = re.sub(r'[^a-zA-Z0-9\s]', '', text)
    return text.split()
