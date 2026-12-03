"""The parts of a question its claims must keep: who it is about, what it is compared
with, and any number it names.

The evaluation found extraction dropping exactly these (2026-11-07: "without diabetes",
"women", "528 Hz", "as retinol"; 2026-11-10: wt_068 kept "high-intensity intervals" in
`product` but wrote the one claim "improves VO2max", so retrieval answered the
neighbouring question). Rule 9 of the extraction prompt already asks for them, and the
model mostly complies, so this does not change the prompt every question sees: it reads
the answer, and EXTRACT asks again only when a part is missing
(``extraction.py::missing_terms_note``). Other questions' requests, and so their eval
recordings, are unchanged.

Deliberately narrow: three patterns, each a qualifier that changes the answer. A loose
"every content word of the question" check flagged phrasing ("after lunch" against "after
a meal") and was not built.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from app.domain.contracts import ExtractionOutput
from app.retrieval.query_builder import POPULATION_HINTS

#: The comparison's other side: "as effective as retinol", "better than high-intensity
#: intervals", "compared with a fixed training plan". It ends at punctuation, at "and"/
#: "or", or at a preposition that starts the outcome ("... for improving VO2max").
_COMPARED_WITH = re.compile(
    r"\b(?:as\s+(?:good|effective|safe|accurate|healthy)\s+as"
    r"|(?:better|worse|safer|more\s+\w+|less\s+\w+)\s+than"
    r"|compared\s+(?:with|to)|versus|vs\.?)\s+"
    r"(?P<other>.+?)(?=\s*[?,.;:!](?:\s|$)|\s+(?:and|or|for|at|in|on|to|when|while)\b|$)",
    re.IGNORECASE,
)

#: "for people without diabetes", "in people with heart disease".
_PEOPLE_WITH = re.compile(
    r"\b(?:for|in)\s+(?:people|adults|patients|those|anyone|someone)\s+"
    r"(?P<cond>with(?:out)?\s+.+?)(?=\s*[?,.;:!](?:\s|$)|\s+(?:and|or)\b|$)",
    re.IGNORECASE,
)

#: A number that names a protocol or a dose of something: "528 Hz", "16:8", "4-7-8",
#: "12-3-30", "10,000 steps". Only with a unit or an inner separator: a bare number is
#: usually a year ("since 2023"), an age or part of a name ("type 2", "zone 2").
_NUMBER = re.compile(
    r"(?<![\w-])\d+(?:(?:[:\-/]\d+)+(?![\w-])|(?:,\d{3})*\s*(?:hz|steps?)\b)",
    re.IGNORECASE,
)

_LEADING_ARTICLE = re.compile(r"^(?:a|an|the|other|some)\s+", re.IGNORECASE)

#: Words of a compared side that name no thing of their own: "other forms of magnesium"
#: compares magnesium with itself, and "magnesium" is the product.
_GENERIC = frozenset(
    {
        "a", "an", "the", "of", "other", "another", "form", "forms", "type", "types",
        "kind", "kinds", "one", "ones", "version", "versions", "regular", "usual",
        "standard", "traditional", "conventional", "normal", "people", "with",
    }
)  # fmt: skip

_WORD = re.compile(r"[a-z0-9]+(?:[:+.\-][a-z0-9]+)*")

#: The words papers (and claims) use for each population, read off the search hints so
#: "nondiabetic adults" keeps "without diabetes" and "female" keeps "women".
_POPULATION_WORDS: dict[str, frozenset[str]] = {
    key: frozenset(
        word.strip('"').lower() for word in re.findall(r'("[^"]+"|[\w-]+)\[tiab\]', hint)
    )
    for key, hint in POPULATION_HINTS.items()
}


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def _covered(word: str, haystack: Iterable[str]) -> bool:
    """A word, up to a suffix, appears among ``haystack`` ("intervals" ~ "interval")."""
    stem = word if len(word) <= 5 or any(c.isdigit() for c in word) else word[:5]
    return any(stem in other for other in haystack)


def required_terms(topic: str) -> list[str]:
    """The qualifiers in ``topic`` a claim must keep, as written in the question."""
    found: list[str] = []
    for match in _COMPARED_WITH.finditer(topic):
        other = _LEADING_ARTICLE.sub("", match.group("other").strip())
        # A side named earlier in the question is the subject compared with itself
        # ("magnesium glycinate ... better than other forms of magnesium").
        earlier = _words(topic[: match.start()])
        own = [w for w in _words(other) if w not in _GENERIC and w not in earlier]
        if own and other.lower() not in {"before", "usual", "placebo", "nothing"}:
            found.append(other)
    for match in _PEOPLE_WITH.finditer(topic):
        found.append(match.group("cond").strip())
    lowered = topic.lower()
    for key in POPULATION_HINTS:
        if re.search(rf"\b{re.escape(key)}\b", lowered) and not any(
            key in term.lower() for term in found
        ):
            found.append(key)
    for match in _NUMBER.finditer(topic):
        number = match.group(0).strip()
        if not any(number in term for term in found):
            found.append(number)
    # One entry per term, in question order.
    return list(dict.fromkeys(found))


def missing_terms(topic: str, output: ExtractionOutput) -> list[str]:
    """The required terms no claim keeps.

    Comparisons and populations must be in a claim (rule 9): wt_068 had its compared
    side in ``product`` and lost it all the same. A number may be in the product
    ("528 Hz sound") as well. A word matches up to a suffix ("intervals" ~ "interval"),
    and a population by any word its search hint uses ("female" for "women").
    """
    claims = [w for claim in output.target_claims for w in _words(claim)]
    product = _words(output.product)
    everything = claims + product + [w for i in output.ingredients for w in _words(i)]
    missing: list[str] = []
    for term in required_terms(topic):
        key = term.lower()
        if key in _POPULATION_WORDS:
            alternatives = _POPULATION_WORDS[key] | {key}
            text = " ".join(output.target_claims).lower()
            if key == "without diabetes":
                if not re.search(r"\bwithout diabet|\bnon-?diabet|\bno diabet", text):
                    missing.append(term)
            elif not any(re.search(rf"\b{re.escape(a)}\b", text) for a in alternatives):
                missing.append(term)
            continue
        words = [w for w in _words(term) if w not in _GENERIC]
        if any(c.isdigit() for c in term) and _NUMBER.fullmatch(term.strip()):
            if not all(_covered(w, everything) for w in words):
                missing.append(term)
            continue
        if term.lower().startswith("without "):
            negated = re.search(r"\bwithout\b|\bnon-?\w|\bno\b", " ".join(claims))
            words = [w for w in words if w != "without"]
            if not negated:
                missing.append(term)
                continue
        if term.lower().startswith("with "):
            words = [w for w in words if w != "with"]
        # Only what the question added: words it named before the comparison are the
        # subject, and need not be repeated in a claim.
        earlier = _words(topic[: topic.lower().find(key)]) if key in topic.lower() else []
        words = [w for w in words if w not in earlier]
        if words and not all(_covered(w, claims) for w in words):
            missing.append(term)
    return missing
