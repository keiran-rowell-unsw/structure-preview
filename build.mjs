import { build } from 'esbuild';

await build({
  entryPoints: ['frontend-src/app.js'],
  bundle: true,
  outfile: 'static/app.js',
  format: 'esm',
  platform: 'browser',
  alias: { 'h264-mp4-encoder': './frontend-src/h264-disabled.js' },
  target: ['es2020'],
  minify: true,
  sourcemap: false,
  legalComments: 'external',
  loader: { '.woff': 'dataurl', '.woff2': 'dataurl', '.ttf': 'dataurl', '.svg': 'dataurl', '.png': 'dataurl', '.jpg': 'dataurl' },
  logLevel: 'info'
});
