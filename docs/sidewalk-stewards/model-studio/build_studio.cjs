const path = require('node:path');
const {createRequire} = require('node:module');
const root = path.resolve(process.argv[2]);
const frontend = path.resolve(process.argv[3], 'utk_curio/frontend/urban-workflows');
const localRequire = createRequire(path.join(frontend, 'package.json'));
const webpack = localRequire('webpack');
const studio = path.join(root, 'sources/studio');

webpack({
  mode: 'production',
  performance: false,
  entry: path.join(studio, 'index.tsx'),
  output: {path: path.join(root, 'scripts'), filename: 'behaviors.js'},
  externalsType: 'window',
  externals: {react: 'React', 'react-dom': 'ReactDOM', 'reactflow': 'ReactFlow'},
  resolve: {extensions: ['.tsx', '.ts', '.js'], modules: [path.join(frontend, 'node_modules'), 'node_modules']},
  plugins: [
    new webpack.NormalModuleReplacementPlugin(/(?:\.\.\/)+utk_curio\/frontend\/urban-workflows\//, resource => {
      const relative = resource.request.split('utk_curio/frontend/urban-workflows/')[1];
      resource.request = path.join(frontend, relative);
    }),
  ],
  module: {rules: [{
    test: /\.(ts|tsx)$/,
    use: {loader: localRequire.resolve('babel-loader'), options: {
      babelrc: false,
      configFile: false,
      presets: ['@babel/preset-env', '@babel/preset-react', '@babel/preset-typescript']
        .map(name => localRequire.resolve(name)),
    }},
  }]},
}, (error, stats) => {
  if (error || stats.hasErrors() || stats.hasWarnings()) {
    console.error(error || stats.toString('errors-warnings'));
    process.exitCode = 1;
    return;
  }
  console.log(path.join(root, 'scripts', 'behaviors.js'));
});
