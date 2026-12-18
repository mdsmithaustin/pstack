#!/usr/bin/env node
import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

export const START = '<!-- pstack-recap:start -->';
export const END = '<!-- pstack-recap:end -->';
const PLACEHOLDER = './sketch.png';
const UUID = '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}';
const RECORD_LINE = '<!-- pstack-recap:sketch sha256=([0-9a-f]{64}) url=(\\S+) -->';
const RECORD = new RegExp(`^${RECORD_LINE}$`, 'm');
const RECORD_AND_NEWLINE = new RegExp(`^${RECORD_LINE}\\n`, 'm');
const IMAGE_FORMS = [
  /!\[[^\]]*\]\(\s*<?([^\s)>]+)>?(?:\s+"[^"]*")?\s*\)/g,
  /<img\b[^>]*?\bsrc\s*=\s*["']([^"']+)["']/gi,
];

export const sha256 = bytes => createHash('sha256').update(bytes).digest('hex');

// github.com and a GHES instance returned this shape for a native upload. GitHub's docs show it only for
// GHE.com. Only the PR's own host is accepted, so URLs on isolation subdomains such as media.<host> stay refused.
export function acceptedUrl(url, host) {
  const m = new RegExp(`^https://([^/]+)/user-attachments/assets/${UUID}$`).exec(url);
  return m !== null && m[1].toLowerCase() === host.toLowerCase();
}

function fetchAttachment(url, host) {
  if (!acceptedUrl(url, host)) throw new Error(`expected a ${host} attachment URL`);
  const version = spawnSync('curl', ['-q', '--version'], { encoding: 'utf8' });
  const match = version.stdout?.match(/\blibcurl\/(\d+)\.(\d+)/);
  if (!match || +match[1] < 7 || (+match[1] === 7 && +match[2] < 83)) {
    throw new Error('attachment redirects require libcurl 7.83.0 or later');
  }
  const auth = spawnSync('gh', ['auth', 'token', '--hostname', host], { encoding: 'utf8' });
  const token = auth.stdout?.trim();
  if (auth.status !== 0 || !token || /\s/.test(token)) throw new Error(`could not read a token for ${host}`);
  const result = spawnSync('curl', [
    '-q', '--proto', '=https', '-s', '-o', '/dev/null', '-w', '%{http_code} %{content_type}',
    '-L', '-H', '@-', url,
  ], { input: `Authorization: Bearer ${token}\n`, encoding: 'utf8' });
  if (result.status !== 0) throw new Error(`attachment fetch failed (curl exit ${result.status})`);
  return result.stdout;
}

export function imageUrls(text, host) {
  return IMAGE_FORMS.flatMap(form => [...text.matchAll(form)].map(m => m[1])).filter(url => acceptedUrl(url, host));
}

export function pastedUrl(text, host) {
  const bare = [...text.matchAll(/https:\/\/[^\s"'<>()]+/g)].map(m => m[0]);
  return [...imageUrls(text, host), ...bare].find(url => acceptedUrl(url, host));
}

export function readRecord(body) {
  const m = RECORD.exec(body);
  return m === null ? undefined : { sha256: m[1], url: m[2] };
}

export function stamp(body, png, host, url) {
  if (url !== undefined && !acceptedUrl(url, host)) throw new Error(`${url} is not a ${host} attachment URL`);
  const out = (url === undefined ? body : body.replaceAll(PLACEHOLDER, url)).replace(RECORD_AND_NEWLINE, '');
  const found = imageUrls(out, host)[0];
  if (found === undefined) throw new Error(`no ${host} attachment image in the body; pass the attachment URL to replace ${PLACEHOLDER}`);
  if (!out.startsWith(START)) throw new Error(`the body must start with ${START}`);
  const record = `<!-- pstack-recap:sketch sha256=${sha256(png)} url=${found} -->`;
  return `${START}\n${record}${out.slice(START.length)}`;
}

export function check(body, host, head, requireImage = true) {
  const problems = [];
  if (!body.trimStart().startsWith(START)) problems.push(`the body does not start with ${START}`);
  if (!body.includes(END)) problems.push(`the body lacks ${END}`);
  if (head !== undefined && !body.includes(head)) problems.push(`the body lacks head SHA ${head}`);
  const urls = imageUrls(body, host);
  if (requireImage && urls.length === 0) problems.push(`the body holds no ${host} attachment image`);
  const record = readRecord(body);
  if (record !== undefined && !urls.includes(record.url)) problems.push('the recorded URL is not the image URL');
  return { problems, url: urls[0] };
}

const readText = path => readFileSync(path, 'utf8').replaceAll('\r\n', '\n');

function main(argv) {
  const [command, ...rest] = argv;
  const opts = {};
  const args = [];
  for (let i = 0; i < rest.length; i++) {
    if (rest[i] === '--host' || rest[i] === '--head') opts[rest[i].slice(2)] = rest[++i];
    else if (rest[i] === '--no-image') opts.noImage = true;
    else args.push(rest[i]);
  }
  const fail = message => { console.error(message); process.exit(1); };
  if (opts.host === undefined) fail('usage: attachment.mjs <url|reuse|stamp|check|fetch> --host <host> ...');
  try {
    if (command === 'url') {
      const url = pastedUrl(readText(args[0]), opts.host);
      if (url === undefined) fail(`no https://${opts.host}/user-attachments/assets/<uuid> URL found`);
      console.log(url);
    } else if (command === 'fetch') {
      console.log(fetchAttachment(args[0], opts.host));
    } else if (command === 'reuse') {
      const record = readRecord(readText(args[1]));
      if (record === undefined || record.sha256 !== sha256(readFileSync(args[0])) || !acceptedUrl(record.url, opts.host)) fail('no reusable attachment');
      console.log(record.url);
    } else if (command === 'stamp') {
      process.stdout.write(stamp(readText(args[1]), readFileSync(args[0]), opts.host, args[2]));
    } else if (command === 'check') {
      const { problems, url } = check(readText(args[0]), opts.host, opts.head, !opts.noImage);
      if (problems.length > 0) fail(problems.join('\n'));
      if (url !== undefined) console.log(url);
    } else {
      fail(`unknown command ${command}`);
    }
  } catch (e) {
    fail(e.message);
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) main(process.argv.slice(2));
