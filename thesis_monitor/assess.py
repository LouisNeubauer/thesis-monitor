"""Assessor (docs/spec.md 6.3, prompt 3): rate one pillar against one filing. A strong
model reads keyword-picked excerpts and may call read-only tools before it submits."""
import re
from pathlib import Path

from thesis_monitor import config, llm, prompts, state, tools
from thesis_monitor.route import count_keywords
from thesis_monitor.schemas import Assessment, FilingRecord, Pillar, Section

SUMMARY_WORDS = 300
GAP = "[...]"  # marks skipped paragraphs, so the model never quotes across a gap


def _window(text: str, keywords: list[str], n: int) -> str:
    """n words of text around the first keyword match (a quarter of them before it),
    keeping the original spacing. The opening n words if no keyword matches."""
    words = list(re.finditer(r"\S+", text))
    if len(words) <= n:
        return text
    at = min((m.start() for k in keywords if k.strip()
              for m in [re.search(rf"(?<!\w){re.escape(k.strip())}(?!\w)", text, re.IGNORECASE)] if m),
             default=0)
    hit = next((i for i, w in enumerate(words) if w.end() > at), 0)
    start = max(0, min(hit - n // 4, len(words) - n))
    return text[words[start].start():words[start + n - 1].end()]


def build_excerpts(sections: list[Section], pillar: Pillar, budget_words: int) -> str:
    """Paragraphs containing pillar keywords plus one neighbor each side, tagged
    [section_id], truncated to budget. Whole section if it fits."""
    blocks, left = [], budget_words
    # Sections with keyword hits first (router order kept within each group), so a long
    # section with no hits cannot use up the budget before the relevant ones.
    sections = sorted(sections, key=lambda s: count_keywords(s.text, pillar.keywords) == 0)
    for s in sections:
        if left <= 0:
            break
        words = len(s.text.split())
        if words <= left:
            body, used = s.text, words
        else:
            paras = [p for p in re.split(r"\n\s*\n", s.text) if p.strip()]
            hits = [i for i, p in enumerate(paras) if count_keywords(p, pillar.keywords)]
            # Keyword paragraphs claim the budget first, then their neighbors. A keyword
            # paragraph too big for what is left is cut to a window around the keyword.
            order = hits + [j for i in hits for j in (i - 1, i + 1) if 0 <= j < len(paras)]
            picked, used = {}, 0
            for j in dict.fromkeys(order):
                n = len(paras[j].split())
                if used + n <= left:
                    picked[j], used = paras[j], used + n
                elif j in hits and left - used > 0:
                    picked[j] = _window(paras[j], pillar.keywords, left - used)
                    used = left
            if picked:  # document order, with a marker wherever paragraphs were skipped
                chosen, prev = [], None
                for j in sorted(picked):
                    if prev is not None and j != prev + 1:
                        chosen.append(GAP)
                    chosen.append(picked[j])
                    prev = j
                body = "\n\n".join(chosen)
            else:  # no keyword anywhere in the section: its opening words
                body = _window(s.text, [], left)
                used = len(body.split())
        blocks.append(f"[{s.section_id}] {s.title}\n{body}")
        left -= used
    return "\n\n".join(blocks) or "(no excerpts)"


def _hide_later_same_day(handlers: dict, filing: FilingRecord) -> None:
    """Spec 5: on the filing's own date, sections of a later accession are not known yet.
    make_tools only binds as_of, so filter here (section_id is '<accession>:<code>')."""
    def later(section_id: str, filing_date: str | None = None) -> bool:
        acc = str(section_id).split(":")[0]
        return acc > filing.accession and filing_date in (None, filing.filing_date)

    search, get = handlers["search_sections"], handlers["get_section"]

    def search_sections(**kw):
        out = search(**kw)
        if not isinstance(out, list):
            return out
        return [r for r in out if not later(r.get("section_id", ""), r.get("filing_date"))]

    def get_section(section_id, **kw):
        out = get(section_id=section_id, **kw)
        if isinstance(out, dict) and "error" not in out and later(out["section_id"], out["filing_date"]):
            return {"error": f"No section {section_id} available as of {filing.filing_date}. "
                             "Use search_sections to find section ids."}
        return out

    import inspect  # keep the original signatures so run_tool_loop can check argument names
    search_sections.__signature__ = inspect.signature(search)
    get_section.__signature__ = inspect.signature(get)
    handlers["search_sections"], handlers["get_section"] = search_sections, get_section


def assess(conn, thesis_row, pillar: Pillar, current_status: str,
           filing: FilingRecord, routed: list[Section], run_id: str
           ) -> tuple[Assessment, list[dict]]:
    """One tool loop on the strong model. as_of is the filing date, bound into every tool."""
    as_of = filing.filing_date
    specs, handlers = tools.make_tools(conn, thesis_row["cik"], as_of, run_id,
                                       f"{thesis_row['thesis_id']}:")
    _hide_later_same_day(handlers, filing)
    summary, _ = tools._first_words(Path(thesis_row["text_path"]).read_text(), SUMMARY_WORDS)
    user = prompts.ASSESS_USER.format(
        ticker=thesis_row["ticker"], thesis_date=thesis_row["thesis_date"], thesis_summary=summary,
        pillar_id=pillar.pillar_id, statement=pillar.statement, confirms_if=pillar.confirms_if,
        breaks_if=pillar.breaks_if, current_status=current_status,
        prior_assessments_block=prompts.render_prior_block(
            handlers["get_prior_assessments"](pillar_id=pillar.pillar_id, n=2)),
        form=filing.form, filing_date=filing.filing_date, accession=filing.accession,
        excerpts_block=build_excerpts(routed, pillar, config.EXCERPT_WORD_BUDGET),
    )
    # Learning from feedback (Tool_Changes item 2): past agree/disagree rulings on this pillar.
    user += prompts.render_rulings_block(
        state.analyst_rulings(conn, f"{thesis_row['thesis_id']}:{pillar.pillar_id}", before=as_of))
    a, trace = llm.run_tool_loop(
        step="assess", model=config.MODEL_STRONG, system=prompts.ASSESS_SYSTEM.format(as_of=as_of),
        user=user, tools=specs, handlers=handlers, terminal_tool="submit_assessment",
        output_model=Assessment, max_tool_calls=config.ASSESS_MAX_TOOL_CALLS, run_id=run_id)
    a.pillar_id = pillar.pillar_id  # the model may echo a different id; the caller's is right
    return a, trace
