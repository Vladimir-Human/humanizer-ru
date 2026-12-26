#!/usr/bin/env node
/* START_MODULE_CONTRACT
 * PURPOSE: Exercise all four fact-check outputs without changing the site's JSON CLI.
 * SCOPE: Test-only, local stdin/stdout; preserve pair order, never echo bad input on error.
 * DEPENDS: Node fs; site/check/facts.js.
 * LINKS: M-SITE-FACTS; R-SITE-FACTS; R-RECEIPT; R-HOLDOUT; V-M-SITE-FACTS.
 * END_MODULE_CONTRACT
 * START_MODULE_MAP
 * report: compare one pair and call each formatter on that very result.
 * CLI: read a nonempty JSON array of string pairs and write one ordered array of reports.
 * END_MODULE_MAP
 */
"use strict";

function report(engine, pair) {
    if (!Array.isArray(pair) || pair.length !== 2 || !pair.every(s => typeof s === "string")) {
        throw new TypeError();
    }
    const result = engine.compare(pair[0], pair[1]);
    return {
        result,
        render: engine.render(result),
        receipt: engine.receipt(result),
        receipt_hint: engine.receipt_hint(result),
    };
}

// START_BLOCK_CLI
try {
    const engine = require("../site/check/facts.js");
    const pairs = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
    if (!Array.isArray(pairs) || !pairs.length) throw new TypeError();
    process.stdout.write(JSON.stringify(pairs.map(pair => report(engine, pair))));
} catch (_) {
    process.stderr.write("Ошибок выполнения: 1.\n");
    process.exitCode = 2;
}
// END_BLOCK_CLI
