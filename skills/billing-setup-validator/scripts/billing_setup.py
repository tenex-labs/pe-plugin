#!/usr/bin/env python3
# Copyright 2026 Anthropic, PBC
# SPDX-License-Identifier: Apache-2.0
"""billing_setup: save the approved billing setup with its approval digests,
and check a saved one before it is used.

Standard library only. Two commands:

  emit    Step 9 of billing-setup-validator, after the yes. Records the
          approval with pe_common.approval_record over the saved exception
          report (the artifact shown) and the inputs it was built from (the
          signed contract file, the CRM quote or opportunity read, the
          config), then saves the payload with its envelope:

            python3 billing_setup.py emit --fields <fields.json> \\
                --report <saved exception report> --contract-file <file> \\
                --crm <file> [--crm <file>] --config <config> \\
                --approved-by "<name>" --approved-at <timestamp with zone> \\
                --out <handoffs/approved-billing-setup-<opportunity_id>.yaml>

          <fields.json> holds the payload fields as approved: portco, the
          identity fields, contract_ref {document, system, via}, the nine
          terms, total_contract_value and exception_report {ref,
          exception_count, dollar_at_risk, exceptions, first_invoice_date}.
          The script adds the approval, the three digests and input_paths.
          It refuses an input it cannot read: a yes over an input that was
          not read cannot be recorded.

  verify  ar-collections Step 3, before a saved setup is used. One result
          per payload; each opportunity stands or falls on its own:

            python3 billing_setup.py verify <payload> [<payload> ...] \\
                [--input <current file> ...] [--report <saved exception report>]

          The current inputs are the payload's own input_paths unless
          --input is given (one payload only). Unapproved when: the approval
          state is not approved; approved_by or approved_at is empty; the
          approval digests are absent (a setup saved before they were
          recorded); the exception report's digest differs from the approved
          digest; the saved exception report, when found, has changed; or any
          recorded input changed or can no longer be read (pc.stale_inputs).

Prints JSON. Exit codes: emit 0 saved, 2 refused or bad input; verify 0 all
approved, 1 any unapproved, 2 bad input. `--selftest` runs built-in cases.
"""

import argparse
import json
import os
import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3] / "shared" / "scripts"))
import pe_common as pc  # noqa: E402
import validate_handoff as vh  # noqa: E402

CONTRACT = "approved-billing-setup"
CONTRACT_VERSION = "1.3"
TERMS = ("bill_to_entity", "bill_to_address", "price", "quantity", "term_months",
         "billing_frequency", "payment_terms", "po_required", "tax_status")
REQUIRED = (("portco", "opportunity_id", "opportunity_id_verbatim", "account_id",
             "account_id_verbatim", "contract_ref") + TERMS + ("total_contract_value", "exception_report"))
REPORT_REQUIRED = ("ref", "exception_count", "dollar_at_risk", "exceptions")


class InputError(Exception):
    pass


# --- emit ---------------------------------------------------------------------

def _pairs(paths):
    """{name: path} keyed as pc._digest_map keys them, so input_paths and
    input_digests share their names."""
    keys = list(pc._digest_map(paths).keys())
    return dict(zip(keys, [str(p) for p in paths]))


def build(fields, *, report, contract_file, crm_files, config, approved_by, approved_at):
    missing = [k for k in REQUIRED if k not in fields or fields[k] is None]
    rep = fields.get("exception_report") or {}
    missing += ["exception_report.%s" % k for k in REPORT_REQUIRED if k not in rep]
    if missing:
        raise InputError("the approved fields are missing %s" % ", ".join(missing))
    if not crm_files:
        raise InputError("the CRM quote or opportunity read is needed (--crm)")
    inputs = [str(contract_file)] + [str(c) for c in crm_files] + [str(config)]
    unread = [p for p in inputs if not os.path.isfile(p)]
    if unread:
        raise InputError("cannot read %s; an approval over an input that was not read cannot be "
                         "recorded" % ", ".join(unread))
    try:
        rec = pc.approval_record(approved_by=approved_by, approved_at=approved_at,
                                 artifact_path=str(report), input_paths=inputs)
    except ValueError as e:
        raise InputError(str(e))
    payload = {"contract": CONTRACT, "contract_version": CONTRACT_VERSION}
    for k in ("portco", "opportunity_id", "opportunity_id_verbatim", "account_id", "account_id_verbatim"):
        payload[k] = fields[k]
    payload["contract_ref"] = dict(fields["contract_ref"], sha256=pc.sha256_file(str(contract_file)))
    payload.update({
        "approval_state": "approved",
        "approved_by": rec["approved_by"],
        "approved_at": rec["approved_at"],
        "approved_artifact_digest": rec["approved_artifact_digest"],
        "input_digests": rec["input_digests"],
        "input_paths": _pairs(inputs),
        "exception_report_path": str(report),
        "erp_setup_state": "drafted",
    })
    for k in TERMS + ("total_contract_value",):
        payload[k] = fields[k]
    er = {k: rep[k] for k in REPORT_REQUIRED}
    er["first_invoice_date"] = rep.get("first_invoice_date")
    payload["exception_report"] = dict({"ref": rep["ref"], "sha256": rec["approved_artifact_digest"]},
                                       **{k: v for k, v in er.items() if k != "ref"})
    return payload, inputs


def write_handoff(path, payload, env):
    """The envelope as a top-level `envelope:` block above the payload fields
    (shared/release-envelope.md), written as JSON, which YAML readers read;
    read back and compared."""
    doc = dict({"envelope": env}, **payload)
    text = json.dumps(doc, indent=1, ensure_ascii=False) + "\n"
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, str(path))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    with open(str(path), encoding="utf-8") as f:
        if json.load(f) != json.loads(text):
            raise IOError("read-back of %s differs from what was written" % path)
    return path


def cmd_emit(a):
    try:
        fields = json.loads(pathlib.Path(a.fields).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise InputError("cannot read the approved fields %s: %s" % (a.fields, e))
    payload, inputs = build(fields, report=a.report, contract_file=a.contract_file, crm_files=a.crm,
                            config=a.config, approved_by=a.approved_by, approved_at=a.approved_at)
    env = pc.envelope(portco=payload["portco"], period=payload["opportunity_id"],
                      scope=payload["opportunity_id"], sources=inputs + [str(a.report)],
                      config_path=a.config, release_state="approved", skill="billing-setup-validator",
                      run_date=a.run_date)
    findings = vh.validate(dict({"envelope": env}, **payload), CONTRACT, require_envelope=True)
    if findings:
        raise InputError("the payload fails its check: %s" % "; ".join(findings))
    write_handoff(a.out, payload, env)
    print(json.dumps({"written": str(a.out), "saved_line": pc.saved_line(a.out),
                      "approved_by": payload["approved_by"], "approved_at": payload["approved_at"],
                      "approved_artifact_digest": payload["approved_artifact_digest"],
                      "input_digests": payload["input_digests"]}, indent=2, ensure_ascii=False))
    return 0


# --- verify -------------------------------------------------------------------

def _unwrap(doc):
    if isinstance(doc, dict) and isinstance(doc.get("payload"), dict) and "envelope" in doc:
        return doc["payload"]
    return {k: v for k, v in (doc or {}).items() if k != "envelope"} if isinstance(doc, dict) else {}


def check(payload, current_inputs=None, report_path=None):
    """{opportunity_id, status, reasons, changed_inputs}. Reasons are plain
    words a controller can act on."""
    reasons, changed = [], []
    opp = payload.get("opportunity_id")
    if payload.get("approval_state") != "approved":
        reasons.append("the billing setup is not approved")
    if not payload.get("approved_by") or not payload.get("approved_at"):
        reasons.append("the approval does not name who approved it and when")
    rep = payload.get("exception_report") or {}
    art = payload.get("approved_artifact_digest")
    digests = payload.get("input_digests")
    contract_sha = (payload.get("contract_ref") or {}).get("sha256")
    if not art or not digests or not contract_sha or not rep.get("sha256"):
        reasons.append("the approval does not record what was approved (saved before that was "
                       "recorded); validate billing for this deal again")
    else:
        if rep.get("sha256") != art:
            reasons.append("the saved exception report is not the one approved")
        if contract_sha not in digests.values():
            reasons.append("the signed contract recorded does not match the inputs approved")
        rpath = report_path or payload.get("exception_report_path")
        if rpath:
            if not os.path.isfile(str(rpath)):
                reasons.append("the approved exception report can no longer be read (%s)"
                               % os.path.basename(str(rpath)))
            elif pc.sha256_file(str(rpath)) != art:
                reasons.append("the exception report has changed since it was approved")
        paths = current_inputs if current_inputs else list((payload.get("input_paths") or {}).values())
        changed = pc.stale_inputs({"input_digests": digests}, paths)
        for name in changed:
            reasons.append("%s has changed or can no longer be read since the approval" % name)
    return {"opportunity_id": opp,
            "status": "unapproved" if reasons else "approved",
            "reasons": reasons, "changed_inputs": changed,
            "payment_terms": payload.get("payment_terms") if not reasons else None}


def cmd_verify(a):
    if a.input and len(a.payload) > 1:
        raise InputError("--input applies to one payload at a time")
    results = []
    for p in a.payload:
        try:
            doc = vh.load(p)
        except (OSError, ValueError, vh.InputError) as e:
            raise InputError("cannot read %s: %s" % (p, e))
        res = check(_unwrap(doc), a.input, a.report)
        res["file"] = p
        results.append(res)
    print(json.dumps({"checked_at": pc.now(), "results": results}, indent=2, ensure_ascii=False))
    return 1 if any(r["status"] != "approved" for r in results) else 0


# --- selftest -----------------------------------------------------------------

def _selftest():
    with tempfile.TemporaryDirectory() as tmp:
        t = pathlib.Path(tmp)
        contract, crm, cfg, report = (t / "msa.pdf", t / "quote.json", t / "pe-config.yaml",
                                      t / "billing-setup-validator-OPP-1.json")
        contract.write_bytes(b"%PDF signed")
        crm.write_text('{"quote": 1}')
        cfg.write_text("meta: {portco: Example Co}\n")
        report.write_text('{"exception_count": 1}')
        fields = {
            "portco": "Example Co", "opportunity_id": "OPP-1", "opportunity_id_verbatim": "Deal 1",
            "account_id": "ACC-1", "account_id_verbatim": "Acme",
            "contract_ref": {"document": "msa.pdf", "system": "docusign", "via": "file export"},
            "bill_to_entity": "Acme", "bill_to_address": {"lines": ["1 Main"], "state": "MN", "country": "US"},
            "price": {"amount": 100, "currency": "USD", "per": "seat per year"}, "quantity": 10,
            "term_months": 12, "billing_frequency": "annual", "payment_terms": "Net 45",
            "po_required": True, "tax_status": {"exempt": False, "certificate": None},
            "total_contract_value": {"amount": 1000, "currency": "USD"},
            "exception_report": {"ref": "r", "exception_count": 1,
                                 "dollar_at_risk": {"amount": 1000, "currency": "USD"},
                                 "exceptions": [{"term": "payment_terms", "contract_value": "Net 45",
                                                 "crm_value": "Net 30", "kind": "field_mismatch"}],
                                 "first_invoice_date": None}}
        ff = t / "fields.json"
        ff.write_text(json.dumps(fields))
        ap = _parser()
        out = t / "handoffs" / "approved-billing-setup-OPP-1.yaml"
        emit = ["emit", "--fields", str(ff), "--report", str(report), "--contract-file", str(contract),
                "--crm", str(crm), "--config", str(cfg), "--approved-by", "Controller",
                "--approved-at", "2026-10-03T10:45:00-06:00", "--out", str(out)]
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            assert cmd_emit(ap.parse_args(emit)) == 0
        doc = vh.load(str(out))
        assert vh.validate(doc, CONTRACT, require_envelope=True) == []
        p = _unwrap(doc)
        assert doc["envelope"]["release_state"] == "approved"
        assert p["approved_artifact_digest"] == pc.sha256_file(str(report)) == p["exception_report"]["sha256"]
        assert p["contract_ref"]["sha256"] == p["input_digests"]["msa.pdf"] == pc.sha256_file(str(contract))
        assert set(p["input_digests"]) == {"msa.pdf", "quote.json", "pe-config.yaml"}
        assert p["erp_setup_state"] == "drafted" and p["contract_version"] == CONTRACT_VERSION
        ok = check(p)
        assert ok["status"] == "approved" and ok["payment_terms"] == "Net 45", ok

        # refusals at emit: no approver, an input not read, a field missing
        for bad, why in ((["--approved-by", ""], "approved_by"),
                         (["--crm", str(t / "gone.json")], "cannot read")):
            argv = list(emit)
            i = argv.index(bad[0])
            argv[i + 1] = bad[1]
            try:
                cmd_emit(ap.parse_args(argv))
                raise AssertionError("emit should refuse: %s" % why)
            except InputError as e:
                assert why in str(e), e
        try:
            build({k: v for k, v in fields.items() if k != "payment_terms"}, report=report,
                  contract_file=contract, crm_files=[crm], config=cfg, approved_by="M", approved_at="T")
            raise AssertionError("emit should refuse a missing term")
        except InputError as e:
            assert "payment_terms" in str(e)

        # a second opportunity, untouched by changes to the first
        contract2 = t / "o2" / "msa.pdf"
        contract2.parent.mkdir()
        contract2.write_bytes(b"%PDF other")
        p2, _ = build(dict(fields, opportunity_id="OPP-2"), report=report, contract_file=contract2,
                      crm_files=[crm], config=cfg, approved_by="M", approved_at="2026-10-03T10:45:00-06:00")

        # stale: the signed contract changed (this opportunity only)
        contract.write_bytes(b"%PDF amended")
        s = check(p)
        assert s["status"] == "unapproved" and s["changed_inputs"] == ["msa.pdf"], s
        assert s["payment_terms"] is None
        assert check(p2)["status"] == "approved"
        contract.write_bytes(b"%PDF signed")
        assert check(p)["status"] == "approved"

        # stale: an input vanished; the report changed; explicit --input paths
        crm.rename(t / "quote.moved")
        assert check(p)["changed_inputs"] == ["quote.json"]
        (t / "quote.moved").rename(crm)
        assert check(p, current_inputs=[str(contract), str(cfg)])["changed_inputs"] == ["quote.json"]
        report.write_text('{"exception_count": 0}')
        assert any("exception report has changed" in r for r in check(p)["reasons"])
        report.write_text('{"exception_count": 1}')

        # unapproved: no digests (older payload), mismatched report digest, no approver, not approved
        old = {k: v for k, v in p.items() if k not in ("approved_artifact_digest", "input_digests")}
        assert any("does not record what was approved" in r for r in check(old)["reasons"])
        assert check(dict(p, exception_report=dict(p["exception_report"], sha256="0" * 64)))["status"] == "unapproved"
        assert check(dict(p, approved_by=None))["status"] == "unapproved"
        assert check(dict(p, approval_state="draft"))["status"] == "unapproved"

        # the CLI: one result per payload, exit 1 when any is unapproved
        legacy = t / "legacy.yaml"
        legacy.write_text("contract: approved-billing-setup\ncontract_version: \"1.1\"\n"
                          "opportunity_id: OPP-9\napproval_state: approved\napproved_by: M\n"
                          "approved_at: 2026-10-03T10:45:00-06:00\npayment_terms: Net 30\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cmd_verify(ap.parse_args(["verify", str(out), str(legacy)]))
        res = {r["opportunity_id"]: r["status"] for r in json.loads(buf.getvalue())["results"]}
        assert rc == 1 and res == {"OPP-1": "approved", "OPP-9": "unapproved"}, (rc, res)
        with contextlib.redirect_stdout(io.StringIO()):
            assert cmd_verify(ap.parse_args(["verify", str(out)])) == 0
    print("billing_setup selftest: ok")
    return 0


def _parser():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    e = sub.add_parser("emit")
    e.add_argument("--fields", required=True)
    e.add_argument("--report", required=True, help="the saved exception report, exactly as shown")
    e.add_argument("--contract-file", required=True)
    e.add_argument("--crm", action="append", default=[], help="the CRM quote or opportunity read")
    e.add_argument("--config", required=True)
    e.add_argument("--approved-by", required=True)
    e.add_argument("--approved-at", required=True)
    e.add_argument("--out", required=True)
    e.add_argument("--run-date")
    v = sub.add_parser("verify")
    v.add_argument("payload", nargs="+")
    v.add_argument("--input", action="append", default=[])
    v.add_argument("--report")
    return ap


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "--selftest" in argv:
        return _selftest()
    a = _parser().parse_args(argv)
    try:
        if a.cmd == "emit":
            return cmd_emit(a)
        if a.cmd == "verify":
            return cmd_verify(a)
    except InputError as e:
        print(json.dumps({"error": str(e)}), file=sys.stderr)
        return 2
    _parser().print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
