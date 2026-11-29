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

Most course delivery bugs are not authoring errors—they are **runtime boundary limits and trigger race conditions**:

1. **The 4,096-Byte Suspend Data Cliff:** SCORM 1.2 strictly caps `cmi.suspend_data` at 4,096 characters. A complex Storyline module tracking dozens of variables, scene visits, and quiz states will silently truncate or fail to resume once this ceiling is breached.
2. **The SCORM Cloud Bottleneck:** Packaging a zip, uploading it to a cloud sandbox, waiting for processing, clicking every button, and sifting through dense raw debug logs eats up to 40% of sprint delivery time.
3. **Trigger Execution Order:** If a slide exit trigger fires before `LMSSetValue("cmi.core.lesson_status", "passed")` commits, the LMS records `incomplete`—and finding out after client UAT is painful.

---

## 🏗️ How It Works

```mermaid
flowchart TD
    A[Exported Storyline / Rise Course] --> B{Choose QA Mode}
    
    subgraph Tier 1: Visual Studio
    B -->|Zero Install / Drag-and-Drop| C[index.html in Browser]
    C --> D[Injected window.API Mock]
    D --> E[Live Telemetry Feed]
    D --> F[Real-Time 4,096-Byte Suspend Gauge]
    end
    
    subgraph Tier 2: Headless CI/CD
    B -->|CLI Batch Automation| G[scripts/scorm_tester.py]
    G --> H[Playwright Headless Chromium]
    H --> I[Automated DOM Crawler: Next / Radio Choices]
    I --> J[Asset 404 & Console Error Capture]
    J --> K[scorm_audit_report.json]
    end
```

---

## 🚀 Quick Start

### Mode 1: Zero-Install Browser Studio (No Terminal Required)
Runs 100% offline directly in Chrome, Edge, or Firefox.

1. Open **`index.html`** in your browser (or visit the **[Live Studio](https://linuxsunil.github.io/SCORM-Tracker-QAOps/)**).
2. Click **📁 Load Exported Folder** in the top navigation bar.
3. Select your unzipped Storyline/Rise output folder containing `index_lms.html` or `story.html`.
4. Interact with the slide canvas on the left while monitoring the live event log and payload gauge on the right.

---

### Mode 2: Automated Headless QA Crawler (CLI)
Automate navigation, interaction selections, and state assertions via Playwright.

#### 1. Clone & Set Up Environment
```bash
git clone https://github.com/linuxsunil/SCORM-Tracker-QAOps.git
cd SCORM-Tracker-QAOps

pip install -r scripts/requirements.txt
playwright install chromium
```

#### 2. Run the Headless Audit
Point the crawler to any unzipped SCORM package:

```bash
# Run headless against the included sample course
python scripts/scorm_tester.py --course ./samples/sample_course

# Run with visible browser window to watch clicks live
python scripts/scorm_tester.py --course ./samples/sample_course --headed
```

#### 3. Audit Output Sample
The runner evaluates telemetry and outputs a structured `scorm_audit_report.json`:

```json
{
  "timestamp": "2026-11-29 13:37:58",
  "summary": {
    "status": "passed",
    "score": "100",
    "suspend_data_bytes": 689,
    "total_calls": 13,
    "warnings_count": 0
  },
  "warnings": [],
  "network_errors": [],
  "console_errors": []
}
```

---

## 📊 Telemetry Metrics Tracked

| Metric | Target CMI Data Model | Threshold / Guardrail | Description |
| :--- | :--- | :--- | :--- |
| **Lesson Status** | `cmi.core.lesson_status` | Must reach `passed` or `completed` | Validates completion criteria transitions cleanly out of `incomplete`. |
| **Suspend Payload** | `cmi.suspend_data` | Warning at `> 3,500`, Error at `> 4,096` | Prevents data truncation that breaks course bookmarking on resume. |
| **Raw Score** | `cmi.core.score.raw` | Matches passing threshold | Verifies calculated quiz values match LMS pass settings. |
| **Session Bounds** | `LMSInitialize` $\rightarrow$ `LMSFinish` | Missing exit commit | Confirms clean communication termination on exit. |
| **Asset Integrity** | Headless Network Pipeline | HTTP 404 / 500 status | Intercepts dropped audio files, video containers, and missing web objects. |

---

## 📂 Repository Structure

```text
SCORM-Tracker-QAOps/
├── index.html                  # Single-file browser studio & live visual telemetry meter
├── scripts/
│   ├── scorm_tester.py         # Headless Playwright automation crawler & auditor
│   └── requirements.txt        # Python dependency (playwright)
├── samples/
│   └── sample_course/          # Instant-run mock Storyline course for testing
│       ├── imsmanifest.xml    # SCORM 1.2 manifest definition
│       └── index_lms.html      # 3-slide interactive mock SCO
└── README.md                   # Documentation
```

---

## 💡 Tech Approach

* **Zero-CORS Local Server Integration:** `scorm_tester.py` serves the target course on an ephemeral localhost thread, bypassing local file protocol cross-origin security errors.
* **Pre-Execution Ingestion:** The mock `window.API` is injected directly into the browser context *before* the module's inline scripts execute, guaranteeing no missed initialization calls.
* **Accessible Selector Navigation:** The automation crawler targets Storyline accessibility attributes (`[data-acc-text='Next']`, `#next`, `.nav-next`), navigating slides without modifying the exported source code.

---

## 👨‍💻 About the Author

**[Sunil Kumar Iyer](https://www.linkedin.com/in/sunil-iyer-b545964/)** is a Senior Instructional Designer, Delivery Manager, and PMO Lead with 10+ years of experience designing enterprise e-learning systems for global organizations. He specializes in rapid prototyping, AI-augmented instructional design workflows, SCORM/xAPI conformance, and automated QA operations for Articulate 360 ecosystems.

[![LinkedIn](https://img.shields.io/badge/LinkedIn-Sunil%20Iyer-0077b5?style=flat-square&logo=linkedin)](https://www.linkedin.com/in/sunil-iyer-b545964/)
[![GitHub](https://img.shields.io/badge/GitHub-linuxsunil-181717?style=flat-square&logo=github)](https://github.com/linuxsunil)

<div align="center">
  <img src="https://capsule-render.vercel.app/api?type=waving&color=0:0284c7,50:1e3a8a,100:0f172a&height=90&section=footer" alt="Footer Wave" width="100%" />
</div>