"""Command line.

    medrec extract samples/cases/case_001.pdf -o out/            # one file or a folder
    medrec eval samples/labels out/                                # score against labels
    medrec keygen                                                  # data encryption key
    medrec adduser alice reviewer                                  # prompts for a password
    medrec serve                                                   # review web app
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path


def cmd_extract(args) -> int:
    import anthropic

    from .extract import ExtractionError, extract_case

    src = Path(args.path)
    files = sorted(src.glob("*.pdf")) if src.is_dir() else [src]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    client = anthropic.Anthropic()
    total, failed = 0.0, 0
    for f in files:
        try:
            report = extract_case(f, client=client, model=args.model, effort=args.effort)
        except (ExtractionError, anthropic.APIError) as e:
            failed += 1
            print(f"{f.name}: FAILED - {e}", file=sys.stderr)
            continue
        (out / f"{report.case_id}.json").write_text(report.model_dump_json(indent=2))
        cost = report.usage.cost_usd if report.usage else 0.0
        total += cost
        verified = sum(m.verification.value == "verified" for m in report.medications)
        print(f"{f.name}: {len(report.medications)} medications ({verified} citations verified), "
              f"{len(report.rule_hits)} rule hits, ${cost:.4f}")
    if files:
        print(f"Total AI cost ${total:.4f}, ${total / len(files):.4f} per case")
    return 1 if failed else 0


def cmd_eval(args) -> int:
    from .evaluate import evaluate_dirs

    result = evaluate_dirs(args.labels, args.preds)
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    m = result["medications"]
    print(f"Cases: {result['cases']}")
    print(f"Medications  precision {m['precision']:.1%}  recall {m['recall']:.1%}  F1 {m['f1']:.1%}  "
          f"(found {m['tp']}, missed {m['fn']}, extra {m['fp']})")
    print("Field accuracy on matched medications:")
    for f, v in result["field_accuracy"].items():
        print(f"  {f:<11} {'-' if v is None else f'{v:.1%}'}")
    print(f"  {'all fields':<11} {result['all_fields_accuracy']:.1%}" if result["all_fields_accuracy"] is not None else "")
    print(f"AI cost: ${result['cost_usd']['total']:.4f} total, ${result['cost_usd']['per_case']:.4f} per case")
    for case_id, errs in result["errors"].items():
        print(f"\n{case_id}:")
        for e in errs:
            if e["type"] == "wrong_field":
                print(f"  {e['medication']}: {e['field']} expected {e['expected']!r}, got {e['got']!r}")
            else:
                print(f"  {e['type']}: {e['medication']} (page {e.get('page')})")
    return 0


def cmd_keygen(args) -> int:
    from .store import new_key

    print(new_key())
    return 0


def cmd_adduser(args) -> int:
    from .auth import Users

    password = getpass.getpass(f"Password for {args.username}: ")
    Users(args.users_file).add(args.username, password, args.role)
    print(f"Saved {args.username} ({args.role})")
    return 0


def cmd_serve(args) -> int:
    import uvicorn

    from .web import create_app

    uvicorn.run(create_app(), host=args.host, port=args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    from .extract import DEFAULT_MODEL

    p = argparse.ArgumentParser(prog="medrec", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    e = sub.add_parser("extract", help="extract medications from a PDF or a folder of PDFs")
    e.add_argument("path")
    e.add_argument("-o", "--out", default="out")
    e.add_argument("--model", default=DEFAULT_MODEL)
    e.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"])
    e.set_defaults(fn=cmd_extract)

    v = sub.add_parser("eval", help="score predictions against labels")
    v.add_argument("labels")
    v.add_argument("preds")
    v.add_argument("--json", action="store_true")
    v.set_defaults(fn=cmd_eval)

    k = sub.add_parser("keygen", help="print a new data encryption key")
    k.set_defaults(fn=cmd_keygen)

    u = sub.add_parser("adduser", help="add or reset a user")
    u.add_argument("username")
    u.add_argument("role", choices=["adjuster", "reviewer", "admin"])
    u.add_argument("--users-file", default=None)
    u.set_defaults(fn=cmd_adduser)

    s = sub.add_parser("serve", help="run the review web app")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(fn=cmd_serve)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
