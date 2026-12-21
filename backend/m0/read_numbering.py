import sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
from pptx import Presentation
from pptx.util import Inches, Pt

PPTX = r"D:\Code-Shepherd\presentation\kms_presentation_v2(수정중).pptx"
prs = Presentation(PPTX)

print(f"Total slides: {len(prs.slides)}\n")
print("="*60)

for i, slide in enumerate(prs.slides):
    texts = []
    for shape in slide.shapes:
        if shape.has_text_frame:
            for para in shape.text_frame.paragraphs:
                t = para.text.strip()
                if t:
                    texts.append(t)
    print(f"\n[Slide {i+1}]")
    for t in texts[:25]:   # At most 25 lines
        print(f"  {repr(t)}")
    if len(texts) > 25:
        print(f"  ... +{len(texts)-25} more lines")
