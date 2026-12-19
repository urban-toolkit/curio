// From a Curio checkout, bundle the optional node without modifying the host.
const fs = require('node:fs');
const path = require('node:path');
const {createRequire} = require('node:module');
const {createHash} = require('node:crypto');

function build(frontend, out, test = false) {
  const src = path.join(__dirname, 'curio.streetvision@1');
  const load = createRequire(path.join(frontend, 'package.json'));
  const webpack = load('webpack');
  const entry = test ? path.join(__dirname,'test-entry.ts') : path.join(src, 'sources/index.tsx');
  const cfg = {
    mode: 'production', context: frontend, entry,
    output: {path: out, filename: test ? 'test.js' : 'scripts/behaviors.js',
      ...(test ? {library: {name:'panoramaTest',type:'window'}} : {})},
    externalsType: 'window', externals: {react:'React',reactflow:'ReactFlow'},
    resolve: {extensions:['.tsx','.ts','.js'], modules:[path.join(frontend,'node_modules')],
      alias: {'@curio': path.join(frontend,'src')}},
    module: {rules:[{
      test: /\.tsx?$/, exclude:/node_modules/,
      use: {loader:load.resolve('babel-loader'), options:{babelrc:false,configFile:false,
        presets:['@babel/preset-env','@babel/preset-react','@babel/preset-typescript'].map(p=>load.resolve(p))}},
    }]},
  };
  return new Promise((resolve,reject) => {
    webpack(cfg,(err,stats)=>{
      if (err) return reject(err);
      if (stats.hasErrors() || stats.hasWarnings()) return reject(Error(stats.toString({all:false,errors:true,warnings:true})));
      resolve();
    });
  });
}

async function main() {
  if (!process.argv[2] || !process.argv[3]) throw Error('Usage: node build.cjs CURIO_FRONTEND NEW_DIRECTORY');
  const output = path.resolve(process.argv[3]);
  const src = path.join(__dirname,'curio.streetvision@1');
  fs.mkdirSync(output);
  for (const filename of ['sources','manifest.json','README.md']) {
    fs.cpSync(path.join(src,filename),path.join(output,filename),{recursive:true});
  }
  await build(path.resolve(process.argv[2]),output);
  const sha256 = {};
  for (const file of fs.readdirSync(output,{recursive:true}).sort()) {
    const full = path.join(output,file);
    if (fs.statSync(full).isFile()) sha256[file.split(path.sep).join('/')] =
      createHash('sha256').update(fs.readFileSync(full)).digest('hex');
  }
  fs.writeFileSync(path.join(output,'integrity.json'),JSON.stringify({sha256},null,2));
  console.log('Street View Panorama built at',output);
}
if (require.main === module) main().catch(error=>{console.error(error);process.exitCode=1;});
module.exports = {build};
