"""Own OCR on roman type (Antiqua) and other languages: a quick synthetic check (2026-12-08, reports/ocr_calibration.md).

    uv run python scripts/ocr_roman_check.py "frk+deu,deu,frk+deu+fra+lat,frk+deu+Latin"

Renders a short translator's preface in German, French, Latin and English in two roman fonts (blurred, rotated 0.6°,
speckled), runs Tesseract with each language set and prints letter accuracy (lower case, word characters, accents
kept). Modern fonts are easier than 18th-century Antiqua: an upper bound, not a calibration. Images in
cache/ocr_calibration/roman/ (git-ignored).
"""
from pathlib import Path

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA

OUT = DATA / "cache" / "ocr_calibration" / "roman"
OUT.mkdir(parents=True, exist_ok=True)
import random
import re
import subprocess
import sys
import unicodedata

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from rapidfuzz.distance import Levenshtein

random.seed(1)
T = {
"de": "Vorrede des Uebersetzers. Ich übergebe hiermit dem Publikum eine Uebersetzung eines Werkes, welches in seinem Vaterlande mit so vielem Beyfall aufgenommen worden ist, daß ich glaubte, unsere Landsleute würden es nicht ungern in ihrer Muttersprache lesen. Ich habe mich bemühet, den Sinn des Verfassers treu wiederzugeben, ohne doch der deutschen Sprache Gewalt anzuthun. Wo ich von dem Original abgewichen bin, habe ich es in den Anmerkungen angezeigt.",
"fr": "Avertissement du traducteur. On a cru rendre service au public en lui présentant la traduction d'un ouvrage qui a été reçu avec tant d'applaudissement dans sa patrie. Le traducteur s'est efforcé de rendre fidèlement le sens de l'auteur, sans faire violence à la langue françoise; et lorsqu'il s'est écarté de l'original, il en a averti le lecteur dans les notes.",
"la": "Praefatio interpretis. Lectori benevolo salutem. Opus hoc, quod in patria sua tanto plausu exceptum est, nostris hominibus latine reddere conatus sum, ut sensum auctoris fideliter exprimerem, neque tamen linguae latinae vim inferrem. Quae ab exemplari mutavi, in notis indicavi. Vale et fave.",
"en": "The translator's preface. The following work having been received with so much applause in its own country, the translator flattered himself that it would not be unacceptable to the English reader. He has endeavoured to render the sense of the author faithfully, and where he has departed from the original, he has noted it.",
}
FONTS = {"serif": "/usr/share/fonts/truetype/freefont/FreeSerif.ttf", "lib": "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf"}
def render(text, font, out):
    W=1200; f=ImageFont.truetype(font, 34); img=Image.new("L",(W,1700),235); d=ImageDraw.Draw(img)
    words=text.split(); lines=[]; cur=""
    for w in words:
        t=(cur+" "+w).strip()
        if d.textlength(t,font=f)>W-160: lines.append(cur); cur=w
        else: cur=t
    lines.append(cur); y=120
    for l in lines: d.text((80,y),l,font=f,fill=30); y+=50
    img=img.rotate(0.6,fillcolor=235).filter(ImageFilter.GaussianBlur(1.1))
    px=img.load()
    for _ in range(25000):
        x,y_=random.randrange(W),random.randrange(1700); px[x,y_]=random.choice([60,200])
    img.save(out)
def norm(t): t=unicodedata.normalize("NFC",t).lower(); return re.sub(r"[^\w]","",t)
langs=sys.argv[1].split(",")
for fn,font in FONTS.items():
  for k,t in T.items():
    p=str(OUT / f"{k}_{fn}.png"); render(t,font,p)
    row=[]
    for L in langs:
        o=subprocess.run(["tesseract",p,"-","-l",L],capture_output=True,text=True,check=False).stdout
        acc=1-Levenshtein.distance(norm(o),norm(t))/len(norm(t)); row.append(f"{L}={acc:.3f}")
    print(k,fn," ".join(row))
