from essayist.review import analyze_essay


def test_analyze_essay_accepts_apa_structure():
    text = """Social media influences participation (Smith, 2020).
Smith (2021) argues that networks matter.

References
Smith, J. (2020). Social media and participation. Journal of Sociology.
Smith, J. (2021). Networks and civic life. Psychology Review.
"""
    result = analyze_essay(text)
    assert result["has_references"] is True
    assert result["in_text_citation_count"] >= 2
    assert result["reference_entry_count"] == 2
    assert not any("No APA" in flag for flag in result["flags"])


def test_analyze_essay_flags_missing_references_and_formulaic_language():
    text = (
        "In today's fast-paced world, social media matters. "
        "In today's fast-paced world, social media matters."
    )
    result = analyze_essay(text)
    assert result["has_references"] is False
    assert "in today's fast-paced world" in result["formulaic_phrases"]
    assert result["repeated_sentences"]
    assert any("heuristic" in flag for flag in result["flags"])


def test_ai_use_disclosure_is_always_present():
    result = analyze_essay("A short draft without references.")
    assert "AI-use disclosure" in result["ai_use_disclosure"]
