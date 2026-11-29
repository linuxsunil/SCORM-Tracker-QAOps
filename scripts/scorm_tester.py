#!/usr/bin/env python3
"""
SCORM-Tracker-QAOps: Automated SCORM 1.2 Telemetry & Headless Auditor
Author: Sunil Kumar Iyer (github.com/linuxsunil)
License: MIT
"""

import os
import sys
import time
import json
import argparse
import http.server
import socketserver
import threading
from playwright.sync_api import sync_playwright

# --- 1. Background Local HTTP Server (Bypasses local CORS / iframe restrictions) ---
class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # Suppress standard HTTP stdout noise

def start_local_server(directory, port=8765):
    handler = lambda *args, **kwargs: QuietHandler(*args, directory=directory, **kwargs)
    httpd = socketserver.TCPServer(("", port), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd

# --- 2. Injected SCORM 1.2 Mock Engine ---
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

# --- 3. Playwright Runner ---
def run_scorm_audit(course_dir, max_slides=40, headless=True, report_out="scorm_audit_report.json"):
    course_dir = os.path.abspath(course_dir)
    if not os.path.exists(course_dir):
        print(f"❌ Error: Course directory not found: {course_dir}")
        sys.exit(1)

    # Locate entry file
    entry_candidates = ["index_lms.html", "story.html", "index.html"]
    entry_file = next((f for f in entry_candidates if os.path.exists(os.path.join(course_dir, f))), None)

    if not entry_file:
        print(f"❌ Error: No SCORM launch file (index_lms.html/story.html) found in {course_dir}")
        sys.exit(1)

    port = 8765
    server = start_local_server(course_dir, port=port)
    target_url = f"http://localhost:{port}/{entry_file}"

    print(f"\n=======================================================")
    print(f"🚀 SCORM-Tracker-QAOps | Starting Headless Audit")
    print(f"📁 Target Course: {course_dir}")
    print(f"🌐 Launch Entry: {entry_file} (serving on port {port})")
    print(f"=======================================================\n")

    network_failures = []
    console_errors = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context()

        # Inject SCORM 1.2 API mock into DOM before any scripts execute
        context.add_init_script(SCORM_MOCK_SCRIPT)
        page = context.new_page()

        # Capture 404s and asset drops
        page.on("requestfailed", lambda req: network_failures.append({
            "url": req.url,
            "failure": req.failure
        }))

        # Capture browser console errors
        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

        try:
            page.goto(target_url, timeout=30000, wait_until="networkidle")
        except Exception as e:
            print(f"⚠️ Page load warning: {e}")

        page.wait_for_timeout(2000)

        # Storyline Common Next Selectors
        next_selectors = [
            "#next",
            "[data-acc-text='Next']",
            "[data-acc-text='next']",
            ".nav-next",
            "button.next",
            "#slide-window [role='button'][aria-label*='Next']",
            "#slide-window [role='button'][aria-label*='next']"
        ]

        print("🔄 Simulating learner click-through...")
        slide_count = 1

        for i in range(max_slides):
            # Check if any multiple-choice or radio buttons need clicking on quiz slides
            try:
                radio = page.locator("input[type='radio'], [role='radio']").first
                if radio.is_visible(timeout=500):
                    radio.click(timeout=1000)
                    page.wait_for_timeout(300)
            except Exception:
                pass

            # Search for visible Next button
            clicked = False
            for sel in next_selectors:
                btn = page.locator(sel).first
                try:
                    if btn.is_visible(timeout=500):
                        btn.click(timeout=1000)
                        clicked = True
                        slide_count += 1
                        page.wait_for_timeout(1000)
                        break
                except Exception:
                    continue

            if not clicked:
                # No more next buttons or reached terminal results slide
                break

        # Give Storyline a moment to commit final results
        page.wait_for_timeout(2000)

        # Extract logged telemetry from browser context
        store_data = page.evaluate("() => window.SCORM_STORE || {}")
        call_logs = page.evaluate("() => window.SCORM_LOGS || []")

        browser.close()

    # Stop local server
    server.shutdown()

    # --- 4. Evaluate Telemetry & Print Summary ---
    lesson_status = store_data.get("cmi.core.lesson_status", "unknown")
    raw_score = store_data.get("cmi.core.score.raw", "N/A")
    suspend_data = store_data.get("cmi.suspend_data", "")
    suspend_length = len(suspend_data)

    print("\n--- 📊 Audit Results ---")
    print(f"• Slides Traversed   : ~{slide_count}")
    print(f"• Lesson Status      : {lesson_status.upper()}")
    print(f"• Raw Score          : {raw_score}")
    print(f"• Suspend Data Size  : {suspend_length} / 4096 bytes ({round(suspend_length/4096*100, 1)}%)")
    print(f"• Total SCORM Calls  : {len(call_logs)}")

    # Warnings
    warnings = []
    if suspend_length > 4096:
        w = f"CRITICAL: cmi.suspend_data overflowed limit by {suspend_length - 4096} characters!"
        print(f"❌ {w}")
        warnings.append(w)
    elif suspend_length > 3500:
        w = f"WARNING: cmi.suspend_data is approaching threshold ({suspend_length}/4096)."
        print(f"⚠️ {w}")
        warnings.append(w)

    if lesson_status not in ["passed", "completed"]:
        w = f"WARNING: Final lesson_status remained '{lesson_status}' instead of passed/completed."
        print(f"⚠️ {w}")
        warnings.append(w)

    if network_failures:
        print(f"⚠️ Network: Detected {len(network_failures)} dropped requests / 404s.")

    # Save Output
    report = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "target": course_dir,
        "entry_file": entry_file,
        "summary": {
            "status": lesson_status,
            "score": raw_score,
            "suspend_data_bytes": suspend_length,
            "total_calls": len(call_logs),
            "warnings_count": len(warnings)
        },
        "warnings": warnings,
        "network_errors": network_failures,
        "console_errors": console_errors,
        "scorm_final_store": store_data,
        "telemetry_log": call_logs
    }

    with open(report_out, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    print(f"\n✅ Audit complete. Detailed JSON telemetry saved to: {report_out}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="SCORM-Tracker-QAOps Headless Automated Auditor")
    parser.add_argument("--course", "-c", required=True, help="Path to unzipped Storyline/Rise SCORM output folder")
    parser.add_argument("--max-slides", "-s", type=int, default=40, help="Maximum slides to traverse (default: 40)")
    parser.add_argument("--headed", action="store_true", help="Run with browser GUI visible (defaults to headless)")
    parser.add_argument("--output", "-o", default="scorm_audit_report.json", help="Output path for JSON report")

    args = parser.parse_args()
    run_scorm_audit(
        course_dir=args.course,
        max_slides=args.max_slides,
        headless=not args.headed,
        report_out=args.output
    )