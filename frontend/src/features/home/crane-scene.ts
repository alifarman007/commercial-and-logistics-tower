import * as THREE from "three";
import { isLive } from "@/lib/live";
import { prefersCalm } from "@/lib/media";
import { subscribeFrame } from "@/lib/frame";

// One gantry crane that lowers a container onto its marked place, lets go, and lifts it again.
// Units are metres, more or less.

const TOP = 16.5; // height of the beams
const HALF_SPAN = 12.5;
const BOX = { x: 8.2, y: 3.5, z: 3.3 };
const HIGH = TOP - 4.6; // where the grab waits
const REST = BOX.y + 0.2; // where the grab is when the container stands on the ground
const LOOK_AT = 7.6;

/** Colours that differ between the light and the dark theme. */
export type CranePalette = {
  /** From the theme in globals.css. */
  page: string;
  accent: string;
  /** The container. */
  box: string;
  steel: number;
  wire: number;
  ground: number;
  casting: number;
  shade: number;
  name: string;
};

/** Lower, let go, rise, wait, come back, take hold, lift, move along the beam, wait, return, wait. */
const PHASES = [
  "lower",
  "drop",
  "rise",
  "wait",
  "return",
  "grip",
  "lift",
  "out",
  "hang",
  "home",
  "rest",
] as const;
const SECONDS = [3.6, 0.9, 1.5, 0.9, 1.5, 0.5, 3.2, 2.8, 0.7, 2.8, 0.5];

const easeInOut = (t: number) => (t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2);

export type CraneScene = { dispose: () => void };

/**
 * Starts the scene on `canvas`. `clearOf` is the text it must not cover.
 * Throws when the browser has no WebGL, so the caller can show the flat drawing.
 */
export function startCraneScene(
  canvas: HTMLCanvasElement,
  stage: HTMLElement,
  clearOf: { title: HTMLElement; text: HTMLElement },
  palette: CranePalette,
): CraneScene {
  const renderer = new THREE.WebGLRenderer({
    canvas,
    antialias: true,
    powerPreference: "low-power",
  });
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(palette.page);
  const camera = new THREE.PerspectiveCamera(19, 1, 10, 3000);

  addLights(scene, palette);
  scene.add(makeGround(palette));
  const mark = addMark(scene, palette);
  const crane = makeCrane(scene, palette);
  const container = makeContainer(renderer.capabilities.getMaxAnisotropy(), palette);
  scene.add(container);

  /* ---------- movement ---------- */

  let phase = 0;
  let phaseTime = 0;
  let side = 1;
  let trolleyX = 0;
  let grabY = HIGH;
  let holding = true;
  let glow = 0;
  const swing = { angle: 0, speed: 0, lastX: 0, lastVelocity: 0 };

  const work = (delta: number) => {
    phaseTime += delta;
    const seconds = SECONDS[phase] ?? 1;
    const eased = easeInOut(Math.min(1, phaseTime / seconds));
    const between = (from: number, to: number) => from + (to - from) * eased;
    const away = 5.6 * side;

    switch (PHASES[phase]) {
      case "lower":
        grabY = between(HIGH, REST);
        break;
      case "drop":
        holding = false;
        break;
      case "rise":
        grabY = between(REST, REST + 3.4);
        break;
      case "return":
        grabY = between(REST + 3.4, REST);
        break;
      case "grip":
        holding = true;
        break;
      case "lift":
        grabY = between(REST, HIGH);
        break;
      case "out":
        trolleyX = between(0, away);
        break;
      case "home":
        trolleyX = between(away, 0);
        break;
    }
    if (phaseTime >= seconds) {
      phaseTime = 0;
      phase = (phase + 1) % PHASES.length;
      if (phase === 0) side = -side;
    }

    // The load hangs on wires, so it swings a little when the trolley speeds up or brakes.
    const velocity = (trolleyX - swing.lastX) / delta;
    const push = THREE.MathUtils.clamp((velocity - swing.lastVelocity) / delta, -4, 4);
    swing.lastX = trolleyX;
    swing.lastVelocity = velocity;
    const rope = TOP - grabY;
    swing.speed +=
      (-(14.7 / (rope + 3)) * swing.angle - 1.1 * swing.speed - (push * 0.55) / (rope + 5)) * delta;
    swing.angle += swing.speed * delta;
    if (!holding || grabY < REST + 0.4) swing.angle *= Math.max(0, 1 - delta * 6);
  };

  const pose = (delta: number) => {
    const rope = TOP - grabY;
    crane.trolley.position.x = trolleyX;
    crane.swing.rotation.z = swing.angle;
    crane.grab.position.y = -rope;
    for (const wire of crane.wires) {
      wire.scale.y = rope;
      wire.position.y = -rope / 2;
    }
    if (holding) {
      const reach = rope + BOX.y / 2 + 0.2;
      container.position.set(
        trolleyX + Math.sin(swing.angle) * reach,
        TOP - Math.cos(swing.angle) * reach,
        0,
      );
      container.rotation.z = swing.angle;
    } else {
      container.position.set(0, BOX.y / 2, 0);
      container.rotation.z = 0;
    }
    const landed = container.position.y < BOX.y / 2 + 0.5;
    glow += ((landed ? 1 : 0) - glow) * Math.min(1, delta * 5);
    mark.opacity = 0.3 + glow * 0.7;
  };

  /* ---------- camera ---------- */

  let distance = 100;
  const view = { turn: 0, tilt: 0, goalTurn: 0, goalTilt: 0 };

  const fit = () => {
    const { clientWidth: width, clientHeight: height } = stage;
    if (!width || !height) return;
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    renderer.setSize(width, height, false);
    camera.aspect = width / height;

    const top = stage.getBoundingClientRect().top;
    const beside = width >= 700; // the text is on the left, the crane on the right
    const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
    const dock = window.innerWidth < 1040 ? 92 : 0;
    const anchor = width > 900 ? clearOf.title : clearOf.text;
    const from = anchor.getBoundingClientRect().bottom - top + (width > 900 ? rem : 0);
    const room = height - from - dock;
    const lens = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * 2;
    distance = Math.max(
      24.5 / ((lens * room) / height),
      31.5 / (lens * camera.aspect * (beside ? 0.6 : 0.98)),
    );
    camera.setViewOffset(
      width,
      height,
      beside ? -width * 0.2 : 0,
      height / 2 - (from + room * (beside ? 0.52 : 0.5)),
      width,
      height,
    );
    camera.updateProjectionMatrix();
  };

  const follow = (event: PointerEvent) => {
    const box = stage.getBoundingClientRect();
    view.goalTurn = ((event.clientX - box.left) / box.width - 0.5) * 0.22;
    view.goalTilt = ((event.clientY - box.top) / box.height - 0.5) * -0.08;
  };
  const letGo = () => {
    view.goalTurn = view.goalTilt = 0;
  };

  let age = 0;
  let drift = 0;
  const draw = (_: number, delta: number) => {
    const calm = prefersCalm();
    const moving = isLive() && !calm;
    age += delta;
    if (moving) drift += delta;
    if (moving && age > 1 && delta > 0) work(delta);
    pose(delta);

    view.turn += (view.goalTurn - view.turn) * Math.min(1, delta * 3);
    view.tilt += (view.goalTilt - view.tilt) * Math.min(1, delta * 3);
    const opening = calm ? 0 : (1 - Math.min(1, age / 2.2)) ** 3; // the camera settles in at the start
    const turn = 0.46 + view.turn + Math.sin(drift * 0.14) * 0.05 + opening * 0.5;
    const tilt = 0.2 + view.tilt + opening * 0.12;
    const away = distance * (1 + opening * 0.22);
    camera.position.set(
      Math.sin(turn) * Math.cos(tilt) * away,
      LOOK_AT + Math.sin(tilt) * away,
      Math.cos(turn) * Math.cos(tilt) * away,
    );
    camera.lookAt(0, LOOK_AT, 0);
    renderer.render(scene, camera);
  };

  fit();
  const observer = new ResizeObserver(fit);
  observer.observe(stage);
  observer.observe(clearOf.text);
  stage.addEventListener("pointermove", follow, { passive: true });
  stage.addEventListener("pointerleave", letGo);
  const stop = subscribeFrame(draw);

  return {
    dispose() {
      stop();
      observer.disconnect();
      stage.removeEventListener("pointermove", follow);
      stage.removeEventListener("pointerleave", letGo);
      scene.traverse((object) => {
        if (!(object instanceof THREE.Mesh)) return;
        object.geometry.dispose();
        for (const material of [object.material].flat() as THREE.MeshStandardMaterial[]) {
          material.map?.dispose();
          material.dispose();
        }
      });
      renderer.dispose();
    },
  };
}

/* ---------- parts ---------- */

function addLights(scene: THREE.Scene, { shade, accent }: CranePalette) {
  scene.add(new THREE.HemisphereLight(0xe6eef2, shade, 1.75));

  const sun = new THREE.DirectionalLight(0xffffff, 4.1);
  sun.position.set(-20, 40, 30);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  sun.shadow.radius = 5;
  sun.shadow.bias = -0.0005;
  sun.shadow.normalBias = 0.03;
  Object.assign(sun.shadow.camera, {
    left: -26,
    right: 26,
    top: 26,
    bottom: -22,
    near: 5,
    far: 110,
  });
  scene.add(sun);

  const rim = new THREE.DirectionalLight(accent, 1.5);
  rim.position.set(30, 14, -26);
  scene.add(rim);
}

/** A pool of light on the ground that fades into the page colour. */
function makeGround({ ground: color }: CranePalette) {
  const pool = drawTexture(512, 512, (c) => {
    const light = c.createRadialGradient(256, 256, 10, 256, 256, 256);
    for (const [stop, alpha] of [
      [0, 1],
      [0.25, 0.78],
      [0.55, 0.3],
      [0.82, 0.06],
      [1, 0],
    ] as const) {
      light.addColorStop(stop, `rgba(255,255,255,${alpha})`);
    }
    c.fillStyle = light;
    c.fillRect(0, 0, 512, 512);
  });
  const ground = new THREE.Mesh(
    new THREE.PlaneGeometry(86, 86),
    new THREE.MeshLambertMaterial({ map: pool, color, transparent: true }),
  );
  ground.rotation.x = -Math.PI / 2;
  ground.receiveShadow = true;
  return ground;
}

/** Four corners on the ground. They light up when the container lands. */
function addMark(scene: THREE.Scene, { accent }: CranePalette) {
  const material = new THREE.MeshBasicMaterial({ color: accent, transparent: true, opacity: 0.3 });
  for (const [a, b] of [
    [-1, -1],
    [1, -1],
    [1, 1],
    [-1, 1],
  ] as const) {
    const x = a * (BOX.x / 2 + 0.9);
    const z = b * (BOX.z / 2 + 0.9);
    const along = new THREE.Mesh(new THREE.PlaneGeometry(1.5, 0.1), material);
    const across = new THREE.Mesh(new THREE.PlaneGeometry(0.1, 1.5), material);
    along.position.set(x - a * 0.75, 0.03, z);
    across.position.set(x, 0.031, z - b * 0.75);
    for (const line of [along, across]) {
      line.rotation.x = -Math.PI / 2;
      line.renderOrder = 1;
      scene.add(line);
    }
  }
  return material;
}

function makeCrane(scene: THREE.Scene, palette: CranePalette) {
  const steel = new THREE.MeshStandardMaterial({
    color: palette.steel,
    roughness: 0.55,
    metalness: 0.25,
  });
  const bar = (
    size: [number, number, number],
    at: [number, number, number],
    parent: THREE.Object3D = scene,
  ) => {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(...size), steel);
    mesh.position.set(...at);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    parent.add(mesh);
    return mesh;
  };
  /** A thin brace between two points of a leg frame. */
  const brace = (x: number, [y1, z1]: [number, number], [y2, z2]: [number, number]) => {
    const mesh = bar([0.12, Math.hypot(y2 - y1, z2 - z1), 0.12], [x, (y1 + y2) / 2, (z1 + z2) / 2]);
    mesh.rotation.x = Math.atan2(z2 - z1, y2 - y1);
  };

  for (const x of [-HALF_SPAN, HALF_SPAN]) {
    for (const z of [-4.4, 4.4]) {
      bar([0.42, TOP, 0.42], [x, TOP / 2, z]);
      bar([1.1, 0.34, 0.9], [x, 0.17, z]); // foot
    }
    bar([0.3, 0.3, 8.8], [x, 1.6, 0]);
    bar([0.42, 0.5, 9.4], [x, TOP, 0]);
    brace(x, [1.6, -4.4], [8.6, 0]);
    brace(x, [1.6, 4.4], [8.6, 0]);
    brace(x, [8.6, 0], [TOP - 0.2, -4.4]);
    brace(x, [8.6, 0], [TOP - 0.2, 4.4]);
  }
  for (const z of [-2.6, 2.6]) {
    // each beam is an I profile: two flanges and a thin web
    bar([HALF_SPAN * 2 + 4, 0.12, 0.5], [0, TOP + 0.9, z]);
    bar([HALF_SPAN * 2 + 4, 0.7, 0.14], [0, TOP + 0.52, z]);
    bar([HALF_SPAN * 2 + 4, 0.12, 0.5], [0, TOP + 0.16, z]);
  }

  const trolley = new THREE.Group();
  trolley.position.y = TOP;
  scene.add(trolley);
  bar([3, 0.34, 6], [0, 1.16, 0], trolley);
  bar([1.7, 0.62, 2.2], [0, 1.62, 0], trolley); // motor house

  const swing = new THREE.Group();
  trolley.add(swing);
  const wireMaterial = new THREE.MeshBasicMaterial({ color: palette.wire });
  const wires = (
    [
      [-2.4, -1],
      [2.4, -1],
      [-2.4, 1],
      [2.4, 1],
    ] as const
  ).map(([x, z]) => {
    const wire = new THREE.Mesh(new THREE.BoxGeometry(0.045, 1, 0.045), wireMaterial);
    wire.position.set(x, 0, z);
    swing.add(wire);
    return wire;
  });

  const grab = new THREE.Group();
  swing.add(grab);
  bar([7.4, 0.24, 0.42], [0, 0, -0.5], grab);
  bar([7.4, 0.24, 0.42], [0, 0, 0.5], grab);
  for (const x of [-3.8, 3.8]) bar([0.34, 0.28, 3], [x, 0, 0], grab);

  return { trolley, swing, wires, grab };
}

function makeContainer(anisotropy: number, palette: CranePalette) {
  const shade = (alpha: number) => `rgba(0,20,30,${alpha})`;
  const frame = (c: CanvasRenderingContext2D, width: number, height: number) => {
    c.strokeStyle = shade(0.42);
    c.lineWidth = 10;
    c.strokeRect(5, 5, width - 10, height - 10);
  };
  const base = (c: CanvasRenderingContext2D, width: number, height: number) => {
    c.fillStyle = palette.box;
    c.fillRect(0, 0, width, height);
  };

  const drawSide = (c: CanvasRenderingContext2D, withName: boolean) => {
    base(c, 1536, 654);
    for (let x = 30; x < 1500; x += 28) {
      const rib = c.createLinearGradient(x, 0, x + 28, 0);
      rib.addColorStop(0, shade(0));
      rib.addColorStop(0.3, shade(0.34));
      rib.addColorStop(0.5, shade(0.3));
      rib.addColorStop(0.62, shade(0.05));
      rib.addColorStop(1, shade(0));
      c.fillStyle = rib;
      c.fillRect(x, 26, 28, 602);
    }
    const dirt = c.createLinearGradient(0, 380, 0, 654);
    dirt.addColorStop(0, shade(0));
    dirt.addColorStop(1, shade(0.26));
    c.fillStyle = dirt;
    c.fillRect(0, 380, 1536, 274);
    frame(c, 1536, 654);
    if (withName) {
      // next/font gives the family a generated name, so it is read from the page
      const family = getComputedStyle(document.documentElement).getPropertyValue("--font-martian");
      c.fillStyle = palette.name;
      c.font = `760 132px ${family || "sans-serif"}`;
      c.textBaseline = "middle";
      c.fillText("C & L", 104, 336);
    }
  };

  const side = drawTexture(1536, 654, (c) => drawSide(c, false));
  const door = drawTexture(600, 636, (c) => {
    base(c, 600, 636);
    frame(c, 600, 636);
    c.fillStyle = shade(0.45);
    c.fillRect(297, 14, 6, 608);
    for (const x of [0.17, 0.36, 0.64, 0.83]) {
      c.fillStyle = shade(0.36);
      c.fillRect(600 * x - 4, 22, 8, 592); // locking bar
      c.fillRect(600 * x - 4, 350, 62, 10); // handle
      for (const y of [70, 540]) c.fillRect(600 * x - 14, y, 28, 14);
    }
  });
  const roof = drawTexture(1536, 618, (c) => {
    base(c, 1536, 618);
    c.fillStyle = shade(0.12);
    for (let x = 34; x < 1500; x += 56) c.fillRect(x, 20, 24, 578);
    frame(c, 1536, 618);
  });
  for (const texture of [side, door, roof]) texture.anisotropy = anisotropy;

  const paint = (map: THREE.Texture) =>
    new THREE.MeshStandardMaterial({ map, roughness: 0.5, metalness: 0.12 });
  const [end, top, long] = [paint(door), paint(roof), paint(side)];

  const box = new THREE.Mesh(new THREE.BoxGeometry(BOX.x, BOX.y, BOX.z), [
    end,
    end,
    top,
    top,
    long,
    long,
  ]);
  box.castShadow = box.receiveShadow = true;

  // corner castings, where the grab takes hold
  const casting = new THREE.MeshStandardMaterial({
    color: palette.casting,
    roughness: 0.6,
    metalness: 0.3,
  });
  for (const x of [-1, 1])
    for (const y of [-1, 1])
      for (const z of [-1, 1]) {
        const corner = new THREE.Mesh(new THREE.BoxGeometry(0.38, 0.34, 0.34), casting);
        corner.position.set(x * (BOX.x / 2 - 0.16), y * (BOX.y / 2 - 0.14), z * (BOX.z / 2 - 0.14));
        corner.castShadow = true;
        box.add(corner);
      }

  // the name goes on once the heading font has loaded
  document.fonts.ready.then(() => {
    const context = (side.image as HTMLCanvasElement).getContext("2d");
    if (!context) return;
    drawSide(context, true);
    side.needsUpdate = true;
  });
  return box;
}

function drawTexture(
  width: number,
  height: number,
  draw: (context: CanvasRenderingContext2D) => void,
) {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext("2d");
  if (context) draw(context);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}
