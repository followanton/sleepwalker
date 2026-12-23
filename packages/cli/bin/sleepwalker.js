#!/usr/bin/env node

import { main } from "../src/cli.js";
import { sanitizeTerminalText } from "../src/theme.js";

// A reader such as "| head" may stop before the output ends. That is not an error.
process.stdout.on("error", (error) => {
  if (error.code !== "EPIPE") {
    throw error;
  }
  process.exit();
});

main(process.argv.slice(2), {
  stdin: process.stdin,
  stdout: process.stdout,
  stderr: process.stderr,
  env: process.env,
  fetch: globalThis.fetch,
}).catch((error) => {
  const message = error && error.message ? error.message : String(error);
  // An error can quote what the engine or a page sent.
  process.stderr.write(`Sleepwalker CLI error: ${sanitizeTerminalText(message)}\n`);
  process.exitCode = typeof error.exitCode === "number" ? error.exitCode : 1;
});
