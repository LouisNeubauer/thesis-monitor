"""Keystone UI (docs/spec.md 8): pages 1-4. The filing reader (page 5 in the spec) was not built.
Run from the repo root:  streamlit run app/streamlit_app.py
"""
import contextlib
import io
import json
import os
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # streamlit puts app/ on the path, not the repo root
os.chdir(ROOT)  # relative paths in config (data/...) mean the repo root, wherever streamlit starts
THESES_DIR = Path(os.getenv("THESES_DIR", ROOT / "data" / "private" / "theses"))  # gitignored

import streamlit as st  # noqa: E402

import html  # noqa: E402

from thesis_monitor import compare, db, decompose, monitor, notable, preview, state  # noqa: E402
from thesis_monitor.schemas import Pillar  # noqa: E402

RUN_ID = "app"  # app runs resume and accumulate; eval runs use their own run_id
RANK = {"INVALIDATED": 2, "TO_REVIEW": 1, "ON_TRACK": 0}
ABBR = {"ON_TRACK": "O", "TO_REVIEW": "R", "INVALIDATED": "I"}  # On track, to Review, Invalidated

st.set_page_config(page_title="Keystone", layout="wide")
conn = db.connect()
db.init_db(conn)
state.require_current_names(conn)


def theses():
    return conn.execute("SELECT * FROM theses ORDER BY created_at DESC").fetchall()


def pick_thesis(label="Position", key=None):
    rows = theses()
    if not rows:
        st.info("No positions yet. Add one on page 1.")
        return None
    ids = [r["thesis_id"] for r in rows]
    tid = st.selectbox(label, ids, key=key,
                       format_func=lambda t: f"{t} ({next(r['ticker'] for r in rows if r['thesis_id'] == t)})")
    return next(r for r in rows if r["thesis_id"] == tid)


def forms(cik: str) -> dict[str, str]:
    from thesis_monitor import retrieval  # Workstream A
    return {f.accession: f.form for f in retrieval.filings_for(conn, cik, "9999-12-31")}


# ---------- 1. Add position ----------
def page_add():
    st.header("1. Add position")
    c1, c2 = st.columns(2)
    ticker = c1.text_input("Ticker").strip().upper()
    tdate = c2.date_input("Thesis date", value=date(2023, 6, 15))
    text = st.text_area("Thesis text", height=250)
    if st.button("Decompose into pillars", disabled=not (ticker and text.strip())):
        tid = f"{ticker.lower()}_{tdate.isoformat()}"
        if conn.execute("SELECT 1 FROM pillars WHERE thesis_id = ?", (tid,)).fetchone():
            st.warning(f"{tid} already has pillars. Approve them on page 2.")
            return
        from thesis_monitor.filings import resolve_cik  # Workstream A
        try:
            cik, company = resolve_cik(ticker)
        except KeyError:
            st.error(f"Unknown ticker {ticker}.")
            return
        except Exception as e:  # network trouble etc.
            st.error(f"Could not look up {ticker}: {e}")
            return
        path = THESES_DIR / f"{tid}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        with conn:  # committed before the LLM call: llm.py logs on its own connection
            conn.execute("INSERT INTO theses (thesis_id, ticker, cik, company_name, thesis_date, text_path,"
                         " split) VALUES (?, ?, ?, ?, ?, ?, 'demo') ON CONFLICT(thesis_id) DO NOTHING",
                         (tid, ticker, cik, company, tdate.isoformat(), str(path)))
        try:
            with st.spinner("Decomposing (strong model)..."):
                d = decompose.decompose(text, ticker, company, tdate.isoformat(), db.new_run_id("decompose"))
        except Exception as e:  # API error or invalid output after retry; the click is safe to repeat
            st.error(f"Decomposition failed: {e}. Try again.")
            return
        decompose.save_proposed(conn, tid, d)
        st.session_state["untestable"] = {tid: d.untestable_claims}
        st.success(f"Proposed {len(d.pillars)} pillars for {tid}. Review them on page 2.")
    for tid, claims in st.session_state.get("untestable", {}).items():
        st.write(f"Untestable claims ({tid}): " + ("; ".join(claims) or "none"))


# ---------- 2. Approve pillars ----------
def page_approve():
    st.header("2. Approve pillars")
    t = pick_thesis()
    if not t:
        return
    rows = conn.execute("SELECT * FROM pillars WHERE thesis_id = ? ORDER BY pillar_id",
                        (t["thesis_id"],)).fetchall()
    for r in rows:
        uid = r["pillar_uid"]
        with st.container(border=True):
            st.markdown(f"**{r['pillar_id']}** · {r['approval_state']}")
            stmt = st.text_input("Statement", r["statement"], key=f"s_{uid}")
            conf = st.text_input("What would prove it right", r["confirms_if"], key=f"c_{uid}")
            brk = st.text_input("What would prove it wrong", r["breaks_if"], key=f"b_{uid}")
            kws = st.text_input("Keywords (comma separated)", ", ".join(json.loads(r["keywords"] or "[]")),
                                key=f"k_{uid}")
            levels = ["high", "medium", "low"]
            testability = st.selectbox("Testability", levels, key=f"t_{uid}",
                                       index=levels.index(r["testability"] or "medium"))
            a, b = st.columns(2)
            if a.button("Approve", key=f"ok_{uid}"):
                edited = Pillar(pillar_id=r["pillar_id"], statement=stmt, confirms_if=conf, breaks_if=brk,
                                evidence_sources=json.loads(r["evidence_sources"] or "[]"),
                                keywords=[k.strip() for k in kws.split(",") if k.strip()],
                                testability=testability)
                decompose.approve(conn, uid, edited)
                st.rerun()
            if b.button("Reject", key=f"no_{uid}"):
                decompose.reject(conn, uid)
                st.rerun()
    n_ok = sum(r["approval_state"] in ("approved", "edited") for r in rows)
    st.write(f"Approved {n_ok}/{len(rows)}. Monitoring uses approved pillars (page 3).")


# ---------- 3. Positions ----------
def page_positions():
    st.header("3. Positions")
    c1, c2 = st.columns([1, 2])
    as_of = c1.date_input("As of", value=date(2024, 6, 30))
    t = pick_thesis("Run monitor for", key="run_for")
    if t and c2.button("Run monitor to date"):
        # ponytail: redirect_stdout is process-wide, so two sessions running at once can
        # mix logs. Fine for one analyst; pass a log callback if the app gets shared.
        out = io.StringIO()
        with st.spinner("Routing and assessing filings..."), contextlib.redirect_stdout(out):
            monitor.run_timeline(conn, t["thesis_id"], as_of.isoformat(), RUN_ID)
        st.code(out.getvalue() or "Nothing new to process.")

    table = []
    for th in theses():
        uids = [r["pillar_uid"] for r in conn.execute(
            "SELECT pillar_uid FROM pillars WHERE thesis_id = ? AND approval_state IN ('approved','edited')",
            (th["thesis_id"],))]
        if not uids:
            continue
        statuses = [state.current_status(conn, u, RUN_ID) for u in uids]
        q = ",".join("?" * len(uids))
        n_changes = conn.execute(f"SELECT COUNT(*) FROM alerts WHERE run_id = ? AND kind = 'status_change'"
                                 f" AND pillar_uid IN ({q})", (RUN_ID, *uids)).fetchone()[0]
        last = conn.execute(f"SELECT accession, as_of FROM status_history WHERE run_id = ? AND pillar_uid IN ({q})"
                            f" ORDER BY as_of DESC, accession DESC LIMIT 1", (RUN_ID, *uids)).fetchone()
        last_s = f"{forms(th['cik']).get(last['accession'], 'filing')} {last['as_of']}" if last else "-"
        table.append({"Ticker": th["ticker"], "Thesis": th["thesis_id"],
                      "Worst": max(statuses, key=lambda s: RANK[s]), "Changes": n_changes,
                      "Last filing": last_s})
    if table:
        st.dataframe(table, hide_index=True, width="stretch")

    t = pick_thesis("Status card", key="card_for")
    if t:
        status_card(t)
        notable_items(t)
        risk_factor_changes(t, as_of.isoformat())


def md_text(text: str) -> str:
    """Filing text shown through st.markdown: escape the characters Markdown would act on
    ($ starts LaTeX, * and _ make italics, < starts HTML), so it reads exactly as filed."""
    return re.sub(r"([\\`*_\[\]#$<>|~])", r"\\\1", text)


def notable_items(t):
    """Item 10: other notable items per filing that touch no pillar. Filled only with NOTABLE_ITEMS=1."""
    notes = notable.notes_for(conn, t["thesis_id"], RUN_ID)
    if not notes:
        return
    st.subheader("Other notable items")
    st.caption("Changes in the filings that touch none of the pillars. Every item quotes the filing word for word.")
    for n in notes:
        st.markdown(f"**{n['form']} filed {n['filing_date']}**")
        for it in n["items"]:
            # The headline comes from the model and the quote from the filing: escape both, so
            # neither can inject HTML into the page.
            st.markdown(f'<div style="margin:0 0 12px"><b>{html.escape(it["headline"])}</b>'
                        f'<blockquote style="margin:4px 0">{html.escape(it["quote"])}</blockquote>'
                        f'<small>{html.escape(it["section"])}, para {int(it["paragraph_no"] or 0)}</small></div>',
                        unsafe_allow_html=True)


def risk_factor_changes(t, as_of: str):
    """Item 11: what a 10-K/10-Q added, removed or reworded in its risk factors vs the latest earlier one."""
    from thesis_monitor import retrieval  # Workstream A
    periodic = [f for f in retrieval.filings_for(conn, t["cik"], as_of) if f.form in compare.FORMS]
    if not periodic:
        return
    st.subheader("What changed in the risk factors")
    st.caption("Each 10-K and 10-Q against the latest earlier 10-K or 10-Q, sentence by sentence. "
               "Plain text comparison, no AI.")
    labels = {f"{f.form} filed {f.filing_date}": f for f in reversed(periodic)}
    f = labels[st.selectbox("Filing", list(labels), key="rf_for")]
    r = compare.compare_risk_factors(conn, t["cik"], f.accession, as_of=f.filing_date)
    if r is None:
        st.info("Nothing to compare: no Risk Factors section here or in an earlier 10-K or 10-Q.")
        return
    st.markdown(f"Against the {r['prev_form']} filed {r['prev_date']}: **{r['n_added']} added, "
                f"{r['n_removed']} removed, {r['n_reworded']} reworded** passages.")
    if r["updates_only"]:
        st.caption("This 10-Q only lists updates to the earlier risk factors, so nothing is shown as removed.")
    for p in r["added"]:
        st.success(md_text(p), icon="➕")
    for p in r["removed"]:
        st.error(md_text(p), icon="➖")
    for x in r["reworded"]:
        with st.expander("Reworded: " + md_text(x["after"][:90]) + "…"):
            st.markdown(f"**Before:** {md_text(x['before'])}\n\n**Now:** {md_text(x['after'])}")


def status_card(t):
    pillars = conn.execute("SELECT * FROM pillars WHERE thesis_id = ? AND approval_state IN"
                           " ('approved','edited') ORDER BY pillar_id", (t["thesis_id"],)).fetchall()
    st.subheader(f"Status card: {t['ticker']}")
    for p in pillars:
        uid = p["pillar_uid"]
        hist = conn.execute("SELECT h.as_of, h.accession, h.old_status, h.new_status, h.changed, a.verdict_final"
                            " FROM status_history h LEFT JOIN assessments a ON a.assessment_id = h.assessment_id"
                            " WHERE h.run_id = ? AND h.pillar_uid = ? ORDER BY h.id", (RUN_ID, uid)).fetchall()
        cur = state.current_status(conn, uid, RUN_ID)
        change = conn.execute("SELECT card_line FROM alerts WHERE run_id = ? AND pillar_uid = ? AND"
                              " kind = 'status_change' ORDER BY as_of DESC, rowid DESC LIMIT 1",
                              (RUN_ID, uid)).fetchone()
        last_ev = next((h["as_of"] for h in reversed(hist) if h["verdict_final"] not in (None, "NO_NEW_EVIDENCE")), None)
        if change and cur != "ON_TRACK":
            st.markdown(f"**{change['card_line']}**")
        elif hist and last_ev is None:
            st.markdown(f"**{p['pillar_id']} {cur}**, no new evidence yet. {p['statement']}")
        else:
            st.markdown(f"**{p['pillar_id']} {cur}** {p['statement']}"
                        + (f" (last evidence {last_ev})" if last_ev else ""))
        if hist:
            st.caption("timeline: " + " ".join(ABBR[h["new_status"]] for h in hist) + "  (O on track, R to review, I invalidated)")
            with st.expander("history"):
                st.dataframe([{"as_of": h["as_of"], "accession": h["accession"], "verdict": h["verdict_final"] or "-",
                               "status": f"{h['old_status']} -> {h['new_status']}"} for h in hist], hide_index=True)


# ---------- 4. Alerts ----------
def page_alerts():
    st.header("4. Alerts")
    # Status changes only: old review cards from before the self-check are not shown.
    rows = conn.execute("SELECT al.*, t.ticker FROM alerts al JOIN pillars p ON p.pillar_uid = al.pillar_uid"
                        " JOIN theses t ON t.thesis_id = p.thesis_id WHERE al.run_id = ? AND al.kind = 'status_change'"
                        " ORDER BY al.as_of DESC, al.rowid DESC", (RUN_ID,)).fetchall()
    if not rows:
        st.info("No alerts yet. Run the monitor on page 3.")
        return
    for al in rows:
        pid = al["pillar_uid"].split(":")[-1]
        fb = al["analyst_feedback"]
        with st.expander(f"{al['as_of']}, {al['ticker']} {pid}: {al['old_status']} -> {al['new_status']}"
                         + (f" ({fb})" if fb else "")):
            st.write(al["card_line"])
            why = json.loads(al["reason"] or "[]")
            if any(w.startswith("self-check") for w in why):  # older rows hold review reasons, not a check
                st.caption("Agent self-check: " + "; ".join(why))
            a = conn.execute("SELECT * FROM assessments WHERE run_id = ? AND pillar_uid = ? AND accession = ?"
                             " ORDER BY rowid DESC LIMIT 1", (RUN_ID, al["pillar_uid"], al["accession"])).fetchone()
            if a:
                st.write(f"Verdict {a['verdict_final']} (model said {a['verdict_raw']}), confidence "
                         f"{a['confidence']}. {a['rationale']}")
                for q in conn.execute("SELECT * FROM evidence_quotes WHERE assessment_id = ? ORDER BY rowid",
                                      (a["assessment_id"],)):
                    st.markdown(f"- [{q['section_id']}] \"{q['text']}\" ({q['match_type']}"
                                + (f", para {q['paragraph_no']}" if q["paragraph_no"] is not None else "") + ")")
                    # Source preview: the filing text around the quote, with the quote highlighted
                    pv = preview.quote_preview(conn, q["section_id"], q["text"], al["as_of"])
                    if pv and st.toggle("Source preview", key=f"pv_{q['quote_id']}"):
                        st.caption(f"{pv['form']} filed {pv['filing_date']}, {pv['title']}")
                        st.markdown(
                            '<div style="max-height:260px;overflow:auto;padding:12px 14px;border:1px solid #E6E8ED;'
                            'border-radius:12px;background:#FAFBFC;font-size:14px;line-height:1.55;white-space:pre-wrap">'
                            f'{html.escape(pv["before"])}<mark style="background:#FFE58F;padding:1px 0">'
                            f'{html.escape(pv["match"])}</mark>{html.escape(pv["after"])}</div>', unsafe_allow_html=True)
                if a["tool_trace"]:
                    st.json(json.loads(a["tool_trace"]), expanded=False)
            c1, c2 = st.columns(2)
            for col, label in ((c1, "agree"), (c2, "disagree")):
                if col.button(label.capitalize(), key=f"{label}_{al['alert_id']}"):
                    with conn:
                        conn.execute("UPDATE alerts SET analyst_feedback = ? WHERE alert_id = ?",
                                     (label, al["alert_id"]))
                    st.rerun()
            # Comments and decisions (Tool_Changes items 1 and 3), kept in state's alert_notes table
            for n in state.notes_for(conn, al["alert_id"]):
                st.markdown(f"**{'PM' if n['role'] == 'pm' else 'Analyst'}**, {n['created_at'][:10]}"
                            + (f", decision: {n['decision']}" if n["decision"] else "") + (f". {n['text']}" if n["text"] else ""))
            with st.form(f"note_{al['alert_id']}", clear_on_submit=True):
                role = st.radio("Posting as", ["Analyst", "PM"], horizontal=True, key=f"role_{al['alert_id']}")
                text = st.text_area("Comment", key=f"text_{al['alert_id']}", height=70)
                decision = st.radio("Decision (analyst only)", ["none", *state.DECISIONS], horizontal=True,
                                    key=f"dec_{al['alert_id']}")
                if st.form_submit_button("Save to the record"):
                    dec = decision if role == "Analyst" and decision != "none" else None
                    if text.strip() or dec:
                        state.add_note(conn, al["alert_id"], role.lower(), text, dec)
                        st.rerun()


PAGES = {"1. Add position": page_add, "2. Approve pillars": page_approve,
         "3. Positions": page_positions, "4. Alerts": page_alerts}
PAGES[st.sidebar.radio("Page", list(PAGES))]()
