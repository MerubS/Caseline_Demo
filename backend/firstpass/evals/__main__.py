"""Eval runs: score the stored pipeline output for a case against its answer key.

Usage (from backend/):
    python -m firstpass.evals score file_a [--run RUN_ID] [--save --label "baseline"]
    python -m firstpass.evals history
    python -m firstpass.evals report --out ../docs/evals.md
    python -m firstpass.evals run file_a --label "..."     # reset the claim, ingest every batch, run the rules, score, save

`run` deletes the claim's runs, findings and reviews and re-ingests with paid model calls. The others only read, except
`--save`, which adds an eval run.
"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

from .. import db
from ..db.repo import evals
from .load import case_dir, issues_for, latest_rules_run, load_key, load_stored, run_batch_label, run_config
from .score import TARGETS, meets, score

SHOWN = ["event_recall", "event_precision", "summary_link_accuracy", "reference_recall", "reference_precision",
         "reference_resolution_accuracy", "duplicate_recall", "duplicate_precision", "duplicate_rate", "unverified_rate",
         "finding_recall", "finding_precision", "missing_recall", "citation_accuracy", "ocr_quote_recall", "tokens",
         "cost_per_file", "cost_per_60_pages", "minutes_per_file", "failed_pages"]
ITERATION_LOG = "## Iteration log"
HISTORY = ["event_recall", "event_precision", "finding_recall", "missing_recall", "citation_accuracy", "duplicate_rate",
           "cost_per_60_pages", "minutes_per_file"]


def _fmt(metric: str, v: float) -> str:
    if metric.startswith("cost"):
        return f"${v:.4f}"
    if metric in ("tokens", "failed_pages"):
        return f"{v:,.0f}"
    if metric in ("seconds", "minutes_per_file"):
        return f"{v:.1f}"
    return f"{v:.2f}"


def _target(metric: str) -> str:
    if metric not in TARGETS:
        return ""
    op, t = TARGETS[metric]
    return f"{'≥' if op == '>=' else '≤'} {_fmt(metric, t)}"


def _rows(metrics: dict) -> list[tuple[str, str, str, str]]:
    keys = SHOWN + sorted(k for k in metrics if k.startswith("finding_recall_"))
    out = []
    for k in keys:
        if k in metrics:
            ok = meets(k, metrics[k])
            out.append((k, _fmt(k, metrics[k]), _target(k), "" if ok is None else ("yes" if ok else "NO")))
    return out


def score_case(case: str, run_id: str | None) -> tuple[dict, dict, str | None]:
    key, ocr = load_key(case)
    with db.tx() as conn:
        claim_id = key["case_id"]
        run_id = run_id or latest_rules_run(conn, claim_id)
        if run_id and not conn.execute("SELECT 1 FROM runs WHERE id = %s AND claim_id = %s", (run_id, claim_id)).fetchone():
            raise SystemExit(f"run {run_id} is not a run of claim {claim_id}")
        stored = load_stored(conn, claim_id, run_id)
        batch = run_batch_label(conn, key, run_id) if run_id else None
    result = score(key, stored, issues_for(key, batch), ocr)
    return result, run_config(key["case_id"], "", run_id, stored), run_id


def print_result(result: dict, run_id: str | None, top: int = 5) -> None:
    print(f"run {run_id or '(none: findings not scored)'}")
    print(f"{'metric':36} {'value':>10}  {'target':>8}  meets")
    for k, v, t, ok in _rows(result["metrics"]):
        print(f"{k:36} {v:>10}  {t:>8}  {ok}")
    if result["unpriced"]:
        print(f"note: no prices configured for {', '.join(result['unpriced'])} (MODEL_PRICES), so cost is not scored")
    c = result["counts"]
    print(f"counts: events {c['matched_events']}/{c['expected_events']} matched of {c['stored_timeline_events']} stored; "
          f"issues {c['matched_issues']}/{c['expected_issues']} matched of {c['stored_findings']} findings")
    for group, items in result["misses"].items():
        if items:
            print(f"-- {group}: {len(items)}")
            for m in items[:top]:
                extra = "" if "present_in_text" not in m else (
                    " [quote is in the page text: extraction miss]" if m["present_in_text"] else " [quote not in the page text: OCR miss]")
                print(f"   {m['kind']:16} p. {m.get('page') or '-':<4} {m['reason']}{extra}")


def save(result: dict, cfg: dict, label: str) -> str:
    with db.tx() as conn:
        return evals.insert_eval_run(conn, {**cfg, "label": label}, result["metrics"], result["misses"])


def history() -> list:
    with db.tx() as conn:
        return evals.list_eval_runs(conn)


def report(out: Path) -> None:
    runs = history()
    lines = ["# Eval runs", "", f"Generated {datetime.now():%Y-%m-%d %H:%M} by `python -m firstpass.evals report`. "
             "Targets are from REQUIREMENTS.md section 6.", ""]
    if not runs:
        lines.append("No eval runs yet. Run `python -m firstpass.evals score file_a --save --label \"...\"`.")
    else:
        lines += ["## History", "", "| Date | Label | " + " | ".join(HISTORY) + " |",
                  "|---|---|" + "---:|" * len(HISTORY),
                  "| | target | " + " | ".join(_target(k) for k in HISTORY) + " |"]
        for r in runs:
            lines.append(f"| {r.at:%Y-%m-%d %H:%M} | {r.config.get('label', '')} | "
                         + " | ".join(_fmt(k, r.metrics[k]) if k in r.metrics else "—" for k in HISTORY) + " |")
        last = runs[-1]
        cfg = last.config
        lines += ["", f"## Latest run: {cfg.get('label', '')} ({last.at:%Y-%m-%d %H:%M})", "",
                  f"Case `{cfg.get('case')}`, rules run `{cfg.get('run_id')}`, models {cfg.get('llm_model')}; embeddings "
                  f"{cfg.get('embed_model')}; prompts {cfg.get('prompt_version')}.", ""]
        if cfg.get("unpriced_models"):
            lines += [f"Cost is not scored: no prices are configured for {', '.join(cfg['unpriced_models'])} "
                      "(`MODEL_PRICES`). Tokens are counted.", ""]
        lines += ["| Metric | Value | Target | Meets |", "|---|---:|---:|---|"]
        lines += [f"| {k} | {v} | {t} | {ok} |" for k, v, t, ok in _rows(last.metrics)]
        for group, items in last.misses.items():
            lines += ["", f"### Misses: {group} ({len(items)})", ""]
            if not items:
                lines.append("None.")
                continue
            lines += ["| Kind | Page | Expected | Produced / reason |", "|---|---:|---|---|"]
            for m in items[:20]:
                why = m.get("reason", "")
                if "present_in_text" in m:
                    why += " (quote is in the page text)" if m["present_in_text"] else " (quote is not in the page text: OCR)"
                lines.append(f"| {m.get('kind', '')} | {m.get('page') or ''} | {m.get('expected') or '—'} | "
                             f"{m.get('produced') if m.get('kind') == 'extra' else why} |")
            if len(items) > 20:
                lines.append(f"| | | … {len(items) - 20} more | |")
    # The hand-written iteration log (change, hypothesis, before and after) survives regeneration.
    log = out.read_text(encoding="utf-8").partition(ITERATION_LOG)[2] if out.exists() else ""
    if log:
        lines += ["", ITERATION_LOG + log.rstrip("\n")]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_case(case: str, label: str) -> int:
    """Reset the claim, ingest every batch, run the rules, score and save."""
    from ..db.seed import seed
    from ..ingest.pipeline import ingest_batch
    from ..llm.__main__ import check as provider_check
    from ..rules import run_rules
    from ..synthetic.casefacts import load

    # Every provider must answer before the claim is reset, or a failed run wipes good data (expired credentials).
    if provider_check() != 0:
        print("provider check failed; nothing was reset or saved", file=sys.stderr)
        return 2
    d = case_dir(case)
    facts = d / "case_facts.yaml"
    seeded = seed(facts)
    claim_id = seeded["claim_id"]
    labels = [b.id for b in load(facts).batches]
    with db.tx() as conn:  # runs cascade to their findings, reviews, tasks and steps
        conn.execute("DELETE FROM runs WHERE claim_id = %s", (claim_id,))
    for b, batch_id in zip(labels, seeded["batch_ids"], strict=True):
        pdf = d / "rendered" / f"{b}.pdf"
        if not pdf.exists():
            print(f"{pdf} not found; run `make render` first", file=sys.stderr)
            return 2
        print(f"ingesting {b} ...", flush=True)
        stats = ingest_batch(claim_id, batch_id, pdf.read_bytes(), force=True)
        if not stats.get("events", {}).get("total"):
            # Providers failing mid-run look like a pipeline that found nothing; do not record that as a result.
            print(f"{b}: no events extracted (extraction failures: {stats.get('extract_failures')}); not scored or saved",
                  file=sys.stderr)
            return 1
    run_id = run_rules(claim_id)
    result, cfg, run_id = score_case(case, run_id)
    print_result(result, run_id)
    print(f"saved eval run {save(result, cfg, label)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("score", help="score what is stored now")
    s.add_argument("case")
    s.add_argument("--run", help="rules run whose findings to score (default: the latest)")
    s.add_argument("--save", action="store_true")
    s.add_argument("--label", default="")
    sub.add_parser("history", help="list saved eval runs")
    r = sub.add_parser("report", help="write the history table and the latest misses")
    r.add_argument("--out", default=str(Path(__file__).resolve().parents[3] / "docs" / "evals.md"))
    n = sub.add_parser("run", help="reset the claim, ingest, run the rules, score and save (paid model calls)")
    n.add_argument("case")
    n.add_argument("--label", required=True)
    args = ap.parse_args(argv)

    try:
        if args.cmd == "score":
            result, cfg, run_id = score_case(args.case, args.run)
            print_result(result, run_id)
            if args.save:
                print(f"saved eval run {save(result, cfg, args.label)}")
        elif args.cmd == "history":
            for r in history():
                print(f"{r.id:>4}  {r.at:%Y-%m-%d %H:%M}  {r.config.get('label', ''):20} "
                      + "  ".join(f"{k} {_fmt(k, r.metrics[k])}" for k in HISTORY if k in r.metrics))
        elif args.cmd == "report":
            report(Path(args.out))
            print(f"wrote {args.out}")
        else:
            return run_case(args.case, args.label)
        return 0
    finally:
        db.close_pool()


if __name__ == "__main__":
    raise SystemExit(main())
