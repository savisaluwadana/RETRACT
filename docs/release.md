# v0.1.0 release and submission checklist

## Automated gates

- Core algorithm and native tests plus Chromium desktop/mobile workflows.
- Wheel and source distribution build, metadata check, packaged web assets.
- Fresh wheel installation outside the checkout on Linux and macOS runners;
  actual architecture is printed in logs. Native wheel compatibility depends
  on the installed Relate build.
- Runtime dependency audit against available advisory data.
- Build and verify a synthetic portable acceptance bundle with no API key.

Download CI artifacts from the corresponding successful run. Do not describe
a queued/failed job as a passed release gate. A dependency audit only covers
known advisories in its database and does not certify security.

## Human acceptance

- Clone/pull the final commit on the target Mac; install from the wheel.
- Run Mission Control end to end, including proof tamper rejection and
  branch promotion, review desktop/mobile layout and record a real demo.
- Run optional live Ollama/OpenAI selection once with synthetic inputs,
  if demonstrating it as live; otherwise label the deterministic agent.
- Verify acceptance bundle and preserve its manifest digest separately.
- Review license/third-party notices, Git history and artifact contents for
  secrets; do not publish real data or environment files.
- Confirm official rules, eligibility, submission deadline and public-repo
  requirements on https://relate.devpost.com/ before publishing.
- Confirm repository visibility and topics; make public only with owner
  approval, tag the accepted commit, create the release and upload artifacts.
- Complete submission and confirm the platform receipt.

## Draft Devpost description

RETRACT is a local graph-native recovery engine for autonomous agents.
When an input is corrected, it traces affected decisions and blocks stale
simulated actions. It searches declared recovery alternatives while preserving
previously valid decisions, exports a portable proof and independently
replays the native event history. Relate stores fact versions, decision
justifications, recovery records, ledger postings and transactional history.
A browser-based Mission Control lets judges reproduce the incident,
compare independent branches and inspect simulated compensation.

Built with Python, embedded Relate, HTML/CSS/JavaScript and GitHub Actions.
AI-assisted development was used. The deterministic default requires no
provider key. Live model adapters are optional and must be verified separately.

## Suggested two-minute recording (adjust to official rules)

0:00–0:15: Show the problem: an agent's approval becomes stale.
0:15–0:40: Seed the causal graph and revoke the primary approval.
0:40–1:05: Compare backup and enhanced native branches; promote the
complete-catalog optimum and show preserved decisions.
1:05–1:25: Download and challenge the proof; inspect an earlier revision.
1:25–1:45: Show reversible compensation and irreversible escalation.
1:45–2:00: Show real CI, measured benchmark limitations, repository and
one-command acceptance bundle. If showing a model call, label its provider.

No submission or public release is made by this checklist.
