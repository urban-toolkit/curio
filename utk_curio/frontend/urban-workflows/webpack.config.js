const fs = require("fs");
const path = require("path");
const webpack = require("webpack");
const Dotenv = require("dotenv-webpack");
const IconChunksAsWritten = require("./webpack/iconChunks");
const IndexPage = require("./webpack/indexPage");
const PageFiles = require("./webpack/pageFiles");

// The `utk` file dependency bundles `require("vega-lite")`; without aliases, webpack can
// resolve that package from `utk-ts/node_modules`, which may be incomplete. Pin the Vega/D3
// stack to this app's node_modules so hoisted transitive deps (vega-util, d3-format, …) always resolve.
const nm = (...segments) => path.join(__dirname, "node_modules", ...segments);

// webpack resolves a module's imports from the module's real path
// (resolve.symlinks), so an alias keyed by a file must name its real path,
// or a symlinked node_modules would never match it.
const realPath = (file) => {
  try {
    return fs.realpathSync(file);
  } catch {
    return file;
  }
};

module.exports = {
  entry: "./src/index.tsx",
  output: {
    // Named after its content, so a browser keeps a file until a build changes
    // it (cli/static_server.py), and a deploy sends only what changed. The
    // icons keep plain names (webpack/iconChunks.js).
    filename: "[name].[contenthash].js",
    path: path.resolve(__dirname, "dist"),
    // With them, the files of the build before are never overwritten.
    clean: true,
    // Assets load relative to the page's <base>, which the frontend server
    // points at the app's path (curio.py start --base-path), so one build
    // serves any prefix.
    publicPath: "auto",
  },
  optimization: {
    // The list of every file's name in a small script of its own: in the main
    // one, each change anywhere would give that a new name too.
    runtimeChunk: "single",
  },
  cache: {
    type: 'filesystem',
    buildDependencies: {
      config: [__filename],
    },
  },
  devServer: {
    // `disableDotRule` because connect-history-api-fallback otherwise refuses to
    // rewrite any path whose last segment contains a dot, and every dataset id is
    // dotted (data.utk.acs-neighborhood-profile). Without it a hard load of
    // /catalog/data/<id> falls through to Express and answers "Cannot GET".
    historyApiFallback: { disableDotRule: true },
    client: {
      overlay: {
        // ResizeObserver loop warnings are benign browser notifications fired when
        // a resize callback cannot deliver all updates in a single animation frame.
        // Webpack-dev-server incorrectly surfaces them as hard errors via window.onerror.
        runtimeErrors: (err) =>
          err?.message !== 'ResizeObserver loop completed with undelivered notifications.',
      },
    },
  },
  resolve: {
    extensions: [".tsx", ".ts", ".js"],
    modules: [path.resolve(__dirname, 'src'), 'node_modules'],
    // After NormalModuleReplacementPlugin strips "node:" prefix, these bare names
    // are stubbed out with empty modules (never executed in the browser).
    fallback: {
      path: false,
      module: false,
      worker_threads: false,
      fs: false,
      os: false,
      crypto: false,
    },
    alias: {
      // vega v6 packages are ESM-only with no "main" field — webpack ignores "exports"
      // when an alias targets a directory, so we point directly to the built ESM files.
      vega: nm("vega", "build", "vega.module.js"),
      "vega-lite": nm("vega-lite", "build", "index.js"),
      "vega-util": nm("vega-util", "build", "index.js"),
      "d3-format": nm("d3-format"),
      // registry/iconRegistry.ts imports one icon module by name
      // (`@fortawesome/free-solid-svg-icons/${name}`), and webpack lists the
      // pack's folder to split each icon into a chunk. The packs' "exports"
      // field refuses that listing; an alias to the folder is resolved as a
      // path, so it is listed, and the index still comes from "module".
      "@fortawesome/free-solid-svg-icons": nm("@fortawesome", "free-solid-svg-icons"),
      "@fortawesome/free-brands-svg-icons": nm("@fortawesome", "free-brands-svg-icons"),
      // monaco-editor sanitizes the HTML of its hovers and suggestions with a
      // copy of DOMPurify of its own (3.2.7 in monaco-editor 0.55.1), which
      // Dependabot cannot see. This sends it to the dompurify package, at the
      // floor package.json's overrides set (tests/bundling/monacoDompurify.test.ts).
      // Monaco then uses the package's one shared instance: it removes every
      // hook after each call, and a setConfig call would override the config
      // it passes. Code of Curio's own that needs DOMPurify should make an
      // instance of its own, with DOMPurify(window).
      [realPath(nm("monaco-editor", "esm", "vs", "base", "browser", "dompurify", "dompurify.js"))]:
        nm("dompurify", "dist", "purify.es.mjs"),
    },
  },
  devtool: "source-map",
  module: {
    rules: [
      {
        test: /\.(ts|tsx)$/,
        exclude: /node_modules/,
        use: "babel-loader",
      },
      // `sourceMap: false` in both CSS rules: css-loader takes it from `devtool`
      // when it is not given, and style-loader then puts each stylesheet's map
      // in the page's script, for every visitor to download.
      //
      // CSS Modules (e.g., Button.module.css)
      // css-loader v7 flipped `modules.namedExport` to true by default, which
      // breaks `import styles from "./X.module.css"` (no default export).
      // Force it back to false so existing default-import usage keeps working.
      {
        test: /\.module\.css$/,
        use: [
          "style-loader",
          {
            loader: "css-loader",
            options: {
              sourceMap: false,
              modules: {
                namedExport: false,
                exportLocalsConvention: "as-is",
              },
            },
          },
        ],
        include: path.resolve(__dirname, "src"),
      },
      // Regular global CSS (e.g., global.css)
      {
        test: /\.css$/,
        exclude: /\.module\.css$/,
        use: ["style-loader", { loader: "css-loader", options: { sourceMap: false } }],
      },
      {
        test: /\.js$/,
        include: /node_modules\/vega/,
        resolve: { fullySpecified: false },
      },
      {
        enforce: "pre",
        test: /\.js$/,
        loader: "source-map-loader",
        exclude: [
          /node_modules\/intro\.js/,
          /node_modules/
        ],
      },
      {
        test: /\.(png|jpe?g|gif|svg)$/i,
        type: 'asset/resource',
      },
      {
        // Rubik is self-hosted (src/styles/fonts.css) rather than fetched from
        // fonts.googleapis.com, so the typeface no longer depends on a CDN
        // being reachable at page load.
        test: /\.woff2?$/i,
        type: 'asset/resource',
      },
      {
        // autk-db picks DuckDB's worker and wasm beside a base URL,
        // import.meta.url by default, which webpack cannot follow; this writes the URLs
        // out so they are emitted as assets. See webpack/autkDbDuckdbAssets.js.
        test: /[\\/]@urban-toolkit[\\/]autk-db[\\/]dist[\\/]browser\.js$/,
        use: [require.resolve('./webpack/autkDbDuckdbAssets.js')],
      },
      {
        // duckdb's worker downloads DuckDB's spatial extension from
        // extensions.duckdb.org on every fresh database. Curio ships the
        // extension, so the worker is taught to ask this instance for it
        // instead (#318); see webpack/duckdbExtensionMirror.js.
        test: /duckdb-browser-[\w.-]*worker[\w.-]*\.js$/,
        type: 'asset/resource',
        use: [require.resolve('./webpack/duckdbExtensionMirror.js')],
      },
    ],
  },
  plugins: [
    // @urban-toolkit/autk-db uses node:path / node:module / node:worker_threads.
    // Webpack 5 treats "node:" as an unhandled URI scheme before resolve.fallback runs.
    // Strip the prefix here so the bare names hit the fallback stubs above.
    new webpack.NormalModuleReplacementPlugin(/^node:/, (resource) => {
      resource.request = resource.request.replace(/^node:/, '');
    }),
    // The page that loads the app, dist/index.html; see webpack/indexPage.js.
    new IndexPage({
      template: "./src/index.html",
      favicon: "./src/assets/favicon.ico",
    }),
    new Dotenv({
      path: ".env",
      systemvars: true,
    }),
    // One chunk per Font Awesome icon, shipped unminified, without a source map
    // and under a plain name; see webpack/iconChunks.js.
    new IconChunksAsWritten(),
    // Which files each page loads, in dist/page-files.json; see
    // webpack/pageFiles.js.
    new PageFiles(),
  ],
};
