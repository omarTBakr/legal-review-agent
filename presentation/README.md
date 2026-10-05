# Presentation: the overall flow

Three slides for a LinkedIn carousel (1080×1350, the 4:5 portrait format), on a white
background in the logo's indigo and yellow, following the project from uploading a PDF to chatting
with the model about its risks.

| File | What it is |
| --- | --- |
| `slide-1.png` | From a PDF to a risk review: upload, check and store, start the workflow, read the pages |
| `slide-2.png` | Verified, then a human in the loop: quotes checked, the merged review, the question, the stored advice |
| `slide-3.png` | Read it, then chat about the risks: results and exports, typed or spoken questions, answers from the evidence, read aloud |
| `overall-flow.pdf` | the same three slides as one document, which LinkedIn shows as a swipeable carousel |
| `build_slides.py` | the content: each stage's one-line text and its small diagram, written to `slides.html` |
| `slides.html` | what `build_slides.py` writes: all three slides as one page |
| `render.py` | renders `slides.html` to the PNGs and the PDF |

Each stage is a short line with a small diagram beside it, so the flow can be followed from the pictures alone.

```bash
python3 presentation/build_slides.py                      # edit the text or a diagram, then
uv run --with playwright python presentation/render.py   # rebuild the PNGs and the PDF (needs Google Chrome)
```

The page loads its fonts (Inter and JetBrains Mono) from Google Fonts, so it
needs a network connection to look the same; offline it falls back to the system
font.
