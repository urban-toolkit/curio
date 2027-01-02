/**
 * Webpack config for the page's own code the server runs in Node.
 *
 * It bundles `src/adapters/node/autkDataCompileServer.ts`, with the
 * `autkDataCompile.ts` the browser compiles an Autark data section with, the
 * `followedNames.ts` the canvas has names follow a deleted connection by, and
 * the code a map reads its input and names its tables with (`tablesFed.ts`),
 * into `dist/autk-data-compile.cjs`, a script Node runs on its own
 * (`utk_curio/common/autk_data_compiler.py`). It ships in `dist/` beside the
 * page, so a pip install has it with no TypeScript sources.
 *
 * The page reads a stored output through `services/api`. Here those reads find
 * the outputs the server handed over (`storedOutputsServer.ts`).
 *
 * Not minified: the compiled JavaScript embeds `loadableFeatures` as its own
 * source text (`loadableFeatures.toString()`).
 *
 * Run via `npm run build:autk-data`. The main app build (`npm run build`)
 * chains it.
 */

const path = require("path");
const webpack = require("webpack");

module.exports = {
  name: "autk-data-compile",
  target: "node",
  entry: path.resolve(__dirname, "src/adapters/node/autkDataCompileServer.ts"),
  output: {
    path: path.resolve(__dirname, "dist"),
    filename: "autk-data-compile.cjs",
  },
  resolve: {
    extensions: [".ts", ".js"],
  },
  module: {
    rules: [
      {
        test: /\.ts$/,
        exclude: /node_modules/,
        use: {
          loader: "babel-loader",
          options: {
            babelrc: false,
            configFile: false,
            presets: [
              ["@babel/preset-env", { targets: { node: "20" } }],
              "@babel/preset-typescript",
            ],
          },
        },
      },
    ],
  },
  plugins: [
    new webpack.NormalModuleReplacementPlugin(
      /\/services\/api$/, path.resolve(__dirname, "src/adapters/node/storedOutputsServer.ts"),
    ),
  ],
  optimization: { minimize: false },
  mode: "production",
  devtool: false,
};
