// Schematic 3D view of a universal milling machine: X moves the table to the right,
// Z+ lowers the table support, Y+ moves the ram of the spindle head towards the
// operator (assumed). Sizes are not to scale; zero is the plus end of every axis.
import * as THREE from 'three';
import { OrbitControls } from '/static/OrbitControls.js';

const MM = 0.001;                 // scene unit = metre

function box(w, h, d, color, metal = 0.3) {
  return new THREE.Mesh(new THREE.BoxGeometry(w, h, d),
    new THREE.MeshStandardMaterial({ color, metalness: metal, roughness: 0.55 }));
}
function cyl(r, h, color, seg = 32) {
  return new THREE.Mesh(new THREE.CylinderGeometry(r, r, h, seg),
    new THREE.MeshStandardMaterial({ color, metalness: 0.6, roughness: 0.35 }));
}

export function createMachine(canvas) {
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  renderer.setPixelRatio(window.devicePixelRatio || 1);
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x20242a);
  const camera = new THREE.PerspectiveCamera(40, 1, 0.01, 20);
  camera.position.set(1.9, 1.6, 2.3);
  const controls = new OrbitControls(camera, canvas);
  controls.target.set(0, 0.85, 0);
  controls.update();

  scene.add(new THREE.HemisphereLight(0xdde8ff, 0x303030, 1.1));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6);
  sun.position.set(2, 3, 2.5);
  scene.add(sun);
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(6, 6),
    new THREE.MeshStandardMaterial({ color: 0x3a3d42, roughness: 0.9 }));
  floor.rotation.x = -Math.PI / 2;
  scene.add(floor);
  const grid = new THREE.GridHelper(6, 30, 0x555a60, 0x464a50);
  grid.position.y = 0.001;
  scene.add(grid);

  const paint = 0x8fa39a, dark = 0x4b5550;
  // Base and column (fixed)
  const base = box(0.9, 0.12, 0.85, dark); base.position.set(0, 0.06, -0.05); scene.add(base);
  const column = box(0.62, 1.55, 0.5, paint); column.position.set(0, 0.12 + 0.775, -0.3); scene.add(column);
  const guide = box(0.42, 1.0, 0.04, 0x6f7c76, 0.5); guide.position.set(0, 0.62, -0.03); scene.add(guide);

  // Z: table bracket moving vertically on the column front
  const knee = new THREE.Group(); scene.add(knee);
  const bracket = box(0.62, 0.32, 0.34, paint); bracket.position.set(0, 0, 0.17); knee.add(bracket);
  const screw = cyl(0.018, 0.55, 0xb8b8b8); screw.position.set(0, -0.42, 0.22); knee.add(screw);

  // X: table moving left/right on the bracket
  const xGroup = new THREE.Group(); xGroup.position.set(0, 0.19, 0.2); knee.add(xGroup);
  const table = box(0.95, 0.06, 0.34, 0x7d8a84, 0.45); xGroup.add(table);
  for (let i = -1; i <= 1; i++) {
    const slot = box(0.95, 0.012, 0.018, 0x2b2f33); slot.position.set(0, 0.026, i * 0.09); xGroup.add(slot);
  }
  const work = box(0.16, 0.06, 0.12, 0xc9a35b, 0.2); work.position.set(0, 0.06, 0); xGroup.add(work);
  const handX = cyl(0.05, 0.02, 0x333333); handX.rotation.z = Math.PI / 2; handX.position.set(0.5, 0, 0); xGroup.add(handX);

  // Y: spindle head ram on top of the column, moving towards the operator
  const slide = new THREE.Group(); slide.position.set(0, 1.55, 0); scene.add(slide);
  const ram = box(0.34, 0.24, 0.75, paint); ram.position.set(0, 0, 0.12); slide.add(ram);
  const head = box(0.26, 0.32, 0.26, 0x7f938a); head.position.set(0, -0.2, 0.5); slide.add(head);
  const motor = cyl(0.09, 0.22, 0x5b6661); motor.position.set(0, 0.2, 0.08); slide.add(motor);
  const spindle = new THREE.Group(); spindle.position.set(0, -0.38, 0.5); slide.add(spindle);
  const quill = cyl(0.045, 0.1, 0xb9bec2); spindle.add(quill);
  const tool = cyl(0.008, 0.09, 0xe0e0e0, 12); tool.position.y = -0.09; spindle.add(tool);
  const flute = box(0.004, 0.08, 0.017, 0x9a9a9a); flute.position.y = -0.09; spindle.add(flute);
  const coolant = new THREE.Mesh(new THREE.ConeGeometry(0.012, 0.12, 12),
    new THREE.MeshBasicMaterial({ color: 0x55c8ff, transparent: true, opacity: 0.6 }));
  coolant.position.set(0.06, -0.47, 0.5); coolant.rotation.z = 0.5; coolant.visible = false; slide.add(coolant);

  // Tool path, drawn in table coordinates so it stays on the work piece
  const maxPts = 20000;
  const trailGeo = new THREE.BufferGeometry();
  trailGeo.setAttribute('position', new THREE.BufferAttribute(new Float32Array(maxPts * 3), 3));
  trailGeo.setDrawRange(0, 0);
  const trail = new THREE.Line(trailGeo, new THREE.LineBasicMaterial({ color: 0xff5533 }));
  trail.frustumCulled = false;
  xGroup.add(trail);
  let trailN = 0;
  const tipWorld = new THREE.Vector3(), tipLocal = new THREE.Vector3(), lastTip = new THREE.Vector3(1e9, 0, 0);

  const target = [0, 0, 0], shown = [0, 0, 0];
  const sign = [1, 1, 1];
  let spinning = false, spinDir = 1;

  function resize() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (canvas.width !== w * renderer.getPixelRatio() || canvas.height !== h * renderer.getPixelRatio()) {
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    }
  }

  function frame() {
    resize();
    for (let k = 0; k < 3; k++) shown[k] += (target[k] - shown[k]) * 0.35;
    xGroup.position.x = 0.2 + sign[0] * shown[0] * MM;
    slide.position.z = sign[1] * shown[1] * MM;
    knee.position.y = 0.42 - sign[2] * shown[2] * MM;
    if (spinning) spindle.rotation.y += 0.6 * spinDir;
    tool.getWorldPosition(tipWorld);
    tipWorld.y -= 0.045;
    xGroup.worldToLocal(tipLocal.copy(tipWorld));       // X and Z move the table, not the tool
    if (tipLocal.distanceTo(lastTip) > 0.0005) {
      const points = trailGeo.attributes.position;
      if (trailN === maxPts) {                          // full: forget the older half
        points.array.copyWithin(0, maxPts / 2 * 3);
        trailN = maxPts / 2;
      }
      points.setXYZ(trailN++, tipLocal.x, tipLocal.y, tipLocal.z);
      points.needsUpdate = true;
      trailGeo.setDrawRange(0, trailN);
      lastTip.copy(tipLocal);
    }
    controls.update();
    renderer.render(scene, camera);
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);

  return {
    update(state) {
      if (state.axes) for (let k = 0; k < 3; k++) target[k] = state.axes[k];
      spinning = !!state.spindle;
      spinDir = state.spindle_dir === -1 ? -1 : 1;
      coolant.visible = !!state.coolant;
    },
    setSign(k, s) { sign[k] = s; },
    clearTrail() { trailN = 0; trailGeo.setDrawRange(0, 0); lastTip.set(1e9, 0, 0); },
  };
}
