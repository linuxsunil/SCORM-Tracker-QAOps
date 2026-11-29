<div align="center">
  <img src="https://capsule-render.vercel.app/api?type=waving&color=0:0f172a,50:1e3a8a,100:0284c7&height=190&section=header&text=SCORM-Tracker-QAOps&fontSize=38&fontColor=ffffff&animation=fadeIn&fontAlignY=38&desc=Zero-LMS%20Telemetry%20Studio%20%E2%80%A2%20Headless%20Playwright%20Crawler%20%E2%80%A2%20Payload%20Auditor&descAlignY=62&descSize=15" alt="SCORM-Tracker-QAOps Banner" width="100%" />

  <a href="https://linuxsunil.github.io/SCORM-Tracker-QAOps/">
    <img src="https://readme-typing-svg.demolab.com?font=Fira+Code&weight=600&size=17&duration=3000&pause=1000&color=0284C7&center=true&vCenter=true&width=720&lines=Catch+silent+SCORM+crashes+before+your+LMS+does.;Monitor+cmi.suspend_data+4%2C096-byte+overflows+live.;Headless+browser+crawling+with+Playwright.;Zero+Install.+100%25+Client-Side+Telemetry+Sandbox." alt="Typing SVG" />
  </a>

  <p>
    <a href="https://linuxsunil.github.io/SCORM-Tracker-QAOps/">
      <img src="https://img.shields.io/badge/Launch%20Live%20Studio-0284c7?style=for-the-badge&logo=githubpages&logoColor=white" alt="Launch Live Studio" />
    </a>
    <img src="https://img.shields.io/badge/SCORM-1.2%20%2F%202004-10b981?style=for-the-badge&logo=codeforces&logoColor=white" alt="SCORM Standard" />
    <img src="https://img.shields.io/badge/Automation-Playwright%20Python-45ba4b?style=for-the-badge&logo=python&logoColor=white" alt="Playwright Python" />
    <img src="https://img.shields.io/badge/Target-Storyline%20%7C%20Rise%20360-6366f1?style=for-the-badge" alt="Target Platforms" />
    <img src="https://img.shields.io/badge/License-MIT-slate?style=for-the-badge" alt="License MIT" />
  </p>
</div>

---

> Stop uploading 200MB `.zip` files to SCORM Cloud just to click through 50 slides by hand. **SCORM-Tracker-QAOps** intercepts runtime LMS events locally, stresses branch triggers headlessly, and warns you before `cmi.suspend_data` quietly corrupts learner resumes.

**Target Audience:** Instructional Designers, eLearning Developers, and QA Engineers delivering Articulate Storyline 360, Rise 360, or custom web-based SCOs to enterprise LMS platforms.

---

## ⚡ The Silent Failures in eLearning Delivery

Most course delivery bugs are not authoring errors — they are **runtime boundary limits and trigger race conditions**:

1. **The 4,096-Byte Suspend Data Cliff:** SCORM 1.2 strictly caps `cmi.suspend_data` at 4,096 characters. A complex Storyline module tracking dozens of variables, scene visits, and quiz states will silently truncate or fail to resume once this ceiling is breached.
2. **The SCORM Cloud Bottleneck:** Packaging a zip, uploading it to a cloud sandbox, waiting for processing, clicking every button, and sifting through dense raw debug logs eats up to 40% of sprint delivery time.
3. **Trigger Execution Order:** If a slide exit trigger fires before `LMSSetValue("cmi.core.lesson_status", "passed")` commits, the LMS records `incomplete` — and finding out after client UAT is painful.

---

## 🏗️ How It Works

```mermaid
flowchart TD
    A[Exported Storyline / Rise Course] --> B{Choose QA Mode}

    subgraph Tier 1: Visual Studio
    B -->|Zero Install / Drag-and-Drop| C[index.html in Browser]
    C --> D[Injected window.API Mock]
    D --> E[Live Telemetry Feed + Export JSON]
    D --> F[Real-Time 4,096-Byte Suspend Gauge]
    end

    subgraph Tier 2: Headless CI/CD
    B -->|CLI Batch Automation| G[scripts/scorm_tester.py]
    G --> H[Playwright Headless Chromium]
    H --> I[DOM Crawler: Next button + Quiz option divs]
    I --> J[Asset 404 & Console Error Capture]
    J --> K[scorm_audit_report.json]
    end
```

---

## 🚀 Quick Start

> **Two ways to use this tool — pick the one that fits:**
> - **No Python?** Open `index.html` in your browser for a live telemetry studio. Zero install.
> - **Want automated assertions?** Use `scorm_tester.py` from the terminal for headless CI-grade auditing.

### Mode 1: Zero-Install Browser Studio (No Terminal Required)
Runs 100% offline directly in Chrome, Edge, or Firefox.

1. Open **`index.html`** in your browser (or visit the **[Live Studio](https://linuxsunil.github.io/SCORM-Tracker-QAOps/)**).
2. Click **📁 Load Folder** in the top navigation bar.
3. Select your unzipped Storyline/Rise output folder containing `index_lms.html` or `story.html`.
4. Interact with the slide canvas on the left while monitoring the live event log and payload gauge on the right.
5. Click **⬇ Export JSON** after the session ends to save a full telemetry snapshot.

> **Note:** Self-contained single-file SCOs load fully. For multi-file Storyline packages (with `story_content/`, audio, video), only the entry HTML is loaded into the sandbox iframe due to browser security constraints. Use `scorm_tester.py` for full multi-file audits.

---

### Mode 2: Automated Headless QA Crawler (CLI)
Automate navigation, interaction selections, and status assertions via Playwright.

#### 1. Clone & Set Up Environment
```bash
git clone https://github.com/linuxsunil/SCORM-Tracker-QAOps.git
cd SCORM-Tracker-QAOps

pip install -r scripts/requirements.txt
playwright install chromium
```

#### 2. Run the Headless Audit

```bash
# Run all three paths in one go — recommended for CI
python scripts/scorm_tester.py --course ./samples/sample_course --mode all

# Test only the passing path
python scripts/scorm_tester.py --course ./samples/sample_course --mode pass

# Test only the failing path
python scripts/scorm_tester.py --course ./samples/sample_course --mode fail

# Test the boundary pass — exactly 60% score
python scripts/scorm_tester.py --course ./samples/sample_course --mode threshold

# Run pass + fail only (no threshold)
python scripts/scorm_tester.py --course ./samples/sample_course --mode both

# Legacy dumb crawl — no quiz interaction
python scripts/scorm_tester.py --course ./samples/sample_course --mode crawl

# Watch the browser interact live
python scripts/scorm_tester.py --course ./samples/sample_course --mode all --headed
```

#### 3. Audit Output
The runner writes structured JSON reports and prints a diff summary:

```json
{
  "timestamp": "2026-11-29 15:37:00",
  "mode": "pass",
  "summary": {
    "status": "passed",
    "score": "80",
    "suspend_data_bytes": 712,
    "total_calls": 38,
    "warnings_count": 1,
    "assertion": "PASS"
  },
  "warnings": [
    "CRITICAL: cmi.suspend_data overflowed by 1104 chars!"
  ],
  "network_errors": [],
  "console_errors": [],
  "scorm_final_store": { "...": "..." },
  "telemetry_log": [ "..." ]
}
```

The overflow warning is **expected** — `index_lms.html` deliberately writes a >4,096-byte payload on the Slide 6→7 transition to validate that your telemetry gauge fires correctly.

---

## 📊 Telemetry Metrics Tracked

| Metric | CMI Data Element | Threshold / Guardrail | Description |
| :--- | :--- | :--- | :--- |
| **Lesson Status** | `cmi.core.lesson_status` | Must reach `passed` or `completed` | Validates completion criteria transitions cleanly out of `incomplete`. |
| **Suspend Payload** | `cmi.suspend_data` | ⚠ Warning `> 3,500` · 🔴 Error `> 4,096` | Prevents silent truncation that breaks course bookmarking on resume. |
| **Raw Score** | `cmi.core.score.raw` | Matches configured pass threshold | Verifies quiz score values are written to the LMS correctly. |
| **Lesson Location** | `cmi.core.lesson_location` | Written on every slide nav | Confirms bookmark writes on each transition for resume support. |
| **Session Bounds** | `LMSInitialize` → `LMSFinish` | Missing exit commit | Confirms clean communication termination on course exit. |
| **Asset Integrity** | Network pipeline (headless only) | HTTP 404 / 500 | Intercepts dropped audio files, video containers, and missing web objects. |

---

## 🧪 Sample Course — `index_lms.html`

The included `samples/sample_course/index_lms.html` is a **10-slide Storyline 360 interaction simulation** purpose-built to exercise every part of the SCORM 1.2 runtime:

| Slide | Interaction Type | What It Tests |
| :--- | :--- | :--- |
| 1 | QA Briefing | Initial `LMSInitialize` boot sequence |
| 2 | Content slide | Per-slide `suspend_data` + `lesson_location` bookmark writes |
| 3–5 | **Multiple Choice (MCQ)** | Graded quiz scoring; correct/wrong paths for `lesson_status` |
| 6 | **Dropdown Matching** | Automated `LMSSetValue` on Submit; triggers overflow write on Next |
| 7 | **Drag-to-Sequence** | Sequence interaction; overflow payload (~5,200 chars) already written |
| 8 | **Click-on-Image Hotspot** | Hotspot click; per-interaction suspend_data commit |
| 9 | **True / False** | Multi-statement graded T/F block |
| 10 | Results | `score.raw` + `lesson_status` + `LMSCommit` + `LMSFinish` |

The **Slide 6→7 transition deliberately writes a ~5,200-byte `suspend_data` payload** to validate that the overflow gauge and CRITICAL warning fire correctly. This is intentional test behaviour, not a bug.

**Pass threshold:** 60% (3 of 5 weighted interactions correct).

---

## 📂 Repository Structure

```text
SCORM-Tracker-QAOps/
├── index.html                   # Single-file browser studio — live telemetry + export JSON
├── scripts/
│   ├── scorm_tester.py          # Headless Playwright crawler; --mode pass|fail|threshold|all|both|crawl
│   └── requirements.txt         # Python dependency: playwright
├── samples/
│   └── sample_course/
│       ├── imsmanifest.xml      # SCORM 1.2 manifest definition
│       └── index_lms.html       # 10-slide Storyline 360 interaction simulation (QA test file)
└── README.md
```

---

## 💡 Technical Approach

* **Zero-CORS Local Server:** `scorm_tester.py` spins up an ephemeral `localhost` thread via Python's `http.server`, bypassing file-protocol cross-origin restrictions that block SCORM API injection.
* **Pre-Execution API Injection:** The mock `window.API` is injected via Playwright's `context.add_init_script()` *before* the SCO's scripts execute — guaranteeing no missed `LMSInitialize` calls.
* **Text-Based Selector Navigation:** The crawler targets quiz option `<div>` elements by text content (`.option:has-text()`), matching how Storyline renders MCQ choices without modifying the exported source.
* **Multi-Path Assertion:** `--mode all` runs pass, fail, and threshold paths in sequence and prints a combined summary table asserting `lesson_status` and `score` for each. `--mode both` runs pass + fail only. Both produce `overall_result: ALL_ASSERTIONS_PASSED` when all assertions hold.

---

## 👨‍💻 About the Author

**[Sunil Kumar Iyer](https://www.linkedin.com/in/sunil-iyer-b545964/)** is a Senior Instructional Designer with 10+ years of experience designing enterprise e-learning systems for global organizations. He specialises in rapid prototyping, AI-augmented instructional design workflows, SCORM/xAPI conformance, and automated QA operations for Articulate 360 ecosystems.

[![LinkedIn](https://img.shields.io/badge/LinkedIn-Sunil%20Iyer-0077b5?style=flat-square&logo=linkedin)](https://www.linkedin.com/in/sunil-iyer-b545964/)
[![GitHub](https://img.shields.io/badge/GitHub-linuxsunil-181717?style=flat-square&logo=github)](https://github.com/linuxsunil)

<div align="center">
  <img src="https://capsule-render.vercel.app/api?type=waving&color=0:0284c7,50:1e3a8a,100:0f172a&height=90&section=footer" alt="Footer Wave" width="100%" />
</div>