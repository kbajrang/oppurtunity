"""Link prioritisation for the crawl frontier.

Keywords are ONE signal, not the only one: every in-scope link gets a baseline so unknown
sections are still explored (just later). M3 adds an embedding-similarity boost through the
`semantic_boost` hook.
"""
import re

STRONG = [
    r"careers?", r"vacanc\w*", r"recruit\w*", r"opportunit\w*", r"grants?", r"fund(?:ing|s)?",
    r"fellow\w*", r"intern(?:s|ship|ships)?", r"call\s*for", r"proposals?", r"rfp", r"eoi",
    r"expression\s*of\s*interest", r"appl(?:y|ication|ications)", r"scholarship\w*", r"csr",
    r"tenders?", r"notification\w*", r"volunteer\w*", r"jobs?", r"openings?", r"hiring",
    r"(?:join|work)\s*(?:us|with\s*us)", r"collaborat\w*", r"partner\w*", r"empanel\w*",
    r"announcement\w*", r"(?:project|research)\s*(?:associate|assistant|fellow|officer)s?",
]
MEDIUM = [
    r"programmes?", r"programs?", r"projects?", r"research", r"initiatives?", r"publications?",
    r"events?", r"news", r"annual\s*reports?", r"what\s*we\s*do", r"our\s*work", r"reports?",
    r"documents?", r"downloads?", r"resources?", r"policy|policies",
]
DOMAIN = [
    r"indigenous", r"tribal", r"adivasi", r"traditional", r"heritage", r"knowledge", r"cultur\w*",
    r"folk", r"biodiversity", r"conservation", r"natural\s*farming", r"regenerative", r"seeds?",
    r"forests?", r"ecolog\w*", r"climate", r"water", r"millets?", r"documentation", r"archives?",
    r"oral", r"iks", r"sustainab\w*", r"livelihood\w*", r"rural", r"artisan\w*", r"crafts?",
]
WEAK = [r"about", r"who\s*we\s*are", r"team", r"people", r"partners?", r"contact", r"donors?", r"supporters?"]
NEGATIVE = [
    r"privacy", r"terms", r"cookies?", r"sitemap", r"disclaimer", r"accessibility",
    r"screen\s*reader", r"skip\s*to", r"copyright\s*policy", r"hyperlink\s*policy", r"gallery",
    r"photos?", r"videos?", r"login", r"log\s*in", r"sign\s*in",
]
NEXT_ANCHORS = {"next", "next page", "older", "older posts", "more", "»", "›", ">", "next »", "next ›"}


def _compile(words):
    return [re.compile(rf"\b(?:{w})\b") for w in words]


_S, _M, _D, _W, _N = map(_compile, (STRONG, MEDIUM, DOMAIN, WEAK, NEGATIVE))


def _tokens(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _hits(patterns, primary: str, context: str) -> float:
    n = 0.0
    for p in patterns:
        if p.search(primary):
            n += 1.0
        elif p.search(context):
            n += 0.5
    return n


def score_link(url: str, anchor: str = "", context: str = "", semantic_boost: float = 0.0) -> float:
    """0..1 relevance guess for 'is this link likely to lead somewhere useful?'"""
    primary = _tokens(f"{url.split('://', 1)[-1]} {anchor}")
    ctx = _tokens(context)
    score = 0.15
    score += min(0.6, 0.30 * _hits(_S, primary, ctx))
    score += min(0.3, 0.12 * _hits(_M, primary, ctx))
    score += min(0.2, 0.08 * _hits(_D, primary, ctx))
    score += min(0.1, 0.05 * _hits(_W, primary, ctx))
    if _hits(_N, primary, ""):
        score -= 0.4
    score += semantic_boost
    return max(0.02, min(1.0, score))


def is_pagination(anchor: str, url: str, rel_next: bool = False) -> bool:
    a = (anchor or "").strip().lower()
    if rel_next or a in NEXT_ANCHORS:
        return True
    return a.isdigit() and bool(re.search(r"[?&](page|paged|p|pg)=", url))


def link_priority(url: str, anchor: str, context: str, depth: int, rel_next: bool = False) -> float:
    p = score_link(url, anchor, context)
    if is_pagination(anchor, url, rel_next):
        p += 0.5
    return p - 0.05 * depth
