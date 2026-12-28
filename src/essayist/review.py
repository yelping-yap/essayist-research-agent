import re
from collections import Counter

FORMULAIC_PHRASES = [
    "delve into",
    "in today's fast-paced world",
    "it is important to note",
    "moreover,",
    "furthermore,",
    "in conclusion,",
    "plays a vital role",
    "a complex and multifaceted",
]


def analyze_essay(text: str) -> dict[str, object]:
    sentences = [
        sentence.strip() for sentence in re.split(r"(?<=[.!?])\s+", text) if sentence.strip()
    ]
    sentence_counts = Counter(sentences)
    repeated_sentences = [sentence for sentence, count in sentence_counts.items() if count > 1]
    lowered = text.lower()
    formulaic = [phrase for phrase in FORMULAIC_PHRASES if phrase in lowered]
    reference_match = re.search(r"(?im)^\s*references\s*$", text)
    reference_text = text[reference_match.end() :] if reference_match else ""
    reference_entries = [
        line.strip()
        for line in reference_text.splitlines()
        if line.strip() and re.search(r"\(\d{4}[a-z]?\)", line)
    ]
    in_text_citations = re.findall(
        r"\([A-Z][A-Za-z'-]+(?:\s+and\s+[A-Z][A-Za-z'-]+)?,\s*\d{4}[a-z]?\)",
        text,
    )
    narrative_citations = re.findall(r"[A-Z][A-Za-z'-]+\s+\(\d{4}[a-z]?\)", text)
    flags: list[str] = []
    if not reference_match:
        flags.append("No APA References heading was found.")
    if not in_text_citations and not narrative_citations:
        flags.append("No recognizable APA in-text citations were found.")
    if reference_match and not reference_entries:
        flags.append("The References section has no recognizable dated entries.")
    if repeated_sentences:
        flags.append("One or more sentences are repeated verbatim.")
    if formulaic:
        flags.append("Formulaic or generic AI-like phrases were found: " + ", ".join(formulaic))
    flags.append("This is a heuristic review, not a plagiarism or AI-detector determination.")
    return {
        "word_count": len(re.findall(r"\b\w+\b", text)),
        "has_references": bool(reference_match),
        "in_text_citation_count": len(in_text_citations) + len(narrative_citations),
        "reference_entry_count": len(reference_entries),
        "repeated_sentences": repeated_sentences,
        "formulaic_phrases": formulaic,
        "flags": flags,
        "ai_use_disclosure": (
            "AI-use disclosure: This draft was generated with AI assistance. "
            "Verify every citation and claim against the cited sources."
        ),
    }
