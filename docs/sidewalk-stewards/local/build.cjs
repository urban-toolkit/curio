// Build a second frontend outside the checkout. Never run the package or
// server-side compiler builds here, since those write into the checkout.
const fs = require("node:fs");
const path = require("node:path");
const { createRequire } = require("node:module");

function freshDirectory(frontend, requested) {
  const root = path.resolve(frontend, "../../..");
  const checkout = fs.existsSync(path.join(root, "curio.py")) ? root : frontend;
  const target = path.resolve(requested);
  const output = path.join(fs.realpathSync(path.dirname(target)), path.basename(target));
  const relative = path.relative(checkout, output);
  if (relative !== ".." && !relative.startsWith(".." + path.sep) && !path.isAbsolute(relative)) {
    throw new Error("Choose an output folder outside the Curio checkout.");
  }
  fs.mkdirSync(output, { mode: 0o700 }); // A fresh leaf, no symlinks or overwrites.
  return output;
}

function configuration(frontend, output) {
  const fromApp = createRequire(path.join(frontend, "package.json"));
  const webpack = fromApp("webpack");
  const Dotenv = fromApp("dotenv-webpack");
  const stock = fromApp("./webpack.config.js");
  if (typeof stock.entry !== "string") throw new Error("Unsupported Curio entry format.");
  const config = {
    ...stock,
    context: frontend,
    mode: "production",
    cache: false,
    devtool: false,
    performance: false,
    optimization: { ...stock.optimization, minimize: false },
    entry: [path.join(__dirname, "mapBridge.js"), stock.entry],
    output: { ...stock.output, path: output },
    resolve: {
      ...stock.resolve,
      alias: {
        ...stock.resolve.alias,
        "@stewards/map-bus$": path.join(frontend, "src/utils/editFeatures/mapEditBus.ts"),
        "@stewards/backend-url$": path.join(frontend, "src/utils/backendUrl.ts"),
      },
    },
    // Only use the runtime address served to this browser. No .env files.
    plugins: [
      ...stock.plugins.filter(plugin => !(plugin instanceof Dotenv)),
      new webpack.DefinePlugin({
        "process.env.BACKEND_URL": JSON.stringify(""),
        "process.env.CURIO_DEFAULT_SAVE_NODE_OUTPUT": "undefined",
      }),
    ],
  };
  return { webpack, config };
}

async function compile(frontend, output, configure = () => {}) {
  const { webpack, config } = configuration(frontend, output);
  configure(config);
  const compiler = webpack(config);
  const stats = await new Promise((resolve, reject) => {
    compiler.run((error, stats) => compiler.close(closeError => {
      if (error || closeError) reject(error || closeError);
      else resolve(stats);
    }));
  });
  const report = stats.toString({ all: false, errors: true, warnings: true });
  if (stats.hasErrors()) throw new Error(report);
  if (report) console.warn(report);
}

if (require.main === module) {
  const [frontendArg, destination] = process.argv.slice(2);
  if (!frontendArg || !destination) throw new Error("Usage: node build.cjs FRONTEND NEW_OUTPUT_DIRECTORY");
  const frontend = fs.realpathSync(frontendArg);
  const output = freshDirectory(frontend, destination);
  process.chdir(frontend); // Resolve project Babel presets and HTML assets.
  compile(frontend, output).then(() => {
    console.log("Local Curio frontend built in " + output);
  }).catch(error => { console.error(error.message); process.exitCode = 1; });
}

module.exports = { compile, freshDirectory };
