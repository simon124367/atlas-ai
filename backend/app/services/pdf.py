"""Research report as PDF, with tables, citations, retrieval dates and disclosures."""
import io
import re
from datetime import datetime
from html import escape
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from pathlib import Path

INK, SOFT, LINE, LINK = colors.HexColor("#1b1d20"), colors.HexColor("#5b6068"), colors.HexColor("#d5d8dc"), colors.HexColor("#7a4e12")
FONT, BOLD = "Helvetica", "Helvetica-Bold"
for d in (Path(__file__).parent.parent / "fonts", Path("/usr/share/fonts/truetype/dejavu")):
    try:   # a Unicode font keeps names and currency signs intact
        pdfmetrics.registerFont(TTFont("Atlas", str(d / "DejaVuSans.ttf")))
        pdfmetrics.registerFont(TTFont("Atlas-Bold", str(d / "DejaVuSans-Bold.ttf")))
        FONT, BOLD = "Atlas", "Atlas-Bold"
        break
    except Exception:
        continue

ST = lambda n, **k: ParagraphStyle(n, fontName=k.pop("font", FONT), textColor=k.pop("color", INK), **k)
TITLE = ST("t", font=BOLD, fontSize=20, leading=25, spaceAfter=6)
H = ST("h", font=BOLD, fontSize=12.5, leading=16, spaceBefore=14, spaceAfter=5, keepWithNext=1)
P = ST("p", fontSize=9.5, leading=14.5, spaceAfter=7)
B = ST("b", fontSize=9.5, leading=14.5, spaceAfter=4, leftIndent=13, bulletIndent=2)
SM = ST("s", fontSize=8, leading=11.5, color=SOFT, spaceAfter=4)
CELL = ST("c", fontSize=8, leading=10.5)
CR = ST("cr", fontSize=8, leading=10.5, alignment=TA_RIGHT)

DISCLAIMER = ("ATLAS AI is an educational research tool, not a licensed financial adviser. This report is not a recommendation to buy or sell anything. Past results do not predict future results, "
              "and all investing carries the risk of loss, including the loss of everything invested. Figures can be delayed, restated or wrong. Check the linked sources before relying on them.")


def _when(s: str | None) -> str:
    try:
        d = datetime.fromisoformat(s)
        return f"{d:%b} {d.day}, {d.year}" + (f" {d:%H:%M} UTC" if "T" in s else "")
    except (TypeError, ValueError):
        return s or "not stated"


def _rich(t: str) -> str:
    return re.sub(r"\[(\d+(?:, ?\d+)*)\]", lambda m: "[" + ", ".join(f'<a href="#src{x.strip()}" color="#7a4e12">{x.strip()}</a>' for x in m[1].split(",")) + "]", escape(t))


def render(r: dict) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=.9 * inch, rightMargin=.9 * inch, topMargin=.85 * inch, bottomMargin=.85 * inch, title=r["title"], author="ATLAS AI")
    W = doc.width
    how = f"Written by an AI model ({r['model']}) from the sources listed, then checked against them in code." if r["engine"] == "ai" else "Assembled by fixed rules from the sources listed. No AI model was used."
    st = [Paragraph(escape(r["title"]), TITLE), Paragraph(f"Generated {_when(r['generated_at'])}. {escape(how)}", SM), Spacer(1, 6)]
    tables = list(r.get("tables") or [])

    def table(t):
        rows = [[Paragraph(f"<b>{escape(str(x))}</b>" if FONT == "Helvetica" else f'<font name="{BOLD}">{escape(str(x))}</font>', CR if i else CELL) for i, x in enumerate(t["columns"])]] + [[Paragraph(escape(str(x)), CR if i else CELL) for i, x in enumerate(row)] for row in t["rows"]]
        n = len(t["columns"])
        first = W * (.28 if n > 5 else .34)
        tb = Table(rows, colWidths=[first] + [(W - first) / (n - 1)] * (n - 1), repeatRows=1)
        tb.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, 0), .8, INK), ("LINEBELOW", (0, 1), (-1, -1), .3, LINE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3), ("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 2)]))
        cap = t["note"] + (f" Sources [{', '.join(map(str, t['cites']))}]." if t.get("cites") else "")
        return [Spacer(1, 4), KeepTogether([Paragraph(escape(t["title"]), ST("tt", font=BOLD, fontSize=9, leading=12, spaceAfter=3)), tb, Spacer(1, 3), Paragraph(_rich(cap), SM)])]
    for s in r["sections"]:
        st.append(Paragraph(escape(s["heading"]), H))
        for para in s["body"].split("\n"):
            if para.strip():
                st.append(Paragraph(_rich(para[2:]), B, bulletText="•") if para.startswith("- ") else Paragraph(_rich(para), P))
        want = "by fiscal year" if s["heading"] == "Historical trends" else "Side by side" if s["heading"] == "Competitor analysis" else None
        for t in [t for t in tables if want and want in t["title"]]:
            st += table(t)
            tables.remove(t)
    for t in tables:
        st += table(t)
    if r.get("conflicts"):
        st.append(Paragraph("Where sources disagree", H))
        for x in r["conflicts"]:
            st.append(Paragraph(_rich(f"{x['what']}: this report uses {x['used']} from {x['used_source']} [{x['n']}]. " + " ".join(f"{o['source']} says {o['value']}, a difference of {o['difference_pct']:.1f}%." for o in x["others"])), P))
    st.append(Paragraph("Source bibliography", H))
    st.append(Paragraph("Quality is a 0 to 100 reliability score. Official filings and statistics rank highest and social media lowest.", SM))
    for e in r["sources"]:
        if not e["cited"]:
            continue
        link = f' <a href="{escape(e["url"], quote=True)}" color="#7a4e12">{escape(e["url"][:105])}{"…" if len(e["url"]) > 105 else ""}</a>' if e["url"] else ""
        pub = f"Published {_when(e['published_at'])}. " if e["published_at"] else ""
        flags = f" Flag: {', '.join(e['flags'])}." if e["flags"] else ""
        st.append(Paragraph(f'<a name="src{e["n"]}"/>[{e["n"]}] {escape(e["source"])}. {escape(e["claim"][:170])}{"…" if len(e["claim"]) > 170 else ""} {pub}Retrieved {_when(e["retrieved_at"])}. Quality {e["quality"]}.{escape(flags)}{link}', SM))
    st += [Paragraph("About this report", H), Paragraph(f"Least certain: {_rich(r['uncertainty'])}", P), Paragraph(DISCLAIMER, SM), Paragraph("This product uses the FRED® API but is not endorsed or certified by the Federal Reserve Bank of St. Louis.", SM)]

    def foot(cv, d):
        cv.saveState()
        cv.setFont(FONT, 7.5)
        cv.setFillColor(SOFT)
        cv.drawString(d.leftMargin, .5 * inch, "ATLAS AI. Educational research, not financial advice.")
        cv.drawRightString(d.leftMargin + W, .5 * inch, str(d.page))
        cv.restoreState()
    doc.build(st, onFirstPage=foot, onLaterPages=foot)
    return buf.getvalue()
