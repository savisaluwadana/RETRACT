# Security and scope

RETRACT v0.1 is a local research preview. Do not use it to execute real money
movement or safety-critical decisions. Only use synthetic or approved data.

The local studio is not a production web server; bind it to loopback only.
Treat local machine access, database files, declared policy, action catalog
and evidence sources as trusted. SHA-256 certificates, proofs and journals
provide consistency checking, not authentication or access control.
Independently preserve trusted hashes for evidence comparison.

LLM outputs are untrusted and constrained to catalog selection. Hosted
providers receive minimized context and may retain data under their policies.
Never commit secrets. Environment credentials are not persisted by RETRACT;
do not expose the local studio or its token publicly.

The project uses a pinned native runtime dependency, clean-install checks
and an advisory audit in CI. These are not a formal security audit. Do not
include private evidence, credentials or reproducible exploit details in
public issue reports. Contact the repository owner privately to report
security concerns; if private vulnerability reporting is enabled, use the
GitHub Security tab.
