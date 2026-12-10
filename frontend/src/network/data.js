import nodesUrl from '../../../data/network_nodes.geojson?url';
import edgesUrl from '../../../data/network_edges.geojson?url';
import referenceUrl from '../../../gis/network_nodes_v1_normalized.geojson?url';

async function readLayer(url) {
  const response = await fetch(url, { cache: 'no-store' });
  if (!response.ok) throw new Error(`Không tải được ${url} (HTTP ${response.status})`);
  const layer = await response.json();
  if (layer?.type !== 'FeatureCollection' || !Array.isArray(layer.features)) {
    throw new Error(`Layer GeoJSON không hợp lệ: ${url}`);
  }
  return layer.features;
}

export function readNetwork() {
  return Promise.all([readLayer(nodesUrl), readLayer(edgesUrl), readLayer(referenceUrl)]);
}
