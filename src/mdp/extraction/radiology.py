"""Plain-language explanation of a WRITTEN radiology report (X-ray, MRI, CT, ultrasound).

What this does: reads the text a radiologist wrote, finds the sections, and explains the medical
words in it using a fixed glossary. It says whether the report calls a finding present, absent or
possible, and repeats what the report itself recommends.

What this does NOT do, and cannot do:
  * It does not look at pictures. An X-ray or MRI image is never interpreted here.
  * It does not diagnose, rank severity, or add a finding the report does not state.
  * The glossary explains words in general terms; what a finding means for this patient is the
    clinician's call.

Every answer carries that limit. Unknown medical words are left unexplained rather than guessed.
"""

from __future__ import annotations

import re

from .context import AFFIRMED, NEGATED, assess

LIMITS = [
    "This explains the words in a written report. It does not look at the scan images and is not a diagnosis.",
    "The explanations are general. Only the treating doctor can say what a finding means for this patient.",
    "Words the glossary does not know are left unexplained, never guessed.",
]

MODALITIES = [
    ("MRI", r"\bMRI\b|magnetic resonance"),
    ("CT scan", r"\bCT\b|\bCECT\b|\bHRCT\b|computed tomograph|\bcat scan\b"),
    ("Ultrasound", r"ultraso|sonograph|\bUSG\b|\bsonogram\b"),
    ("X-ray", r"x[- ]?ray|radiograph|\bCXR\b|\bPA view\b|\bAP view\b"),
]
REGIONS = [
    ("chest", r"\bchest\b|\blungs?\b|thorax|thoracic|\bCXR\b|cardiac"),
    ("brain / head", r"\bbrain\b|\bhead\b|cranial|\bskull\b|cerebr"),
    ("spine", r"\bspine\b|lumbar|cervical|lumbosacral|sacr(?:al|um)|dorsal spine"),
    ("knee", r"\bknee\b|meniscus|cruciate"),
    ("shoulder", r"\bshoulder\b|rotator cuff"),
    ("hip / pelvis", r"\bhip\b|\bpelvi[cs]\b"),
    ("abdomen", r"abdom|\bliver\b|hepatic|gall ?bladder|\bkidney|\brenal\b|pancrea|spleen"),
    ("hand / wrist", r"\bwrist\b|\bhand\b|\bfinger"),
    ("foot / ankle", r"\bankle\b|\bfoot\b|\bheel\b"),
    ("neck", r"\bneck\b|\bthyroid\b"),
]

# (id, pattern, plain-language meaning)
GLOSSARY: list[tuple[str, str, str]] = [
    # chest
    ("consolidation", r"consolidation", "An area of lung that looks solid instead of airy, usually because the air spaces are filled with fluid or inflammation. A common cause is infection."),
    ("pleural effusion", r"pleural effusions?|\beffusions?\b", "Fluid collected in the space around the lung or in a joint."),
    ("pneumothorax", r"pneumothorax", "Air in the space between the lung and the chest wall, which can make the lung partly collapse."),
    ("opacity", r"opacit(?:y|ies)|infiltrates?|haziness", "A whiter patch on the image where something denser than normal air or tissue is. It describes how it looks, not the cause."),
    ("atelectasis", r"atelectasis|collapse", "Part of the lung that is not fully expanded."),
    ("cardiomegaly", r"cardiomegaly|enlarged heart|heart (?:is )?enlarged|cardiothoracic ratio (?:is )?increased", "The heart shadow looks larger than expected."),
    ("nodule", r"nodules?|nodular", "A small rounded spot. Many are harmless, so reports usually say whether to re-check it."),
    ("mass", r"\bmass(?:es)?\b|space[- ]occupying lesion|\bSOL\b", "A lump or growth of tissue. The report cannot say what kind it is without further tests."),
    ("lesion", r"\blesions?\b", "An area where the tissue looks different from its surroundings. The word describes appearance only."),
    ("calcification", r"calcifications?|calcified", "A small deposit of calcium. Often old and harmless, but it depends on where it is."),
    ("emphysema", r"emphysema|hyperinflation|hyperinflated", "The lungs hold more air than usual, a pattern seen with long-term lung conditions."),
    ("fibrosis", r"fibrosis|fibrotic|scarring", "Scar-like tissue."),
    ("costophrenic", r"blunting of (?:the )?(?:right |left |bilateral )?costophrenic|costophrenic angles? (?:is |are )?blunt(?:ed)?", "The sharp corner at the bottom of the lung looks rounded, which can mean a little fluid there."),
    ("mediastinum", r"mediastin(?:um|al)", "The middle part of the chest between the lungs, holding the heart and large vessels."),
    ("hilar", r"hil(?:ar|um)", "The area where the airways and blood vessels enter each lung."),
    # bones and joints
    ("fracture", r"fractures?|fractured", "A break in a bone."),
    ("dislocation", r"dislocations?|subluxation", "A joint whose bones are out of their normal position."),
    ("degenerative", r"degenerative|osteoarthrit(?:is|ic)|spondylosis|osteophytes?", "Wear-and-tear changes in joints or the spine, common with age."),
    ("joint space", r"(?:narrowing|reduction|loss) of (?:the )?joint space|joint space narrowing", "The cushion (cartilage) between two bones looks thinner than normal."),
    ("osteopenia", r"osteopeni[ac]|osteoporo(?:sis|tic)|reduced bone density", "Bones that look less dense than normal, which makes them more likely to break."),
    ("sclerosis", r"sclerosis|sclerotic", "Bone or tissue that looks denser or harder than normal."),
    ("lytic", r"lytic|bone destruction", "An area where bone looks eaten away. The cause needs more tests."),
    ("tear", r"\btears?\b|\btorn\b|\brupture[ds]?\b", "A rip or break in a muscle, tendon, ligament or cartilage."),
    ("meniscus", r"menisc(?:al|us)(?: tear)?", "The C-shaped cushion in the knee."),
    ("ligament", r"ligament|\bACL\b|\bPCL\b|cruciate", "A band of tissue that holds bones together at a joint."),
    ("tendon", r"tendinopathy|tendinitis|tendonitis|rotator cuff", "Irritation or wear of the cord that joins a muscle to a bone."),
    ("bursitis", r"bursitis", "Inflammation of a small fluid sac that cushions a joint."),
    ("synovitis", r"synovitis", "Inflammation of the lining of a joint."),
    # spine
    ("disc bulge", r"disc (?:bulges?|protrusions?|herniations?|extrusions?)|bulging disc|herniated disc|disc prolapse|\bPIVD\b", "A spinal disc (the cushion between back bones) pushing outward. It may or may not press on a nerve."),
    ("stenosis", r"stenosis|canal narrowing|narrowing of (?:the )?(?:spinal )?canal|foraminal narrowing", "A narrowed passage, for example the space for the spinal cord or nerves."),
    ("nerve root", r"nerve root (?:compression|impingement|compromise)|radiculopathy", "A spinal nerve being squeezed or irritated where it leaves the spine."),
    ("listhesis", r"listhesis", "One back bone slipped forward over the one below."),
    ("lordosis", r"loss of (?:normal )?(?:cervical |lumbar )?lordosis|straightening of (?:the )?(?:cervical |lumbar )?spine", "The normal curve of the spine looks flattened, often seen with muscle spasm."),
    # brain / MRI
    ("hyperintense", r"hyperintens(?:e|ity|ities)|high signal|T2 (?:bright|signal)", "A brighter area on an MRI image. It shows where tissue differs from normal; the cause comes from the whole picture."),
    ("hypointense", r"hypointens(?:e|ity|ities)|low signal", "A darker area on an MRI image."),
    ("enhancement", r"enhanc(?:ement|ing)", "An area that lights up after contrast dye was given."),
    ("white matter", r"white matter (?:lesions?|changes?|hyperintens\w+)|periventricular", "Small bright spots in the brain's connecting fibres. They are common with ageing and with blood-pressure or migraine history."),
    ("infarct", r"infarcts?|infarction|ischemi[ac]|ischaemi[ac]", "Tissue that has been short of blood supply."),
    ("haemorrhage", r"h(?:a)?emorrhage|hematoma|haematoma|bleed(?:ing)?", "Bleeding inside the body, for example in the brain or in a joint. Where it is and how much matters, so the doctor explains the importance."),
    ("edema", r"o?edema", "Swelling from extra fluid in the tissue."),
    ("midline shift", r"midline shift", "The middle of the brain is pushed to one side, usually by swelling or a mass."),
    ("hydrocephalus", r"hydrocephalus|ventriculomegaly|dilated ventricles", "Enlarged fluid spaces in the brain."),
    ("atrophy", r"atrophy|atrophic|volume loss", "Tissue that has shrunk."),
    # abdomen / ultrasound
    ("hepatomegaly", r"hepatomegaly|enlarged liver", "The liver is larger than expected."),
    ("fatty liver", r"fatty liver|hepatic steatosis|steatosis|increased (?:hepatic )?echogenicity", "Extra fat in the liver."),
    ("gallstones", r"gall ?stones?|cholelithiasis|calculus|calculi|renal stones?", "Hard stones formed from minerals, in the gallbladder or kidney."),
    ("hydronephrosis", r"hydronephrosis|pelvicalyceal dilat\w+", "The kidney's drainage area looks swollen, often because urine flow is blocked."),
    ("cyst", r"\bcysts?\b|cystic", "A fluid-filled sac. Most simple cysts are harmless."),
    ("lymph nodes", r"lymphadenopathy|enlarged (?:lymph )?nodes?", "Lymph nodes (small immune glands) that look bigger than usual."),
    ("ascites", r"ascites|free fluid", "Fluid inside the abdomen."),
    # general words in reports
    ("contrast", r"\bcontrast\b|gadolinium", "A dye given to make some tissues show up more clearly."),
    ("bilateral", r"bilateral(?:ly)?", "On both sides."),
    ("unilateral", r"unilateral", "On one side only."),
]
# OCR often drops spaces ("discbulge"), so a space in a pattern may also be nothing
_COMPILED = [(k, re.compile(p.replace(" ?", r"\s*").replace(" ", r"\s*"), re.I), plain) for k, p, plain in GLOSSARY]

_HEAD = re.compile(
    r"^[ \t]*(?P<h>technique|procedure|clinical (?:history|indication|information|details)|history|indication|"
    r"comparison|findings?|impressions?|conclusions?|opinion|advice|recommendations?|report)[ \t]*[:\-][ \t]*(?P<rest>.*)$", re.I)
_KEY = {"technique": "technique", "procedure": "technique", "comparison": "comparison",
        "finding": "findings", "findings": "findings", "impression": "impression", "impressions": "impression",
        "conclusion": "impression", "conclusions": "impression", "opinion": "impression",
        "advice": "advice", "recommendation": "advice", "recommendations": "advice", "report": "findings"}
_REASSURING = re.compile(
    r"\b(?:unremarkable|within normal limits|normal (?:study|chest|appearance)|no acute\b[^.\n]*|"
    r"no (?:significant|focal|obvious|definite) (?:abnormality|abnormalities)|appears normal|are normal|is normal)", re.I)
_ADVICE = re.compile(r"(?:recommend\w*|advis\w+|suggest\w*|correlat\w+|follow[- ]?up|further\s*(?:evaluation|imaging|assessment)|"
                     r"biops\w+|repeat\s*(?:scan|imaging|study)|consult\w*)", re.I)
_NORMAL_AFTER = re.compile(r"\W*(?:\w+\W+){0,3}?(?:intact|normal|unremarkable|preserved|clear|patent|maintained)\b", re.I)
_URGENT = re.compile(r"\b(?:urgent(?:ly)?|critical|emergen(?:t|cy)|immediate(?:ly)?|stat)\b", re.I)


_COMPACT = {"MRI": ("mri", "magneticresonance"), "CT scan": ("ctscan", "ctchest", "ctabdomen", "ctbrain", "computedtomograph"),
            "Ultrasound": ("ultrasound", "sonograph", "usgabdomen"), "X-ray": ("xray", "radiograph", "cxr"),
            "chest": ("chest", "thorax"), "brain / head": ("brain", "headct", "skull"),
            "spine": ("spine", "lumbar", "cervicalspine", "lumbosacral"), "knee": ("knee",), "shoulder": ("shoulder",),
            "hip / pelvis": ("pelvis", "hipjoint"), "abdomen": ("abdomen",)}


def _pick(patterns, text: str) -> list[str]:
    found = [name for name, pat in patterns if re.search(pat, text, re.I)]
    if not found:
        # the heading of a scanned report may have lost its spaces ("MRILUMBARSPINE")
        head = re.sub(r"[^a-z]", "", text[:400].lower())
        found = [name for name, _ in patterns if any(w in head for w in _COMPACT.get(name, ()))]
    return found


def _sections(text: str) -> dict[str, str]:
    out: dict[str, list[str]] = {}
    cur = "preamble"
    for line in text.splitlines():
        m = _HEAD.match(line)
        if m:
            cur = _KEY[m["h"].lower()] if m["h"].lower() in _KEY else (
                "history" if "history" in m["h"].lower() or "indication" in m["h"].lower() or "clinical" in m["h"].lower() else "other")
            if m["rest"].strip():
                out.setdefault(cur, []).append(m["rest"].strip())
            else:
                out.setdefault(cur, [])
            continue
        if line.strip():
            out.setdefault(cur, []).append(line.strip())
    return {k: " ".join(v) for k, v in out.items() if v}


def _sentences(block: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<!\d)\.(?=\s|$|[A-Z])|;|\n", block) if len(s.strip()) > 3]


def explain_report(text: str) -> dict:
    """Explain a written radiology report. `text` should already be de-identified."""
    modalities = _pick(MODALITIES, text)
    regions = _pick(REGIONS, text)
    sections = _sections(text)
    has_core = "findings" in sections or "impression" in sections
    if not modalities and not has_core:
        return {"is_radiology_report": False, "limits": LIMITS,
                "message": ("This does not look like a written radiology report: no scan type and no "
                            "Findings or Impression section were found. If the file is a picture of a scan, "
                            "the picture itself is not interpreted here.")}
    body = " ".join(sections.get(k, "") for k in ("findings", "impression") if k in sections) or text
    base = text.find(body[:60]) if body[:60] in text else 0
    findings: list[dict] = []
    seen: set[tuple] = set()
    for sent in _sentences(body):
        for key, pat, plain in _COMPILED:
            for m in pat.finditer(sent):
                ctx = assess(sent, m.start(), m.end())
                if ctx.family:
                    continue
                status = {AFFIRMED: "reported", NEGATED: "reported absent"}.get(ctx.status, "reported as possible")
                if ctx.historical and status == "reported":
                    status = "reported as previous"
                if status == "reported" and _NORMAL_AFTER.match(sent[m.end():m.end() + 45]):
                    status = "reported normal"          # e.g. "the ligament is intact"
                sig = (key, status)           # explain each term once; the first sentence is shown
                if sig in seen:
                    continue
                seen.add(sig)
                findings.append({"term": m.group(0), "meaning": plain, "status": status, "sentence": sent})
                break
    reassuring = []
    for sent in _sentences(body):
        if _REASSURING.search(sent) and not any(f["sentence"] == sent and f["status"] != "reported absent" for f in findings):
            reassuring.append(sent)
    advice = [s for s in _sentences(body + ". " + sections.get("advice", "")) if _ADVICE.search(s)]
    urgent = sorted({m.group(0).lower() for m in _URGENT.finditer(body) if assess(body, m.start(), m.end()).status == AFFIRMED})
    unexplained = not findings
    return {
        "is_radiology_report": True,
        "modality": modalities,
        "body_region": regions,
        "sections": {k: sections[k] for k in ("history", "technique", "comparison", "findings", "impression", "advice") if k in sections},
        "findings_explained": findings,
        "normal_statements": reassuring,
        "report_advice": list(dict.fromkeys(advice)),
        "urgent_words": urgent,
        "no_known_terms": unexplained,
        "limits": LIMITS,
    }
