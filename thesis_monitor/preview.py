"""Source preview: the part of a filing a quote comes from, with the quote marked.

Same idea as the source preview in our Grok hackathon app: next to every quote, a small window
shows the actual filing text around it, with the quoted sentences highlighted, so the reader
can check the claim in context without opening the whole filing.

Both the Streamlit app and scripts/build_demo_html.py use this. Section text is read through
retrieval.get_section with an as_of date, like every other filing read.
"""
from thesis_monitor import retrieval, verify

WINDOW_CHARS = 700  # text shown before and after the quote


def source_window(section_text: str, quote: str, chars: int = WINDOW_CHARS) -> dict | None:
    """Split the text around a quote into before / match / after, or None if the quote isn't there.

    The quote is found the same way the verifier finds it (exact, then whitespace and
    typography folded), so a quote that passed verification always gets a preview.
    """
    match_type, start, _ = verify.locate_quote(quote, section_text)
    if start is None:
        return None
    if match_type == "exact":
        end = start + len(quote)
    else:  # normalized match: map the end of the quote back to the stored text
        norm_text, index_map = verify.normalize_with_map(section_text)
        norm_quote = verify.normalize(quote)
        n_start = norm_text.find(norm_quote)
        end = index_map[n_start + len(norm_quote) - 1] + 1

    # Widen to whole words so the window never starts or ends mid-word.
    a = max(0, start - chars)
    if a > 0:
        space = section_text.find(" ", a, start)
        a = space + 1 if space != -1 else a
    b = min(len(section_text), end + chars)
    if b < len(section_text):
        space = section_text.rfind(" ", end, b)
        b = space if space != -1 else b
    return {"before": ("…" if a > 0 else "") + section_text[a:start],
            "match": section_text[start:end],
            "after": section_text[end:b] + ("…" if b < len(section_text) else "")}


def quote_preview(conn, section_id: str, quote: str, as_of: str) -> dict | None:
    """source_window for a quote in a stored section, plus the section's title, form and date."""
    try:
        section = retrieval.get_section(conn, section_id, as_of)
    except (KeyError, PermissionError):
        return None
    window = source_window(section.text, quote)
    if window is None:
        return None
    return {**window, "title": section.title, "form": section.form, "filing_date": section.filing_date}
