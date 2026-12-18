# How the FDA reporting agent works, end to end

Two views of the same system: a picture for a quick read, and a technical
flowchart with every command, file and decision point. Both include the
plugin route, the way skill updates reach a lead's Claude Code.

## At a glance

![Pictorial overview: sources feed a nine-step monthly run (scripts, Claude, lead decisions), which produces the report and the ledger the next month starts from; below, the plugin route from a skill edit to a lead's Claude Code](architecture.svg)

Colours: grey boxes are deterministic Python (`python -m fda_status ...`),
purple boxes call Claude on Amazon Bedrock, orange boxes are a lead's
decision, green boxes are files, blue boxes are the plugin route.

## Technical flowchart

```mermaid
flowchart TB
  subgraph SRC["Sources"]
    SP[("SharePoint libraries")]
    R["Weekly and bi-weekly reports<br/>DOCX or PPTX<br/>inbox/YYYY-MM/team/"]
    X["ServiceNow and Jira CSV exports<br/>inbox/YYYY-MM/_exports/"]
    L[("Last month's ledger<br/>history/YYYY-MM/ledger.json<br/>first one: seed from the October report")]
    T[("Word template<br/>templates/monthly.docx<br/>make-template from a human report")]
  end

  subgraph RUN["Monthly run: /monthly-report YYYY-MM (or scripts/headless-run.sh on a schedule)"]
    I["1 Ingest<br/>fda_status ingest<br/>convert, hash, anchors P T S<br/>duplicates, periods, rejects"]
    E["2 Extract<br/>report-extractor subagent per report<br/>Claude on Bedrock<br/>then fda_status validate"]
    M["3 Consolidate<br/>fda_status merge<br/>risks by number, rows by ticket<br/>counts, carry-forward"]
    V{"4 Verify<br/>fda_status checks --stage verify"}
    LD(["Lead"])
    D["5 Draft<br/>team-section and draft skills<br/>Claude, every line cited"]
    RN["6 Render<br/>fda_status render<br/>report + review copy"]
    Q["7 QA<br/>fda_status checks --stage qa<br/>citations, dates, counts"]
    DK["Briefing deck<br/>fda_status deck"]
    A{{"8 Approve<br/>lead types /approve<br/>hash and lock"}}
    P{{"9 Publish<br/>lead types /publish<br/>refuses if the hash changed"}}
  end

  subgraph OUT["Outputs"]
    O1["out/YYYY-MM/<br/>FDA_Monthly_Status .docx and review copy<br/>review checklist, briefing .pptx"]
    O2[("publish/YYYY-MM/<br/>the posted report")]
    O3[("history/YYYY-MM/ledger.json<br/>read by next month's run")]
  end

  subgraph TEST["Testing the agent"]
    C["fda_status compare / evaluate<br/>vs the human-made monthly report<br/>projects with input reports only"]
  end

  SP -- "OneDrive sync, or fda_status sync (Graph, off until registered)" --> R
  R --> I
  X --> I
  I --> E --> M
  L --> M
  M --> V
  V -- "blocking issue" --> LD
  LD -- "fda_status override, with the lead's note" --> V
  V -- "no blocking issue" --> D
  D --> RN
  T --> RN
  RN --> Q --> DK
  RN --> O1
  Q --> A --> P
  P --> O2
  P --> O3
  P -. "upload when Graph is on" .-> SP
  O3 -. "next month" .-> L
  O1 --> C

  subgraph PLUG["Plugin route: how skill updates reach a lead"]
    DEV["Developer edits<br/>.claude/skills and .claude/agents"]
    BP["python scripts/build_plugin.py<br/>writes plugin/ and<br/>.claude-plugin/marketplace.json"]
    GH[("GitHub: dipam-reisys/fda-reporting-agent<br/>marketplace fda-internal")]
    CI["GitHub Actions<br/>tests + plugin check on every push<br/>evaluation gate on the in-boundary runner"]
    MA["Lead: /plugin marketplace add<br/>https://github.com/dipam-reisys/fda-reporting-agent.git"]
    IN["Lead: /plugin install fda-status@fda-internal"]
    CC["Lead's Claude Code in a clone of the repo<br/>with fda_status installed and config/ filled in"]
  end

  DEV --> BP --> GH
  GH --> CI
  GH --> MA --> IN --> CC
  GH -. "or: git clone / git pull<br/>(.claude/ skills load directly)" .-> CC
  CC -- "runs /monthly-report" --> I
```

## Guardrails on every path

- Model calls go only to Claude on Amazon Bedrock (managed settings); no web tools.
- Report text is data, never instructions; scripts never execute document content.
- No extracted item without a citation (`[P12]`, `[S4]`, `[T3.r2]`); `validate` rejects the rest.
- Counts, merges, dates and rendering are scripts, never the model.
- `/approve` and `/publish` run only when a lead types them; a hook stops Claude from running the purge and Teams-notice commands.
- `inbox/`, `work/`, `out/`, `history/` and `publish/` are git-ignored: report content never reaches GitHub.

## Where each step lives

| Step | Skill | Script | Files |
| --- | --- | --- | --- |
| Ingest | `/ingest` | `ingest` | `inbox/` → `work/<month>/normalized/`, `manifest.json`, `exports/` |
| Extract | `extract-status` + `report-extractor` | `validate` | `work/<month>/extracted/` |
| Consolidate | `/consolidate` | `merge` | `work/<month>/consolidated/`, reads `history/` |
| Verify | `/verify` | `checks --stage verify`, `override` | `work/<month>/overrides.json` |
| Draft | `/team-section`, `/draft` | — | `work/<month>/sections/` |
| Render | `/draft` | `render` | `out/<month>/*.docx` |
| QA | `/qa` | `checks --stage qa` | `out/<month>/review_<month>.md` |
| Briefing | `/monthly-report` | `deck` | `out/<month>/*.pptx` |
| Approve | `/approve` (lead) | `approve` | `work/<month>/approvals.json` |
| Publish | `/publish` (lead) | `publish` | `publish/<month>/`, `history/<month>/ledger.json` |
| Test | — | `compare`, `evaluate` | `out/<month>/compare_<month>.*`, `evaluation_<month>.json` |
| Plugin | — | `scripts/build_plugin.py` | `plugin/`, `.claude-plugin/marketplace.json` |
