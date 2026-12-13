"""Generate synthetic workers' compensation case files with answer keys.

Every person, clinic, claim number and date here is made up. Each page is stamped
SYNTHETIC. Some pages are rendered as noisy, slightly rotated images with no text layer,
to stand in for scanned faxes.

    uv run python scripts/make_synthetic.py            # writes samples/cases + samples/labels
"""

from __future__ import annotations

import io
import json
import random
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

OUT = Path(__file__).resolve().parent.parent / "samples"
W, H = LETTER


@dataclass
class Med:
    name: str
    dose: str | None
    frequency: str | None
    start_date: str | None  # YYYY-MM-DD
    prescriber: str | None
    status: str = "active"
    pages: list[int] = field(default_factory=list)  # filled while rendering


@dataclass
class Page:
    kind: str  # request | progress | pharmacy | letter
    title: str
    lines: list[str | tuple[str, Med]]  # plain line, or (line, med it mentions)
    scanned: bool = False


@dataclass
class Case:
    case_id: str
    patient: str
    dob: str
    claim: str
    employer: str
    clinic: str
    pages: list[Page]
    meds: list[Med]


def us(d: str) -> str:
    y, m, dd = d.split("-")
    return f"{m}/{dd}/{y}"


def long_date(d: str) -> str:
    import calendar

    y, m, dd = d.split("-")
    return f"{calendar.month_name[int(m)]} {int(dd)}, {y}"


# ---------------------------------------------------------------------------------------
# Case definitions. Label truth comes from these Med objects, so text and labels agree.
# ---------------------------------------------------------------------------------------


def case_001() -> Case:
    raman = "Priya Raman, MD"
    ibu = Med("Ibuprofen", "800 mg", "three times daily", "2026-03-02", raman)
    cyc = Med("Cyclobenzaprine", "10 mg", "at bedtime", "2026-03-02", raman)
    tram = Med("Tramadol", "50 mg", "every 6 hours as needed", "2026-02-20", "Marcus Bell, PA-C", status="discontinued")
    pages = [
        Page("request", "REQUEST FOR AUTHORIZATION - TREATMENT", [
            "Date of request: 03/16/2026",
            "Requesting physician: Priya Raman, MD (Occupational Medicine)",
            "Diagnosis: Lumbar strain (S39.012A), date of injury 02/18/2026",
            "",
            "Treatment requested:",
            "1. Physical therapy, 2 times per week for 6 weeks (12 visits).",
            ("2. Continue Ibuprofen 800 mg by mouth three times daily with food.", ibu),
            "",
            "Clinical rationale: Pain 6/10, improving. Patient is on modified duty.",
        ]),
        Page("progress", "PROGRESS NOTE", [
            "Visit date: 03/02/2026        Provider: Priya Raman, MD",
            "Subjective: Low back pain after lifting a pallet at work on 02/18/2026.",
            "Pain radiates to right buttock. No numbness or weakness.",
            "",
            "Medications:",
            ("- Tramadol 50 mg every 6 hours as needed - stopped today, caused nausea", tram),
            ("  (originally started 02/20/2026 by Marcus Bell, PA-C, urgent care).", None),
            ("- Start Ibuprofen 800 mg three times daily with food.", ibu),
            ("- Start Cyclobenzaprine 10 mg at bedtime for muscle spasm.", cyc),
            "",
            "Plan: Modified duty, no lifting over 15 lb. Return in 2 weeks.",
        ]),
        Page("pharmacy", "PHARMACY DISPENSING RECORD", [
            "Pharmacy: Harbor Lane Pharmacy #212 (synthetic)",
            "Rx      Drug / strength           Sig                  Filled      Prescriber",
            ("100411  Ibuprofen 800 mg tab      1 tab TID w/ food    03/02/2026  P. Raman MD", ibu),
            ("100412  Cyclobenzaprine 10 mg tab 1 tab at bedtime     03/02/2026  P. Raman MD", cyc),
            ("099870  Tramadol 50 mg tab        1 tab q6h PRN pain   02/20/2026  M. Bell PA-C", tram),
        ]),
        Page("letter", "WORK STATUS", [
            "Patient may return to modified duty on 03/03/2026.",
            "Restrictions: no lifting over 15 lb, no repetitive bending, sit/stand as needed.",
            "Next evaluation: 03/16/2026.",
            "Signed: Priya Raman, MD",
        ]),
    ]
    return Case("case_001", "Jordan Q. Sample", "1984-07-11", "WC-26-000101", "Northgate Freight (synthetic)",
                "Eastside Occupational Health (synthetic)", pages, [ibu, cyc, tram])


def case_002() -> Case:
    okafor = "Daniel Okafor, MD"
    oxy = Med("Oxycodone", "10 mg", "every 4 hours as needed", "2026-04-08", okafor)
    nap = Med("Naproxen", "500 mg", "twice daily", "2026-04-08", okafor)
    ibu = Med("Ibuprofen", "600 mg", "four times daily", "2026-03-30", "Lena Fischer, NP")
    alp = Med("Alprazolam", "0.5 mg", "at bedtime", "2025-11-14", "Ruth Adeyemi, MD")
    gaba = Med("Gabapentin", "300 mg", "three times daily", "2026-04-08", okafor)
    pages = [
        Page("request", "REQUEST FOR AUTHORIZATION", [
            "Date: 04/22/2026     Physician: Daniel Okafor, MD, Orthopedics",
            "Diagnosis: Right rotator cuff tear (M75.121), injury date 03/27/2026",
            "",
            "Requested:",
            ("A. Oxycodone 10 mg tablet, 1 tablet every 4 hours as needed for pain, #180 (30 days).", oxy),
            "B. MRI right shoulder without contrast.",
            "",
            "Rationale: Severe pain limiting sleep. Surgical consult pending MRI.",
        ]),
        Page("progress", "ORTHOPEDIC CONSULTATION", [
            "Date of service: 04/08/2026",
            "History: Fell from a ladder at work 03/27/2026, landed on right shoulder.",
            "Seen at urgent care 03/30/2026 by Lena Fischer, NP.",
            "",
            "Current medications reported by patient:",
            ("  * Ibuprofen 600 mg four times daily (from urgent care, started 03/30/2026)", ibu),
            ("  * Alprazolam 0.5 mg at bedtime - from PCP Ruth Adeyemi, MD since 11/14/2025", alp),
            "",
            "Plan today:",
            ("  * Begin Oxycodone 10 mg every 4 hours as needed for severe pain.", oxy),
            ("  * Begin Naproxen 500 mg twice daily.", nap),
            ("  * Begin Gabapentin 300 mg three times daily for nerve pain.", gaba),
            "  * Sling for comfort. MRI requested.",
        ]),
        Page("letter", "PATIENT QUESTIONNAIRE", [
            "Pain today (0-10): 8",
            "Sleep: wakes 3-4 times per night due to shoulder pain.",
            "Patient states he still takes the urgent care ibuprofen along with the new pills.",
        ]),
        Page("pharmacy", "PHARMACY PROFILE (LAST 90 DAYS)", [
            "Drug                         Qty   Days  Directions            Date        Prescriber",
            ("Alprazolam 0.5 mg            30    30    1 at bedtime          04/01/2026  R. Adeyemi MD", alp),
            ("Ibuprofen 600 mg             120   30    1 four times daily    03/30/2026  L. Fischer NP", ibu),
            ("Oxycodone HCl 10 mg          180   30    1 q4h prn pain        04/08/2026  D. Okafor MD", oxy),
            ("Naproxen 500 mg              60    30    1 twice daily         04/08/2026  D. Okafor MD", nap),
            ("Gabapentin 300 mg            90    30    1 three times daily   04/08/2026  D. Okafor MD", gaba),
        ]),
    ]
    return Case("case_002", "Alex R. Example", "1979-02-03", "WC-26-000202", "Summit Roofing (synthetic)",
                "Bayview Orthopedics (synthetic)", pages, [oxy, nap, ibu, alp, gaba])


def case_003() -> Case:
    chen = "Wei Chen, DO"
    hyd = Med("Hydrocodone/acetaminophen", "10 mg/325 mg", "every 6 hours as needed", "2026-05-04", chen)
    mel = Med("Meloxicam", "15 mg", "once daily", "2026-05-04", chen)
    tiz = Med("Tizanidine", "4 mg", "every 8 hours as needed", "2026-05-04", chen)
    gaba_lo = Med("Gabapentin", "300 mg", "three times daily", "2026-05-04", chen, status="discontinued")
    gaba_hi = Med("Gabapentin", "600 mg", "three times daily", "2026-05-25", chen)
    pages = [
        Page("request", "REQUEST FOR AUTHORIZATION", [
            "Request date: 05/26/2026    Provider: Wei Chen, DO (Physical Medicine)",
            "Diagnosis: Left knee medial meniscus tear (S83.242A), DOI 04/29/2026",
            "",
            "Treatment requested:",
            ("1) Gabapentin 600 mg three times daily (dose increase), 90 day supply.", gaba_hi),
            "2) Left knee arthroscopy consult.",
        ]),
        Page("progress", "INITIAL EVALUATION (FAXED)", [
            "DOS: 05/04/2026   Wei Chen, DO",
            "Twisted left knee stepping off forklift 04/29/2026. Swelling, locking.",
            "Rx today:",
            ("- Hydrocodone/APAP 10/325 mg 1 tab every 6 hours as needed", hyd),
            ("- Meloxicam 15 mg once daily", mel),
            ("- Tizanidine 4 mg every 8 hours as needed for spasm", tiz),
            ("- Gabapentin 300 mg three times daily", gaba_lo),
            "Crutches, ice, elevate.",
        ], scanned=True),
        Page("progress", "FOLLOW-UP NOTE (FAXED)", [
            "DOS: 05/25/2026   Wei Chen, DO",
            "Still burning pain medial knee at night.",
            ("Gabapentin increased from 300 mg TID to 600 mg three times daily.", gaba_hi),
            ("Continue hydrocodone/APAP, meloxicam, tizanidine as before.", None),
            "MRI confirms medial meniscus tear.",
        ], scanned=True),
        Page("pharmacy", "PHARMACY CLAIMS HISTORY", [
            "Fill date   Medication                       Directions                 Prescriber",
            ("05/04/2026  Hydrocodone-APAP 10-325 mg tab   1 tab q6h prn pain         W. Chen DO", hyd),
            ("05/04/2026  Meloxicam 15 mg tab              1 tab once daily           W. Chen DO", mel),
            ("05/04/2026  Tizanidine 4 mg tab              1 tab q8h prn spasm        W. Chen DO", tiz),
            ("05/04/2026  Gabapentin 300 mg cap            1 cap three times daily    W. Chen DO", gaba_lo),
            ("05/25/2026  Gabapentin 600 mg tab            1 tab three times daily    W. Chen DO", gaba_hi),
        ]),
    ]
    return Case("case_003", "Sam T. Placeholder", "1991-10-22", "WC-26-000303", "Riverside Warehousing (synthetic)",
                "Midtown Spine & Joint (synthetic)", pages, [hyd, mel, tiz, gaba_lo, gaba_hi])


# ---------------------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------------------


def header_lines(case: Case, page: Page, n: int, total: int) -> list[str]:
    return [
        case.clinic,
        f"Patient: {case.patient}   DOB: {us(case.dob)}   Claim #: {case.claim}",
        f"Employer: {case.employer}",
    ]


def draw_typed(c: canvas.Canvas, case: Case, page: Page, n: int, total: int) -> None:
    c.setFont("Helvetica-Bold", 9)
    c.setFillGray(0.45)
    c.drawString(40, H - 30, "SYNTHETIC RECORD - NOT A REAL PATIENT - FOR SOFTWARE TESTING ONLY")
    c.setFillGray(0)
    y = H - 60
    for i, line in enumerate(header_lines(case, page, n, total)):
        c.setFont("Helvetica-Bold" if i == 0 else "Helvetica", 11 if i == 0 else 9)
        c.drawString(40, y, line)
        y -= 14
    c.line(40, y + 4, W - 40, y + 4)
    y -= 16
    c.setFont("Helvetica-Bold", 13)
    c.drawString(40, y, page.title)
    y -= 24
    mono = page.kind == "pharmacy"
    for item in page.lines:
        text = item[0] if isinstance(item, tuple) else item
        c.setFont("Courier" if mono else "Helvetica", 8 if mono else 10)
        c.drawString(40, y, text)
        y -= 13 if mono else 15
    c.setFont("Helvetica", 8)
    c.drawString(W / 2 - 20, 30, f"Page {n} of {total}")


def _font(size: int):
    for path in ("/System/Library/Fonts/Supplemental/Courier New.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def scanned_image(case: Case, page: Page, n: int, total: int, rng: random.Random) -> Image.Image:
    """Render a page like a faxed scan: grey noise, slight skew, blur. No text layer."""
    scale = 2  # 144 dpi
    img = Image.new("L", (int(W * scale), int(H * scale)), 250)
    d = ImageDraw.Draw(img)
    f_small, f_body, f_title = _font(18), _font(24), _font(30)
    y = 50
    d.text((70, y), "SYNTHETIC RECORD - NOT A REAL PATIENT", font=f_small, fill=110)
    y += 50
    for line in header_lines(case, page, n, total):
        d.text((70, y), line, font=f_small, fill=20)
        y += 30
    d.text((70, y), f"FAX  {rng.randint(200, 999)}-555-{rng.randint(1000, 9999)}  p.{n}", font=f_small, fill=60)
    y += 60
    d.text((70, y), page.title, font=f_title, fill=0)
    y += 70
    for item in page.lines:
        text = item[0] if isinstance(item, tuple) else item
        d.text((70 + rng.randint(-2, 2), y), text, font=f_body, fill=rng.randint(0, 40))
        y += 40
    d.text((img.width // 2 - 60, img.height - 70), f"Page {n} of {total}", font=f_small, fill=30)
    # Fax-style noise: speckles and a couple of streaks.
    px = img.load()
    for _ in range(9000):
        x, yy = rng.randrange(img.width), rng.randrange(img.height)
        px[x, yy] = rng.choice((0, 60, 120))
    for _ in range(2):
        sy = rng.randrange(img.height)
        d.line((0, sy, img.width, sy + rng.randint(-3, 3)), fill=170, width=2)
    img = img.rotate(rng.uniform(-1.4, 1.4), resample=Image.BICUBIC, expand=False, fillcolor=250)
    return img.filter(ImageFilter.GaussianBlur(0.6))


def render(case: Case, out_dir: Path, rng: random.Random) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{case.case_id}.pdf"
    c = canvas.Canvas(str(path), pagesize=LETTER, invariant=1)
    c.setTitle(f"Synthetic case {case.case_id}")
    total = len(case.pages)
    for n, page in enumerate(case.pages, start=1):
        for item in page.lines:
            if isinstance(item, tuple) and item[1] is not None and n not in item[1].pages:
                item[1].pages.append(n)
        if page.scanned:
            img = scanned_image(case, page, n, total, rng)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            buf.seek(0)
            c.drawImage(ImageReader(buf), 0, 0, width=W, height=H)
        else:
            draw_typed(c, case, page, n, total)
        c.showPage()
    c.save()
    return path


def label(case: Case) -> dict:
    return {
        "case_id": case.case_id,
        "source_file": f"{case.case_id}.pdf",
        "scanned_pages": [i + 1 for i, p in enumerate(case.pages) if p.scanned],
        "medications": [
            {
                "name": m.name,
                "dose": m.dose,
                "frequency": m.frequency,
                "start_date": m.start_date,
                "prescriber": m.prescriber,
                "status": m.status,
                "page": sorted(m.pages),
            }
            for m in case.meds
        ],
    }


def main() -> None:
    rng = random.Random(7)
    for build in (case_001, case_002, case_003):
        case = build()
        pdf = render(case, OUT / "cases", rng)
        lab = OUT / "labels" / f"{case.case_id}.json"
        lab.parent.mkdir(parents=True, exist_ok=True)
        lab.write_text(json.dumps(label(case), indent=2) + "\n")
        print(f"wrote {pdf.relative_to(OUT.parent)} and {lab.relative_to(OUT.parent)}")


if __name__ == "__main__":
    main()
