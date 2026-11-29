"""
Text preprocessing shared by the index and the queries.
Same pipeline as the Part 3 notebook (project_progress/part_3/IRWA_part3.ipynb),
so the web app ranks exactly like the evaluated algorithms.
"""
from functools import lru_cache
from typing import Any, Dict, List, Union

from nltk.corpus import stopwords
from nltk.stem import PorterStemmer

STOP_WORDS = set(stopwords.words("english"))
_stemmer = PorterStemmer()


@lru_cache(maxsize=None)
def _stem(word: str) -> str:
    # the corpus has only a few thousand distinct words, caching makes indexing much faster
    return _stemmer.stem(word)


def split_joined_words(text: str) -> str:
    """'cotton/linen' -> 'cotton linen' (only when the separator touches a letter, so 2.5 stays)."""
    chars = list(text)
    for i, ch in enumerate(text):
        if ch in "/.,-":
            prev_letter = i > 0 and text[i - 1].isalpha()
            next_letter = i < len(text) - 1 and text[i + 1].isalpha()
            if prev_letter or next_letter:
                chars[i] = " "
    return "".join(chars)


def merge_tshirt(words: List[str]) -> List[str]:
    """All the spellings of t-shirt ('t shirt', 't shirts', 'tshirts') -> 'tshirt'."""
    result = []
    i = 0
    while i < len(words):
        if words[i] == "t" and i + 1 < len(words) and words[i + 1] in ("shirt", "shirts"):
            result.append("tshirt")
            i += 2
        else:
            result.append("tshirt" if words[i] == "tshirts" else words[i])
            i += 1
    return result


def build_terms(text: str) -> List[str]:
    """lowercase -> split joined words -> tshirt -> clean chars -> remove stop words -> Porter stem."""
    text = split_joined_words((text or "").lower())
    words = merge_tshirt(text.split())
    words = ["".join(ch for ch in w if ch.isalnum() or ch in "/%.") for w in words]
    words = [w.strip("./") for w in words]
    words = [w for w in words if w and w not in STOP_WORDS]
    return [_stem(w) for w in words]


# --- product_details: only the attributes that describe the product ---
KEEP_DETAILS = {
    'fabric', 'pattern', 'sleeve', 'sleeve type', 'type', 'generic name',
    'ideal for', 'fit', 'brand fit', 'color', 'brand color', 'secondary color',
    'shade', 'neck type', 'neck', 'collar', 'occasion', 'closure', 'fly',
    'top closure', 'hooded', 'reversible', 'stretchable', 'rise', 'hem',
    'faded', 'distressed', 'length type', 'pocket type', 'pockets',
    'waistband', 'character', 'fabric details', 'knit type', 'weave type',
    'material', 'outer material', 'sole material', 'lining', 'lining material',
    'top fabric', 'bottom fabric', 'top type', 'bottom type', 'coat type',
    'upper pattern',
}
YES_NO_FIELDS = {'hooded', 'reversible', 'stretchable'}
MISSING = {'', 'na', 'n/a', 'n.a.', 'none', 'null', 'nan', '-', '--', 'not available', 'not applicable'}


def preprocess_details(details: Union[Dict[str, Any], List[Dict[str, Any]], None]) -> List[str]:
    """Clean attribute values of product_details (accepts the raw list of dicts or a merged dict)."""
    if isinstance(details, dict):
        details = [details]
    values = []
    for d in details or []:
        for key, value in d.items():
            key = " ".join(str(key).lower().split())
            if key not in KEEP_DETAILS or value is None:
                continue
            for part in str(value).split(","):
                part = " ".join(part.lower().split())
                if part in MISSING:
                    continue
                if key in YES_NO_FIELDS:
                    if part != "yes":
                        continue
                    part = key
                elif part.isdigit() or part == "no" or part.startswith(("no ", "not ")):
                    continue
                elif key in ("fit", "brand fit") and part.endswith(" fit"):
                    part = part[:-4]  # slim fit -> slim
                if part not in values:
                    values.append(part)
    return values
