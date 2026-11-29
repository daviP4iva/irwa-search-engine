"""
RAG: summarise the search results with an LLM (Groq API).

Improvements over the baseline (kept below as BASELINE_PROMPT_TEMPLATE / generate_response_baseline
so both versions can be compared in the report):

1. Richer product context: brand, type, price (+ original price and discount), rating, stock,
   main attributes and a short description, instead of only PID + title.
   Top 10 results, exact duplicates removed.
2. Better prompt:
   - grounding rules (only use the given data, copy PIDs exactly, never invent features),
   - first analyse what the user asks for (query words + active filters + sort order),
   - justify with concrete data (price, rating, attributes),
   - search context: AND vs relaxed OR match and words the search could not use,
   - JSON output, low temperature.
3. "No good products" handling:
   - 0 results: the LLM is not called,
   - three-level answer: match / partial / none (with what is missing or how to refine),
   - validation of the answer: invalid JSON or PIDs that are not in the results are discarded.
"""
import json
import os
import re
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from groq import Groq

from myapp.core.preprocess import MISSING

load_dotenv()  # take environment variables from .env

DEFAULT_MODEL = "openai/gpt-oss-20b"
TOP_N = 10
DESCRIPTION_CHARS = 150
MAX_ATTRIBUTES = 6

# product_details keys worth showing to the LLM, in order of preference
ATTRIBUTE_KEYS = ["Fabric", "Outer Material", "Material", "Color", "Fit", "Pattern", "Sleeve",
                  "Neck Type", "Occasion", "Type", "Ideal For", "Closure"]

SORT_INTENT = {
    "price_asc": "sorted by price, lowest first (the user is looking for cheap products)",
    "price_desc": "sorted by price, highest first (the user is looking for premium / higher-end products)",
    "rating_desc": "sorted by rating, best first (the user is looking for well-rated products)",
}

VALID_STATUS = {"match", "partial", "none"}

NO_RESULTS_ANSWER = {
    "status": "none",
    "understood_request": "",
    "best": None,
    "alternative": None,
    "note": "No products match your search, so there is nothing to recommend. Try other words or remove some filters.",
}
ERROR_ANSWER = {
    "status": "error",
    "note": "The AI summary is not available right now. Check your credentials (.env file) or account limits.",
}


PROMPT_TEMPLATE = """You are a product advisor for a fashion e-commerce search engine.
Your job is to recommend products ONLY from the retrieved list below.

## Rules (very important)
- Use ONLY the information given in "Retrieved products". Never invent products, prices, ratings or features.
- Copy PIDs exactly as written in the list. Never write a PID that is not in the list.
- If a piece of information is not in the list (e.g. size, exact material), say it is not available instead of guessing.
- Out-of-stock products can only be recommended if there is no in-stock product that fits.

## How to decide
1. First analyse what the user wants: product type, gender, colour, material, fit, style and any price limit
   (words like "cheap", "under 300", "premium"). Also take into account the active filters and sort order
   described in "Search context" (they are part of what the user wants).
2. Check each product against those requirements. Explicit price limits and active filters are HARD
   requirements: prefer a product that meets them over one that matches other words more exactly.
3. Choose the product that fits best. Use rating, discount and stock only to break ties.
4. Justify with concrete data from the list (price, rating, discount, attributes), not generic phrases.

## How to answer
Return ONLY a JSON object, no text before or after, with this structure:
{{
  "understood_request": "one short sentence with the requirements you extracted from the request AND from the active filters / sort order (e.g. 'well-rated women printed kurta, rating 4+, up to ₹600')",
  "status": "match" | "partial" | "none",
  "best": {{"pid": "<PID from the list>", "reason": "1-2 sentences with concrete data"}} or null,
  "alternative": {{"pid": "<another PID from the list>", "reason": "1 sentence"}} or null,
  "note": "only for partial/none: what is missing and how the user could refine the search, otherwise empty string"
}}
- "match": at least one product satisfies all the requirements.
- "partial": no product satisfies everything; recommend the closest one and say in "note" what is missing.
- "none": nothing in the list is a reasonable option; "best" and "alternative" are null and "note" suggests how to search.

## Search context
{search_context}

## User request
{user_query}

## Retrieved products (in ranking order)
{retrieved_results}
"""


BASELINE_PROMPT_TEMPLATE = """
        You are an expert product advisor helping users choose the best option from retrieved e-commerce products.

        ## Instructions:
        1. Identify the single best product that matches the user's request.
        2. Present the recommendation clearly in this format:
        - Best Product: [Product PID] [Product Name]
        - Why: [Explain in plain language why this product is the best fit, referring to specific attributes like price, features, quality, or fit to user’s needs.]
        3. If there is another product that could also work, mention it briefly as an alternative.
        4. If no product is a good fit, return ONLY this exact phrase:
        "There are no good products that fit the request based on the retrieved results."

        ## Retrieved Products:
        {retrieved_results}

        ## User Request:
        {user_query}

        ## Output Format:
        - Best Product: ...
        - Why: ...
        - Alternative (optional): ...
    """


def _money(value: Optional[float]) -> str:
    return "₹{:,.0f}".format(value)


def _clean(text: Any) -> str:
    return " ".join(str(text).split())


def _attributes(details: Optional[Dict[str, Any]]) -> str:
    if not details:
        return ""
    parts = []
    for key in ATTRIBUTE_KEYS:
        value = details.get(key)
        if value is None or _clean(value).lower() in MISSING:
            continue
        parts.append("{}: {}".format(key.lower(), _clean(value)))
        if len(parts) == MAX_ATTRIBUTES:
            break
    return "; ".join(parts)


def select_products(results: list, top_n: int = TOP_N) -> list:
    """Top-n results without exact duplicates (same title, price and rating)."""
    seen, selected = set(), []
    for doc in results:
        key = (_clean(doc.title).lower(), doc.selling_price, doc.average_rating)
        if key in seen:
            continue
        seen.add(key)
        selected.append(doc)
        if len(selected) == top_n:
            break
    return selected


def format_product(position: int, doc) -> str:
    lines = ["[{}] PID: {} | {}".format(position, doc.pid, _clean(doc.title))]
    head = []
    if doc.brand:
        head.append("brand: {}".format(_clean(doc.brand)))
    if doc.sub_category:
        head.append("type: {}".format(_clean(doc.sub_category)))
    if head:
        lines[0] += " | " + " | ".join(head)

    info = []
    if doc.selling_price is not None:
        price = "price: " + _money(doc.selling_price)
        if doc.actual_price and doc.actual_price > doc.selling_price:
            price += " (was {}{})".format(_money(doc.actual_price),
                                         ", {:g}% off".format(doc.discount) if doc.discount else "")
        info.append(price)
    info.append("rating: {:.1f}/5".format(doc.average_rating) if doc.average_rating is not None
                else "rating: no ratings yet")
    info.append("OUT OF STOCK" if doc.out_of_stock else "in stock")
    lines.append("    " + " | ".join(info))

    attributes = _attributes(doc.product_details)
    if attributes:
        lines.append("    attributes: " + attributes)
    if doc.description:
        description = _clean(doc.description)
        if len(description) > DESCRIPTION_CHARS:
            description = description[:DESCRIPTION_CHARS].rsplit(" ", 1)[0] + "…"
        lines.append("    description: " + description)
    return "\n".join(lines)


def build_search_context(search_response, filters: Optional[Dict[str, Optional[float]]],
                         sort_by: Optional[str]) -> str:
    lines = []
    if search_response.match_mode == "or":
        lines.append("- Match: NO product contains all the words of the request. The search was relaxed and "
                     "these products contain only SOME of the words, so they may not fit everything.")
    else:
        lines.append("- Match: all the products contain all the (known) words of the request.")
    if search_response.ignored_terms:
        lines.append("- Words of the request that the search could NOT use (not in the catalogue): {}. "
                     "Check them yourself against the product data (e.g. a price limit).".format(
                         ", ".join(search_response.ignored_terms)))

    filters = filters or {}
    if filters.get("min_rating") is not None:
        lines.append("- Filter: only products rated {:g} stars or more (the user wants well-rated products).".format(
            filters["min_rating"]))
    if filters.get("min_price") is not None or filters.get("max_price") is not None:
        low = _money(filters["min_price"]) if filters.get("min_price") is not None else "any"
        high = _money(filters["max_price"]) if filters.get("max_price") is not None else "any"
        lines.append("- Filter: price between {} and {} (the user's budget).".format(low, high))
    if sort_by in SORT_INTENT:
        lines.append("- Order: " + SORT_INTENT[sort_by] + ".")
    lines.append("- Total matching products: {} (you see the top {} without duplicates).".format(
        search_response.total_found, TOP_N))
    return "\n".join(lines)


def _extract_json(text: str) -> Optional[dict]:
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        pass
    match = re.search(r"\{.*\}", text or "", re.S)  # tolerate text around the JSON
    if match:
        try:
            return json.loads(match.group(0))
        except ValueError:
            return None
    return None


def validate_answer(raw: Optional[dict], products: list) -> dict:
    """Keep only what can be trusted: known status, PIDs that are in the products given to the LLM."""
    if not isinstance(raw, dict):
        return dict(ERROR_ANSWER)
    by_pid = {doc.pid: doc for doc in products}

    def pick(entry):
        if not isinstance(entry, dict):
            return None
        doc = by_pid.get(str(entry.get("pid", "")).strip())
        if doc is None:
            return None  # invented or wrong PID -> discarded
        return {"pid": doc.pid, "title": _clean(doc.title), "details_url": doc.details_url,
                "reason": _clean(entry.get("reason", ""))}

    answer = {
        "status": raw.get("status") if raw.get("status") in VALID_STATUS else "partial",
        "understood_request": _clean(raw.get("understood_request", "")),
        "best": pick(raw.get("best")),
        "alternative": pick(raw.get("alternative")),
        "note": _clean(raw.get("note", "")),
    }
    if answer["alternative"] and answer["best"] and answer["alternative"]["pid"] == answer["best"]["pid"]:
        answer["alternative"] = None
    if answer["best"] is None and answer["alternative"] is not None:
        answer["best"], answer["alternative"] = answer["alternative"], None
    if answer["status"] == "none":
        answer["best"] = answer["alternative"] = None
    elif answer["best"] is None:
        # the LLM recommended something we cannot verify: show a neutral message, never an invented product
        answer["status"] = "none"
        if not answer["note"]:
            answer["note"] = "The assistant could not find a clear recommendation among these results."
    return answer


class RAGGenerator:

    def __init__(self):
        self.model_name = os.environ.get("GROQ_MODEL") or DEFAULT_MODEL
        self.temperature = 0.2

    def _client(self):
        return Groq(api_key=os.environ.get("GROQ_API_KEY"))

    def build_prompt(self, user_query: str, search_response, filters=None, sort_by=None):
        products = select_products(search_response.results)
        prompt = PROMPT_TEMPLATE.format(
            search_context=build_search_context(search_response, filters, sort_by),
            user_query=user_query,
            retrieved_results="\n".join(format_product(i, d) for i, d in enumerate(products, 1)),
        )
        return prompt, products

    def generate_response(self, user_query: str, search_response, filters=None, sort_by=None) -> dict:
        """
        Improved RAG answer.
        :return: dict with status (match / partial / none / error), understood_request,
                 best and alternative ({pid, title, details_url, reason} or None) and note.
        """
        if not search_response.results:
            return dict(NO_RESULTS_ANSWER)  # nothing to summarise: do not call the LLM

        prompt, products = self.build_prompt(user_query, search_response, filters, sort_by)
        text = None
        # 1st try: JSON mode (the API checks the output is valid JSON).
        # If the model produced malformed JSON the API rejects it: retry once in plain mode
        # and extract the JSON ourselves (it is validated anyway).
        for json_mode in (True, False):
            try:
                params = dict(model=self.model_name,
                              messages=[{"role": "user", "content": prompt}],
                              temperature=self.temperature)
                if json_mode:
                    params["response_format"] = {"type": "json_object"}
                completion = self._client().chat.completions.create(**params)
                text = completion.choices[0].message.content
                break
            except Exception as e:
                print(f"Error during RAG generation (json_mode={json_mode}): {e}")
                if "json_validate_failed" not in str(e):
                    break  # credentials, limits, network...: retrying will not help
        if text is None:
            return dict(ERROR_ANSWER)

        answer = validate_answer(_extract_json(text), products)
        print("RAG raw answer:", text)
        print("RAG validated answer:", answer)
        return answer

    def generate_response_baseline(self, user_query: str, retrieved_results: list, top_N: int = 20) -> str:
        """Original RAG of the boilerplate (only PID + title), kept to compare in the report."""
        try:
            formatted_results = "\n".join(
                [f"- PID: {res.pid}, Title: {res.title}" for res in retrieved_results[:top_N]]
            )
            prompt = BASELINE_PROMPT_TEMPLATE.format(retrieved_results=formatted_results, user_query=user_query)
            completion = self._client().chat.completions.create(
                messages=[{"role": "user", "content": prompt}],
                model=self.model_name,
            )
            return completion.choices[0].message.content
        except Exception as e:
            print(f"Error during RAG generation: {e}")
            return "RAG is not available. Check your credentials (.env file) or account limits."
