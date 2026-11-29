#!/usr/bin/env python3
"""
SCORM-Tracker-QAOps: Automated SCORM 1.2 Telemetry & Headless Auditor
Author: Sunil Kumar Iyer (github.com/linuxsunil)
License: MIT

Quick Start — run from the repo root:
  python scripts/scorm_tester.py --course samples/sample_course --mode all        # recommended
  python scripts/scorm_tester.py --course samples/sample_course --mode pass
  python scripts/scorm_tester.py --course samples/sample_course --mode fail
  python scripts/scorm_tester.py --course samples/sample_course --mode threshold
  python scripts/scorm_tester.py --course samples/sample_course --mode both
  python scripts/scorm_tester.py --course samples/sample_course --mode crawl

  Replace samples/sample_course with the path to your own unzipped SCORM folder.
  Add --headed to watch the browser interact live.

Modes:
  --mode pass       Navigate + click correct quiz answers → expects lesson_status=passed
  --mode fail       Navigate + click wrong quiz answers   → expects lesson_status=failed
  --mode threshold  Click 3/5 correct (exactly 60%) → asserts boundary pass at score=60
  --mode both       Run pass + fail sequentially, write two reports + a diff summary
  --mode all        Run pass + fail + threshold, write four reports + combined summary
  --mode crawl      Original dumb click-through (no quiz interaction) — legacy default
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
    socketserver.TCPServer.allow_reuse_address = True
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
        # slide 3 — Q1: correct = C "4,096 characters"
        3: "4,096 characters",
        # slide 4 — Q2: correct = B "LMSCommit"
        4: "LMSCommit",
        # slide 5 — Q3: correct = B "scormdriver.js"
        5: "scormdriver.js",
    },
    "fail": {
        # slide 3 — Q1: wrong = A "1,024 characters"
        3: "1,024 characters",
        # slide 4 — Q2: wrong = A "LMSGetValue"
        4: "LMSGetValue",
        # slide 5 — Q3: wrong = A "wider viewport"
        5: "wider viewport",
    },
    # threshold: correct MCQs only (3/5 interactions = 60%) — exact pass boundary
    "threshold": {
        3: "4,096 characters",
        4: "LMSCommit",
        5: "scormdriver.js",
    },
}

# MCQ slides — automated option-click + Submit interaction.
QUIZ_SLIDES = {3, 4, 5}

# Non-MCQ interaction slides — each has its own handler in run_single_audit.
# Slide 6: Dropdown Match  (4 <select> elements + Submit)
# Slide 7: Drag-to-Rank    (not automated — drag API not reliable headless)
# Slide 8: Hotspot         (click correct cell + Submit)
# Slide 9: True/False      (click 4 buttons + Submit)
NON_MCQ_SLIDES = {6, 8, 9}

# Correct answers for Dropdown Match (slide 6): match-0→B, match-1→C, match-2→D, match-3→A
MATCH_ANSWERS = {
    "pass":      ["B","C","D","A"],   # all correct
    "fail":      ["A","A","A","B"],   # all wrong
    "threshold": ["A","A","A","B"],   # wrong — keep score at 3/5
}

# Correct answer for Hotspot (slide 8): cell index 1 (#hs-1)
HOTSPOT_ANSWER = {
    "pass":      "hs-1",   # correct
    "fail":      "hs-0",   # wrong
    "threshold": "hs-0",   # wrong — keep score at 3/5
}

# Correct answers for T/F (slide 9): TF_CORRECT = ["true","false","true","false"]
# Button IDs: tf-t{n} = True button for question n, tf-f{n} = False button
TF_ANSWERS = {
    # Q0=True, Q1=False, Q2=True, Q3=False
    "pass":      ["tf-t0", "tf-f1", "tf-t2", "tf-f3"],   # all correct
    "fail":      ["tf-f0", "tf-t1", "tf-f2", "tf-t3"],   # all wrong
    "threshold": ["tf-f0", "tf-t1", "tf-f2", "tf-t3"],   # all wrong — keep score at 3/5
}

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
    quiz_mode: "pass" | "fail" | "threshold" | "crawl"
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
        # ── MCQ interaction (slides 3–5) ──────────────────────
        if quiz_mode in ("pass", "fail", "threshold") and current_slide in QUIZ_SLIDES:
            answer_text = QUIZ_ANSWERS[quiz_mode][current_slide]
            try:
                # Extra settle time on first MCQ slide — renderSlide() must
                # finish toggling .active before the option onclick handlers fire.
                if current_slide == min(QUIZ_SLIDES):
                    page.wait_for_timeout(800)

                # Wait for the option divs in the active panel to be visible.
                # display:none on inactive panels means we must scope to .active.
                page.wait_for_selector(".slide-panel.active .option", state="visible", timeout=4000)

                # Use JS .click() directly rather than Playwright pointer simulation.
                # Playwright's click dispatches pointer/mouse events which can race
                # with inline onclick handler registration on the first MCQ slide.
                # The browser's native element.click() runs the onclick synchronously,
                # guaranteeing selectOption() fires and gradeMCQ() records the answer.
                clicked = page.evaluate(f"""() => {{
                    const opts = document.querySelectorAll('.slide-panel.active .option');
                    for (const o of opts) {{
                        if (o.textContent.includes('{answer_text}')) {{
                            o.click();
                            return true;
                        }}
                    }}
                    return false;
                }}""")
                if clicked:
                    print(f"    ✎ Q{current_slide - 2}: clicked option containing '{answer_text}' ✓")
                    page.wait_for_timeout(400)

                    # Click Submit
                    submit = page.locator("#submit-btn")
                    if submit.is_visible(timeout=2000):
                        submit.click(timeout=2000)
                        print(f"    ✔ Q{current_slide - 2}: submitted")
                        page.wait_for_timeout(600)
                else:
                    # Dump option texts to diagnose mismatch
                    opts_text = page.evaluate("""() => {
                        const opts = document.querySelectorAll('.slide-panel.active .option');
                        return Array.from(opts).map(o => o.textContent.trim());
                    }""")
                    print(f"    ⚠️  Q{current_slide - 2}: option '{answer_text}' not found. Visible options: {opts_text}")
            except Exception as e:
                print(f"    ⚠️  Could not interact with MCQ on slide {current_slide}: {e}")

            # Debug: read back suspend_data to confirm click landed
            try:
                sd_raw = page.evaluate("() => { try { return window.SCORM_STORE['cmi.suspend_data'] || '' } catch(e) { return '' } }")
                if sd_raw:
                    import json as _json
                    sd = _json.loads(sd_raw)
                    print(f"    🔍 MCQ state after slide {current_slide}: {sd.get('mcq', {})}")
            except Exception:
                pass

        # ── Non-MCQ interaction (slides 6, 8, 9) ─────────────
        elif quiz_mode in ("pass", "fail", "threshold") and current_slide in NON_MCQ_SLIDES:
            try:
                if current_slide == 6:
                    # Dropdown Match: set all 4 <select> elements then Submit
                    page.wait_for_selector(".slide-panel.active select", state="visible", timeout=3000)
                    vals = MATCH_ANSWERS[quiz_mode]
                    for i, val in enumerate(vals):
                        sel = page.locator(f"#match-{i}")
                        if sel.is_visible(timeout=1000):
                            sel.select_option(val)
                            page.wait_for_timeout(100)
                    print(f"    ✎ Slide 6 (Match): set dropdowns to {vals}")
                    submit = page.locator("#submit-btn")
                    if submit.is_visible(timeout=2000):
                        submit.click(timeout=2000)
                        print(f"    ✔ Slide 6 (Match): submitted")
                        page.wait_for_timeout(600)

                elif current_slide == 8:
                    # Hotspot: click correct cell then Submit
                    cell_id = HOTSPOT_ANSWER[quiz_mode]
                    page.wait_for_selector(f"#{cell_id}", state="visible", timeout=3000)
                    page.locator(f"#{cell_id}").click(timeout=2000)
                    print(f"    ✎ Slide 8 (Hotspot): clicked #{cell_id}")
                    page.wait_for_timeout(300)
                    submit = page.locator("#submit-btn")
                    if submit.is_visible(timeout=2000):
                        submit.click(timeout=2000)
                        print(f"    ✔ Slide 8 (Hotspot): submitted")
                        page.wait_for_timeout(600)

                elif current_slide == 9:
                    # True/False: click the correct button for each question
                    page.wait_for_selector(".tf-btn", state="visible", timeout=3000)
                    btn_ids = TF_ANSWERS[quiz_mode]
                    for btn_id in btn_ids:
                        btn = page.locator(f"#{btn_id}")
                        if btn.is_visible(timeout=1000):
                            btn.click(timeout=2000)
                            page.wait_for_timeout(100)
                    print(f"    ✎ Slide 9 (T/F): clicked {btn_ids}")
                    submit = page.locator("#submit-btn")
                    if submit.is_visible(timeout=2000):
                        submit.click(timeout=2000)
                        print(f"    ✔ Slide 9 (T/F): submitted")
                        page.wait_for_timeout(600)

            except Exception as e:
                print(f"    ⚠️  Could not interact with slide {current_slide}: {e}")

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

    # Threshold score assertion — expect exactly 60
    if quiz_mode == "threshold":
        try:
            score_val = int(float(raw_score))
            if score_val != 60:
                w = f"ASSERTION FAILED: threshold mode expected score=60 but got {score_val}."
                warnings.append(w)
        except (ValueError, TypeError):
            w = f"ASSERTION FAILED: threshold mode could not parse score '{raw_score}'."
            warnings.append(w)

    if lesson_status not in ("passed", "completed", "failed"):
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
                "N/A" if not expected_status
                else ("FAIL" if any("ASSERTION FAILED" in w for w in warnings) else "PASS")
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

    # ── All available commands (shown first so user can copy) ──
    base_cmd = f"python scripts/scorm_tester.py --course \"{course_dir}\" --output \"{report_out}\""
    print(f"\n{'='*58}")
    print(f"  📋 Available Commands — copy & run any one")
    print(f"  {'─'*54}")
    for m in ["pass", "fail", "threshold", "all", "both", "crawl"]:
        print(f"  {base_cmd} --mode {m}")
    print(f"{'='*58}")

    # ── Command banner — copy-pasteable repro command ────────
    headed_flag = " --headed" if not headless else ""
    repro_cmd = (f"python scripts/scorm_tester.py "
                 f"--course \"{course_dir}\" "
                 f"--mode {quiz_mode} "
                 f"--output \"{report_out}\"{headed_flag}")

    print(f"\n{'='*58}")
    print(f"  🚀 SCORM-Tracker-QAOps  |  Headless Audit")
    print(f"{'='*58}")
    print(f"  📁 Course  : {course_dir}")
    print(f"  🌐 Entry   : {entry_file}")
    print(f"  🎯 Mode    : {quiz_mode.upper()}")
    print(f"  👁️  Headed  : {not headless}")
    print(f"  {'─'*54}")
    print(f"  ▶  {repro_cmd}")
    print(f"{'='*58}")

    # Decide which runs to execute
    if quiz_mode == "all":
        runs = [("pass", "passed"), ("fail", "failed"), ("threshold", "passed")]
    elif quiz_mode == "both":
        runs = [("pass", "passed"), ("fail", "failed")]
    elif quiz_mode == "pass":
        runs = [("pass", "passed")]
    elif quiz_mode == "fail":
        runs = [("fail", "failed")]
    elif quiz_mode == "threshold":
        runs = [("threshold", "passed")]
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
    if quiz_mode == "all":
        base = os.path.splitext(report_out)[0]
        pass_path      = f"{base}_pass.json"
        fail_path      = f"{base}_fail.json"
        threshold_path = f"{base}_threshold.json"
        with open(pass_path,      "w", encoding="utf-8") as f: json.dump(reports[0], f, indent=2)
        with open(fail_path,      "w", encoding="utf-8") as f: json.dump(reports[1], f, indent=2)
        with open(threshold_path, "w", encoding="utf-8") as f: json.dump(reports[2], f, indent=2)

        p_sum = reports[0]["summary"]
        f_sum = reports[1]["summary"]
        t_sum = reports[2]["summary"]

        def _icon(s): return "✅" if s == "PASS" else ("❌" if s == "FAIL" else "➖")

        all_pass = all(r["summary"]["assertion"] == "PASS" for r in reports)
        overall  = "ALL_ASSERTIONS_PASSED" if all_pass else "ASSERTION_FAILURES_DETECTED"

        summary = {
            "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "mode": "all",
            "pass_run":      {"assertion": p_sum["assertion"], "status": p_sum["status"], "score": p_sum["score"], "suspend_data_bytes": p_sum["suspend_data_bytes"], "warnings": reports[0]["warnings"]},
            "fail_run":      {"assertion": f_sum["assertion"], "status": f_sum["status"], "score": f_sum["score"], "suspend_data_bytes": f_sum["suspend_data_bytes"], "warnings": reports[1]["warnings"]},
            "threshold_run": {"assertion": t_sum["assertion"], "status": t_sum["status"], "score": t_sum["score"], "suspend_data_bytes": t_sum["suspend_data_bytes"], "warnings": reports[2]["warnings"]},
            "overall_result": overall,
        }
        with open(report_out, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)

        result_icon = "✅" if all_pass else "❌"
        print(f"\n{'='*58}")
        print(f"  {'─'*54}")
        print(f"  {'RUN':<12} {'STATUS':<10} {'SCORE':>6}   {'ASSERTION'}")
        print(f"  {'─'*54}")
        for label, rep in [("PASS", reports[0]), ("FAIL", reports[1]), ("THRESHOLD", reports[2])]:
            s = rep["summary"]
            icon = _icon(s["assertion"])
            print(f"  {label:<12} {s['status'].upper():<10} {str(s['score']):>6}   {icon} {s['assertion']}")
        print(f"  {'─'*54}")
        print(f"  📄 {pass_path}")
        print(f"  📄 {fail_path}")
        print(f"  📄 {threshold_path}")
        print(f"  📄 {report_out}  (summary)")
        print(f"  {'─'*54}")
        print(f"  {result_icon} Overall: {overall}")
        print(f"{'='*58}\n")

    elif quiz_mode == "both":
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

        r = reports[0]
        s = r["summary"]
        assertion_icon = "✅" if s["assertion"] == "PASS" else ("➖" if s["assertion"] == "N/A" else "❌")
        print(f"\n{'='*58}")
        print(f"  📄 Report → {report_out}")
        print(f"  {'─'*54}")
        print(f"  Mode              : {r['mode'].upper()}")
        print(f"  Lesson status     : {s['status'].upper()}")
        print(f"  Raw score         : {s['score']}")
        print(f"  Suspend data      : {s['suspend_data_bytes']} / 4096 bytes")
        print(f"  Total SCORM calls : {s['total_calls']}")
        print(f"  Assertion         : {assertion_icon} {s['assertion']}")
        if r["warnings"]:
            for w in r["warnings"]:
                print(f"  ⚠️   {w}")
        print(f"{'='*58}\n")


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
        choices=["pass", "fail", "both", "threshold", "all", "crawl"],
        help=(
            "pass      — click correct answers, assert lesson_status=passed\n"
            "fail      — click wrong answers,   assert lesson_status=failed\n"
            "both      — run pass + fail, write 3 output files  [default]\n"
            "threshold — 3/5 correct (exactly 60%), assert boundary pass\n"
            "all       — run pass + fail + threshold, combined summary\n"
            "crawl     — legacy dumb click-through, no quiz interaction"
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