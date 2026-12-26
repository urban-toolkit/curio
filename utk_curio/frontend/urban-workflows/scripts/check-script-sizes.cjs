// Fails when the scripts of a page are over their limit: the main script, which
// every page loads, sign-in included, and the canvas's part, which most of
// Curio's code is in. So a limit raised here is a choice somebody makes. The
// Docker image's build runs it once dist/ is built. It is not part of `npm run
// build`, which a clone runs when Curio starts and which stops that start when
// it fails.
//
//   node scripts/check-script-sizes.cjs [dist folder]
const fs = require("fs");
const path = require("path");

/** In bytes, before compression, which is what a browser has to read and run. */
const MAIN_LIMIT = 820_000;
const CANVAS_LIMIT = 6_200_000;

const dist = path.resolve(process.argv[2] || path.join(__dirname, "..", "dist"));
const mb = (bytes) => `${(bytes / 1e6).toFixed(2)} MB`;
const fail = (why) => {
  console.error(why);
  process.exit(1);
};
const read = (name) => {
  const file = path.join(dist, name);
  return fs.existsSync(file) ? fs.readFileSync(file, "utf8") : fail(`There is no ${name} in ${dist}`);
};
const total = (scripts) =>
  scripts.reduce((sum, script) => {
    const file = path.join(dist, script);
    return sum + (fs.existsSync(file) ? fs.statSync(file).size : fail(`There is no ${script} in ${dist}`));
  }, 0);

// Every script the page itself names, whatever it is called: its name says
// what it holds, and there can be more than one.
const main = Array.from(read("index.html").matchAll(/<script\b[^>]*\ssrc="([^"]+)"/g), (tag) => tag[1]);
// The canvas's files, which webpack/pageFiles.js wrote down. Some are the main
// script's, which the page has by then.
const listed = JSON.parse(read("page-files.json")).canvas ?? [];
const canvas = listed.filter((script) => !main.includes(script));
if (main.length === 0) fail("index.html names no script to check");
if (canvas.length === 0) fail("page-files.json names no script of the canvas to check");

const checks = [
  ["The main script", total(main), MAIN_LIMIT, "MAIN_LIMIT", "Every page loads it whole: load what only some pages need with import()"],
  ["The canvas's part", total(canvas), CANVAS_LIMIT, "CANVAS_LIMIT", "Load what a dataflow does not always show with import()"],
];
for (const [what, size, limit, name, advice] of checks) {
  if (size > limit) {
    fail(
      `${what} is ${mb(size)}, over its limit of ${mb(limit)}. ${advice}, or raise ${name} in ${path.basename(__filename)}.`,
    );
  }
  console.log(`${what} is ${mb(size)}, within its limit of ${mb(limit)}.`);
}
