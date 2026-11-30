import pandas as pd

from myapp.search.objects import Document
from typing import List, Dict


def load_corpus(path) -> List[Document]:
    """Load the JSON file as a dict pid -> Document."""
    df = pd.read_json(path)
    corpus = _build_corpus(df)
    return corpus

def _build_corpus(df: pd.DataFrame) -> Dict[str, Document]:
    """Build the corpus from the dataframe."""
    corpus = {}
    for _, row in df.iterrows():
        doc = Document(**row.to_dict())
        corpus[doc.pid] = doc
    return corpus

