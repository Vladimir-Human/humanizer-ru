/* START_MODULE_CONTRACT
 * PURPOSE: Deterministic, grapheme-safe, lossless local diff engine for site/sverka/:
 *          preserves raw whitespace and line endings, splits excluded chatbot notes without
 *          losing a single character, aligns paragraphs then words with Myers O((N+M)D),
 *          guards against ambiguous repeats and huge inputs with bounded line fallback,
 *          and annotates visually confusable Unicode differences (NFD/NFC, ZWJ, U+202F, spaces).
 * SCOPE: Browser (window.HumanizerDiff) and Node (module.exports); zero dependencies, no network.
 * DEPENDS: Optional Intl.Segmenter (built-in modern JS) with surrogate/combining/ZWJ fallback;
 *          optional HumanizerNotes.splitNotes for exact note-boundary separation.
 * LINKS: M-SITE-SVERKA; R-SITE-FACTS; R-NOTES-NOT-TEXT.
 * END_MODULE_CONTRACT
 * START_MODULE_MAP
 * splitGraphemes: grapheme-cluster segmentation (Intl.Segmenter + safe fallback).
 * tokenize: lossless word / homogeneous-whitespace / grapheme tokenization.
 * splitRawNotes: lossless split of raw answer into rawEdit + rawExcluded matching splitNotes().
 * describeCodepointDiff: Russian human-readable annotation for invisible/Unicode/space diffs.
 * diffTexts: paragraph -> word Myers diff with boundary shifting, ambiguity guard, bounded fallback.
 * reconstructBefore / reconstructAfter: exact lossless reconstruction helpers for verification.
 * END_MODULE_MAP
 */
(function (root, factory) {
    "use strict";
    if (typeof module === "object" && module.exports) {
        module.exports = factory();
    } else {
        root.HumanizerDiff = factory();
    }
}(typeof window !== "undefined" ? window : globalThis, function () {
    "use strict";

    // START_BLOCK_UNICODE
    const GRAPHEME_SEGMENTER = (typeof Intl !== "undefined" && typeof Intl.Segmenter === "function")
        ? new Intl.Segmenter("ru", { granularity: "grapheme" })
        : null;

    const WORD_CHAR_RX = /^[\p{L}\p{N}]/u;
    const WHITESPACE_CHAR_RX = /^[\t\n\v\f\r \u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]$/;
    const COMBINING_RX = /\p{M}/u;
    const INVISIBLE_OR_SPECIAL_CP = new Map([
        [0x0009, "табуляция"],
        [0x000a, "перенос строки"],
        [0x000d, "возврат каретки"],
        [0x0020, "обычный пробел"],
        [0x00a0, "неразрывный пробел"],
        [0x00ad, "мягкий перенос"],
        [0x2009, "тонкий пробел"],
        [0x200b, "пробел нулевой ширины"],
        [0x200c, "разделитель ZWNJ"],
        [0x200d, "связка ZWJ"],
        [0x202f, "узкий неразрывный пробел"],
        [0x2060, "неразрывный соединитель"],
        [0xfe0f, "селектор варианта эмодзи"],
        [0xfeff, "BOM / ZWNBSP"]
    ]);

    const PY_SPACE_SET = new Set([
        0x09, 0x0a, 0x0b, 0x0c, 0x0d, 0x1c, 0x1d, 0x1e, 0x1f, 0x20, 0x85, 0xa0, 0x1680,
        0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007, 0x2008, 0x2009, 0x200a,
        0x2028, 0x2029, 0x202f, 0x205f, 0x3000
    ]);

    function pyStrip(text) {
        let a = 0;
        let b = text.length;
        while (a < b && PY_SPACE_SET.has(text.charCodeAt(a))) a += 1;
        while (b > a && PY_SPACE_SET.has(text.charCodeAt(b - 1))) b -= 1;
        return a === 0 && b === text.length ? text : text.slice(a, b);
    }

    function pyRstrip(text) {
        let b = text.length;
        while (b > 0 && PY_SPACE_SET.has(text.charCodeAt(b - 1))) b -= 1;
        return b === text.length ? text : text.slice(0, b);
    }

    function formatCp(cp) {
        return "U+" + cp.toString(16).toUpperCase().padStart(4, "0");
    }

    // Fallback grapheme splitter when Intl.Segmenter is unavailable: keeps surrogate pairs,
    // combining marks, variation selectors, skin-tone modifiers, and ZWJ sequences intact.
    function fallbackGraphemes(text) {
        const cps = Array.from(text);
        const out = [];
        for (let i = 0; i < cps.length; i += 1) {
            let cluster = cps[i];
            while (i + 1 < cps.length) {
                const next = cps[i + 1];
                const ncp = next.codePointAt(0);
                if (COMBINING_RX.test(next) || ncp === 0xfe0e || ncp === 0xfe0f || (ncp >= 0x1f3fb && ncp <= 0x1f3ff)) {
                    cluster += next;
                    i += 1;
                    continue;
                }
                if (ncp === 0x200d && i + 2 < cps.length) {
                    cluster += next + cps[i + 2];
                    i += 2;
                    continue;
                }
                break;
            }
            out.push(cluster);
        }
        return out;
    }

    function splitGraphemes(text) {
        const s = String(text ?? "");
        if (!s) return [];
        if (GRAPHEME_SEGMENTER) {
            const out = [];
            for (const seg of GRAPHEME_SEGMENTER.segment(s)) {
                out.push(seg.segment);
            }
            return out;
        }
        return fallbackGraphemes(s);
    }

    // START_CONTRACT: tokenize
    // PURPOSE: Split text into lossless grapheme-safe tokens for word-level diffing.
    //          Runs of identical whitespace stay separate from different whitespace codepoints
    //          (e.g. U+0020 vs U+202F), and compound emoji / combining sequences stay whole.
    // INPUTS: text (string). OUTPUTS: string[] with tokens.join("") === text.
    // END_CONTRACT: tokenize
    function tokenize(text) {
        const graphemes = splitGraphemes(text);
        const tokens = [];
        let i = 0;
        while (i < graphemes.length) {
            const g = graphemes[i];
            if (WORD_CHAR_RX.test(g)) {
                let run = g;
                i += 1;
                while (i < graphemes.length && WORD_CHAR_RX.test(graphemes[i])) {
                    run += graphemes[i];
                    i += 1;
                }
                tokens.push(run);
            } else if (g.length === 1 && WHITESPACE_CHAR_RX.test(g)) {
                if (g === "\n") {
                    tokens.push("\n");
                    i += 1;
                } else {
                    let run = g;
                    i += 1;
                    while (i < graphemes.length && graphemes[i] === g) {
                        run += graphemes[i];
                        i += 1;
                    }
                    tokens.push(run);
                }
            } else {
                tokens.push(g);
                i += 1;
            }
        }
        return tokens;
    }

    function listSpecialCodepoints(text) {
        const items = [];
        const seen = new Set();
        for (const ch of Array.from(text)) {
            const cp = ch.codePointAt(0);
            const label = INVISIBLE_OR_SPECIAL_CP.get(cp);
            if (label) {
                const key = formatCp(cp);
                if (!seen.has(key)) {
                    seen.add(key);
                    items.push(label + " " + key);
                }
            } else if (COMBINING_RX.test(ch)) {
                const key = formatCp(cp);
                if (!seen.has(key)) {
                    seen.add(key);
                    items.push("комбинирующий знак " + key);
                }
            }
        }
        return items;
    }

    function spellCodepoints(text) {
        const cps = Array.from(text);
        if (cps.length > 24) {
            const special = listSpecialCodepoints(text);
            return special.length ? special.join(", ") : "";
        }
        const parts = [];
        for (const ch of cps) {
            const cp = ch.codePointAt(0);
            const label = INVISIBLE_OR_SPECIAL_CP.get(cp);
            if (label) {
                parts.push(label + " " + formatCp(cp));
            } else if (COMBINING_RX.test(ch)) {
                parts.push(formatCp(cp));
            } else {
                parts.push(ch + " (" + formatCp(cp) + ")");
            }
        }
        return parts.join(" + ");
    }

    // START_CONTRACT: describeCodepointDiff
    // PURPOSE: Produce Russian explanatory badges when del/ins differ in whitespace, newlines,
    //          combining marks, ZWJ, or NFC-equivalent sequences so subtle differences are visible.
    // INPUTS: delText (string), insText (string).
    // OUTPUTS: { delNote: string, insNote: string, hasUnicodeDetail: boolean }.
    // END_CONTRACT: describeCodepointDiff
    function describeCodepointDiff(delText, insText) {
        const d = String(delText || "");
        const ins = String(insText || "");
        const dWsOnly = d.length > 0 && Array.from(d).every(ch => ch.length === 1 && WHITESPACE_CHAR_RX.test(ch));
        const iWsOnly = ins.length > 0 && Array.from(ins).every(ch => ch.length === 1 && WHITESPACE_CHAR_RX.test(ch));
        const nfcEqual = d.length > 0 && ins.length > 0 && d !== ins && d.normalize("NFC") === ins.normalize("NFC");
        const hasSpecialD = listSpecialCodepoints(d).length > 0;
        const hasSpecialI = listSpecialCodepoints(ins).length > 0;

        if (nfcEqual) {
            // Find the exact differing grapheme(s) to keep the badge crisp.
            const dg = splitGraphemes(d);
            const ig = splitGraphemes(ins);
            let a = 0;
            while (a < dg.length && a < ig.length && dg[a] === ig[a]) a += 1;
            let bD = dg.length;
            let bI = ig.length;
            while (bD > a && bI > a && dg[bD - 1] === ig[bI - 1]) {
                bD -= 1;
                bI -= 1;
            }
            const dDiff = dg.slice(a, bD).join("") || d;
            const iDiff = ig.slice(a, bI).join("") || ins;
            return {
                delNote: spellCodepoints(dDiff),
                insNote: spellCodepoints(iDiff),
                hasUnicodeDetail: true
            };
        }

        let delNote = "";
        let insNote = "";
        if (dWsOnly) {
            delNote = listSpecialCodepoints(d).join(", ");
            if (d.length > 1) delNote += " ×" + d.length;
        } else if (hasSpecialD && (d.indexOf("\u200d") >= 0 || d.indexOf("\u200b") >= 0 || d.indexOf("\u202f") >= 0 || d.indexOf("\u00a0") >= 0 || COMBINING_RX.test(d))) {
            delNote = listSpecialCodepoints(d).join(", ");
        }

        if (iWsOnly) {
            insNote = listSpecialCodepoints(ins).join(", ");
            if (ins.length > 1) insNote += " ×" + ins.length;
        } else if (hasSpecialI && (ins.indexOf("\u200d") >= 0 || ins.indexOf("\u200b") >= 0 || ins.indexOf("\u202f") >= 0 || ins.indexOf("\u00a0") >= 0 || COMBINING_RX.test(ins))) {
            insNote = listSpecialCodepoints(ins).join(", ");
        }

        return {
            delNote,
            insNote,
            hasUnicodeDetail: Boolean(delNote || insNote)
        };
    }
    // END_BLOCK_UNICODE

    // START_BLOCK_RAW_NOTES
    // START_CONTRACT: splitRawNotes
    // PURPOSE: Separate raw answer into rawEdit + rawExcluded matching HumanizerNotes.splitNotes()
    //          without trimming or dropping whitespace/newlines. rawEdit + rawExcluded === rawAnswer.
    // INPUTS: answer (string), source (string), notesMod (optional { splitNotes }).
    // OUTPUTS: { rawAnswer, rawEdit, rawExcluded, cleanEdit, cutNotes, hasExcludedNotes }.
    // END_CONTRACT: splitRawNotes
    function splitRawNotes(answer, source, notesMod) {
        const rawAnswer = String(answer ?? "");
        // Normalize for note classification only, never for the reversible diff.
        const normalized = rawAnswer.replace(/\r\n?/g, "\n");
        let cleanEdit = pyStrip(normalized);
        let cutNotes = "";
        if (notesMod && typeof notesMod.splitNotes === "function") {
            const pair = notesMod.splitNotes(normalized, String(source ?? "").replace(/\r\n?/g, "\n"));
            cleanEdit = pair[0];
            cutNotes = pair[1];
        }
        if (!cutNotes) {
            return {
                rawAnswer,
                rawEdit: rawAnswer,
                rawExcluded: "",
                cleanEdit,
                cutNotes: "",
                hasExcludedNotes: false
            };
        }
        // Even entries are lines, odd entries are their original terminators.
        const trimmedLines = pyRstrip(rawAnswer).split(/(\r\n?|\n)/);
        let last = -1;
        for (let i = 0; i < trimmedLines.length; i += 2) {
            if (pyStrip(trimmedLines[i]) === "---") last = i;
        }
        if (last < 0) {
            return {
                rawAnswer,
                rawEdit: rawAnswer,
                rawExcluded: "",
                cleanEdit,
                cutNotes,
                hasExcludedNotes: false
            };
        }
        const rawEdit = trimmedLines.slice(0, Math.max(0, last - 1)).join("");
        const rawExcluded = rawAnswer.slice(rawEdit.length);
        return {
            rawAnswer,
            rawEdit,
            rawExcluded,
            cleanEdit,
            cutNotes,
            hasExcludedNotes: true
        };
    }
    // END_BLOCK_RAW_NOTES

    // START_BLOCK_MYERS
    function splitLinesKeep(text) {
        if (!text) return [];
        const out = [];
        let start = 0;
        for (let i = 0; i < text.length; i += 1) {
            if (text.charCodeAt(i) === 10) {
                out.push(text.slice(start, i + 1));
                start = i + 1;
            }
        }
        if (start < text.length) out.push(text.slice(start));
        return out;
    }

    // Bounded Myers O((N+M)*D) diff over string arrays.
    // Returns array of { op: "eq"|"del"|"ins", items: string[] } or null if D exceeds maxD.
    function myersDiff(a, b, maxD) {
        const n = a.length;
        const m = b.length;
        if (n === 0 && m === 0) return [];
        if (n === 0) return [{ op: "ins", items: b.slice() }];
        if (m === 0) return [{ op: "del", items: a.slice() }];

        const limit = Math.min(maxD, n + m);
        const offset = limit;
        const size = 2 * limit + 1;
        let v = new Int32Array(size);
        v.fill(-1);
        v[offset + 1] = 0;
        const trace = [];
        let foundD = -1;

        for (let d = 0; d <= limit; d += 1) {
            const vSnap = v.slice();
            trace.push(vSnap);
            const nextV = v.slice();
            for (let k = -d; k <= d; k += 2) {
                let x;
                const kIdx = offset + k;
                if (k === -d || (k !== d && v[kIdx - 1] < v[kIdx + 1])) {
                    x = v[kIdx + 1];
                } else {
                    x = v[kIdx - 1] + 1;
                }
                let y = x - k;
                while (x < n && y < m && a[x] === b[y]) {
                    x += 1;
                    y += 1;
                }
                nextV[kIdx] = x;
                if (x >= n && y >= m) {
                    foundD = d;
                    break;
                }
            }
            v = nextV;
            if (foundD >= 0) break;
        }

        if (foundD < 0) return null;

        // Backtrack from (n, m) through trace.
        const rev = [];
        let x = n;
        let y = m;
        for (let d = foundD; d > 0; d -= 1) {
            const prevV = trace[d];
            const k = x - y;
            const kIdx = offset + k;
            let prevK;
            if (k === -d || (k !== d && prevV[kIdx - 1] < prevV[kIdx + 1])) {
                prevK = k + 1;
            } else {
                prevK = k - 1;
            }
            const prevX = prevV[offset + prevK];
            const prevY = prevX - prevK;
            while (x > prevX && y > prevY) {
                rev.push({ op: "eq", item: a[x - 1] });
                x -= 1;
                y -= 1;
            }
            if (x === prevX) {
                rev.push({ op: "ins", item: b[y - 1] });
                y -= 1;
            } else {
                rev.push({ op: "del", item: a[x - 1] });
                x -= 1;
            }
        }
        while (x > 0 && y > 0) {
            rev.push({ op: "eq", item: a[x - 1] });
            x -= 1;
            y -= 1;
        }
        while (x > 0) {
            rev.push({ op: "del", item: a[x - 1] });
            x -= 1;
        }
        while (y > 0) {
            rev.push({ op: "ins", item: b[y - 1] });
            y -= 1;
        }
        rev.reverse();

        const grouped = [];
        for (const step of rev) {
            if (grouped.length && grouped[grouped.length - 1].op === step.op) {
                grouped[grouped.length - 1].items.push(step.item);
            } else {
                grouped.push({ op: step.op, items: [step.item] });
            }
        }
        return grouped;
    }

    function mergeTextOps(ops) {
        const out = [];
        for (const op of ops) {
            if (!op.text) continue;
            if (out.length && out[out.length - 1].op === op.op) {
                out[out.length - 1].text += op.text;
            } else {
                out.push({ op: op.op, text: op.text });
            }
        }
        // Normalize adjacent ins+del to del+ins for consistent display.
        for (let i = 0; i + 1 < out.length; i += 1) {
            if (out[i].op === "ins" && out[i + 1].op === "del") {
                const tmp = out[i];
                out[i] = out[i + 1];
                out[i + 1] = tmp;
            }
        }
        // Re-merge in case swaps created adjacent same ops.
        const finalOps = [];
        for (const op of out) {
            if (finalOps.length && finalOps[finalOps.length - 1].op === op.op) {
                finalOps[finalOps.length - 1].text += op.text;
            } else {
                finalOps.push(op);
            }
        }
        return finalOps;
    }

    // Lossless boundary shift on token ops: slides a pure del or ins across an adjacent eq
    // when the del/ins ends with the exact preceding eq tokens (e.g. "По словам " in case 55),
    // aligning edits to clause/sentence boundaries without changing reconstruction.
    function shiftTokenBoundaries(grouped) {
        const ops = grouped.map(g => ({ op: g.op, items: g.items.slice() }));
        let changed = true;
        let guard = 0;
        while (changed && guard < 16) {
            changed = false;
            guard += 1;
            for (let i = 1; i < ops.length; i += 1) {
                const prev = ops[i - 1];
                const cur = ops[i];
                if (prev.op !== "eq" || cur.op === "eq") continue;
                const pLen = prev.items.length;
                const cLen = cur.items.length;
                if (pLen > 0 && cLen >= pLen) {
                    let match = true;
                    for (let j = 0; j < pLen; j += 1) {
                        if (cur.items[cLen - pLen + j] !== prev.items[j]) {
                            match = false;
                            break;
                        }
                    }
                    if (match) {
                        // Move prev eq after cur: eq(P) + cur(X + P) == cur(P + X) + eq(P).
                        const shifted = prev.items.concat(cur.items.slice(0, cLen - pLen));
                        const eqCopy = prev.items.slice();
                        ops[i - 1] = { op: cur.op, items: shifted };
                        ops[i] = { op: "eq", items: eqCopy };
                        changed = true;
                    }
                }
            }
            // Merge adjacent identical ops after shifts.
            const merged = [];
            for (const item of ops) {
                if (!item.items.length) continue;
                if (merged.length && merged[merged.length - 1].op === item.op) {
                    merged[merged.length - 1].items.push(...item.items);
                } else {
                    merged.push(item);
                }
            }
            ops.length = 0;
            ops.push(...merged);
        }
        return ops;
    }

    function isWordToken(tok) {
        return tok.length > 0 && WORD_CHAR_RX.test(tok);
    }

    // Detect highly fragmented / ambiguous repeat matches in a changed block.
    // If word alignment would assign false addresses to repeated words, fall back to
    // showing the whole changed paragraph cleanly.
    function isAmbiguousWordDiff(tokenOps, beforeTokens, afterTokens) {
        let eqWords = 0;
        let totalBeforeWords = 0;
        let totalAfterWords = 0;
        const wordFreqBefore = new Map();
        const wordFreqAfter = new Map();
        for (const t of beforeTokens) {
            if (isWordToken(t)) {
                totalBeforeWords += 1;
                const k = t.toLowerCase();
                wordFreqBefore.set(k, (wordFreqBefore.get(k) || 0) + 1);
            }
        }
        for (const t of afterTokens) {
            if (isWordToken(t)) {
                totalAfterWords += 1;
                const k = t.toLowerCase();
                wordFreqAfter.set(k, (wordFreqAfter.get(k) || 0) + 1);
            }
        }
        const totalWords = Math.max(totalBeforeWords, totalAfterWords);
        if (totalWords < 6) return false;

        let tinyRepeatedEqIslands = 0;
        let nonEqCount = 0;
        let uniqueEqWords = 0;
        for (let i = 0; i < tokenOps.length; i += 1) {
            const seg = tokenOps[i];
            if (seg.op !== "eq") {
                nonEqCount += 1;
                continue;
            }
            const segWords = seg.items.filter(isWordToken);
            eqWords += segWords.length;
            for (const w of segWords) {
                const k = w.toLowerCase();
                if ((wordFreqBefore.get(k) || 0) === 1 && (wordFreqAfter.get(k) || 0) === 1) {
                    uniqueEqWords += 1;
                }
            }
            if (segWords.length <= 2 && i > 0 && i + 1 < tokenOps.length) {
                const allRepeated = segWords.length > 0 && segWords.every(w => {
                    const k = w.toLowerCase();
                    return (wordFreqBefore.get(k) || 0) >= 2 || (wordFreqAfter.get(k) || 0) >= 2;
                });
                if (allRepeated) tinyRepeatedEqIslands += 1;
            }
        }
        const keptRatio = eqWords / totalWords;
        if (keptRatio < 0.45 && uniqueEqWords === 0 && nonEqCount >= 4) return true;
        if (keptRatio < 0.35 && tinyRepeatedEqIslands >= 2) return true;
        if (keptRatio < 0.2 && tokenOps.length >= 9) return true;
        return false;
    }

    // Split a single paragraph into sentence units (text + trailing punctuation/space) for
    // detecting whole-sentence moves/permutations (e.g. case 55) before word-level diffing.
    function splitSentencesKeep(text) {
        const parts = [];
        // Match only boundaries. Matching sentence bodies can skip everything
        // up to an internal dot in a price, date or URL.
        const boundary = /[.!?](?:\s+|$)/g;
        let start = 0;
        while (boundary.exec(text) !== null) {
            parts.push(text.slice(start, boundary.lastIndex));
            start = boundary.lastIndex;
        }
        if (start < text.length) parts.push(text.slice(start));
        return parts;
    }

    function sentenceCore(s) {
        return pyStrip(s).replace(/[.!?]+$/, "");
    }

    // If a paragraph is a permutation/move of whole sentences (at least one full multi-word
    // sentence matches verbatim across different positions), align by sentences first.
    function trySentencePermutationDiff(beforeStr, afterStr) {
        const aSents = splitSentencesKeep(beforeStr);
        const bSents = splitSentencesKeep(afterStr);
        if (aSents.length < 2 || bSents.length < 2) return null;
        if (aSents.length > 60 || bSents.length > 60) return null;

        const aCores = aSents.map(sentenceCore);
        const bCores = bSents.map(sentenceCore);
        // Require at least one multi-word sentence that moved to a different index.
        let hasMovedMatch = false;
        for (let i = 0; i < aCores.length; i += 1) {
            if (aCores[i].split(/\s+/).length < 3) continue;
            const j = bCores.indexOf(aCores[i]);
            if (j >= 0 && j !== i) {
                hasMovedMatch = true;
                break;
            }
        }
        if (!hasMovedMatch) return null;

        const sentDiff = myersDiff(aCores, bCores, 40);
        if (!sentDiff) return null;
        const keptCores = sentDiff.filter(g => g.op === "eq").reduce((n, g) => n + g.items.length, 0);
        if (keptCores === 0) return null;

        // Reconstruct lossless raw ops using original sentence slices (preserving punctuation/spaces).
        const ops = [];
        let ai = 0;
        let bi = 0;
        for (const g of sentDiff) {
            for (let k = 0; k < g.items.length; k += 1) {
                if (g.op === "eq") {
                    const sa = aSents[ai];
                    const sb = bSents[bi];
                    ai += 1;
                    bi += 1;
                    if (sa === sb) {
                        ops.push({ op: "eq", text: sa });
                    } else {
                        // Core sentence is identical; only boundary punctuation/whitespace differs.
                        const core = sentenceCore(sa);
                        const aPos = sa.indexOf(core);
                        const bPos = sb.indexOf(core);
                        if (aPos >= 0 && bPos >= 0) {
                            const aPre = sa.slice(0, aPos);
                            const bPre = sb.slice(0, bPos);
                            const aPost = sa.slice(aPos + core.length);
                            const bPost = sb.slice(bPos + core.length);
                            if (aPre === bPre) {
                                if (aPre) ops.push({ op: "eq", text: aPre });
                            } else {
                                if (aPre) ops.push({ op: "del", text: aPre });
                                if (bPre) ops.push({ op: "ins", text: bPre });
                            }
                            if (core) ops.push({ op: "eq", text: core });
                            if (aPost === bPost) {
                                if (aPost) ops.push({ op: "eq", text: aPost });
                            } else {
                                if (aPost) ops.push({ op: "del", text: aPost });
                                if (bPost) ops.push({ op: "ins", text: bPost });
                            }
                        } else {
                            ops.push({ op: "del", text: sa });
                            ops.push({ op: "ins", text: sb });
                        }
                    }
                } else if (g.op === "del") {
                    ops.push({ op: "del", text: aSents[ai] });
                    ai += 1;
                } else {
                    ops.push({ op: "ins", text: bSents[bi] });
                    bi += 1;
                }
            }
        }
        return mergeTextOps(ops);
    }

    function diffBlockWords(beforeStr, afterStr, opts) {
        if (beforeStr === afterStr) {
            return { ops: beforeStr ? [{ op: "eq", text: beforeStr }] : [], truncated: false, ambiguous: false };
        }
        const sentOps = trySentencePermutationDiff(beforeStr, afterStr);
        if (sentOps) {
            return { ops: sentOps, truncated: false, ambiguous: false };
        }
        const aToks = tokenize(beforeStr);
        const bToks = tokenize(afterStr);

        // Trim identical token prefix & suffix in O(N).
        let pref = 0;
        const minLen = Math.min(aToks.length, bToks.length);
        while (pref < minLen && aToks[pref] === bToks[pref]) pref += 1;
        let suff = 0;
        while (suff < minLen - pref && aToks[aToks.length - 1 - suff] === bToks[bToks.length - 1 - suff]) {
            suff += 1;
        }

        const midA = aToks.slice(pref, aToks.length - suff);
        const midB = bToks.slice(pref, bToks.length - suff);
        const out = [];
        if (pref > 0) out.push({ op: "eq", text: aToks.slice(0, pref).join("") });

        let truncated = false;
        let ambiguous = false;
        if (midA.length === 0 && midB.length === 0) {
            // Equal after all.
        } else if (midA.length === 0) {
            out.push({ op: "ins", text: midB.join("") });
        } else if (midB.length === 0) {
            out.push({ op: "del", text: midA.join("") });
        } else if (midA.length + midB.length > opts.maxWordTokens) {
            truncated = true;
            out.push({ op: "del", text: midA.join("") });
            out.push({ op: "ins", text: midB.join("") });
        } else {
            const rawGrouped = myersDiff(midA, midB, opts.maxWordD);
            if (!rawGrouped) {
                truncated = true;
                out.push({ op: "del", text: midA.join("") });
                out.push({ op: "ins", text: midB.join("") });
            } else {
                const shifted = shiftTokenBoundaries(rawGrouped);
                if (isAmbiguousWordDiff(shifted, midA, midB)) {
                    ambiguous = true;
                    out.push({ op: "del", text: midA.join("") });
                    out.push({ op: "ins", text: midB.join("") });
                } else {
                    for (const g of shifted) {
                        out.push({ op: g.op, text: g.items.join("") });
                    }
                }
            }
        }

        if (suff > 0) out.push({ op: "eq", text: aToks.slice(aToks.length - suff).join("") });
        return { ops: mergeTextOps(out), truncated, ambiguous };
    }
    // END_BLOCK_MYERS

    // START_BLOCK_HUNKS
    // Build context-folded hunks so large documents (e.g. 130 KB with 3 local edits) render
    // instantaneously with all changes visible and long unchanged runs expandable on demand.
    function buildHunks(ops, contextChars) {
        if (!ops.length) return [];
        const hasChanges = ops.some(o => o.op !== "eq");
        if (!hasChanges) {
            const full = ops.map(o => o.text).join("");
            if (full.length <= contextChars * 4) {
                return [{ kind: "change", ops: [{ op: "eq", text: full }], hasEdit: false }];
            }
            return [{ kind: "fold", text: full, charCount: Array.from(full).length }];
        }

        // Split long "eq" ops into head context + folded middle + tail context using grapheme boundaries.
        const pieces = [];
        for (let i = 0; i < ops.length; i += 1) {
            const op = ops[i];
            if (op.op !== "eq") {
                pieces.push({ kind: "op", op: op.op, text: op.text });
                continue;
            }
            const hasPrevEdit = i > 0;
            const hasNextEdit = i + 1 < ops.length;
            const threshold = (hasPrevEdit ? contextChars : 0) + (hasNextEdit ? contextChars : 0) + 80;
            if (op.text.length <= threshold) {
                pieces.push({ kind: "op", op: "eq", text: op.text });
                continue;
            }
            const graphemes = splitGraphemes(op.text);
            let headLen = 0;
            if (hasPrevEdit) {
                let chars = 0;
                while (headLen < graphemes.length && chars < contextChars) {
                    chars += graphemes[headLen].length;
                    headLen += 1;
                }
            }
            let tailLen = 0;
            if (hasNextEdit) {
                let chars = 0;
                while (tailLen < graphemes.length - headLen && chars < contextChars) {
                    chars += graphemes[graphemes.length - 1 - tailLen].length;
                    tailLen += 1;
                }
            }
            const midStart = headLen;
            const midEnd = graphemes.length - tailLen;
            if (midEnd - midStart < 20) {
                pieces.push({ kind: "op", op: "eq", text: op.text });
                continue;
            }
            if (midStart > 0) {
                pieces.push({ kind: "op", op: "eq", text: graphemes.slice(0, midStart).join("") });
            }
            const midText = graphemes.slice(midStart, midEnd).join("");
            pieces.push({ kind: "fold", text: midText, charCount: midEnd - midStart });
            if (tailLen > 0) {
                pieces.push({ kind: "op", op: "eq", text: graphemes.slice(midEnd).join("") });
            }
        }

        const hunks = [];
        let curOps = [];
        function flush() {
            if (!curOps.length) return;
            hunks.push({
                kind: "change",
                ops: curOps,
                hasEdit: curOps.some(o => o.op !== "eq")
            });
            curOps = [];
        }
        for (const p of pieces) {
            if (p.kind === "fold") {
                flush();
                hunks.push(p);
            } else {
                curOps.push({ op: p.op, text: p.text });
            }
        }
        flush();
        return hunks;
    }

    function countChanges(ops) {
        let count = 0;
        let i = 0;
        while (i < ops.length) {
            if (ops[i].op === "eq") {
                i += 1;
                continue;
            }
            count += 1;
            if (ops[i].op === "del" && i + 1 < ops.length && ops[i + 1].op === "ins") {
                i += 2;
            } else {
                i += 1;
            }
        }
        return count;
    }

    // START_CONTRACT: diffTexts
    // PURPOSE: Compute a lossless, grapheme-safe, bounded paragraph-then-word diff between
    //          two raw strings without normalizing away whitespace, line breaks, or Unicode forms.
    // INPUTS: before (string), after (string), options (optional limits).
    // OUTPUTS: { before, after, rawEqual, mode, truncated, ambiguousBlocks, changeCount, ops, hunks }.
    // END_CONTRACT: diffTexts
    function diffTexts(before, after, options) {
        const rawBefore = String(before ?? "");
        const rawAfter = String(after ?? "");
        const opts = {
            maxBlocks: (options && options.maxBlocks) || 8000,
            maxBlockD: (options && options.maxBlockD) || 400,
            maxWordTokens: (options && options.maxWordTokens) || 65000,
            maxWordD: (options && options.maxWordD) || 250,
            contextChars: (options && options.contextChars) || 90
        };

        if (rawBefore === rawAfter) {
            const ops = rawBefore ? [{ op: "eq", text: rawBefore }] : [];
            return {
                before: rawBefore,
                after: rawAfter,
                rawEqual: true,
                mode: "exact",
                truncated: false,
                ambiguousBlocks: 0,
                changeCount: 0,
                ops,
                hunks: buildHunks(ops, opts.contextChars)
            };
        }

        const aLines = splitLinesKeep(rawBefore);
        const bLines = splitLinesKeep(rawAfter);

        let pref = 0;
        const minLines = Math.min(aLines.length, bLines.length);
        while (pref < minLines && aLines[pref] === bLines[pref]) pref += 1;
        let suff = 0;
        while (suff < minLines - pref && aLines[aLines.length - 1 - suff] === bLines[bLines.length - 1 - suff]) {
            suff += 1;
        }

        const midA = aLines.slice(pref, aLines.length - suff);
        const midB = bLines.slice(pref, bLines.length - suff);
        const allOps = [];
        if (pref > 0) allOps.push({ op: "eq", text: aLines.slice(0, pref).join("") });

        let truncated = false;
        let ambiguousBlocks = 0;
        let mode = "word";

        function runLineFallback(linesA, linesB) {
            const pairs = Math.max(linesA.length, linesB.length);
            let diffPairs = 0;
            for (let i = 0; i < pairs; i += 1) {
                if ((linesA[i] || "") !== (linesB[i] || "")) diffPairs += 1;
            }
            const refineWords = diffPairs <= 40;
            for (let i = 0; i < pairs; i += 1) {
                const la = i < linesA.length ? linesA[i] : "";
                const lb = i < linesB.length ? linesB[i] : "";
                if (la === lb) {
                    allOps.push({ op: "eq", text: la });
                } else if (refineWords && la && lb) {
                    const inner = diffBlockWords(la, lb, opts);
                    if (inner.ambiguous) ambiguousBlocks += 1;
                    allOps.push(...inner.ops);
                } else {
                    if (la) allOps.push({ op: "del", text: la });
                    if (lb) allOps.push({ op: "ins", text: lb });
                }
            }
        }

        if (midA.length === 0 && midB.length > 0) {
            allOps.push({ op: "ins", text: midB.join("") });
        } else if (midB.length === 0 && midA.length > 0) {
            allOps.push({ op: "del", text: midA.join("") });
        } else if (midA.length + midB.length > opts.maxBlocks) {
            // Bounded linear line-by-line fallback: never drops text, O(N) time.
            truncated = true;
            mode = "line-fallback";
            runLineFallback(midA, midB);
        } else {
            const lineDiff = myersDiff(midA, midB, opts.maxBlockD);
            if (!lineDiff) {
                truncated = true;
                mode = "line-fallback";
                runLineFallback(midA, midB);
            } else {
                // Pair adjacent del + ins block runs for inner word-level diffing.
                let i = 0;
                while (i < lineDiff.length) {
                    const g = lineDiff[i];
                    if (g.op === "eq") {
                        allOps.push({ op: "eq", text: g.items.join("") });
                        i += 1;
                    } else if (g.op === "del" && i + 1 < lineDiff.length && lineDiff[i + 1].op === "ins") {
                        const delStr = g.items.join("");
                        const insStr = lineDiff[i + 1].items.join("");
                        const inner = diffBlockWords(delStr, insStr, opts);
                        if (inner.truncated) {
                            truncated = true;
                            mode = "line-fallback";
                        }
                        if (inner.ambiguous) ambiguousBlocks += 1;
                        allOps.push(...inner.ops);
                        i += 2;
                    } else if (g.op === "ins" && i + 1 < lineDiff.length && lineDiff[i + 1].op === "del") {
                        const insStr = g.items.join("");
                        const delStr = lineDiff[i + 1].items.join("");
                        const inner = diffBlockWords(delStr, insStr, opts);
                        if (inner.truncated) {
                            truncated = true;
                            mode = "line-fallback";
                        }
                        if (inner.ambiguous) ambiguousBlocks += 1;
                        allOps.push(...inner.ops);
                        i += 2;
                    } else {
                        allOps.push({ op: g.op, text: g.items.join("") });
                        i += 1;
                    }
                }
            }
        }

        if (suff > 0) allOps.push({ op: "eq", text: aLines.slice(aLines.length - suff).join("") });

        const ops = mergeTextOps(allOps);
        return {
            before: rawBefore,
            after: rawAfter,
            rawEqual: false,
            mode,
            truncated,
            ambiguousBlocks,
            changeCount: countChanges(ops),
            ops,
            hunks: buildHunks(ops, opts.contextChars)
        };
    }

    function reconstructBefore(diffResult) {
        let out = "";
        for (const op of diffResult.ops) {
            if (op.op === "eq" || op.op === "del") out += op.text;
        }
        return out;
    }

    function reconstructAfter(diffResult) {
        let out = "";
        for (const op of diffResult.ops) {
            if (op.op === "eq" || op.op === "ins") out += op.text;
        }
        return out;
    }
    // END_BLOCK_HUNKS

    return {
        splitGraphemes,
        tokenize,
        splitRawNotes,
        describeCodepointDiff,
        diffTexts,
        reconstructBefore,
        reconstructAfter
    };
}));
