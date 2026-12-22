<div align="center">

<img src="froned-dashbord/app/assets/idrjo-mark.svg" alt="Idrjo" width="96" height="96"/>

# Idrjo

### Your personal job-search workspace: it studies with you, tailors your resume and applies for you, all on your own computer

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![Platform](https://img.shields.io/badge/macOS%20%7C%20Linux-111?style=for-the-badge&logo=apple)](#-quick-start)
[![License](https://img.shields.io/badge/License-MIT-F5A623?style=for-the-badge)](LICENSE)

**[Quick start](#-quick-start)** · **[What it does](#-what-it-does)** · **[How it works](#-how-it-works)** · **[Full guide](GUIDE.md)**

</div>

<br/>

> [!NOTE]
> Your data stays on your machine. It only goes out through the browsers you sign in to and the AI CLI you already use (Claude Code or Kiro).


## ✨ Why Idrjo

<table>
<tr>
<td width="33%" valign="top">

### ✅ Checked on the page
Idrjo only reports a login, application, profile save or post as done after it has checked the page and seen it there.

</td>
<td width="33%" valign="top">

### 🔒 Nothing made up
Answers come only from your resume, your facts and what you've told it. When it doesn't know, it asks you in the **Action inbox** instead of guessing.

</td>
<td width="33%" valign="top">

### 🧾 Every run is recorded
Each run writes to an SQLite ledger and a daily report with links, keeps its full log, and saves the exact resume each recruiter received.

</td>
</tr>
</table>

---

## 🚀 Quick start

```bash
git clone git@github.com:drj1211/idrjo.git
cd idrjo
bash setup.sh
```

That's it. `setup.sh` does the following, in order:

| Step | What happens |
|:---:|---|
| 1️⃣ | Installs Python 3.11+, Node.js, Poppler and Chrome if they're missing |
| 2️⃣ | Creates `venv/` and installs the locked Python and dashboard packages |
| 3️⃣ | Signs you in to **Claude Code** or **Kiro CLI** |
| 4️⃣ | Installs the `idrjo` command and starts the dashboard |
| 5️⃣ | Opens **http://127.0.0.1:8100/#/onboarding**, where you upload your resume and confirm your details |

<details>
<summary><b>setup.sh flags</b></summary>

| Flag | Effect |
|---|---|
| `--provider claude\|kiro` | choose the AI CLI without being asked |
| `--skip-login` | skip the AI CLI sign-in step |
| `--no-start` | install everything, but don't start the dashboard |
| `--no-open` | start the dashboard, but don't open the browser |
| `--check` | only report what's installed and what's missing |

</details>

<details>
<summary><b>Prefer to set it up by hand?</b></summary>

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.lock
./scripts/setup_user.sh          # your private data repo -> user/, and .env
python3 -m pipeline onboard      # resume + facts -> user/inputs/
python3 -m naukri_bot --dry-run  # see what it would apply to; clicks nothing
scripts/idrjo install && idrjo start
```

</details>

### Day to day

| Command | Does |
|---|---|
| `idrjo start` | start the dashboard on http://127.0.0.1:8100 |
| `idrjo stop` | stop it |
| `idrjo status` | check whether it's running |
| `idrjo logs` | follow the dashboard log |
| `python3 -m pipeline` | run the whole morning: study, profiles, applications, briefings (picks up where it stopped) |

The daily pipeline uses the latest installed bot code and your saved settings on
each run. Set `PLATFORMS=hirist,instahyre,cutshort,wellfound` to include all four
boards, and `STARTUP_JOBS=true` to include YC and Hacker News. Naukri applications
and the Naukri/LinkedIn profile reviews are already part of the full pipeline.
Each board reviews its profile before applying; Cutshort checks pending recruiter
questionnaires before looking for new jobs. Existing application records and
questionnaire records carry forward between days to prevent repeat submissions.

A full run on a new day builds its plan from the current settings. Continuing a
full run on the same day adds newly enabled boards and skips completed stages.
The dashboard's **Resume workflow** keeps that saved workflow's exact scope; use
a new full pipeline run to include newly enabled boards. `DRY_RUN=true` previews
bot work without marking the daily plan complete, and the dashboard's Practice
choice controls the mode explicitly. These commands run the pipeline when
started; they do not install a daily clock schedule.

> [!TIP]
> The first real run on each site opens a visible Chrome window so you can enter the OTP. After that the session is saved under `user/browser/` and later runs sign in on their own.
>
> On a Mac, when the checkout sits in Desktop, Documents or Downloads, the dashboard keeps the Chrome profiles in `~/Library/Application Support/Idrjo/` and makes `user/browser` a link to that folder. macOS does not let a Chrome started by the dashboard open a profile inside those three folders: the browser would sit in a "cannot read and write to its data directory" dialog and every run would time out.

---

## 🧩 What it does

| | Feature | Highlights |
|---|---|---|
| 📚 | **Learn** | Shared 90-day AI/ML, system-design and full-stack interview course, daily DSA, and additional papers, tech news and GitHub discoveries |
| 👤 | **Profile** | Writes one profile plan from your resume to Naukri, LinkedIn, Hirist, Instahyre, Cutshort and Wellfound, then checks each one |
| 📄 | **Resume** | Compiles your LaTeX resume and tailors it for each job by reordering what's already there, never adding to it |
| 🎯 | **Apply** | Naukri, Hirist, Instahyre, Cutshort, Wellfound and company career sites (Greenhouse, Lever, Workday and more), ranked by an LLM against your resume |
| 💬 | **Answer** | Fills in screening questions from your answers, your profile and quotes from your resume. If none of them has the answer, it asks you |
| ✉️ | **Outreach** | Writes cold-email drafts to recruiters and one LinkedIn post a day, in your voice |
| 📊 | **Report** | One daily report with what was applied, what was tried, what's left for you, and every run's log |
| 🖥️ | **Dashboard** | Every bot as a button, live logs, a live view of each bot's browser, a Stop button, the application ledger and insights |

### Application intelligence and company knowledge

**Bot Crew → Application intelligence** shows the configured AI limits and recent attempts.
The browser agent uses the shared application policy and a board-specific playbook in
[`sites_bot/skills/application`](sites_bot/skills/application). It follows the job's ATS redirects,
checks the selected Google account and permissions, reads matching verification mail, and stops
for missing facts or human checks. For an explicit application mailbox on the posting it can
prepare and send a factual email with the supplied resume; unrelated recruiter outreach stays drafts-only.
Success requires page evidence or a matching message in Gmail Sent. Interrupted or uncertain
AI attempts remain blocked across restarts. After checking the actual outcome, use the panel's
review buttons to mark it sent or permit a retry. Dry runs never send.

The startup bot follows YC's **Apply to role** link and handles the candidate form or
Work at a Startup redirect with the saved profile and resume. The separate founder
funding application is never used. A CAPTCHA or missing candidate sign-in remains a
manual step, and opening a role form is not counted as a submitted application.

Cutshort application runs also check pending **[Questionnaire]** forms in the candidate's
Messages. Answers use saved facts and the resume. Ordinary chat messages are not sent.
Questionnaire progress is tracked separately from the original application so an
already-applied role can receive its requested answers without applying again.
Each run can handle up to ten pending questionnaires within the shared AI task limit.
Uncertain sends and later questionnaires in an already completed thread require review.

Profile checks read the actual Cutshort talent card and the Wellfound Preferences and
Resume pages, as well as Hirist's profile sections. Fields a board does not support are
reported separately; missing facts and unverified saves remain visible. A board's own
completion meter can differ from the number of saved fields the bot can verify.

**Knowledge & Data → Companies** is a searchable database of employers from discovered jobs.
It shows website, careers, public business email/phone, CEO, CTO, hiring contact, location,
industry, description, LinkedIn and size when supporting evidence can be checked. Each finding
has a direct source and quote; missing fields remain visible. Application rows link to the same
company record with Pending, Researching, Found, Partial, Not found or Failed status.
These local automation records are available only to the local workspace or its explicit owner.

Select company rows, then choose **Draft selected** to prepare pitches for that exact selection
(up to 50 companies). Selections survive searching and pagination. After confirmation, the
Drafts view shows each recipient, pitch, attached résumé and save result. Only verified public
hiring addresses are used; companies without one remain marked as missing.

The company draft saver reuses the verified **Google / Gmail** session in Connections when
its account matches the sender. It checks the active Gmail account, uploads the PDF résumé,
then reopens the saved draft to verify the recipient, body and attachment. An existing Gmail
app-password connection is also supported. The shared automation browser must be available;
the dashboard prevents another workflow from using it during the save. Interrupted or
ambiguous saves require review, and existing drafts are reused. **This action never sends email.**

The final daily stage, `research:companies`, researches up to 10 remaining employers after all
application lanes finish. A remaining backlog keeps the stage pending for the next continuation.
Previously researched employers are reused; failed research backs off and stops automatic retries
after three attempts. Use **Research this company** to refresh a partial, missing or failed record.
Research uses the configured Claude/Kiro CLI with web tools only and never sends messages.

```bash
venv/bin/python -m common.company_research --limit 10       # next pending employers
venv/bin/python -m common.company_research --dry-run        # count only; no AI/web calls or writes
venv/bin/python -m pipeline continue --only research:companies
```

Application assistance respects `BROWSER_AGENT`, `BROWSER_AGENT_LIMIT`,
`BROWSER_AGENT_TIMEOUT_S` and `BROWSER_AGENT_BUDGET_USD`. Set
`BROWSER_AGENT_BUDGET_USD=0` to remove the app's per-application dollar cap; positive
values pass a dollar cap to Claude Code. Your Claude account usage limits still
apply, and billing follows the CLI's login or API credentials. This does not change
the separate profile-agent budget. A fresh website layout, inaccessible
source, MFA or CAPTCHA can still require review; neither a model report nor missing public data
is presented as a verified success.

### Supported job boards

![Naukri](https://img.shields.io/badge/Naukri-0A66C2?style=flat-square)
![LinkedIn](https://img.shields.io/badge/LinkedIn-0077B5?style=flat-square&logo=linkedin&logoColor=white)
![Hirist](https://img.shields.io/badge/Hirist-1E88E5?style=flat-square)
![Instahyre](https://img.shields.io/badge/Instahyre-00BFA5?style=flat-square)
![Cutshort](https://img.shields.io/badge/Cutshort-FF7043?style=flat-square)
![Wellfound](https://img.shields.io/badge/Wellfound-000000?style=flat-square)
![Greenhouse](https://img.shields.io/badge/Greenhouse-24A47F?style=flat-square)
![Lever](https://img.shields.io/badge/Lever-555?style=flat-square)
![Workday](https://img.shields.io/badge/Workday-F5A623?style=flat-square)

---

## ⚙️ How it works

```mermaid
flowchart LR
    R[📄 Your resume] --> O[Onboarding<br/>profile + answers]
    O --> L[📚 Learn<br/>plan + briefings]
    O --> P[👤 Profiles<br/>write + verify]
    O --> A[🎯 Apply<br/>search · rank · tailor]
    A --> Q{Question<br/>answerable?}
    Q -- yes --> S[✅ Submit + verify]
    Q -- no --> I[📥 Action inbox<br/>for you]
    S --> D[(Ledger + daily report)]
    P --> D
    L --> D
```

Each site runs in its own process with its own Chrome profile. You can also run each one in its own Docker container and watch its screen in your browser.

---

## 🧰 Requirements

| Tool | Why |
|---|---|
| **macOS** (Linux works for the bots) | launchd schedules are macOS-only |
| **Python 3.11+**, **Node 22.19+** | the bots and the dashboard |
| **Google Chrome** | every bot drives a real browser |
| **Claude Code** or **Kiro CLI**, signed in | ranking, answers, briefings, writing (no API key needed) |
| **tectonic** *(optional)* | compiling and tailoring a LaTeX resume |
| **Docker** *(optional)* | one container per site |

`setup.sh` installs the required ones for you.

---

## ✅ Verify it works

```bash
venv/bin/python -m pytest -q tests   # ~2 minutes
python3 -m pipeline status           # today's progress (read-only)
idrjo status                        # is the dashboard up?
```

<details>
<summary><b>Common problems</b></summary>

| Problem | Fix |
|---|---|
| `ModuleNotFoundError` | `pip install -r requirements.lock` inside the venv |
| Exit code 2, "needs a human" | run with a visible window and finish the OTP in Chrome |
| Dashboard port busy | `idrjo start --port 8116`, or stop the process `idrjo start` names |
| A board says "signed out" | sign in again from the dashboard's **Connections** page |
| Tailoring fails | needs a `.tex` resume and `brew install tectonic` |

More in the [full guide](GUIDE.md#troubleshooting).

</details>

---

## 📖 Learn more

| Document | What's in it |
|---|---|
| **[GUIDE.md](GUIDE.md)** | every feature, command, dashboard page and `.env` key in detail |
| [froned-dashbord/README.md](froned-dashbord/README.md) | the dashboard, plus the optional accounts mode |
| [idrjo-api/README.md](idrjo-api/README.md) | the account API |
| [CONTRIBUTING.md](CONTRIBUTING.md) | how to help |
| [.env.example](.env.example) | every setting and its default |

---

> [!WARNING]
> Use Idrjo responsibly and within each site's terms. LinkedIn's User Agreement forbids automated access, and Naukri and the other boards may restrict accounts that automate. Start with dry runs and low limits, and read the daily report. Idrjo is provided for educational use.

---

## 📄 License

Released under the [MIT license](LICENSE).
