"""Cost scenarios for the German case: preface counts × coding model × coding design × transcription × checks.

Every per-preface coding cost is measured (reports/costs.csv, the M1 tuning runs: what OpenRouter actually billed);
everything else is marked as an assumption in the report. Writes reports/cost_scenarios.md; $0 (no model calls).

    uv run python -m scripts.cost_scenarios
"""
# ruff: noqa: ISC004
from __future__ import annotations

from pathlib import Path

import pandas as pd

import sys as _sys  # noqa: E402
from pathlib import Path as _Path  # noqa: E402
_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # also runnable as `python scripts/<name>.py`
from pipeline.paths import DATA as ROOT  # the data folder (pipeline.paths)
OUT = ROOT / "reports" / "cost_scenarios.md"

COUNTS = [6_000, 9_000, 12_000, 15_000, 19_000]          # German prefaces: low / … / middle / David's target / high
MODELS = {                                                # label: OpenRouter id (measured on the 99 tuning prefaces)
    "DeepSeek V4.1 Flash": "deepseek/deepseek-v4.1-flash",
    "GPT-5.6 Luna": "openai/gpt-5.6-luna",
    "Claude Haiku 5.5": "anthropic/claude-haiku-5.5",
    "Gemini 3.8 Flash": "google/gemini-3.8-flash",
    "Mistral Large 4": "mistralai/mistral-large-4-0",
    "Claude Sonnet 5.5": "anthropic/claude-sonnet-5.5",
    "Claude Opus 5.5": "anthropic/claude-opus-5.5",
}
DISAGREE = 0.30          # assumed share of prefaces on which two coders differ on at least one code
PAGES_PER_SET = 9.3      # VD18: 36,257 pages / 3,913 sets (reports/tp_texts_vd18.md)
TRANSCRIBE = {           # $ a page for a vision model's transcription: ASSUMED, to be measured on 100 pages
    "none (library OCR as is)": 0.0, "flash-class vision model": 0.003, "mid-class": 0.015, "top-class": 0.03}
DATA = {"low": 70, "expected": 135, "high": 225}          # data work still to come (reports/cost_projection.md)
DEV = {"low": 60, "expected": 100, "high": 200}           # tuning, codebook v1, held-out run
QUALITY = {  # agreement with David's v0 codes (b=1) and mean kappa: tuning set (99) where run, else screening sample (20)
    "DeepSeek V4.1 Flash": "67%, κ 0.36 (20)", "GPT-5.6 Luna": "58%, κ 0.26 (20)", "Claude Haiku 5.5": "76%, κ 0.40 (99)",
    "Gemini 3.8 Flash": "75%, κ 0.43 (99)", "Mistral Large 4": "74%, κ 0.42 (20)", "Claude Sonnet 5.5": "79%, κ 0.47 (99)",
    "Claude Opus 5.5": "76%, κ 0.45 (20)"}
HUMAN = {"none": 0, "second coder on 250 prefaces (≈ 85 h at $20–25)": 2_000}


def measured() -> pd.DataFrame:
    """$ a preface on the 98–99 tuning prefaces, all models on one basis. Haiku, Sonnet and Gemini Flash were run on the
    whole tuning set; the others only on the 19-preface screening sample (shorter prefaces). Those are scaled by
    Sonnet's ratio between the two (same tokenizer as Opus; on the same 19 prefaces Opus cost exactly 2× Sonnet)."""
    c = pd.read_csv(ROOT / "reports" / "costs.csv")
    c = c[(c.stage == "code_m1") & (c.n_items > 0) & (c.cost_usd > 0)]
    tune = c[c.notes.str.contains(r"items \(tune\), text v1,", regex=True)]
    screen = c[c.notes.str.contains("(screen)", regex=False) & (c.prompt_version == "code_moves_v2")]
    agg = lambda d: d.groupby("model").agg(n=("n_items", "sum"), inp=("input_tokens", "sum"),
                                           out=("output_tokens", "sum"), cost=("cost_usd", "sum"))
    t, sc = agg(tune), agg(screen)
    t["basis"], sc["basis"] = "tuning set", "screening sample × scale"
    son = "anthropic/claude-sonnet-5.5"
    scale = (t.at[son, "cost"] / t.at[son, "n"]) / (sc.at[son, "cost"] / sc.at[son, "n"])
    rows = []
    for m in set(t.index) | set(sc.index):
        if m in t.index:
            r = t.loc[m].copy()
            r["per"] = r.cost / r.n
        else:
            r = sc.loc[m].copy()
            r["per"] = r.cost / r.n * scale
        r["screen_per"] = sc.at[m, "cost"] / sc.at[m, "n"] if m in sc.index else float("nan")
        rows.append(r.rename(m))
    out = pd.DataFrame(rows)
    out.attrs["scale"] = scale
    return out


def designs(per: dict[str, float]) -> dict[str, float]:
    """Cost per preface of each coding design, from the measured single-pass costs."""
    s, o, f, h = per["Claude Sonnet 5.5"], per["Claude Opus 5.5"], per["Gemini 3.8 Flash"], per["Claude Haiku 5.5"]
    return {
        "A. one pass, Haiku": h,
        "B. one pass, Sonnet": s,
        "C. one pass, Opus": o,
        "D. Sonnet × 3, majority (self-consistency)": 3 * s,
        f"E. Sonnet + Gemini Flash, Opus settles the ≈ {DISAGREE:.0%} they disagree on": s + f + DISAGREE * o,
        "F. Opus + Sonnet, a third (Gemini) settles disagreements": o + s + DISAGREE * f,
        "G. panel of three (Opus, Sonnet, Gemini), majority": o + s + f,
        "H. Opus × 3, majority": 3 * o,
    }


def money(x: float) -> str:
    return f"${x:,.0f}" if x >= 10 else f"${x:,.2f}"


def table(head: list[str], rows: list[list[str]]) -> list[str]:
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *["| " + " | ".join(r) + " |" for r in rows], ""]


def main() -> None:
    g = measured()
    per = {k: float(g.at[v, "per"]) for k, v in MODELS.items() if v in g.index}
    L = ["# Cost scenarios: the German case (2026-12-10)", "",
         "_`uv run python -m scripts.cost_scenarios`; per-preface coding costs are **measured** (what OpenRouter billed "
         "for the M1 tuning runs, `reports/costs.csv`); rows marked *assumed* are not. $0 to build._", "",
         "## 1. What one coded preface costs, by model (measured)", "",
         "One coding pass = the codebook and instructions (≈ 9,000 tokens, the same every time) + the preface's OCR text "
         "+ the model's answer (codes, evidence quotes, borderlines). The tuning prefaces average ≈ 2,400 words (median "
         "1,050); the corpus sets ≈ 1,700 (median 850–1,100), so the corpus will cost ≈ 20% less a preface than these figures (not applied below: a margin).", ""]
    rows = []
    for k, v in MODELS.items():
        if v not in g.index:
            continue
        r = g.loc[v]
        rows.append([k, r.basis, f"{r.inp / r.n:,.0f}", f"{r.out / r.n:,.0f}", f"${r.screen_per:.4f}",
                     f"**${r.per:.4f}**", money(r.per * 12_000), QUALITY.get(k, "")])
    L += table(["model", "measured on", "tokens in / preface", "tokens out / preface",
                "$ / preface, same 19 screening prefaces", "$ / preface, tuning basis", "× 12,000 prefaces",
                "agreement with v0 (prefaces)"], rows)
    L += [f"Models run only on the screening sample are scaled to the tuning set by Sonnet's ratio "
          f"(×{g.attrs['scale']:.2f}). Token counts are per model's own tokenizer.", ""]
    L += ["Token counts differ by model because each counts tokens its own way (old German OCR is costly in some). "
          "Opus and Mistral were measured on 21 prefaces only. Quality so far (tuning, v1 prompt): Haiku 76% agreement "
          "with your codes, κ 0.40; the stronger models are being compared in the D53 tuning.", "",
          "## 2. Coding designs: cost per preface and at five corpus sizes", "",
          "Quality grows with the number of independent readings and with the model; cost grows the same way. The 'Sonnet + Gemini + Opus on disagreements' design is the one the tuning (D53) is set up to test.", ""]
    ds = designs(per)
    L += table(["design", "$ / preface", *[f"{n // 1000}k prefaces" for n in COUNTS]],
               [[k, f"${v:.3f}", *[money(v * n) for n in COUNTS]] for k, v in ds.items()])
    L += [f"Disagreement share {DISAGREE:.0%} is *assumed* (on the tuning set the models differ on some code in most "
          "prefaces, but on a whole preface's ≈ 25 codes the adjudicator reads only the disputed codes: cost scales with "
          "the share of prefaces, not codes).", "",
          "## 3. Sensitivity", "",
          "- **Longer prefaces:** cost scales almost linearly with text length above the fixed ≈ 7,000-token codebook. "
          "If the corpus sets ran 50% longer than the tuning prefaces (they run shorter), the costs above rise ≈ 35%.",
          "- **One full re-run** after a codebook change in production: ×2 on the coding line. The D53 plan avoids it "
          "(codebook v1 frozen before production; tuning on 100).",
          "- **Reasoning effort:** measured at *low*. *High* typically doubles or triples output tokens (*assumed* "
          "×1.5–2.5 on cost).",
          "- **Prompt caching** is already on for Claude models (D56): measured −7%, as the preface texts and answers "
          "dominate; included in the costs above. **Batch APIs** (−50% at the providers) are not offered through "
          "OpenRouter as far as we know: unverified.",
          "- **Prices fall** for a given quality, typically several-fold a year (*assumed*); coding a year later is "
          "cheaper.", "",
          "## 4. Transcription for the public site (optional, *assumed* prices)", "",
          f"≈ {PAGES_PER_SET} pages a set (title page, paratexts).", ""]
    L += table(["model class", "$ / page", *[f"{n // 1000}k sets" for n in COUNTS]],
               [[k, f"${v:.3f}", *[money(v * PAGES_PER_SET * n) for n in COUNTS]] for k, v in TRANSCRIBE.items()])
    L += ["Measure before deciding: 100 pages, 2–3 models, error rate against your transcriptions (≈ $2–5).", "",
          "## 5. Whole German case: named scenarios", "",
          "Still to spend from today (≈ $67 spent so far). Data work and development at their expected values unless "
          "said.", ""]
    n_mid = 12_000
    named = [
        ("Shoestring", "A. one pass, Haiku", "none (library OCR as is)", "none", "low"),
        ("Lean", "B. one pass, Sonnet", "none (library OCR as is)", "none", "expected"),
        ("Recommended",
         f"E. Sonnet + Gemini Flash, Opus settles the ≈ {DISAGREE:.0%} they disagree on",
         "flash-class vision model", "none", "expected"),
        ("Belt and braces", "G. panel of three (Opus, Sonnet, Gemini), majority", "flash-class vision model",
         "second coder on 250 prefaces (≈ 85 h at $20–25)", "expected"),
        ("Premium", "H. Opus × 3, majority", "mid-class", "second coder on 250 prefaces (≈ 85 h at $20–25)", "high"),
    ]
    rows = []
    for name, d, tr, hu, lvl in named:
        parts = {n: DATA[lvl] + DEV[lvl] + ds[d] * n + TRANSCRIBE[tr] * PAGES_PER_SET * n + HUMAN[hu] for n in COUNTS}
        rows.append([f"**{name}**", d.split(". ", 1)[1], tr, hu.split(" (")[0], *[money(parts[n]) for n in COUNTS]])
    L += table(["scenario", "coding", "transcription", "human check", *[f"{n // 1000}k" for n in COUNTS]], rows)
    rec = DATA["expected"] + DEV["expected"] + ds[named[2][1]] * n_mid + TRANSCRIBE["flash-class vision model"] * \
        PAGES_PER_SET * n_mid
    L += [f"At the middle estimate (12k prefaces) the recommended scenario is ≈ {money(rec)}: "
          f"coding {money(ds[named[2][1]] * n_mid)}, transcription "
          f"{money(TRANSCRIBE['flash-class vision model'] * PAGES_PER_SET * n_mid)}, data work "
          f"{money(DATA['expected'])}, development {money(DEV['expected'])}.", "",
          "## 6. The shoestring plan (David, 2026-12-10: Haiku and perhaps one similarly cheap second model)", "",
          "**What the tuning says:** on the same 99 prefaces Haiku agrees with your codes 76% (κ 0.40), Gemini Flash 75% "
          "(κ 0.43), Sonnet 79% (κ 0.47; +2.7 points, 95% CI +1.4 to +5.0) at 13× Haiku's price; Opus on the 20-preface "
          "screen did no better than Haiku. All models stall at κ ≈ 0.4–0.5 on the same codes ([10], [11], [13], [24]: "
          "they say 'present' far more often than you did). **So the ceiling is set by the codebook and the prompt, not "
          "the model:** money spent on stronger models buys ≈ 3 points; work on the definitions (cheap: a Haiku tuning "
          "run on the 99 costs ≈ $0.40) and your blind recode (the human yardstick) buy more. DeepSeek and Luna are "
          "cheaper but clearly worse (67%, 58%; DeepSeek looped on some prefaces): not a second coder.", ""]
    hk, gm, so = per["Claude Haiku 5.5"], per["Gemini 3.8 Flash"], per["Claude Sonnet 5.5"]
    shoe = {
        "S1. Haiku, one pass": hk,
        "S2. Haiku twice (a second pass at another setting); disagreements become borderlines": 2 * hk,
        "S3. Haiku + Gemini Flash, two independent readings; disagreements become borderlines": hk + gm,
        f"S4. as S3, and Sonnet reads only the disputed codes of the ≈ {DISAGREE:.0%} prefaces with a dispute":
            hk + gm + DISAGREE * so,
    }
    L += table(["design", "$ / preface", *[f"{n // 1000}k" for n in COUNTS]],
               [[k, f"${v:.4f}", *[money(v * n) for n in COUNTS]] for k, v in shoe.items()])
    bench = 328 * so
    L += [f"**Benchmark, not production:** the strong model only where it proves something: Sonnet on all 328 TPDP "
          f"prefaces (100 tuning + 228 held-out) ≈ {money(bench)}, Opus ≈ {money(328 * per['Claude Opus 5.5'])}. That "
          "gives the sentence a funder wants: *the cheap pipeline agrees with the expert's codes X%, a frontier model "
          "Y%, the expert with himself Z%.*", "",
          "**Order on the shoestring (≈ $20 a week, D56):** (1) codebook v1 and prompt tuned with Haiku on the 99 "
          "(≈ $0.40 a run); (2) the held-out run, Haiku + Sonnet benchmark (≈ $20); (3) S1 on every German preface "
          "(≈ $25–75, two to four weeks of budget); (4) S3's second reading when there is money (≈ $90–290). Text: "
          "OCR as is (the M1 text test: coding on raw OCR = coding on cleaned text, 76% both).", "",
          "## 7. Why the numbers are small", "",
          "A preface is ≈ 17,000 tokens in and ≈ 2,000 out for one model reading. At today's prices that is between a "
          "third of a cent (DeepSeek, Haiku) and eleven cents (Opus). Even 19,000 prefaces read three times by the most "
          "expensive model stay in four figures. The money that changes quality is (a) more independent readings and "
          "stronger models (the designs above, up to ≈ ×30 between A and H), and (b) people: a second human coder, "
          "experts for other languages. A model reading cannot be more trustworthy than the human agreement it is "
          "checked against.", ""]
    OUT.write_text("\n".join(L), encoding="utf-8")
    print(f"written {OUT.relative_to(ROOT)}; $0 (no model calls)")


if __name__ == "__main__":
    from pipeline.runinfo import announce
    with announce(__doc__):
        main()
