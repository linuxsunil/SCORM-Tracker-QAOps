#!/usr/bin/env python3
"""
SCORM-Tracker-QAOps: Automated SCORM 1.2 Telemetry & Headless Auditor
Author: Sunil Kumar Iyer (github.com/linuxsunil)
License: MIT

Modes:
  --mode pass   Navigate + click correct quiz answers → expects lesson_status=passed
  --mode fail   Navigate + click wrong quiz answers   → expects lesson_status=failed
  --mode both   Run pass AND fail sequentially, write two reports + a diff summary
  --mode crawl  Original dumb click-through (no quiz interaction) — legacy default
"""

import os
import sys
import time
import json
import argparse
import http.server
import socketserver
import threading
from datetime import datetime
from playwright.sync_api import sync_playwright

# ─────────────────────────────────────────────────────────────
# 1. Background Local HTTP Server
# ─────────────────────────────────────────────────────────────
class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

def start_local_server(directory, port=8765):
    handler = lambda *args, **kwargs: QuietHandler(*args, directory=directory, **kwargs)
    httpd = socketserver.TCPServer(("", port), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd

# ─────────────────────────────────────────────────────────────
# 2. SCORM 1.2 Mock Engine (injected before page scripts run)
# ─────────────────────────────────────────────────────────────
SCORM_MOCK_SCRIPT = """
window.SCORM_LOGS = [];
window.SCORM_STORE = {
    "cmi.core.lesson_status": "not attempted",
    "cmi.core.student_id": "QA_PLAYWRIGHT_BOT",
    "cmi.core.student_name": "Auditor, Automated",
    "cmi.core.score.raw": "",
    "cmi.suspend_data": "",
    "cmi.core.lesson_location": ""
};

window.API = {
    LMSInitialize: function(param) {
        window.SCORM_STORE["cmi.core.lesson_status"] = "incomplete";
        window.SCORM_LOGS.push({ action: "LMSInitialize", param: param, time: Date.now() });
        return "true";
    },
    LMSGetValue: function(param) {
        var val = window.SCORM_STORE[param] || "";
        window.SCORM_LOGS.push({ action: "LMSGetValue", param: param, val: val, time: Date.now() });
        return val;
    },
    LMSSetValue: function(param, val) {
        window.SCORM_STORE[param] = String(val);
        window.SCORM_LOGS.push({ action: "LMSSetValue", param: param, val: String(val), time: Date.now() });
        return "true";
    },
    LMSCommit: function(param) {
        window.SCORM_LOGS.push({ action: "LMSCommit", param: param, time: Date.now() });
        return "true";
    },
    LMSFinish: function(param) {
        window.SCORM_LOGS.push({ action: "LMSFinish", param: param, time: Date.now() });
        return "true";
    },
    LMSGetLastError: function() { return "0"; },
    LMSGetErrorString: function(code) { return "No error"; },
    LMSGetDiagnostic: function(code) { return "No error"; }
};
"""

# ─────────────────────────────────────────────────────────────
# 3. Quiz Answer Maps (keyed to index_lms.html option text)
#
#    index_lms.html: 10-slide Storyline 360 interaction simulation
#    MCQ slides 3–5 — correct answers: Q1=C, Q2=B, Q3=B
#    Slides 6–9 — Dropdown Match, Sequence Rank, Hotspot, True/False
#    (non-MCQ slides are not auto-interacted; Submit must be clicked by tester)
#
#    Each entry is a substring that uniquely identifies the option div text.
# ─────────────────────────────────────────────────────────────
QUIZ_ANSWERS = {
    "pass": {
        # slide 3 — Q1: correct = C "4096 characters"
        3: "4096 characters",
        # slide 4 — Q2: correct = B "LMSCommit"
        4: "LMSCommit",
        # slide 5 — Q3: correct = B "scormdriver.js"
        5: "scormdriver.js",
    },
    "fail": {
        # slide 3 — Q1: wrong = A "1024 characters"
        3: "1024 characters",
        # slide 4 — Q2: wrong = A "LMSGetValue"
        4: "LMSGetValue",
        # slide 5 — Q3: wrong = A "wider viewport"
        5: "wider viewport",
    }
}

# MCQ slides — only these get automated option-click + Submit interaction.
# Slides 6 (Dropdown), 7 (Rank), 8 (Hotspot), 9 (T/F) require manual
# interaction in the browser studio; in headless mode they are navigated past.
QUIZ_SLIDES = {3, 4, 5}

# Next button selectors — ordered by specificity
NEXT_SELECTORS = [
    "#next-btn",                                    # index_lms.html native
    "#next",
    "[data-acc-text='Next']",
    "[data-acc-text='next']",
    ".nav-next",
    "button.next",
    "#slide-window [role='button'][aria-label*='Next']",
    "#slide-window [role='button'][aria-label*='next']",
]

# ─────────────────────────────────────────────────────────────
# 4. Single-run audit engine
# ─────────────────────────────────────────────────────────────
def run_single_audit(page, target_url, quiz_mode, max_slides, label):
    """
    Navigate through the course in one Playwright page session.
    quiz_mode: "pass" | "fail" | "crawl"
    """
    network_failures = []
    console_errors = []

    page.on("requestfailed", lambda req: network_failures.append({
        "url": req.url, "failure": req.failure
    }))
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

    print(f"\n  ▶ [{label}] Loading {target_url}")
    try:
        page.goto(target_url, timeout=30000, wait_until="networkidle")
    except Exception as e:
        print(f"  ⚠️  Page load warning: {e}")

    page.wait_for_timeout(2000)

    current_slide = 1
    slide_count = 1

    print(f"  ▶ [{label}] Simulating learner ({quiz_mode} path)...")

    for _ in range(max_slides):
        # ── Quiz interaction ──────────────────────────────────
        if quiz_mode in ("pass", "fail") and current_slide in QUIZ_SLIDES:
            answer_text = QUIZ_ANSWERS[quiz_mode][current_slide]
            try:
                # Wait for option divs to be present in the DOM before attempting
                # interaction — guards against timing race on first quiz slide (slide 3)
                # where the bot may arrive before the slide has fully rendered.
                page.wait_for_selector(".option", timeout=3000)

                # Click the matching option div
                option = page.locator(f".option:has-text('{answer_text}')").first
                if option.is_visible(timeout=2000):
                    option.click(timeout=2000)
                    print(f"    ✎ Q{current_slide - 2}: clicked option containing '{answer_text}'")
                    page.wait_for_timeout(400)

                    # Click Submit
                    submit = page.locator("#submit-btn")
                    if submit.is_visible(timeout=2000):
                        submit.click(timeout=2000)
                        print(f"    ✔ Q{current_slide - 2}: submitted")
                        page.wait_for_timeout(600)
            except Exception as e:
                print(f"    ⚠️  Could not interact with quiz on slide {current_slide}: {e}")

            # Debug: read back suspend_data to confirm click landed
            try:
                sd_raw = page.evaluate("() => { try { return window.SCORM_STORE['cmi.suspend_data'] || '' } catch(e) { return '' } }")
                if sd_raw:
                    import json as _json
                    sd = _json.loads(sd_raw)
                    print(f"    🔍 MCQ state after slide {current_slide}: {sd.get('mcq', {})}")
            except Exception:
                pass

        # ── Navigate to next slide ────────────────────────────
        clicked = False
        for sel in NEXT_SELECTORS:
            btn = page.locator(sel).first
            try:
                if btn.is_visible(timeout=500) and not btn.is_disabled():
                    btn.click(timeout=1000)
                    clicked = True
                    current_slide += 1
                    slide_count += 1
                    page.wait_for_timeout(1000)
                    break
            except Exception:
                continue

        if not clicked:
            # Results slide reached or no next button
            break

    # Give course time to commit final state + LMSFinish
    page.wait_for_timeout(2500)

    store_data = page.evaluate("() => window.SCORM_STORE || {}")
    call_logs  = page.evaluate("() => window.SCORM_LOGS  || []")

    return store_data, call_logs, network_failures, console_errors, slide_count


# ─────────────────────────────────────────────────────────────
# 5. Build + print report for one run
# ─────────────────────────────────────────────────────────────
def build_report(course_dir, entry_file, quiz_mode, store_data, call_logs,
                 network_failures, console_errors, slide_count,
                 expected_status=None):

    lesson_status  = store_data.get("cmi.core.lesson_status", "unknown")
    raw_score      = store_data.get("cmi.core.score.raw", "N/A")
    suspend_data   = store_data.get("cmi.suspend_data", "")
    suspend_length = len(suspend_data)

    warnings = []

    # Suspend data overflow
    if suspend_length > 4096:
        w = f"CRITICAL: cmi.suspend_data overflowed by {suspend_length - 4096} chars!"
        warnings.append(w)
    elif suspend_length > 3500:
        w = f"WARNING: cmi.suspend_data approaching limit ({suspend_length}/4096)."
        warnings.append(w)

    # Status assertion
    if expected_status and lesson_status != expected_status:
        w = (f"ASSERTION FAILED: expected lesson_status='{expected_status}' "
             f"but got '{lesson_status}'.")
        warnings.append(w)
    elif lesson_status not in ("passed", "completed", "failed"):
        w = f"WARNING: Final lesson_status is '{lesson_status}' — unexpected terminal state."
        warnings.append(w)

    if network_failures:
        for nf in network_failures:
            warnings.append(f"NETWORK_ERROR: {nf.get('url')} — {nf.get('failure')}")

    # Print summary
    status_icon = "✅" if not warnings else "⚠️ "
    print(f"\n  {'─'*52}")
    print(f"  {status_icon} [{quiz_mode.upper()} RUN] Results")
    print(f"  {'─'*52}")
    print(f"  Slides traversed  : {slide_count}")
    print(f"  Lesson status     : {lesson_status.upper()}")
    print(f"  Raw score         : {raw_score}")
    print(f"  Suspend data      : {suspend_length} / 4096 bytes ({round(suspend_length/4096*100,1)}%)")
    print(f"  Total SCORM calls : {len(call_logs)}")
    if warnings:
        for w in warnings:
            print(f"  ⚠️  {w}")

    return {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "mode": quiz_mode,
        "target": course_dir,
        "entry_file": entry_file,
        "summary": {
            "status": lesson_status,
            "score": raw_score,
            "suspend_data_bytes": suspend_length,
            "total_calls": len(call_logs),
            "warnings_count": len(warnings),
            "assertion": (
                "PASS" if (expected_status and lesson_status == expected_status)
                else ("N/A" if not expected_status else "FAIL")
            )
        },
        "warnings": warnings,
        "network_errors": network_failures,
        "console_errors": console_errors,
        "scorm_final_store": store_data,
        "telemetry_log": call_logs,
    }


# ─────────────────────────────────────────────────────────────
# 6. Main orchestrator
# ─────────────────────────────────────────────────────────────
def run_scorm_audit(course_dir, quiz_mode="both", max_slides=40,
                    headless=True, report_out="scorm_audit_report.json"):

    course_dir = os.path.abspath(course_dir)
    if not os.path.exists(course_dir):
        print(f"❌ Course directory not found: {course_dir}")
        sys.exit(1)

    entry_candidates = ["index_lms.html", "story.html", "index.html"]
    entry_file = next(
        (f for f in entry_candidates if os.path.exists(os.path.join(course_dir, f))), None
    )
    if not entry_file:
        print(f"❌ No SCORM launch file found in {course_dir}")
        sys.exit(1)

    port = 8765
    server = start_local_server(course_dir, port=port)
    target_url = f"http://localhost:{port}/{entry_file}"

    print(f"\n{'='*58}")
    print(f"  🚀 SCORM-Tracker-QAOps  |  Headless Audit")
    print(f"{'='*58}")
    print(f"  📁 Course  : {course_dir}")
    print(f"  🌐 Entry   : {entry_file}")
    print(f"  🎯 Mode    : {quiz_mode.upper()}")
    print(f"  👁️  Headed  : {not headless}")
    print(f"{'='*58}")

    # Decide which runs to execute
    if quiz_mode == "both":
        runs = [("pass", "passed"), ("fail", "failed")]
    elif quiz_mode == "pass":
        runs = [("pass", "passed")]
    elif quiz_mode == "fail":
        runs = [("fail", "failed")]
    else:  # crawl — legacy dumb nav
        runs = [("crawl", None)]

    reports = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)

        for (run_mode, expected) in runs:
            context = browser.new_context()
            context.add_init_script(SCORM_MOCK_SCRIPT)
            page = context.new_page()

            store, logs, net_errs, con_errs, slides = run_single_audit(
                page, target_url, run_mode, max_slides, run_mode.upper()
            )
            context.close()

            report = build_report(
                course_dir, entry_file, run_mode,
                store, logs, net_errs, con_errs, slides,
                expected_status=expected
            )
            reports.append(report)

        browser.close()

    server.shutdown()

    # ── Write output ─────────────────────────────────────────
    if quiz_mode == "both":
        # Write individual reports
        base = os.path.splitext(report_out)[0]
        pass_path = f"{base}_pass.json"
        fail_path = f"{base}_fail.json"
        with open(pass_path, "w", encoding="utf-8") as f:
            json.dump(reports[0], f, indent=2)
        with open(fail_path, "w", encoding="utf-8") as f:
            json.dump(reports[1], f, indent=2)

        # Write a diff summary
        p_sum = reports[0]["summary"]
        f_sum = reports[1]["summary"]
        diff = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "mode": "both",
            "pass_run": {
                "assertion": p_sum["assertion"],
                "status": p_sum["status"],
                "score": p_sum["score"],
                "suspend_data_bytes": p_sum["suspend_data_bytes"],
                "total_calls": p_sum["total_calls"],
                "warnings": reports[0]["warnings"],
            },
            "fail_run": {
                "assertion": f_sum["assertion"],
                "status": f_sum["status"],
                "score": f_sum["score"],
                "suspend_data_bytes": f_sum["suspend_data_bytes"],
                "total_calls": f_sum["total_calls"],
                "warnings": reports[1]["warnings"],
            },
            "overall_result": (
                "ALL_ASSERTIONS_PASSED"
                if p_sum["assertion"] == "PASS" and f_sum["assertion"] == "PASS"
                else "ASSERTION_FAILURES_DETECTED"
            )
        }
        with open(report_out, "w", encoding="utf-8") as f:
            json.dump(diff, f, indent=2)

        print(f"\n{'='*58}")
        print(f"  📄 Pass report  → {pass_path}")
        print(f"  📄 Fail report  → {fail_path}")
        print(f"  📄 Diff summary → {report_out}")
        result_icon = "✅" if diff["overall_result"] == "ALL_ASSERTIONS_PASSED" else "❌"
        print(f"  {result_icon} Overall: {diff['overall_result']}")
        print(f"{'='*58}\n")

    else:
        with open(report_out, "w", encoding="utf-8") as f:
            json.dump(reports[0], f, indent=2)
        print(f"\n  ✅ Report saved → {report_out}\n")


# ─────────────────────────────────────────────────────────────
# 7. CLI entry point
# ─────────────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="SCORM-Tracker-QAOps — Headless SCORM 1.2 Auditor",
        formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--course", "-c", required=True,
        help="Path to unzipped Storyline/Rise SCORM output folder")
    parser.add_argument("--mode", "-m", default="both",
        choices=["pass", "fail", "both", "crawl"],
        help=(
            "pass  — click correct answers, assert lesson_status=passed\n"
            "fail  — click wrong answers,   assert lesson_status=failed\n"
            "both  — run pass then fail, write 3 output files  [default]\n"
            "crawl — legacy dumb click-through, no quiz interaction"
        ))
    parser.add_argument("--max-slides", "-s", type=int, default=40,
        help="Maximum slides to traverse per run (default: 40)")
    parser.add_argument("--headed", action="store_true",
        help="Show browser window (default: headless)")
    parser.add_argument("--output", "-o", default="scorm_audit_report.json",
        help="Output JSON path (default: scorm_audit_report.json)")

    args = parser.parse_args()
    run_scorm_audit(
        course_dir=args.course,
        quiz_mode=args.mode,
        max_slides=args.max_slides,
        headless=not args.headed,
        report_out=args.output,
    )