# Mission Control

Launch retract-studio and open http://127.0.0.1:8765. The original causal
challenge now opens preloaded with six native decisions and a pending simulated payment. Click Run recovery demo, then Recover affected decisions. The manual challenge controls remain available. Mission Control adds a persisted mutation journal,
revision inspection through actual replay, two independent native recovery
branch files, complete-catalog optimal promotion, a separate interactive
financial policy sandbox, and deterministic agent challenge results.

Historical inspection uses a temporary native database, removed after the
result is returned. Recovery branches are durable files within the lab data
directory. Promotion requires the branch parent revision and journal hash to
match the active database and re-applies the original full-catalog optimum.
Branch-local proof alone only establishes the selected singleton catalog.
Resetting the causal challenge starts a new graph and hides previous branch
controls; it does not delete previous databases or reset the independent
payment sandbox. The session controls are in memory; reopening a saved file
is supported through the CLI/SDK, not a browser file picker.

The payment lab deliberately uses synthetic USD transfers; compensation
reverses the modeled ledger, and escalation preserves an unresolved manual
review. Agent activity uses a deterministic proposal function and reports
observed revisions and outcomes, not actual LLM inference. Optional real
providers remain available via the explicitly configured CLI. No hosted
deployment, multi-user access, arbitrary file paths or remote tool execution.

Native and Chromium tests exercise both original and extended flows. The CI
artifact includes desktop and mobile screenshots; a passing automated
browser test is not a substitute for a human visual review.

Promotion additionally rejects a branch whose verified journal head changed after
comparison, requiring a fresh branch. The parent gate checks its own head and
revision atomically even if another mutation occurs between comparison and apply.
