"""Semantic product category and type recommendations."""
from functools import lru_cache
from threading import RLock

from flask import current_app

_model = None
_model_key = None
_model_lock = RLock()


class ProductSuggestionUnavailable(Exception):
    """Raised when the configured embedding model cannot serve recommendations."""


def _configured_product_types():
    raw = current_app.config.get("PRODUCT_SUGGESTION_TYPES", "")
    values = raw.split(",") if isinstance(raw, str) else raw
    result = []
    seen = set()
    for value in values or ():
        label = str(value).strip()
        normalized = label.casefold()
        if label and normalized not in seen and len(label) <= 50:
            result.append(label)
            seen.add(normalized)
        if len(result) == 100:
            break
    return result


def _sentence_model():
    global _model, _model_key
    model_name = str(current_app.config.get("PRODUCT_SUGGESTION_MODEL") or "").strip()
    device = str(current_app.config.get("PRODUCT_SUGGESTION_DEVICE") or "cpu").strip()
    if not model_name:
        raise ProductSuggestionUnavailable("Product suggestion model is not configured")
    key = (model_name, device)
    with _model_lock:
        if _model is not None and _model_key == key:
            return _model
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError:
            current_app.logger.error(
                "Product suggestions require sentence-transformers; install backend requirements"
            )
            raise ProductSuggestionUnavailable(
                "Product suggestions require the sentence-transformers package"
            ) from None
        try:
            loaded = SentenceTransformer(
                model_name,
                device=device,
                trust_remote_code=False,
            )
        except Exception as exc:
            current_app.logger.exception(
                "Could not load product suggestion model %s", model_name
            )
            raise ProductSuggestionUnavailable(
                "Product suggestion model could not be loaded; check the model name, "
                "Hugging Face access, cache, and device configuration"
            ) from exc
        _candidate_embeddings.cache_clear()
        _model, _model_key = loaded, key
        return _model


@lru_cache(maxsize=32)
def _candidate_embeddings(model, descriptions):
    return model.encode(
        list(descriptions),
        convert_to_numpy=True,
        normalize_embeddings=True,
        show_progress_bar=False,
    )


def _rank_matches(query_embedding, embeddings, candidates, limit, minimum_similarity):
    matches = []
    for candidate in candidates:
        index = candidate["embedding_index"]
        score = float(query_embedding @ embeddings[index])
        if score < minimum_similarity:
            continue
        matches.append({
            **candidate["value"],
            "similarity": round(max(-1.0, min(score, 1.0)), 4),
        })
    matches.sort(key=lambda item: (-item["similarity"], item["name"].casefold()))
    return matches[:limit]


def recommend_product_details(name, categories, category_context=None, limit=3):
    product_name = str(name or "").strip()
    if not product_name:
        return {"categories": [], "product_types": [], "new_category_names": []}
    if len(product_name) > 255:
        raise ValueError("Product name must be at most 255 characters")
    try:
        minimum_similarity = float(current_app.config.get(
            "PRODUCT_SUGGESTION_MIN_SIMILARITY", 0.28
        ))
    except (TypeError, ValueError):
        raise ProductSuggestionUnavailable(
            "Product suggestion similarity threshold is not a valid number"
        ) from None
    if not 0 <= minimum_similarity <= 1:
        raise ProductSuggestionUnavailable(
            "Product suggestion similarity threshold must be between 0 and 1"
        )
    types = _configured_product_types()
    if not types and not categories:
        return {"categories": [], "product_types": [], "new_category_names": []}

    query = product_name
    if category_context:
        query += " " + str(category_context).strip()
    category_candidates = [{
        "text": "Product category: " + category.name + ". " + (category.description or ""),
        "value": {"id": category.id, "name": category.name},
    } for category in categories]
    type_candidates = [{
        "text": "A retail product of type " + product_type,
        "value": {"name": product_type},
    } for product_type in types]
    candidates = category_candidates + type_candidates

    try:
        model = _sentence_model()
        if candidates:
            for index, candidate in enumerate(candidates):
                candidate["embedding_index"] = index
            descriptions = tuple(candidate["text"] for candidate in candidates)
            with _model_lock:
                embeddings = _candidate_embeddings(model, descriptions)
                query_embedding = model.encode(
                    [query],
                    convert_to_numpy=True,
                    normalize_embeddings=True,
                    show_progress_bar=False,
                )[0]
            category_matches = _rank_matches(
                query_embedding, embeddings, category_candidates, limit,
                minimum_similarity,
            )
            type_matches = _rank_matches(
                query_embedding, embeddings, type_candidates, limit,
                minimum_similarity,
            )
        else:
            category_matches, type_matches = [], []
    except ProductSuggestionUnavailable:
        raise
    except Exception as exc:
        current_app.logger.exception("Product suggestion inference failed")
        raise ProductSuggestionUnavailable(
            "Product suggestions are temporarily unavailable"
        ) from exc

    existing_names = {category.name.casefold() for category in categories}
    new_category_names = [] if category_matches else [
        item["name"] for item in type_matches
        if item["name"].casefold() not in existing_names
    ]
    return {
        "categories": category_matches,
        "product_types": type_matches,
        "new_category_names": new_category_names[:limit],
    }


def warm_up_product_suggestions():
    model = _sentence_model()
    with _model_lock:
        model.encode(
            ["Product recommendation warm-up"],
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
