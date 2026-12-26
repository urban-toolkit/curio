// Fails when the page's main script is over its limit. Every page loads that
// script whole, sign-in included, so what only some pages need goes in a file
// of its own (`import()`), as the code editor does, and a limit raised here is
// a choice somebody makes. The Docker image's build runs it once dist/ is
// built. It is not part of `npm run build`, which a clone runs when Curio
// starts and which stops that start when it fails.
//
//   node scripts/check-main-script-size.cjs [dist folder]
const fs = require("fs");
const path = require("path");

/** In bytes, before compression, which is what a browser has to read and run. */
const LIMIT = 7_500_000;

const dist = path.resolve(process.argv[2] || path.join(__dirname, "..", "dist"));
const script = path.join(dist, "bundle.js");
const mb = (bytes) => `${(bytes / 1e6).toFixed(2)} MB`;

if (!fs.existsSync(script)) {
  console.error(`There is no main script to check: ${script}`);
  process.exit(1);
}
const { size } = fs.statSync(script);
if (size > LIMIT) {
  console.error(
    `The page's main script, bundle.js, is ${mb(size)}, over its limit of ${mb(LIMIT)}. ` +
      "Every page loads it whole: load what only some pages need with import(), " +
      `or raise LIMIT in ${path.basename(__filename)}.`,
  );
  process.exit(1);
}
console.log(`bundle.js is ${mb(size)}, within its limit of ${mb(LIMIT)}.`);
