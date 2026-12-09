#!/usr/bin/env python3
# Copyright 2026 Anthropic, PBC
# SPDX-License-Identifier: Apache-2.0
"""deal-coach: talk ratio and rep question count, computed the same way every run.

Standard library only. Reads one call transcript (a Zoom VTT, or a Zoom text
export with "[HH:MM:SS - HH:MM:SS] Speaker: text" cues), sums speaking time by
speaker and prints one JSON object (the figures block) to stdout.

The calculation:

  Talk ratio = rep speaking time / total call time; question count; next
  step set (yes/no, dated).

Three outcomes, each named in the output, never mixed:
  * talk_ratio_measured: every cue has a start and an end. Rep speaking time
    is the sum of (end - start) over the rep's cues.
  * talk_ratio_proxy: cues carry a start time only. Each turn runs from its
    start to the next turn's start; the last turn runs to the stated call end
    (the "Duration:" header). With no stated call end the last turn is not
    counted and is named. The method is printed; a proxy is never reported
    as measured.
  * not measured: the file cannot be parsed, has no speaker labels, or the
    rep is not among the speakers. The reason is printed.

Total call time is the stated "Duration:" header when present; otherwise the
span from 00:00:00 to the last cue end (VTT timestamps run from call start).
The basis used is printed.

Rep question count = the number of "?" on the rep's cues (method printed).

Exit codes: 0 ok (including a not-measured result); 2 bad arguments.
"""

import argparse
import hashlib
import json
import os
import re
import sys
from decimal import Decimal, ROUND_HALF_UP

SCRIPT_VERSION = "1.0.1"
NOT_MEASURED = "not measured"

TS = r"(\d{1,2}:)?\d{1,2}:\d{2}(?:[.,]\d{1,3})?"
VTT_CUE = re.compile(r"^\s*(?P<s>%s)\s*-->\s*(?P<e>%s)" % (TS, TS))
BRACKET_RANGE = re.compile(r"^\s*\[(?P<s>%s)\s*-\s*(?P<e>%s)\]\s*(?P<rest>.*)$" % (TS, TS))
BRACKET_START = re.compile(r"^\s*\[?(?P<s>%s)\]?\s+(?P<rest>[^\d\s].*)$" % TS)
SPEAKER = re.compile(r"^\s*(?:<v\s+(?P<v>[^>]+)>(?P<vt>.*?)(?:</v>)?|(?P<n>[^:<>]{1,80}?):\s+(?P<t>.*))\s*$")
DURATION = re.compile(r"^\s*Duration:\s*(?P<d>%s)\s*$" % TS, re.I)


def secs(ts):
    ts = ts.replace(",", ".")
    parts = ts.split(":")
    if len(parts) == 2:
        parts = ["0"] + parts
    h, m, s = parts
    return Decimal(h) * 3600 + Decimal(m) * 60 + Decimal(s)


def split_speaker(text):
    m = SPEAKER.match(text)
    if not m:
        return None, text.strip()
    if m.group("v"):
        return m.group("v").strip(), (m.group("vt") or "").strip()
    return m.group("n").strip(), m.group("t").strip()


def parse(text):
    """Return (cues, stated_duration, fmt). cues: [{speaker, start, end|None, text}]."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    stated = None
    for ln in lines[:20]:
        dm = DURATION.match(ln)
        if dm:
            stated = secs(dm.group("d"))
    cues = []
    if lines and lines[0].lstrip("﻿").startswith("WEBVTT"):
        i = 0
        while i < len(lines):
            m = VTT_CUE.match(lines[i])
            if m:
                body = []
                i += 1
                while i < len(lines) and lines[i].strip():
                    body.append(lines[i].strip())
                    i += 1
                spk, txt = split_speaker(" ".join(body))
                cues.append({"speaker": spk, "start": secs(m.group("s")),
                             "end": secs(m.group("e")), "text": txt})
            i += 1
        return cues, stated, "vtt"
    fmt = None
    for ln in lines:
        m = BRACKET_RANGE.match(ln)
        if m:
            spk, txt = split_speaker(m.group("rest"))
            cues.append({"speaker": spk, "start": secs(m.group("s")),
                         "end": secs(m.group("e")), "text": txt})
            fmt = fmt or "zoom_text_ranges"
            continue
        m = BRACKET_START.match(ln)
        if m:
            spk, txt = split_speaker(m.group("rest"))
            cues.append({"speaker": spk, "start": secs(m.group("s")),
                         "end": None, "text": txt})
            fmt = fmt or "zoom_text_starts"
    return cues, stated, fmt


def ratio(num, den):
    return float((num / den).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP))


def compute(text, rep, source_name="transcript"):
    out = {
        "script": "deal-coach/talk_ratio.py", "script_version": SCRIPT_VERSION,
        "source": source_name, "rep": rep,
        "talk_ratio_measured": None, "talk_ratio_proxy": None,
        "proxy_method": None, "status": None, "reason": None,
        "rep_speaking_seconds": None, "total_call_seconds": None,
        "total_call_basis": None, "seconds_by_speaker": {},
        "rep_question_count": None,
        "question_count_method": "count of '?' on the rep's cues",
        "notes": [],
    }
    try:
        cues, stated, fmt = parse(text)
    except Exception as exc:  # unparseable is a result, not a crash
        out.update(status=NOT_MEASURED, reason="transcript could not be parsed: %s" % exc)
        return out
    out["format"] = fmt
    if not cues:
        out.update(status=NOT_MEASURED,
                   reason="no timed cues found (no timing): talk ratio not measured")
        return out
    if any(c["speaker"] is None for c in cues):
        out.update(status=NOT_MEASURED,
                   reason="%d cue(s) have no speaker label: the rep's turns cannot be told apart"
                   % sum(1 for c in cues if c["speaker"] is None))
        return out
    speakers = sorted({c["speaker"] for c in cues})
    if rep not in speakers:
        out.update(status=NOT_MEASURED,
                   reason="rep %r is not a speaker label in the transcript (labels: %s); ask which speaker is the rep"
                   % (rep, ", ".join(speakers)))
        return out
    out["rep_question_count"] = sum(c["text"].count("?") for c in cues if c["speaker"] == rep)

    measured = all(c["end"] is not None for c in cues)
    by = {}
    if measured:
        spans = {}
        for c in cues:
            if c["end"] < c["start"]:
                out.update(status=NOT_MEASURED,
                           reason="a cue ends before it starts at %s" % c["start"])
                return out
            spans.setdefault(c["speaker"], []).append((c["start"], c["end"]))
        # Overlapping cues for one speaker count once: merge them before summing,
        # so a speaker never talks for longer than the call.
        for spk, ivs in spans.items():
            ivs.sort()
            total_spk, cur_s, cur_e = Decimal(0), ivs[0][0], ivs[0][1]
            for s, e in ivs[1:]:
                if s <= cur_e:
                    cur_e = max(cur_e, e)
                else:
                    total_spk += cur_e - cur_s
                    cur_s, cur_e = s, e
            by[spk] = total_spk + (cur_e - cur_s)
        last_end = max(c["end"] for c in cues)
    else:
        cues = sorted(cues, key=lambda c: c["start"])
        for i, c in enumerate(cues):
            if i + 1 < len(cues):
                d = cues[i + 1]["start"] - c["start"]
            elif stated is not None:
                d = stated - c["start"]
            else:
                out["notes"].append("last turn (%s at %ss) not counted: no stated call end"
                                    % (c["speaker"], c["start"]))
                continue
            by[c["speaker"]] = by.get(c["speaker"], Decimal(0)) + max(d, Decimal(0))
        last_end = stated if stated is not None else cues[-1]["start"]

    if stated is not None:
        total, basis = stated, "stated Duration header"
    else:
        total, basis = last_end, "00:00:00 to the last cue end"
    rep_secs = by.get(rep, Decimal(0))
    out["seconds_by_speaker"] = {k: float(v) for k, v in sorted(by.items())}
    out["rep_speaking_seconds"] = float(rep_secs)
    out["total_call_seconds"] = float(total)
    out["total_call_basis"] = basis
    if total <= 0:
        out.update(status=NOT_MEASURED, reason="total call time is zero")
        return out
    if measured:
        out["talk_ratio_measured"] = ratio(rep_secs, total)
        out["status"] = "measured"
    else:
        out["talk_ratio_proxy"] = ratio(rep_secs, total)
        out["proxy_method"] = ("cues have start times only: each turn runs to the next turn's start; "
                               "the last turn runs to the stated call end, or is not counted when there is none")
        out["status"] = "proxy, not measured"
    return out


def selftest():
    zoom = ("Zoom transcript export\nDuration: 00:13:00\n---\n"
            "[00:00:05 - 00:00:50] Buyer: Has that changed?\n"
            "[00:00:52 - 00:01:52] Rep: Nine.\n"
            "[00:03:16 - 00:07:16] Buyer: Let me show you.\n"
            "[00:08:30 - 00:09:10] Buyer: What would you need?\n"
            "[00:10:39 - 00:11:09] Buyer: Have you talked to your CFO?\n"
            "[00:12:03 - 00:12:38] Buyer: Can we book Thursday?\n")
    r = compute(zoom, "Buyer")
    assert r["status"] == "measured", r
    assert r["rep_speaking_seconds"] == 390.0 and r["total_call_seconds"] == 780.0, r
    assert r["talk_ratio_measured"] == 0.5 and r["talk_ratio_proxy"] is None, r
    assert r["rep_question_count"] == 4, r
    vtt = ("WEBVTT\n\n1\n00:00:00.000 --> 00:00:30.000\n<v Rep A>Hello?</v>\n\n"
           "2\n00:00:30.000 --> 00:01:30.000\nBuyer B: Hi there.\n")
    r = compute(vtt, "Rep A")
    assert r["status"] == "measured" and r["talk_ratio_measured"] == 0.333333, r
    starts = "Duration: 00:02:00\n[00:00:00] Rep A: Hi?\n[00:00:30] Buyer B: Hello.\n[00:01:30] Rep A: Bye.\n"
    r = compute(starts, "Rep A")
    assert r["talk_ratio_measured"] is None and r["talk_ratio_proxy"] == 0.5, r
    assert r["proxy_method"] and r["status"] == "proxy, not measured", r
    r = compute(starts.replace("Duration: 00:02:00\n", ""), "Rep A")
    assert r["talk_ratio_proxy"] == 0.333333 and r["notes"], r
    r = compute("just some pasted notes with no timing\n", "Rep A")
    assert r["status"] == NOT_MEASURED and r["reason"], r
    overlap = ("WEBVTT\n\n00:00:00.000 --> 00:00:08.000\n<v Rep>Hi.</v>\n\n"
               "00:00:02.000 --> 00:00:10.000\n<v Rep>Still me.</v>\n")
    r = compute(overlap, "Rep")   # overlapping cues: 10 s of speech, not 16
    assert r["rep_speaking_seconds"] == 10.0 and r["talk_ratio_measured"] == 1.0, r
    r = compute(zoom, "Someone Else")
    assert r["status"] == NOT_MEASURED and "not a speaker" in r["reason"], r
    print("talk_ratio selftest: ok")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description="Talk ratio from a call transcript; prints the figures block as JSON.")
    p.add_argument("transcript", nargs="?", help="a Zoom VTT or Zoom text export")
    p.add_argument("--rep", help="the rep's speaker label (the CRM opportunity owner)")
    p.add_argument("--run-date", help="YYYY-MM-DD; recorded in the envelope")
    p.add_argument("--portco")
    p.add_argument("--out", help="also write the JSON here, wrapped in the release envelope")
    p.add_argument("--selftest", action="store_true")
    a = p.parse_args(argv)
    if a.selftest:
        return selftest()
    if not a.transcript or not a.rep:
        p.error("transcript and --rep are required")
    name = os.path.basename(a.transcript)
    try:
        with open(a.transcript, "rb") as fh:
            raw = fh.read()
        text = raw.decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        result = compute("", a.rep, name)
        result.update(status=NOT_MEASURED, reason="file could not be read: %s" % exc)
        raw = None
    else:
        result = compute(text, a.rep, name)
        result["source_sha256"] = hashlib.sha256(raw).hexdigest()
    result["run_date"] = a.run_date
    print(json.dumps(result, indent=2, sort_keys=True))
    if a.out:
        import pathlib
        sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3] / "shared" / "scripts"))
        try:
            import pe_common as pc
        except ImportError:
            print("cannot write --out: shared/scripts/pe_common.py not found", file=sys.stderr)
            return 2
        env = pc.envelope(portco=a.portco, period=a.run_date, scope="call:%s" % name,
                          sources=[a.transcript], revision=1, release_state="draft",
                          blockers=[result["reason"]] if result.get("reason") else [],
                          skill="deal-coach", run_date=a.run_date)
        try:
            pc.write_json(a.out, result, env)
        except OSError as e:
            print("talk_ratio.py: not saved: %s could not be written (%s)" % (a.out, e), file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
