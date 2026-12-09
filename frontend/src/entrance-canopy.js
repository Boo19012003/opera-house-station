import * as THREE from 'three';

export function entranceCanopy({ geometry, base_z_m }, style) {
  const ring = geometry.coordinates[0].slice(0, -1);
  const edge = style.front_edge;
  const [a, b, c, d] = [...ring.slice(edge), ...ring.slice(0, edge)];
  const front = new THREE.Vector2((a[0] + b[0]) / 2, (a[1] + b[1]) / 2);
  const rear = new THREE.Vector2((c[0] + d[0]) / 2, (c[1] + d[1]) / 2);
  const axis = rear.sub(front);
  const length = axis.length();
  const width = Math.hypot(b[0] - a[0], b[1] - a[1]);
  const group = new THREE.Group();
  group.position.set(front.x, base_z_m, -front.y);
  group.rotation.y = Math.atan2(axis.y, axis.x);

  const solid = new THREE.MeshStandardMaterial({ color: 0x485d6c, roughness: 0.55 });
  const plinth = new THREE.MeshStandardMaterial({ color: 0x8c9ca6, roughness: 0.85 });
  const glass = new THREE.MeshStandardMaterial({
    color: 0x87c5d7, transparent: true, opacity: 0.32, depthWrite: false, roughness: 0.24,
  });
  const profileLength = style.roof_profile_xz.at(-1)[0];
  const roof = style.roof_profile_xz.map(([x, z]) => [length * x / profileLength, z]);
  const underside = roof.map(([x, z]) => [x, z - style.roof_thickness_m]);

  function strip(upper, lower, thickness, centerZ, material) {
    const shape = new THREE.Shape();
    for (const [index, [x, height]] of [...upper, ...lower.toReversed()].entries()) {
      if (index === 0) shape.moveTo(x, height);
      else shape.lineTo(x, height);
    }
    shape.closePath();
    const mesh = new THREE.Mesh(new THREE.ExtrudeGeometry(shape, { depth: thickness, bevelEnabled: false }), material);
    mesh.position.z = centerZ - thickness / 2;
    group.add(mesh);
  }

  function box(size, center, material) {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(...size), material);
    mesh.position.set(...center);
    group.add(mesh);
  }

  const baseHeight = style.plinth_height_m;
  const baseThickness = style.plinth_thickness_m;
  const frame = style.frame_width_m;
  const glassThickness = style.glass_thickness_m;
  const floorProfile = [[0, baseHeight], [length, baseHeight]];
  const roofBeam = underside.map(([x, z]) => [x, z - frame]);
  strip(roof, underside, width, 0, solid);

  const frontHeight = underside[0][1];
  const rearHeight = underside.at(-1)[1];
  for (const side of [-1, 1]) {
    const wallZ = side * (width - baseThickness) / 2;
    box([length, baseHeight, baseThickness], [length / 2, baseHeight / 2, wallZ], plinth);
    strip(underside, floorProfile, glassThickness, wallZ, glass);
    strip(underside, roofBeam, frame, wallZ, solid);
    box([frame, frontHeight, frame], [frame / 2, frontHeight / 2, wallZ], solid);
    box([frame, rearHeight, frame], [length - frame / 2, rearHeight / 2, wallZ], solid);
  }
  box([baseThickness, baseHeight, width - 2 * baseThickness],
      [length - baseThickness / 2, baseHeight / 2, 0], plinth);
  box([glassThickness, rearHeight - baseHeight, width - baseThickness],
      [length - baseThickness / 2, (rearHeight + baseHeight) / 2, 0], glass);
  box([frame, frame, width], [frame / 2, frontHeight - frame / 2, 0], solid);
  return group;
}
