"""Conservative venue aliases. Match complete cleaned names, never substrings."""

from __future__ import annotations

import html
import re
import unicodedata

GROUPS = {
    "NeurIPS": [
        "NIPS",
        "Advances in Neural Information Processing Systems",
        "Neural Information Processing Systems",
        "Conference on Neural Information Processing Systems",
    ],
    "ICML": ["International Conference on Machine Learning"],
    "ICLR": ["International Conference on Learning Representations"],
    "CVPR": [
        "Conference on Computer Vision and Pattern Recognition",
        "Computer Vision and Pattern Recognition",
    ],
    "ICCV": ["International Conference on Computer Vision"],
    "ECCV": ["European Conference on Computer Vision"],
    "ACL": [
        "Annual Meeting of the Association for Computational Linguistics",
        "Association for Computational Linguistics",
    ],
    "EMNLP": [
        "Conference on Empirical Methods in Natural Language Processing",
        "Empirical Methods in Natural Language Processing",
    ],
    "NAACL": [
        "Conference of the North American Chapter of the Association for Computational Linguistics",
        "North American Chapter of the Association for Computational Linguistics",
    ],
    "AAAI": [
        "AAAI Conference on Artificial Intelligence",
        "Conference on Artificial Intelligence",
    ],
    "IJCAI": ["International Joint Conference on Artificial Intelligence"],
    "KDD": [
        "SIGKDD",
        "SIGKDD International Conference on Knowledge Discovery and Data Mining",
        "International Conference on Knowledge Discovery and Data Mining",
        "SIGKDD Conference on Knowledge Discovery and Data Mining",
    ],
    "SIGIR": [
        "International SIGIR Conference on Research and Development in Information Retrieval",
        "SIGIR Conference on Research and Development in Information Retrieval",
    ],
    "CHI": [
        "CHI Conference on Human Factors in Computing Systems",
        "Conference on Human Factors in Computing Systems",
    ],
    "Machine Learning": ["Mach. Learn."],
    "Nature Machine Intelligence": ["Nat. Mach. Intell."],
    "Nature Communications": ["Nat. Commun."],
    "Nature Methods": ["Nat. Methods"],
    "Communications of the ACM": ["Commun. ACM"],
    "Artificial Intelligence": ["Artif. Intell."],
    "Nature": ["Nature (London)"],
    "Science": ["Science (New York, N.Y.)"],
    "PNAS": [
        "Proceedings of the National Academy of Sciences",
        "Proceedings of the National Academy of Sciences of the United States of America",
        "Proc Natl Acad Sci USA",
        "Proc Natl Acad Sci U S A",
    ],
    "JMLR": ["Journal of Machine Learning Research", "J Mach Learn Res"],
    "TPAMI": [
        "PAMI",
        "Transactions on Pattern Analysis and Machine Intelligence",
        "Trans Pattern Anal Mach Intell",
    ],
}


YEAR = re.compile(r"\b[0-9]{4}\b")
EDITION = re.compile(r"\b[0-9]+(?:st|nd|rd|th)\b")


# Only an apostrophe attached to a conference acronym introduces a short year.
# Bare proceedings volumes, possessives, ordinals and quoted numbers stay intact.
SHORT_YEAR = re.compile(
    r"\b(neurips|nips|icml|iclr|cvpr|iccv|eccv|acl|emnlp|naacl|aaai|ijcai|kdd|sigkdd|sigir|chi)"
    r"\s*['’‘]([0-9]{2})(?![\w'’‘%]|[.,][0-9])"
)


def event_conflicts(left: str, right: str, registered_year: str = "") -> list[str]:
    """Compare explicit event qualifiers before removing them for alias lookup."""
    a, b = (
        unicodedata.normalize("NFKC", html.unescape(x)).casefold()
        for x in (left, right)
    )
    reasons = []
    for label, pattern in (("venue year", YEAR), ("venue edition", EDITION)):
        supplied, registered = set(pattern.findall(a)), set(pattern.findall(b))
        if supplied and registered and supplied != registered:
            reasons.append(
                f"{label}: {', '.join(sorted(supplied))} → {', '.join(sorted(registered))}"
            )
    # A two-digit suffix cannot tell us the century. Keep the full-year
    # comparison above and check every explicit short year before aliasing.
    short = {m[2] for text in (a, b) for m in SHORT_YEAR.finditer(text)}
    if short:
        full = set(YEAR.findall(a)) | set(YEAR.findall(b))
        if YEAR.fullmatch(registered_year):
            full.add(registered_year)
        if len(short | {year[-2:] for year in full}) > 1:
            markers = ["'" + year for year in sorted(short)] + sorted(full)
            reasons.append("venue year: " + " vs ".join(markers))
    return reasons


def clean(value: str) -> str:
    s = (
        unicodedata.normalize("NFKC", html.unescape(value))
        .casefold()
        .replace("&", " and ")
    )
    s = re.sub(r": human language technologies(?:, volume .*)?$", "", s)
    s = SHORT_YEAR.sub(r"\1", s)
    s = YEAR.sub(" ", EDITION.sub(" ", s))
    # Keep ACM when it identifies the journal itself.
    s = re.sub(r"\b(?:ieee|cvf)\b", " ", s)
    s = re.sub(r"^\s*acm\b|\b(proceedings of (?:the )?)acm\b", r"\1", s)
    s = re.sub(r"\W+", " ", s).strip()
    return re.sub(r"^proceedings of (?:the )?", "", s)


ALIASES = {
    clean(name): abbr for abbr, names in GROUPS.items() for name in [abbr] + names
}


def venue(value: str) -> str | None:
    name = clean(value)
    # NeurIPS proceedings often append the series volume and the old acronym.
    if re.fullmatch(
        r"advances in neural information processing systems(?: \d{1,3})?(?: (?:neurips|nips))?",
        name,
    ):
        return "NeurIPS"
    if name in ALIASES:
        return ALIASES[name]
    for short in GROUPS:
        expanded = re.sub(r" " + short.casefold() + r"(?: \d+)?$", "", name)
        if ALIASES.get(expanded) == short:
            return short
    return None
