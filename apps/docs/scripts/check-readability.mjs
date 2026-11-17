import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { relative, resolve } from 'node:path';

const TARGET_MIN = 60;
const TARGET_MAX = 70;
const DEFAULT_PATH = 'src/content/docs';

function collectMarkdownFiles(inputPath) {
  const absolutePath = resolve(inputPath);

  if (!existsSync(absolutePath)) {
    throw new Error(`Path does not exist: ${inputPath}`);
  }

  if (statSync(absolutePath).isFile()) {
    return absolutePath.endsWith('.md') ? [absolutePath] : [];
  }

  return readdirSync(absolutePath, { withFileTypes: true }).flatMap((entry) => {
    const childPath = resolve(absolutePath, entry.name);

    if (entry.isDirectory()) {
      return collectMarkdownFiles(childPath);
    }

    return entry.isFile() && entry.name.endsWith('.md') ? [childPath] : [];
  });
}

function proseFromMarkdown(markdown) {
  const withoutFrontmatter = markdown.replace(
    /^---\s*\r?\n[\s\S]*?\r?\n---\s*(?:\r?\n|$)/,
    '',
  );

  const withoutBlocks = withoutFrontmatter
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/~~~[\s\S]*?~~~/g, ' ')
    .replace(/<[^>]+>/g, ' ');

  return withoutBlocks
    .split(/\r?\n/)
    .filter((line) => {
      const trimmed = line.trim();
      return (
        trimmed &&
        !trimmed.startsWith('|') &&
        !trimmed.startsWith('>') &&
        !/^#{1,6}\s/.test(trimmed) &&
        !/^[-*_]{3,}$/.test(trimmed) &&
        !/^\[[^\]]+\]:\s/.test(trimmed)
      );
    })
    .join(' ')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/https?:\/\/\S+/g, ' ')
    .replace(/`[^`]*`/g, ' ')
    .replace(/^[\s]*[-*+]\s+/gm, '')
    .replace(/[*_~]/g, ' ');
}

function countSyllables(word) {
  if (/^\d/.test(word)) {
    return 1;
  }

  const normalized = word.toLowerCase();
  const exceptions = {
    are: 1,
    does: 1,
    every: 2,
    hour: 1,
    one: 1,
    people: 2,
    queue: 1,
    some: 1,
    the: 1,
    were: 1,
  };

  if (exceptions[normalized]) {
    return exceptions[normalized];
  }

  const withoutSilentE = normalized.replace(/(?:[^aeiouy]e)$/, '');
  const vowelGroups = withoutSilentE.match(/[aeiouy]+/g);
  return Math.max(1, vowelGroups?.length ?? 0);
}

function scoreText(text) {
  const words = text.match(/\b(?:[a-z]+(?:'[a-z]+)?|\d+(?:\.\d+)?)\b/gi) ?? [];
  const sentences = text.match(/[.!?]+(?=\s|$)/g) ?? [];

  if (words.length === 0 || sentences.length === 0) {
    return null;
  }

  const syllables = words.reduce((total, word) => total + countSyllables(word), 0);
  const readingEase =
    206.835 - 1.015 * (words.length / sentences.length) - 84.6 * (syllables / words.length);

  return { readingEase, words: words.length, sentences: sentences.length };
}

const inputPaths = process.argv.slice(2);
const paths = inputPaths.length > 0 ? inputPaths : [DEFAULT_PATH];
const files = [...new Set(paths.flatMap(collectMarkdownFiles))].sort();

if (files.length === 0) {
  console.error('No Markdown files found.');
  process.exit(1);
}

let inRange = 0;
let scoredFiles = 0;

for (const filePath of files) {
  const prose = proseFromMarkdown(readFileSync(filePath, 'utf8'));
  const score = scoreText(prose);
  const displayPath = relative(process.cwd(), filePath) || filePath;

  if (!score) {
    console.log(`SKIP  ${displayPath}  no prose with complete sentences`);
    continue;
  }

  scoredFiles += 1;
  const inTargetRange = score.readingEase >= TARGET_MIN && score.readingEase <= TARGET_MAX;
  const status = inTargetRange ? 'OK' : 'WARN';
  if (inTargetRange) {
    inRange += 1;
  }

  console.log(
    `${status.padEnd(5)} ${displayPath}  ${score.readingEase.toFixed(1)} reading ease  ` +
      `${score.words} words, ${score.sentences} sentences`,
  );
}

console.log(
  `\nTarget: ${TARGET_MIN}-${TARGET_MAX} Flesch Reading Ease. ` +
    `${inRange}/${scoredFiles} scored file${scoredFiles === 1 ? '' : 's'} in range.`,
);
console.log('Scores are estimates: this tool uses a small local syllable heuristic and does not block publishing.');
