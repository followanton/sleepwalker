// Readable results of AI Visibility and Content Intelligence runs, the same for
// `visibility`, `ci` and saved tests.
//
// Prompts, answers, addresses and error texts come from AI platforms and web
// pages, so everything goes through sanitizeTerminalText.

import { asList, printKeyValue, printList } from "./format.js";
import { sanitizeTerminalText, styleStatus } from "./theme.js";

const MAX_LISTED_ERROR_CHARS = 160;

export function oneLine(value) {
  return sanitizeTerminalText(value).replace(/\s+/g, " ").trim();
}

// Longer texts of an AI platform or a web page get a margin, so that no line of
// them can pass for a line of the CLI.
export function withMargin(text) {
  return sanitizeTerminalText(text).split("\n").map((line) => `  ${line}`.trimEnd()).join("\n");
}

export function countOf(number, noun) {
  return `${number} ${noun}${number === 1 ? "" : "s"}`;
}

// Rows of cells in columns. A cell is a text and its style. The last cell of a
// row does not widen its column, so a long error text moves nothing.
function columnWidths(rows) {
  const widths = [];
  for (const row of rows) {
    row.slice(0, -1).forEach(([text], column) => {
      widths[column] = Math.max(widths[column] || 0, text.length);
    });
  }
  return widths;
}

function printRows(stdout, rows, widths) {
  for (const row of rows) {
    const last = row.findLastIndex(([text]) => text);
    const cells = row.slice(0, last + 1).map(([text, style], column) => {
      return `${style(text)}${column === last ? "" : " ".repeat(widths[column] - text.length)}`;
    });
    stdout.write(`  ${cells.join("  ")}\n`);
  }
}

// ---------------------------------------------------------------------------
// AI Visibility
// ---------------------------------------------------------------------------

function anyMention(mentions) {
  return Boolean(mentions?.brand_mentioned || mentions?.url_mentioned || mentions?.domain_mentioned);
}

// What an answer says about the brand, and which sources it names.
function readAnswer(item, result, theme) {
  const answer = {
    prompt: oneLine(item.prompt),
    platform: oneLine(item.platform) || "unknown",
    // The answers of a saved test do not name their model.
    model: oneLine(item.model || result.platform_results?.[item.platform]?.model || result.model),
    sources: "",
  };
  const error = oneLine(item.error);
  if (error || !item.response_text) {
    return { ...answer, failed: true, verdict: `failed: ${error || "the platform sent no text"}`, style: theme.error };
  }
  const count = item.citations?.length || 0;
  answer.sources = count ? countOf(count, "source") : "no sources";
  if (item.citation_mentions?.url_mentioned) {
    answer.sources += ", your page is one of them";
  } else if (item.citation_mentions?.domain_mentioned) {
    answer.sources += ", your site is one of them";
  } else if (item.citation_mentions?.brand_mentioned) {
    answer.sources += ", the brand name is in an address";
  }
  if (anyMention(item.body_mentions)) {
    return { ...answer, verdict: "mentioned in the answer", style: theme.accent };
  }
  if (anyMention(item.citation_mentions)) {
    return { ...answer, verdict: "only in the sources", style: theme.info };
  }
  return { ...answer, verdict: "not mentioned", style: theme.muted };
}

function printAnswers(stdout, result, theme) {
  const { mention_rate: rate, mentioned_count: mentioned, total_prompts: total } = result.summary || {};
  if (total !== undefined) {
    const text = total ? `${rate}% (${mentioned} of ${countOf(total, "answer")})` : "n/a (every question failed)";
    printKeyValue(stdout, [["Mention rate", theme.accent(text)]], theme);
  }

  const digits = String(result.results.length).length;
  const rowsByPrompt = new Map();
  result.results.forEach((item, index) => {
    const answer = readAnswer(item, result, theme);
    const row = [
      [String(index + 1).padStart(digits), theme.id],
      [answer.platform, theme.info],
      [answer.model, theme.muted],
    ];
    if (answer.failed) {
      const cut = answer.verdict.length > MAX_LISTED_ERROR_CHARS;
      row.push([cut ? `${answer.verdict.slice(0, MAX_LISTED_ERROR_CHARS)}...` : answer.verdict, answer.style]);
    } else {
      row.push([answer.verdict, answer.style], [answer.sources, theme.muted]);
    }
    if (!rowsByPrompt.has(answer.prompt)) {
      rowsByPrompt.set(answer.prompt, []);
    }
    rowsByPrompt.get(answer.prompt).push(row);
  });

  const widths = columnWidths([...rowsByPrompt.values()].flat());
  for (const [prompt, rows] of rowsByPrompt) {
    stdout.write(`\n${theme.bold(prompt)}\n`);
    printRows(stdout, rows, widths);
  }
}

function printAnswer(stdout, result, number, theme) {
  const item = result.results[number - 1];
  const answer = readAnswer(item, result, theme);
  printKeyValue(stdout, [
    ["Answer", `${number} of ${result.results.length}`],
    ["Prompt", answer.prompt],
    ["Platform", theme.info(answer.platform)],
    ["Model", answer.model],
    ["Result", answer.style(answer.verdict)],
  ], theme);

  const text = sanitizeTerminalText(item.response_text).trim();
  if (text) {
    stdout.write(`\n${withMargin(text)}\n`);
  }
  if (item.citations?.length) {
    stdout.write(`\n${theme.accent("Sources")}\n`);
    const digits = String(item.citations.length).length;
    item.citations.forEach((address, index) => {
      stdout.write(`  ${String(index + 1).padStart(digits)}  ${theme.info(oneLine(address))}\n`);
    });
  }
  printSearches(stdout, item.search_trace, theme);
}

// The searches that the platform reported for an answer. The pages belong to
// the whole search: nobody says which query found which page.
function printSearches(stdout, trace, theme) {
  if (trace?.searches?.length) {
    stdout.write(`\n${theme.accent("Web searches")}\n`);
    for (const search of trace.searches) {
      stdout.write(`  - ${(search.queries || []).map(oneLine).join("; ") || "query not reported"}\n`);
      for (const page of search.sources || []) {
        stdout.write(`      ${theme.info(oneLine(page.url))}${page.title ? `  ${oneLine(page.title)}` : ""}\n`);
      }
    }
  }
  if (trace?.opened_pages?.length) {
    stdout.write(`\n${theme.accent("Pages it opened")}\n`);
    for (const address of trace.opened_pages) {
      stdout.write(`  - ${theme.info(oneLine(address))}\n`);
    }
  }
  if (trace?.truncated) {
    stdout.write(`\n${theme.muted("The platform reported more searches or pages than the engine keeps.")}\n`);
  }
}

// ---------------------------------------------------------------------------
// Content Intelligence
// ---------------------------------------------------------------------------

export function scoreText(score, band) {
  return score === undefined || score === null ? "" : oneLine(`${score}${band ? ` - ${band}` : ""}`);
}

export function printContentScore(stdout, scores, theme, moreRows = []) {
  printKeyValue(stdout, [
    ["Overall", theme.ci(scoreText(scores.overall_score, scores.overall_band) || "n/a")],
    ["Note", oneLine(scores.overall_score_note)],
    ["Page type", oneLine(scores.page_type)],
    ["Depth", scoreText(scores.sufficiency?.score, scores.sufficiency?.verdict)],
    ["Freshness", scoreText(scores.freshness?.score)],
    ...moreRows,
  ], theme);
  const recommendations = asList(scores.top_recommendations).slice(0, 3);
  if (recommendations.length) {
    stdout.write(`\n${theme.ci("Top recommendations")}\n`);
    printList(stdout, recommendations, (item) => `${theme.ci("-")} ${oneLine(item)}`);
  }
}

// ---------------------------------------------------------------------------
// Runs
// ---------------------------------------------------------------------------

export function hasAnswers(run) {
  return Boolean(run.ca_result?.results?.length);
}

function isWaiting(run) {
  return ["queued", "running"].includes(run.status);
}

export function checkAnswer(run, number) {
  const count = run.ca_result?.results?.length || 0;
  if (number > count) {
    const none = isWaiting(run) ? "This run has no answers yet." : "This run has no answers.";
    throw new Error(count ? `There is no answer ${number}. This run has ${countOf(count, "answer")}.` : none);
  }
}

// Prints what a run found, or only the answer with this number.
export function printResults(stdout, run, theme, answer) {
  const result = run.ca_result || {};
  if (answer !== undefined) {
    printAnswer(stdout, result, answer, theme);
  } else if (hasAnswers(run)) {
    printAnswers(stdout, result, theme);
  } else if (result.scores) {
    printContentScore(stdout, result.scores, theme);
  } else {
    stdout.write(`${oneLine(run.explanation) || (isWaiting(run) ? "There are no results yet." : "This run has no results.")}\n`);
  }
}

export function formatDate(value) {
  const date = new Date(value || NaN);
  return Number.isNaN(date.getTime()) ? oneLine(value) : `${date.toISOString().slice(0, 16).replace("T", " ")} UTC`;
}

function runScore(run) {
  // Every question failed, so there is no rate.
  if (run.total_prompts === 0) {
    return "no answers";
  }
  if (run.mention_rate !== undefined && run.mention_rate !== null) {
    return `mention rate ${run.mention_rate}%`;
  }
  const score = scoreText(run.overall_score);
  return score && `score ${score}`;
}

function runChange(run) {
  const change = run.delta_mention_rate ?? run.delta_overall_score;
  if (change === undefined || change === null) {
    return "";
  }
  return change ? `${change > 0 ? "up" : "down"} ${countOf(Math.abs(change), "point")}` : "no change";
}

// The runs of a saved test, each with the change since the run before it.
export function printSavedRuns(stdout, runs, theme) {
  const rows = runs.map((run) => [
    [oneLine(run.run_id), theme.id],
    [formatDate(run.created_at), theme.muted],
    [oneLine(run.status), (status) => styleStatus(theme, status)],
    [oneLine(runScore(run)), theme.bold],
    [runChange(run), theme.muted],
  ]);
  printRows(stdout, rows, columnWidths(rows));
}
