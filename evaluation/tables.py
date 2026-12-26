r"""IaCSecBench — LaTeX table emission.

Every result table in the manuscript is written from here. No table is
hand-authored, so a number in the paper cannot drift from the measurement that
produced it.

Split out of :mod:`evaluation.analyze`, which retains aggregation, the
statistical comparisons and the CLI. Presentation-only data lives here too:
display labels, the not-estimable marker, and the layer names.

Conventions these emitters hold to
----------------------------------
Numeric columns are ``r``, never ``c``. Each is emitted to a fixed number of
decimal places, which is what makes right alignment line the decimal points up;
centring does not, once a value crosses from one integer digit to two.
``siunitx`` is deliberately not used: the fixed decimal places make it
unnecessary, and its option names differ between versions 2 and 3.

Confidence intervals share a cell with the rate they qualify rather than
occupying a column of their own: two columns per rate is wider than a
single-column measure allows, and an interval is a bracketed literal whose own
digits are already fixed-width, so it needs no column to align in. Label columns
wrap in an ``X`` column.

Every table states its target width as ``\linewidth``, so none can overrun the
measure of a journal class this module cannot see.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from evaluation.normalize import MatchLevel
from evaluation.stats import ConfusionMatrix, clopper_pearson

if TYPE_CHECKING:  # pragma: no cover - annotations only
    from evaluation.analyze import ToolResult

TOOL_LABELS = {
    "checkov": ("Checkov", "AST static analysis"),
    "tfsec": ("tfsec", "HCL lexical scanning"),
    "trivy": ("Trivy", "HCL scanning, tfsec successor"),
    "opa": ("OPA (plan-level)", "Rego over compiled plan"),
    "iacsecbench": ("IaCSecBench", "Composite pipeline"),
    "iacsb_layer1": ("IaCSecBench L1", "Repository-edge scanning"),
}

NOT_ESTIMABLE = "n/e"


def _fmt_pct(value: float | None, estimable: bool = True) -> str:
    if not estimable or value is None:
        return NOT_ESTIMABLE
    return f"{value * 100:.2f}"


def _fmt_ci(matrix: ConfusionMatrix, which: str, estimable: bool = True) -> str:
    if not estimable:
        return NOT_ESTIMABLE
    interval = getattr(matrix, f"{which}_ci")()
    if interval is None:
        return NOT_ESTIMABLE
    interval = interval.as_pct()
    return f"$[{interval.lower:.2f}, {interval.upper:.2f}]$"


def _fmt_dmin(value: int | None) -> str:
    """Minimum detectable discordance, or an em-dash rule when none is attainable.

    ``None`` is the case worth reading: at five or fewer discordant pairs no split
    reaches $\\alpha = 0.05$, so the test could not have rejected whatever the
    tools did. Printing a number there would imply a threshold that does not
    exist, and printing nothing would read as missing data.
    """
    return "---" if value is None else str(value)


def _fmt_p(value: float) -> str:
    """Formats a p-value for a right-aligned column.

    Always three decimal places, so the column's decimal points align under right
    alignment. ``<0.001`` is one glyph wider than a bare value; right alignment
    still lines the decimals up because the comparator sits to the left of the
    digits rather than displacing them.
    """
    if value < 0.001:
        return "$<0.001$"
    return f"${value:.3f}$"


def _not_run_comment(status: dict[str, str]) -> str | None:
    not_run = sorted(t for t, s in status.items() if s == "not_run")
    if not not_run:
        return None
    labels = ", ".join(TOOL_LABELS.get(t, (t, ""))[0] for t in not_run)
    return f"% Not installed in the measurement environment and therefore excluded: {labels}."


def emit_performance_table(
    results: dict[str, dict[MatchLevel, ToolResult]],
    status: dict[str, str],
    level: MatchLevel,
) -> str:
    """Emits the confusion-matrix counts and MCC.

    Counts and rates are separate tables. As one ten-column table this fitted
    only because the earlier IEEE revision set it in a float spanning both
    columns; at the single-column measure this journal uses it overran by more
    than an inch, and adding the specificity column the compliant cases support
    would have made it worse. The
    split is also the more readable arrangement: counts answer "what happened",
    :func:`emit_rates_table` answers "how precisely is it known".
    """
    # A criterion can exclude cases, and a tool can have execution errors.
    # Report actual scored denominators rather than the size of the input corpus.
    counts = {
        (levels[level].matrix.positives, levels[level].matrix.negatives)
        for tool, levels in results.items()
        if status.get(tool) == "run"
    }
    if len(counts) == 1:
        n_positives, n_negatives = next(iter(counts))
        cohort = f"($N = {n_positives + n_negatives}$: {n_positives} vulnerable, {n_negatives} compliant). "
    else:
        cohort = "(scored case counts vary by tool; each row gives its own counts). "
    lines = [
        "% Generated by evaluation/analyze.py -- do not edit by hand.",
        "% Regenerate with: python -m evaluation.analyze",
        f"% Matching strictness level: {level}",
        "\\begin{table}[!t]",
        "\\caption{Confusion-matrix counts on the admissible corpus "
        + cohort
        + "Rates and intervals over the same counts are in "
        "Table~\\ref{tab:rates}.}",
        "\\label{tab:performance}",
        "\\centering",
        "\\small",
        "\\setlength{\\tabcolsep}{5pt}",
        # Counts right-aligned so their digits line up; MCC to three decimals for
        # the same reason. See the module docstring on why never `c'.
        "\\begin{tabular}{@{}l r r r r r@{}}",
        "\\toprule",
        "\\textbf{Tool} & \\textbf{TP} & \\textbf{FP} & \\textbf{TN} & \\textbf{FN} & "
        "\\textbf{MCC} \\\\",
        "\\midrule",
    ]

    for tool in sorted(results):
        if status.get(tool) != "run":
            continue
        result = results[tool][level]
        m = result.matrix
        label = TOOL_LABELS.get(tool, (tool, ""))[0]
        mcc = f"{m.mcc:.3f}" if result.mcc_estimable else NOT_ESTIMABLE
        lines.append(f"{label} & {m.tp} & {m.fp} & {m.tn} & {m.fn} & {mcc} \\\\")

    lines += ["\\bottomrule", "\\end{tabular}", "\\end{table}", ""]
    if (comment := _not_run_comment(status)) is not None:
        lines.insert(-1, comment)
    return "\n".join(lines)


def emit_rates_table(
    results: dict[str, dict[MatchLevel, ToolResult]],
    status: dict[str, str],
    level: MatchLevel,
) -> str:
    """Emits recall, precision and specificity, each with its exact interval.

    Specificity is included because the corpus carries compliant cases and
    therefore supports it. Omitting it while arguing at length that
    over-detection is the cost that matters would have reported only the half of
    the behaviour that flatters a detector.

    Each rate and its interval share one cell. Separate percentage and interval
    columns are wider, and the interval is not a number to be aligned on: it is a
    bracketed literal whose own digits are already fixed-width.
    """
    lines = [
        "% Generated by evaluation/analyze.py -- do not edit by hand.",
        f"% Matching strictness level: {level}",
        "\\begin{table}[!t]",
        "\\caption{Detection rates with exact Clopper--Pearson 95\\% intervals, "
        "over the counts of Table~\\ref{tab:performance}. Recall's denominator is "
        "the vulnerable-case count fixed by the corpus design; precision's is the "
        "number of findings the tool emitted, so its interval is conditional on "
        "that realised count rather than a marginal statement about the tool. "
        f"Entries marked {NOT_ESTIMABLE} are not estimable from this corpus.}}",
        "\\label{tab:rates}",
        "\\centering",
        "\\footnotesize",
        "\\setlength{\\tabcolsep}{3pt}",
        # tabularx against \linewidth: the target width is stated, so this table
        # cannot overrun the measure whatever the journal class sets it to. The
        # rate columns are ragged-left so that the leading digits of equal-width
        # cells still line up on the right.
        "\\begin{tabularx}{\\linewidth}{@{}l"
        " >{\\raggedleft\\arraybackslash}X"
        " >{\\raggedleft\\arraybackslash}X"
        " >{\\raggedleft\\arraybackslash}X@{}}",
        "\\toprule",
        "\\textbf{Tool} & \\textbf{Recall \\%} & \\textbf{Precision \\%} & "
        "\\textbf{Specificity \\%} \\\\",
        "\\midrule",
    ]

    for tool in sorted(results):
        if status.get(tool) != "run":
            continue
        result = results[tool][level]
        m = result.matrix
        label = TOOL_LABELS.get(tool, (tool, ""))[0]
        cells = " & ".join(
            _fmt_rate(m, which, estimable)
            for which, estimable in (
                ("recall", True),
                ("precision", result.precision_estimable),
                ("specificity", result.specificity_estimable),
            )
        )
        lines.append(f"{label} & {cells} \\\\")

    lines += ["\\bottomrule", "\\end{tabularx}", "\\end{table}", ""]
    if (comment := _not_run_comment(status)) is not None:
        lines.insert(-1, comment)
    return "\n".join(lines)


def _fmt_rate(matrix: ConfusionMatrix, which: str, estimable: bool) -> str:
    """A rate and its interval in one cell, e.g. ``88.46 [69.85, 97.55]``."""
    if not estimable:
        return NOT_ESTIMABLE
    interval = _fmt_ci(matrix, which)
    if interval == NOT_ESTIMABLE:
        return NOT_ESTIMABLE
    value = getattr(matrix, which)
    return f"{value * 100:.2f} {interval}"


# Which tools constitute which validation layer of the composed pipeline.
# Layer 2 (native module testing) is absent by design: `terraform test` validates
# module behaviour -- variable constraints, outputs, conditional creation -- and
# is not a misconfiguration detector over single-resource security cases. Claiming
# a layer-2 detection count on this corpus would misrepresent what the layer does.
PIPELINE_LAYERS = {
    "L1 (repository edge)": "iacsb_layer1",
    "L3 (compiled plan)": "opa",
}
LAYER2_NOTE = (
    "Layer 2 (native module testing) is not scored: it validates module behaviour "
    "rather than detecting resource misconfiguration, so it has no detection "
    "count on this corpus."
)


def emit_layer_table(
    results: dict[str, dict[MatchLevel, ToolResult]],
    status: dict[str, str],
    level: MatchLevel,
    n_positives: int,
) -> str:
    """Emits layer attribution with explicit overlap between layers.

    Intersection sizes are reported alongside per-layer counts. A strictly
    additive attribution -- each layer detecting a disjoint case set -- is
    implausible on a real corpus, so the overlap is stated rather than left to be
    inferred from totals that happen to sum.
    """
    detected: dict[str, set[str]] = {}
    for label, tool in PIPELINE_LAYERS.items():
        if status.get(tool) != "run":
            continue
        outcomes = results[tool][level].outcomes
        detected[label] = {cid for cid, cls in outcomes.items() if cls == "TP"}

    lines = [
        "% Generated by evaluation/analyze.py -- do not edit by hand.",
        "\\begin{table}[!t]",
        "\\caption{Layer attribution over the vulnerable cases. Overlap is reported "
        "explicitly: layers are not assumed to detect disjoint sets. " + LAYER2_NOTE + "}",
        "\\label{tab:layers}",
        "\\centering",
        "\\small",
        # The configuration column is an X column so a long label wraps inside the
        # cell instead of pushing the numeric columns off the edge of the float.
        # tabularx needs an explicit target width, and \linewidth is whatever the
        # journal class sets, so the table cannot overrun a measure this emitter
        # does not know in advance.
        "\\begin{tabularx}{\\linewidth}{@{}X r r@{}}",
        "\\toprule",
        "\\textbf{Configuration} & \\textbf{Detected} & \\textbf{Recall (\\%)} \\\\",
        "\\midrule",
    ]

    def row(label: str, cases: set[str]) -> str:
        pct = (len(cases) / n_positives * 100.0) if n_positives else 0.0
        return f"{label} & {len(cases)} & {pct:.2f} \\\\"

    for label in sorted(detected):
        lines.append(row(label, detected[label]))

    if len(detected) >= 2:
        labels = sorted(detected)
        lines.append("\\midrule")
        for i, first in enumerate(labels):
            for second in labels[i + 1 :]:
                overlap = detected[first] & detected[second]
                # Spelling both layers out in full ("L1 (repository edge) $\cap$
                # L3 (compiled plan)") overran the column. The parenthetical
                # gloss is already carried by the rows above, so the short
                # identifier is unambiguous here and fits.
                lines.append(
                    f"\\quad {_layer_key(first)} $\\cap$ {_layer_key(second)} "
                    f"(overlap) & {len(overlap)} & "
                    f"{(len(overlap) / n_positives * 100.0) if n_positives else 0.0:.2f} \\\\"
                )
        union: set[str] = set()
        for cases in detected.values():
            union |= cases
        lines.append("\\midrule")
        lines.append(
            f"\\textbf{{Union of scored layers}} & \\textbf{{{len(union)}}} & "
            f"\\textbf{{{(len(union) / n_positives * 100.0) if n_positives else 0.0:.2f}}} \\\\"
        )

    lines += ["\\bottomrule", "\\end{tabularx}", "\\end{table}", ""]
    return "\n".join(lines)


def _layer_key(label: str) -> str:
    """Reduces ``"L1 (repository edge)"`` to ``"L1"`` for use in overlap rows.

    Falls back to the full label when there is no parenthetical to strip, so an
    added layer without the ``Ln (gloss)`` shape still names itself rather than
    silently emitting an empty cell.
    """
    return label.split(" (", 1)[0].strip() or label


def _criterion_gain(control: ToolResult, permissive: ToolResult) -> int:
    """Counts vulnerable cases the permissive criterion credits and ``control`` does not.

    Counted case by case from the recorded outcomes rather than differenced from
    the two true-positive totals. The criteria nest -- a finding that maps to the
    case's control is a finding, so anything credited at ``control`` is credited
    at ``any`` -- and a subtraction would let a violation of that nesting cancel
    silently against a gain elsewhere. Here it raises instead.
    """
    gained = 0
    lost: list[str] = []
    for case_id, label in control.outcomes.items():
        other = permissive.outcomes.get(case_id)
        if label == "FN" and other == "TP":
            gained += 1
        elif label == "TP" and other == "FN":
            lost.append(case_id)
    if lost:
        raise ValueError(
            f"{control.tool}: {len(lost)} case(s) credited at the control criterion but "
            f"not at the permissive one, which the nesting of the criteria forbids: "
            f"{', '.join(sorted(lost))}"
        )
    return gained


def emit_strictness_table(
    results: dict[str, dict[MatchLevel, ToolResult]], status: dict[str, str]
) -> str:
    """Emits recall under each matching strictness level.

    The gap between the ``control`` and ``any`` columns quantifies how much of a
    tool's apparent detection rate comes from findings unrelated to the
    vulnerability the case was authored to contain.

    That gap is the paper's headline quantity, so it is emitted with the count of
    cases behind it and an exact interval on that count. A spread of 7.69 points
    is two cases out of twenty-six, and a reader who is shown only the percentage
    cannot tell that from a spread estimated on a corpus that could support it.
    """
    # The resource criterion applies only where the ground truth names a resource
    # address, so its denominator can be smaller than the other two columns'. The
    # caption states both counts rather than let the column pass as comparable.
    scored = [t for t in sorted(results) if status.get(t) == "run"]
    n_all = results[scored[0]]["control"].matrix.positives if scored else 0
    n_res = results[scored[0]]["resource"].matrix.positives if scored else 0
    lines = [
        "% Generated by evaluation/analyze.py -- do not edit by hand.",
        "\\begin{table}[!t]",
        "\\caption{Recall under three finding-matching criteria. "
        "\\emph{Control} credits a detection only when the tool's rule maps to the "
        "control the case violates; \\emph{resource} credits any finding on the "
        "expected resource; \\emph{any} credits any finding whatsoever. "
        "The criteria are not a single ordering. \\emph{Resource} is computed only "
        f"over the vulnerable cases whose ground truth names a resource address ({n_res} "
        f"of {n_all} here), so its column is not directly comparable with the other two. "
        "$\\Delta$ is the control-to-any spread, reported as the count of "
        "vulnerable cases the permissive criterion adds and as the corresponding "
        "percentage with an exact Clopper--Pearson interval on that count. It is "
        "given per tool rather than summarised, because the spread differs by an "
        "order of magnitude across the set and a single headline figure would be "
        "carried entirely by its largest member.}",
        "\\label{tab:strictness}",
        "\\centering",
        "\\footnotesize",
        # Right-aligned for the same reason as the performance table: fixed decimal
        # places make right alignment line the decimal points up, and centring does
        # not once a value crosses from one integer digit to two. The interval
        # shares a cell with the spread it qualifies, per the module convention.
        "\\setlength{\\tabcolsep}{3pt}",
        # Five columns, not six. An `r' column never wraps, so a sixth bold header
        # of its own width pushed the row 14pt past the measure; the case count
        # therefore shares the final cell with the spread it counts. That cell is
        # `X', which wraps, so no widening of the interval text can overfull it.
        "\\begin{tabularx}{\\linewidth}{@{}l r r r >{\\raggedleft\\arraybackslash}X@{}}",
        "\\toprule",
        "\\textbf{Tool} & \\textbf{Control (\\%)} & \\textbf{Resource (\\%)} & "
        "\\textbf{Any (\\%)} & \\textbf{$\\Delta$ (pts, 95\\% CI, cases)} \\\\",
        "\\midrule",
    ]
    for tool in sorted(results):
        if status.get(tool) != "run":
            continue
        label = TOOL_LABELS.get(tool, (tool, ""))[0]
        cells = " & ".join(
            _fmt_pct(
                results[tool][lvl].matrix.recall,
                estimable=(lvl != "resource" or results[tool][lvl].n_resource_applicable > 0),
            )
            for lvl in ("control", "resource", "any")
        )
        # The spread is emitted rather than left for the reader to subtract, so
        # that the claim the paper makes about criterion sensitivity is a column
        # of the table and not an arithmetic step taken in the prose.
        control = results[tool]["control"]
        permissive = results[tool]["any"]
        spread = (permissive.matrix.recall - control.matrix.recall) * 100.0
        gained = _criterion_gain(control, permissive)
        n_pos = control.matrix.positives
        # Because the criteria nest, every case behind the spread is discordant in
        # the same direction, so the spread is a binomial proportion over the
        # vulnerable cases and the same exact interval used for recall applies.
        interval = clopper_pearson(gained, n_pos).as_pct() if n_pos else None
        ci = (
            f"$[{interval.lower:.2f}, {interval.upper:.2f}]$"
            if interval is not None
            else NOT_ESTIMABLE
        )
        lines.append(f"{label} & {cells} & {spread:.2f} {ci} ({gained}/{n_pos}) \\\\")
    lines += ["\\bottomrule", "\\end{tabularx}", "\\end{table}", ""]
    return "\n".join(lines)


def emit_latency_table(
    results: dict[str, dict[MatchLevel, ToolResult]], status: dict[str, str], repeats: int
) -> str:
    lines = [
        "% Generated by evaluation/analyze.py -- do not edit by hand.",
        "\\begin{table}[!t]",
        # The plan-level exclusion belongs in the caption, not only in the prose
        # that surrounds it. A table is extracted, pasted into slides and quoted in
        # reviews on its own, and read that way an 18 ms figure next to a 2.4 s one
        # invites a conclusion about relative cost that the measurement does not
        # support.
        f"\\caption{{Measured per-case execution latency over {repeats} repetitions. "
        "Values are mean $\\pm$ standard deviation on the environment recorded in "
        "\\texttt{results/run\\_manifest.json}. Each tool is measured at its own "
        "interface: the plan-level figure covers policy evaluation over an "
        "already-compiled plan document and excludes the \\texttt{terraform init} "
        "and \\texttt{terraform plan} invocations that produce it, which are expected "
        "to dominate that layer's wall-clock cost in continuous integration. It is therefore a "
        "lower bound, and is not comparable with the source-level figures, which "
        "have no equivalent preparation step.}",
        "\\label{tab:latency}",
        "\\centering",
        "\\small",
        # Mean and standard deviation are separate right-aligned columns joined by
        # a \pm placed in the inter-column gap, so the \pm signs form a vertical
        # line and each side's decimal points align independently. Emitted as one
        # right-flushed string ("$2371.0 \pm 85.8$") only the final glyph aligned:
        # 2371.0 and 0.2 sat with their decimal points three places apart and the
        # \pm signs wandered with them.
        # tabularx, not tabular: as a fixed-width tabular this table ran 29pt past
        # the column edge, because the paradigm labels are long and the widest mean
        # is four digits. An X column absorbs the slack by wrapping the label rather
        # than pushing the numbers out of the float.
        "\\setlength{\\tabcolsep}{4pt}",
        "\\begin{tabularx}{\\linewidth}{@{}l X r@{\\,$\\pm$\\,}r@{}}",
        "\\toprule",
        "\\textbf{Tool} & \\textbf{Evaluation layer} & "
        "\\multicolumn{2}{c}{\\textbf{Latency (ms)}} \\\\",
        "\\midrule",
    ]
    for tool in sorted(results):
        if status.get(tool) != "run":
            continue
        label, category = TOOL_LABELS.get(tool, (tool, "-"))
        summary = results[tool]["control"].latency_summary()
        if summary["mean_ms"] is None:
            # Spans both numeric columns: an unmeasured tool has no \pm to place,
            # and leaving the second cell empty would still typeset the separator.
            cell = f"\\multicolumn{{2}}{{c}}{{{NOT_ESTIMABLE}}}"
        else:
            # Two decimals, not one. The repository-edge layer measures
            # 0.1467 +- 0.0534 ms over 144 samples; at one decimal that printed as
            # "0.1 +- 0.1", a standard deviation equal to the mean, which reads as
            # an unmeasurable quantity. The measurement is fine -- its coefficient
            # of variation is 36% -- and only the display precision was wrong. Two
            # decimals carry the smallest figure without changing any other.
            cell = f"${summary['mean_ms']:.2f}$ & ${summary['sd_ms']:.2f}$"
        lines.append(f"{label} & {category} & {cell} \\\\")
    lines += ["\\bottomrule", "\\end{tabularx}", "\\end{table}", ""]
    return "\n".join(lines)


def emit_mcnemar_table(comparisons: dict[str, Any], reference: str) -> str:
    lines = [
        "% Generated by evaluation/analyze.py -- do not edit by hand.",
        "\\begin{table}[!t]",
        "\\caption{Exact McNemar comparisons against "
        f"{TOOL_LABELS.get(reference, (reference, ''))[0]}. "
        "$b$ counts cases the reference classifies correctly and the comparator "
        "does not, counting both missed violations and spurious findings; $c$ is "
        "the converse. $p$ is the two-sided exact binomial value, "
        "$p_{\\text{adj}}$ its Holm--Bonferroni correction across the tool family. "
        "The odds ratio carries a Haldane--Anscombe correction so that a zero "
        "discordant cell yields a finite estimate. $d_{\\min}$ is the smallest "
        "$|b-c|$ the exact test could have called significant at this many "
        "discordant pairs; a dash means no split could, so the comparison had no "
        "power and its non-significance is not evidence of similarity.}",
        "\\label{tab:mcnemar}",
        "\\centering",
        "\\small",
        "\\setlength{\\tabcolsep}{3pt}",
        # Numeric columns are right-aligned, not centred. Each is emitted with a
        # fixed number of decimal places below, so right alignment lines the
        # decimal points up; centring did not, and 0.45 next to 14.33 in the OR
        # column was the visible symptom.
        "\\begin{tabular}{@{}l r r r r r r r@{}}",
        "\\toprule",
        # \textbf around a math group does not bold the symbol -- math ignores the
        # surrounding text font -- so the old \textbf{$b$} rendered unbold beside
        # bold text headers. Bolding a math variable properly needs \bm, which is
        # not loaded; plain italic math is the conventional alternative and is
        # what these cells already displayed, so nothing moves visually.
        "\\textbf{Comparator} & $b$ & $c$ & $d_{\\min}$ & $p$ & "
        "$p_{\\text{adj}}$ & \\textbf{OR} & Cohen's $g$ \\\\",
        "\\midrule",
    ]
    if "error" in comparisons:
        lines.append(f"\\multicolumn{{8}}{{l}}{{{comparisons['error']}}} \\\\")
    for tool, entry in sorted(comparisons.items()):
        if tool == "error":
            continue
        label = TOOL_LABELS.get(tool, (tool, ""))[0]
        p_raw = entry["p_exact"]
        p_adj = entry.get("holm", {}).get("p_adjusted", p_raw)
        lines.append(
            f"{label} & {entry['b']} & {entry['c']} & "
            f"{_fmt_dmin(entry.get('min_detectable_discordance'))} & "
            f"{_fmt_p(p_raw)} & {_fmt_p(p_adj)} & "
            f"{entry['odds_ratio']:.2f} & {entry['cohens_g']:.3f} \\\\"
        )
    lines += ["\\bottomrule", "\\end{tabular}", "\\end{table}", ""]
    return "\n".join(lines)


def emit_allpairs_table(rows: list[dict[str, Any]], level: MatchLevel) -> str:
    """Emits every pairwise comparison, with the correction applied across all of them."""
    lines = [
        "% Generated by evaluation/analyze.py -- do not edit by hand.",
        "% Regenerate with: python -m evaluation.analyze",
        f"% Matching strictness level: {level}",
        "\\begin{table}[!t]",
        "\\caption{Exact McNemar comparisons over every tool pair, with "
        "Holm--Bonferroni applied across the full set of pairs rather than across "
        "one tool's family. $b$ counts cases the left tool classifies correctly and "
        "the right does not; $c$ is the converse. Both error types count. The "
        "correction is stronger here than in Table~\\ref{tab:mcnemar} because the "
        "family is larger. $d_{\\min}$ is the smallest $|b-c|$ this pair's "
        "discordant count could have resolved; a dash means none could.}",
        "\\label{tab:allpairs}",
        "\\centering",
        "\\small",
        # Fixed columns with tight padding. As a plain tabular at the default
        # 6pt tabcolsep this ran 13.7pt past the column; at 3pt the twelve
        # inter-column gaps give back 36pt, which is ample. tabularx was tried
        # first and rejected: X columns are wider than the tool names need, so
        # every row came out badly underfull.
        "\\setlength{\\tabcolsep}{3pt}",
        "\\begin{tabular}{@{}l l r r r r r@{}}",
        "\\toprule",
        "\\textbf{Tool A} & \\textbf{Tool B} & $b$ & $c$ & $d_{\\min}$ & $p$ & "
        "$p_{\\text{adj}}$ \\\\",
        "\\midrule",
    ]
    if not rows:
        lines.append("\\multicolumn{7}{l}{No tool pair produced comparable output.} \\\\")
    for row in rows:
        left = TOOL_LABELS.get(row["left"], (row["left"], ""))[0]
        right = TOOL_LABELS.get(row["right"], (row["right"], ""))[0]
        p_adj = row.get("holm", {}).get("p_adjusted", row["p_exact"])
        lines.append(
            f"{left} & {right} & {row['b']} & {row['c']} & "
            f"{_fmt_dmin(row.get('min_detectable_discordance'))} & "
            f"{_fmt_p(row['p_exact'])} & {_fmt_p(p_adj)} \\\\"
        )
    lines += ["\\bottomrule", "\\end{tabular}", "\\end{table}", ""]
    return "\n".join(lines)


def latex_defects(content: str) -> list[str]:
    """Reports structural defects in a generated LaTeX table.

    A stray brace in an emitter's caption string surfaces during typesetting as
    ``Extra }, or forgotten \\endgroup`` attributed to the generated file, which
    gives no indication of which emitter produced it. Catching it at generation
    time names the emitter instead. Escaped braces are discounted, since
    ``\\{`` is a literal character rather than a group delimiter.
    """
    defects: list[str] = []
    unescaped = re.sub(r"\\[{}]", "", content)
    delta = unescaped.count("{") - unescaped.count("}")
    if delta:
        direction = "unclosed {" if delta > 0 else "extra }"
        defects.append(f"brace imbalance ({direction} x{abs(delta)})")

    for index, line in enumerate(content.splitlines(), start=1):
        bare = re.sub(r"\\[{}]", "", line)
        if line.lstrip().startswith("\\caption") and bare.count("{") != bare.count("}"):
            defects.append(f"line {index}: caption braces do not balance on one line")

    # tabularx is counted separately rather than folded into the tabular check:
    # "\\begin{tabular}" is not a substring of "\\begin{tabularx}{...}", so an
    # emitter that opened tabularx and closed tabular would balance both counts at
    # zero and report clean. The layer-attribution table uses tabularx to let a
    # long configuration label wrap, so this is a live case, not a hypothetical.
    for environment in ("table", "tabular", "tabularx"):
        opens = content.count(f"\\begin{{{environment}}}")
        closes = content.count(f"\\end{{{environment}}}")
        if opens != closes:
            defects.append(f"{environment}: {opens} begin vs {closes} end")

    if "\\caption" in content and "\\label" not in content:
        defects.append("caption without label; \\ref to this table would print '??'")

    return defects
