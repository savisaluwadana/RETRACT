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
- Run optional live Gemini/Ollama/OpenAI selection once with synthetic inputs,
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

0:00–0:15: Start on the preloaded incident; click Run recovery demo and show the stale $100 simulated payment BLOCKED.
0:15–0:40: Show the revoked approval, risk review, payment authorization and settlement. Point out redundant audit, daily reporting and liquidity reserve stayed valid.
0:40–1:05: Click Recover affected decisions; show the five-credit backup, restored decisions and independently verified proof.
1:05–1:25: Show the saved Relate file and actual dependency graph; explain native relationships, not logs, determine propagation.
1:25–1:45: Download proof and challenge the tampered proof. Optionally commit a fresh simulated action, not the stale one.
1:45–2:00: Show the clone/install instructions, no-key demo and final CI. Keep optional live model and extended labs out of the main story unless actually demonstrated.

No submission or public release is made by this checklist.

## Pre-publication secret review

The submission security gate scans the checked-out repository's reachable Git history and tracked current files with pinned Gitleaks, with full redaction and no repository credentials persisted. A passing scan is not proof that no secrets or private data exist. Review flags, private commit messages and author metadata, deleted branches/tags, generated files, screenshots, third-party rights and any untracked local data separately. Never copy .env, real model traces or personal data into public artifacts. If a real credential is found, revoke/rotate it before publication and remove exposed history under explicit owner approval. Do not make the repository public until the owner approves.

For the final exact public submission commit, verify both release-wheel jobs, the submission-demo report, the browser screenshot artifacts and secret-review gate. A pre-merge branch result is not a substitute for final main CI. The submission demo is deterministic; do not represent optional Gemini inference as tested unless a real run was performed.
