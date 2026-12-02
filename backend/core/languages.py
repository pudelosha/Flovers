"""One language selector for catalogue and API human-readable messages."""
from django.conf import settings
from django.utils.translation.trans_real import parse_accept_lang_header


def normalize_language(value: str | None) -> str:
    code = str(value or "").strip().lower().replace("_", "-").split("-", 1)[0]
    return code if code in settings.SUPPORTED_LANGS else "en"


def request_language(request) -> str:
    if request is None:
        return "en"
    query = getattr(request, "query_params", getattr(request, "GET", {}))
    if query.get("lang"):
        return normalize_language(query["lang"])
    # Respect quality weights and never treat ';q=...' as part of a language code.
    for language, quality in parse_accept_lang_header(request.headers.get("Accept-Language", "")):
        base = language.lower().replace("_", "-").split("-", 1)[0]
        if quality > 0 and base in settings.SUPPORTED_LANGS:
            return base
    return "en"
