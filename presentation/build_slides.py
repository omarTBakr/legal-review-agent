# ruff: noqa: E501
"""Writes slides.html: three slides, each stage a short line plus a small diagram.

python3 presentation/build_slides.py && python3 presentation/render.py
"""

import pathlib

HERE = pathlib.Path(__file__).parent

# every icon is drawn on a 180 x 100 canvas, in the logo's palette
ICONS = {
    "upload": """
      <rect x="16" y="20" width="44" height="58" rx="7" class="fi"/><rect x="26" y="34" width="24" height="5" rx="2.5" class="fl"/><rect x="26" y="46" width="24" height="5" rx="2.5" class="fl"/><rect x="26" y="58" width="16" height="5" rx="2.5" class="fl"/>
      <path d="M72 50H108M96 36L110 50L96 64" class="sy"/>
      <rect x="118" y="24" width="50" height="52" rx="12" class="so"/><text x="143" y="57" class="mono">API</text>""",
    "store": """
      <rect x="14" y="20" width="44" height="58" rx="7" class="fi"/><path d="M26 50L35 59L48 41" class="sy"/>
      <path d="M70 50H104M92 36L106 50L92 64" class="sy"/>
      <path d="M120 34V68A24 9 0 0 0 168 68V34" class="fi"/><ellipse cx="144" cy="34" rx="24" ry="9" class="fl"/><path d="M120 50A24 9 0 0 0 168 50" class="so"/>""",
    "workflow": """
      <path d="M44 50H76M104 50H136" class="so"/>
      <circle cx="30" cy="50" r="17" class="fi"/><path d="M25 41L40 50L25 59Z" class="fyfill"/>
      <circle cx="90" cy="50" r="17" class="fi"/><circle cx="90" cy="50" r="6" class="fl"/>
      <circle cx="150" cy="50" r="17" class="fy"/><path d="M141 50L148 57L160 43" class="sink"/>""",
    "pages": """
      <rect x="12" y="30" width="20" height="40" rx="5" class="fi"/><rect x="38" y="30" width="20" height="40" rx="5" class="fi"/><rect x="64" y="30" width="20" height="40" rx="5" class="fi"/>
      <path d="M92 50H110M102 40L112 50L102 60" class="sy"/>
      <rect x="120" y="22" width="50" height="56" rx="14" class="fi"/>
      <circle cx="135" cy="46" r="8" class="fw"/><circle cx="155" cy="46" r="8" class="fw"/><circle cx="138" cy="46" r="4" class="pupil"/><circle cx="158" cy="46" r="4" class="pupil"/>
      <circle cx="146" cy="66" r="4" class="fy"/>""",
    "verify": """
      <rect x="22" y="8" width="92" height="84" rx="9" class="fi"/><rect x="32" y="22" width="48" height="6" rx="3" class="fl"/>
      <rect x="28" y="38" width="80" height="16" rx="8" class="fy"/><rect x="36" y="43" width="62" height="6" rx="3" class="ink"/>
      <rect x="32" y="64" width="56" height="6" rx="3" class="fl"/>
      <circle cx="138" cy="64" r="26" class="fy"/><path d="M125 64L135 74L152 54" class="sink"/>""",
    "merge": """
      <rect x="12" y="10" width="40" height="24" rx="6" class="fi"/><rect x="12" y="38" width="40" height="24" rx="6" class="fl"/><rect x="12" y="66" width="40" height="24" rx="6" class="fi"/>
      <path d="M58 22C76 22 78 50 94 50M58 50H94M58 78C76 78 78 50 94 50" class="so"/>
      <rect x="102" y="12" width="64" height="76" rx="9" class="fi"/>
      <circle cx="120" cy="34" r="8" fill="#e5484d"/><circle cx="120" cy="56" r="7" fill="#f5a524"/><circle cx="120" cy="74" r="6" class="fy"/>
      <rect x="136" y="30" width="22" height="5" rx="2.5" class="fl"/><rect x="136" y="52" width="22" height="5" rx="2.5" class="fl"/><rect x="136" y="71" width="22" height="5" rx="2.5" class="fl"/>""",
    "question": """
      <path d="M26 12H104Q118 12 118 26V54Q118 68 104 68H62L40 86V68H26Q12 68 12 54V26Q12 12 26 12Z" class="fy"/><text x="65" y="53" class="qmark">?</text>
      <circle cx="146" cy="50" r="24" class="so"/><rect x="136" y="38" width="7" height="24" rx="3" class="fy"/><rect x="149" y="38" width="7" height="24" rx="3" class="fy"/>""",
    "revise": """
      <rect x="12" y="24" width="44" height="58" rx="7" class="fi"/><rect x="22" y="40" width="24" height="5" rx="2.5" class="fl"/><rect x="22" y="52" width="24" height="5" rx="2.5" class="fy"/><rect x="22" y="64" width="16" height="5" rx="2.5" class="fl"/>
      <path d="M26 12A22 22 0 0 1 52 12M48 6L53 12L46 17" class="sy"/>
      <path d="M68 52H100M88 40L102 52L88 64" class="sy"/>
      <path d="M118 36V70A24 9 0 0 0 166 70V36" class="fi"/><ellipse cx="142" cy="36" rx="24" ry="9" class="fl"/>""",
    "mail": """
      <rect x="36" y="22" width="108" height="62" rx="11" class="fi"/><path d="M38 28L90 62L142 28" class="sy"/>
      <circle cx="140" cy="26" r="9" class="fy"/>""",
    "export": """
      <rect x="12" y="14" width="50" height="72" rx="8" class="fi"/><rect x="22" y="30" width="28" height="5" rx="2.5" class="fl"/><rect x="22" y="42" width="28" height="5" rx="2.5" class="fy"/><rect x="22" y="54" width="20" height="5" rx="2.5" class="fl"/>
      <path d="M70 50H92" class="so"/>
      <rect x="98" y="8" width="70" height="24" rx="8" class="chipbox"/><text x="133" y="25" class="mono s">{ } JSON</text>
      <rect x="98" y="38" width="70" height="24" rx="8" class="chipbox"/><text x="133" y="55" class="mono s">PDF</text>
      <rect x="98" y="68" width="70" height="24" rx="8" class="chipbox"/><text x="133" y="85" class="mono s">REGISTER</text>""",
    "mic": """
      <path d="M48 36Q36 50 48 64M34 26Q16 50 34 74" class="sy thin"/><path d="M132 36Q144 50 132 64M146 26Q164 50 146 74" class="sy thin"/>
      <rect x="74" y="10" width="32" height="50" rx="16" class="fi"/><path d="M62 46A28 28 0 0 0 118 46" class="so"/><path d="M90 74V90M76 90H104" class="so"/>""",
    "chat": """
      <path d="M26 10H100Q114 10 114 24V46Q114 60 100 60H62L40 78V60H26Q12 60 12 46V24Q12 10 26 10Z" class="fi"/>
      <rect x="26" y="24" width="74" height="6" rx="3" class="fl"/><rect x="26" y="38" width="50" height="6" rx="3" class="fl"/>
      <path d="M128 40V30" class="dash"/><rect x="124" y="42" width="40" height="50" rx="8" class="so" style="fill:rgba(91,120,232,.25)"/><rect x="130" y="58" width="28" height="9" rx="4.5" class="fy"/><rect x="130" y="74" width="18" height="5" rx="2.5" class="fl"/>
      <circle cx="144" cy="26" r="10" class="fy"/><text x="144" y="31" class="mono s ink2">p2</text>""",
    "speaker": """
      <path d="M16 38H34L56 20V68L34 50H16Z" class="fi"/><path d="M68 34Q80 44 68 54M76 24Q96 44 76 64" class="sy thin"/>
      <rect x="104" y="30" width="62" height="14" rx="7" class="fl"/><rect x="104" y="52" width="40" height="14" rx="7" class="fy"/><rect x="150" y="52" width="16" height="14" rx="7" class="fl"/>
      <rect x="20" y="78" width="34" height="8" rx="4" class="fl"/><rect x="60" y="78" width="52" height="8" rx="4" class="fy"/><rect x="118" y="78" width="40" height="8" rx="4" class="fl"/>""",
}

CHIPS = {
    "sev": '<div class="chips"><span class="chip c1">CRITICAL</span><span class="chip c2">HIGH</span><span class="chip c3">MEDIUM</span><span class="chip c4">LOW</span></div>',
}

SLIDES = [
    {
        "cls": "s1",
        "kicker": "Overall flow",
        "title": "From a PDF to a <em>risk review</em>",
        "lede": "Contracts go in. A durable workflow reads every page.",
        "steps": [
            (1, "Upload the PDFs", "One or many, from the UI or the API.", "upload"),
            (2, "Check and store", "A real PDF, within the limit, kept in S3.", "store"),
            (3, "Start the workflow", "Temporal runs it. You get a task id at once.", "workflow"),
            (4, "Read the pages", "The model flags risks, each with a quote.", "pages"),
        ],
        "foot": "FastAPI · Temporal · S3 · LLM",
        "next": "Next: the human in the loop →",
    },
    {
        "cls": "s2",
        "kicker": "Overall flow",
        "title": "Verified, then a <em>human</em> in the loop",
        "lede": "Every risk proves itself, and the model can stop and ask.",
        "steps": [
            (5, "Verify every quote", "Each quote is matched to its page.", "verify"),
            (6, "Merge into one review", "Summary and risks, worst first.", "merge", "sev"),
            (7, "Ask when it must", "Which party? Which law? Answer by typing or voice.", "question", None, True),
            (8, "Revise and store", "The answer is folded in, then saved as JSON.", "revise"),
            (9, "Send the report", "Optionally emailed to the project.", "mail"),
        ],
        "foot": "Temporal signals · Qwen3-ASR",
        "next": "Next: read it and chat →",
    },
    {
        "cls": "s3",
        "kicker": "Overall flow",
        "title": "Read it, then <em>chat</em> about the risks",
        "lede": "Everything is read back from storage.",
        "steps": [
            (10, "Read and export", "Risks by severity, quote by quote.", "export"),
            (11, "Ask, typed or spoken", "Speech is transcribed first.", "mic"),
            (12, "Answered from the evidence", "Advice plus the pages, and which pages it read.", "chat"),
            (13, "Read it aloud", "Each word lights up as it is spoken.", "speaker"),
        ],
        "foot": "FastAPI · Temporal · S3 · Kokoro",
        "next": "github.com/omarTBakr/legal-review-agent",
    },
]


def step_html(step, index):
    number, title, text, icon, *rest = step
    extra = CHIPS.get(rest[0], "") if rest and rest[0] else ""
    decision = " decision" if len(rest) > 1 and rest[1] else ""
    tone = " blue" if index % 2 else ""
    return f"""
    <div class="step{tone}{decision}"><div class="num">{number}</div>
      <div class="body"><h3>{title}</h3><p>{text}</p>{extra}</div>
      <svg class="ic" viewBox="0 0 180 100" aria-hidden="true">{ICONS[icon]}</svg></div>"""


def slide_html(position, slide):
    steps = "".join(step_html(step, i) for i, step in enumerate(slide["steps"]))
    return f"""
<section class="slide {slide['cls']}">
  <header><div class="brand"><img src="mark.svg" alt="">LegalReview</div><div class="pill"><b>{position}</b> / {len(SLIDES)}</div></header>
  <div class="kicker">{slide['kicker']}</div>
  <h1>{slide['title']}</h1>
  <p class="lede">{slide['lede']}</p>
  <div class="flow">{steps}
  </div>
  <footer><span class="stack">{slide['foot']}</span><span class="next">{slide['next']}</span></footer>
</section>"""


CSS = """
  :root{--bg1:#0d1024;--bg2:#1a1f4e;--ind:#5b78e8;--ind2:#8da2f4;--yel:#ffd43b;--red:#e5484d;--amb:#f5a524;--ink:#eef1ff;--mut:#a9b2d6;--card:rgba(255,255,255,.06);--line:rgba(255,255,255,.14)}
  *{box-sizing:border-box;margin:0}
  body{background:#000;font-family:Inter,system-ui,sans-serif;color:var(--ink)}
  .slide{width:1080px;height:1350px;position:relative;overflow:hidden;padding:50px 64px 44px;display:flex;flex-direction:column;page-break-after:always;
    background:radial-gradient(900px 700px at 100% 0%,rgba(91,120,232,.35),transparent 60%),radial-gradient(800px 700px at 0% 100%,rgba(255,212,59,.12),transparent 60%),linear-gradient(160deg,var(--bg1),var(--bg2))}
  .slide.s2{background:radial-gradient(900px 700px at 0% 0%,rgba(255,212,59,.16),transparent 60%),radial-gradient(900px 800px at 100% 100%,rgba(91,120,232,.38),transparent 60%),linear-gradient(200deg,var(--bg1),#1b1747)}
  .slide.s3{background:radial-gradient(1000px 800px at 100% 0%,rgba(141,162,244,.30),transparent 60%),radial-gradient(800px 700px at 0% 100%,rgba(91,120,232,.30),transparent 60%),linear-gradient(170deg,#0d1024,#17214f)}
  header{display:flex;align-items:center;justify-content:space-between}
  .brand{display:flex;align-items:center;gap:16px;font-weight:700;font-size:30px;letter-spacing:-.3px}
  .brand img{width:62px;height:62px}
  .pill{font-weight:600;font-size:22px;color:var(--mut);border:1.5px solid var(--line);border-radius:999px;padding:8px 22px}
  .pill b{color:var(--yel)}
  .kicker{margin-top:30px;font-size:22px;font-weight:700;letter-spacing:.18em;text-transform:uppercase;color:var(--yel)}
  h1{margin-top:10px;font-size:70px;line-height:1.03;font-weight:800;letter-spacing:-2.5px}
  h1 em{font-style:normal;background:linear-gradient(180deg,transparent 58%,rgba(255,212,59,.85) 58% 92%,transparent 92%);padding:0 6px;margin:0 -6px;color:#fff}
  .lede{margin-top:14px;font-size:28px;line-height:1.32;color:var(--mut);max-width:960px}
  .flow{margin-top:28px;position:relative;flex:1;display:flex;flex-direction:column;gap:16px;justify-content:space-between}
  .flow:before{content:"";position:absolute;left:46px;top:36px;bottom:36px;width:3px;background:linear-gradient(var(--yel),var(--ind) 40%,var(--ind2));opacity:.75;border-radius:3px}
  .step{position:relative;display:flex;gap:24px;align-items:center;background:var(--card);border:1.5px solid var(--line);border-radius:28px;padding:16px 24px 16px 20px;flex:1}
  .num{flex:none;width:58px;height:58px;border-radius:50%;display:grid;place-items:center;font-weight:800;font-size:28px;color:#10142e;background:var(--yel);box-shadow:0 0 0 8px rgba(13,16,36,.95),0 0 0 10px rgba(255,212,59,.35)}
  .step.blue .num{background:var(--ind2)}
  .body{flex:1}
  .step h3{font-size:36px;font-weight:700;letter-spacing:-.6px}
  .step p{margin-top:6px;font-size:25px;line-height:1.3;color:var(--mut)}
  .ic{flex:none;width:250px;height:139px;filter:drop-shadow(0 6px 14px rgba(0,0,0,.35))}
  .decision{background:linear-gradient(135deg,rgba(255,212,59,.18),rgba(255,212,59,.06));border-color:rgba(255,212,59,.55)}
  .chips{display:flex;gap:10px;margin-top:12px;flex-wrap:wrap}
  .chip{font-weight:800;font-size:18px;letter-spacing:.06em;border-radius:999px;padding:6px 14px;color:#10142e}
  .c1{background:var(--red);color:#fff}.c2{background:#f6865b}.c3{background:var(--amb)}.c4{background:var(--yel)}
  footer{margin-top:20px;display:flex;justify-content:space-between;align-items:center;font-size:21px;color:var(--mut)}
  footer .stack{font-family:"JetBrains Mono",monospace;font-size:19px}
  .next{color:var(--yel);font-weight:700;font-size:23px}
  /* diagram parts */
  .ic .fi{fill:#5b78e8}.ic .fl{fill:#8da2f4}.ic .fy{fill:#ffd43b}.ic .fw{fill:#eef1ff}.ic .ink{fill:#1f2a6b}.ic .pupil{fill:#1f2a6b}.ic .fyfill{fill:#ffd43b}
  .ic .so{stroke:#8da2f4;stroke-width:5;fill:none;stroke-linecap:round;stroke-linejoin:round}
  .ic .sy{stroke:#ffd43b;stroke-width:6;fill:none;stroke-linecap:round;stroke-linejoin:round}.ic .sy.thin{stroke-width:4.5}
  .ic .sink{stroke:#1f2a6b;stroke-width:6;fill:none;stroke-linecap:round;stroke-linejoin:round}
  .ic .dash{stroke:#8da2f4;stroke-width:3;stroke-dasharray:4 5}
  .ic .chipbox{fill:rgba(255,212,59,.16);stroke:rgba(255,212,59,.6);stroke-width:2}
  .ic .mono{font:700 17px "JetBrains Mono",monospace;fill:#eef1ff;text-anchor:middle}.ic .mono.s{font-size:13px;fill:#ffd43b}.ic .ink2{fill:#1f2a6b}
  .ic .qmark{font:800 54px Inter,sans-serif;fill:#1f2a6b;text-anchor:middle}
"""

HEAD = """<!doctype html>
<html><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@500;700&display=swap" rel="stylesheet">
<style>""" + CSS + "</style></head><body>"

html = HEAD + "".join(slide_html(i, s) for i, s in enumerate(SLIDES, start=1)) + "\n</body></html>\n"
(HERE / "slides.html").write_text(html)
print("slides.html written")
