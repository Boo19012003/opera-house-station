import { realpathSync } from 'node:fs';
import { isAbsolute, relative, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig, normalizePath } from 'vite';

const frontend = fileURLToPath(new URL('.', import.meta.url));
const data = resolve(frontend, '../data');
const viewer = resolve(data, 'viewer');
const nodeReference = resolve(frontend, '../gis/network_nodes_v1_normalized.geojson');
const dataPrefix = '@station-data/';

function stationData() {
  return {
    name: 'station-data',
    enforce: 'pre',
    resolveId(source) {
      if (!source.startsWith(dataPrefix)) return;
      const filename = source.slice(dataPrefix.length);
      if (!/^[\w-]+\.json$/.test(filename)) this.error(`Invalid station data file: ${filename}`);
      if (relative(data, realpathSync(data))) this.error(`Station data directory must be located at ${data}`);

      const file = realpathSync(resolve(viewer, filename));
      const fromViewer = relative(viewer, file);
      if (isAbsolute(fromViewer) || fromViewer === '..' || fromViewer.startsWith(`..${sep}`)) {
        this.error(`Station data must resolve within ${viewer}: ${filename}`);
      }
      return normalizePath(file);
    },
  };
}

export default defineConfig(({ mode }) => ({
  plugins: [stationData()],
  server: {
    fs: {
      allow: [frontend, viewer, nodeReference, resolve(data, 'network_nodes.geojson'), resolve(data, 'network_edges.geojson')],
    },
    proxy: {
      '/api/': {
        target: mode === 'docker' ? 'http://api:8000' : 'http://127.0.0.1:8000',
        rewrite: path => path.slice('/api'.length),
      },
    },
  },
}));
