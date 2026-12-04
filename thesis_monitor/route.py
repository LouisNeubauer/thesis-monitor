"""Router (docs/spec.md 6.3, prompt 2): which pillars does a filing touch, and which
sections should the assessor read? Code counts keyword hits, a fast model decides,
then code adds back any pillar the keywords say it missed (recall backstop)."""
import re

from pydantic import BaseModel

from thesis_monitor import config, llm, prompts
from thesis_monitor.schemas import FilingRecord, Pillar, Route, Section

BACKSTOP_HITS = 3  # spec open decision 6; tune on the dev thesis only
MAX_SECTIONS = 4   # matches Route.section_ids max_length
OPENING_WORDS = 120


class RouteOut(BaseModel):
    """What the model fills in. Like schemas.Route but with no cap on section_ids,
    so one over-long list is trimmed in code instead of failing the whole filing."""
    pillar_id: str
    touched: bool
    section_ids: list[str] = []
    reason: str


class Routes(BaseModel):
    """Wrapper so the model returns one object holding every pillar's route."""
    routes: list[RouteOut]


def keyword_hits(section: Section, keywords: list[str]) -> int:
    """Case-insensitive whole-word/phrase matches of all keywords in the section text.
    Lookarounds instead of \\b so keywords like "U.S." or "10%" still match."""
    # ponytail: spec 6.3 puts keyword_hits in retrieval.py (Workstream A); switch the
    # import to retrieval.keyword_hits when it lands so router and baseline count alike.
    return count_keywords(section.text, keywords)


def count_keywords(text: str, keywords: list[str]) -> int:
    """keyword_hits on plain text (assess counts per paragraph)."""
    return sum(len(re.findall(rf"(?<!\w){re.escape(k.strip())}(?!\w)", text, re.IGNORECASE))
               for k in keywords if k.strip())


def _hits(sections: list[Section], pillars: list[Pillar]) -> dict[tuple[str, str], int]:
    """(pillar_id, section_id) -> hit count."""
    return {(p.pillar_id, s.section_id): keyword_hits(s, p.keywords)
            for p in pillars for s in sections}


def _pid(raw: str) -> str:
    """Normalize the model's pillar id: "p2", " P2", "Pillar 2" -> "P2"."""
    m = re.search(r"\d+", raw)
    return f"P{int(m.group())}" if m else raw.strip().upper()


def build_section_table(sections: list[Section], pillars: list[Pillar]) -> str:
    """One line per section: id | title | words | hits by pillar | opening text."""
    hits = _hits(sections, pillars)
    rows = []
    for s in sections:
        by_pillar = " ".join(f"{p.pillar_id}:{hits[p.pillar_id, s.section_id]}"
                             for p in pillars if hits[p.pillar_id, s.section_id]) or "-"
        opening = " ".join(s.text.split()[:OPENING_WORDS])  # also flattens newlines
        title = " ".join(s.title.split()).replace("|", "/")  # keep the columns intact
        rows.append(f"{s.section_id} | {title} | {s.word_count} | {by_pillar} | {opening}")
    return "\n".join(rows)


def route(filing: FilingRecord, sections: list[Section], pillars: list[Pillar],
          run_id: str) -> list[Route]:
    """Cheap model call. Code then adds any pillar with >= 3 keyword hits in a
    section the model left out (recall backstop)."""
    user = prompts.ROUTE_USER.format(
        form=filing.form, filing_date=filing.filing_date, accession=filing.accession,
        items=", ".join(filing.items) or "n/a",
        pillars_block=prompts.render_pillars_block(pillars),
        sections_table=build_section_table(sections, pillars),
    )
    out = llm.call_structured(step="route", model=config.MODEL_FAST,
                              system=prompts.ROUTE_SYSTEM, user=user,
                              tool_name="submit_routes", output_model=Routes, run_id=run_id,
                              max_tokens=8000)  # models think by default; thinking counts here
    return _clean_and_backstop(out.routes, sections, pillars)


def _clean_and_backstop(model_routes: list[RouteOut], sections: list[Section],
                        pillars: list[Pillar]) -> list[Route]:
    """Exactly one route per pillar, in pillar order, with only real section ids."""
    # Accept a full section id, or a bare section code ("10Q-P1-I2") the model may echo.
    to_id = {s.section_id: s.section_id for s in sections} | {s.code: s.section_id for s in sections}
    merged: dict[str, RouteOut] = {}  # pillar ids the model made up are ignored below
    for r in model_routes:
        pid = _pid(r.pillar_id)
        if pid in merged:  # two entries for one pillar: keep both answers
            m = merged[pid]
            merged[pid] = RouteOut(pillar_id=pid, touched=m.touched or r.touched,
                                   section_ids=m.section_ids + r.section_ids,
                                   reason=f"{m.reason} / {r.reason}")
        else:
            merged[pid] = r
    hits = _hits(sections, pillars)
    result = []
    for p in pillars:
        r = merged.get(p.pillar_id) or RouteOut(pillar_id=p.pillar_id, touched=False,
                                                reason="not returned by router")
        picked = list(dict.fromkeys(to_id[s.strip()] for s in r.section_ids
                                    if s.strip() in to_id))[:MAX_SECTIONS]
        missed = sorted((s.section_id for s in sections
                         if hits[p.pillar_id, s.section_id] >= BACKSTOP_HITS
                         and s.section_id not in picked),
                        key=lambda sid: -hits[p.pillar_id, sid])
        if r.touched and not picked and not missed:
            # Touched but no usable section id: read the sections with any keyword hit.
            missed = sorted((s.section_id for s in sections if hits[p.pillar_id, s.section_id]),
                            key=lambda sid: -hits[p.pillar_id, sid])
        added = missed[:MAX_SECTIONS - len(picked)]
        reason = r.reason
        if added:
            reason += f" [backstop added {', '.join(added)}]"
        # Any listed section counts as touched: missing a pillar is worse than extra reading.
        result.append(Route(pillar_id=p.pillar_id, touched=r.touched or bool(picked + added),
                            section_ids=picked + added, reason=reason))
    return result
