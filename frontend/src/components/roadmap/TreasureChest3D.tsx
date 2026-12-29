import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import * as THREE from 'three';
import { useEffect, useRef, useState, type MouseEvent } from 'react';

interface TreasureChest3DProps {
  unlocked: boolean;
  claimed: boolean;
  canClaim: boolean;
  requirement: string;
  onClaim?: () => Promise<ChestClaimResult | null>;
  autoOpenOnly?: boolean;
}

interface ChestClaimResult {
  reward_type: 'xp' | 'double_xp' | 'triple_xp' | 'streak_freeze';
  reward_title: string;
  xp_awarded: number;
  streak_freezes: number;
  pyblocks_awarded: number;
  boost_multiplier: number;
  boost_expires_at: string | null;
  already_claimed: boolean;
}

function roundedBox(
  width: number,
  height: number,
  depth: number,
  material: THREE.Material,
  radius = 0.055
) {
  const mesh = new THREE.Mesh(new RoundedBoxGeometry(width, height, depth, 4, radius), material);
  mesh.castShadow = true;
  mesh.receiveShadow = true;
  return mesh;
}

function makeStarGeometry() {
  const shape = new THREE.Shape();
  for (let i = 0; i < 10; i += 1) {
    const radius = i % 2 === 0 ? 0.11 : 0.05;
    const angle = (i / 10) * Math.PI * 2 - Math.PI / 2;
    const x = Math.cos(angle) * radius;
    const y = Math.sin(angle) * radius;
    if (i === 0) shape.moveTo(x, y);
    else shape.lineTo(x, y);
  }
  shape.closePath();
  return new THREE.ExtrudeGeometry(shape, { depth: 0.035, bevelEnabled: true, bevelSegments: 1, bevelSize: 0.012, bevelThickness: 0.01 });
}

export function TreasureChest3D({
  unlocked,
  claimed,
  canClaim,
  requirement,
  onClaim,
  autoOpenOnly = false,
}: TreasureChest3DProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const openRef = useRef(false);
  const burstAtRef = useRef(0);
  const hoverRef = useRef(false);
  const [popup, setPopup] = useState<string | null>(null);
  const [isOpen, setIsOpen] = useState(false);
  const [isClaiming, setIsClaiming] = useState(false);
  const [webglUnavailable, setWebglUnavailable] = useState(false);
  const [inView, setInView] = useState(false);

  useEffect(() => {
    const stage = stageRef.current;
    if (!stage) return;
    if (!('IntersectionObserver' in window)) {
      setInView(true);
      return;
    }
    const observer = new IntersectionObserver(
      ([entry]) => setInView(entry.isIntersecting),
      { rootMargin: '100px 0px', threshold: 0.02 }
    );
    observer.observe(stage);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!unlocked) return;
    openRef.current = true;
    setIsOpen(true);
  }, [unlocked]);

  useEffect(() => {
    if (!inView) return;
    const canvas = canvasRef.current;
    if (!canvas) return;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: 'low-power' });
    } catch {
      setWebglUnavailable(true);
      return;
    }

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.3;
    renderer.shadowMap.enabled = true;
    renderer.shadowMap.type = THREE.PCFShadowMap;

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(33, 1, 0.1, 40);
    camera.position.set(2.35, 1.85, 3.55);
    camera.lookAt(0, 0.78, 0);

    scene.add(new THREE.HemisphereLight(0x9de7ff, 0x09202b, 1.9));
    const keyLight = new THREE.DirectionalLight(0xffe4a5, 3.2);
    keyLight.position.set(-2.4, 4.5, 3.4);
    keyLight.castShadow = true;
    keyLight.shadow.mapSize.set(512, 512);
    keyLight.shadow.camera.left = -2.5;
    keyLight.shadow.camera.right = 2.5;
    keyLight.shadow.camera.top = 3;
    keyLight.shadow.camera.bottom = -2;
    scene.add(keyLight);

    const gold = new THREE.MeshStandardMaterial({ color: 0xe9a928, metalness: 0.78, roughness: 0.26 });
    const goldLight = new THREE.MeshStandardMaterial({ color: 0xffd76b, metalness: 0.62, roughness: 0.2, emissive: 0x7b4000, emissiveIntensity: 0.16 });
    const darkGold = new THREE.MeshStandardMaterial({ color: 0x8a4c11, metalness: 0.7, roughness: 0.34 });
    const wood = new THREE.MeshStandardMaterial({ color: 0x8a431f, roughness: 0.56 });
    const woodLight = new THREE.MeshStandardMaterial({ color: 0xb96831, roughness: 0.5 });
    const woodDark = new THREE.MeshStandardMaterial({ color: 0x5c2c19, roughness: 0.62 });
    const innerWood = new THREE.MeshStandardMaterial({ color: 0x3e211b, roughness: 0.7, emissive: 0x5a280d, emissiveIntensity: 0.28 });

    const platform = new THREE.Mesh(
      new THREE.CylinderGeometry(0.95, 1.02, 0.14, 32),
      new THREE.MeshStandardMaterial({ color: 0x0e4d5a, metalness: 0.32, roughness: 0.48 })
    );
    platform.position.y = 0.07;
    platform.castShadow = true;
    platform.receiveShadow = true;
    scene.add(platform);
    const platformTrim = new THREE.Mesh(new THREE.TorusGeometry(0.88, 0.035, 8, 32), gold);
    platformTrim.rotation.x = Math.PI / 2;
    platformTrim.position.y = 0.145;
    scene.add(platformTrim);

    const ground = new THREE.Mesh(
      new THREE.CircleGeometry(1.4, 32),
      new THREE.ShadowMaterial({ color: 0x000000, opacity: 0.32 })
    );
    ground.rotation.x = -Math.PI / 2;
    ground.position.y = 0.001;
    ground.receiveShadow = true;
    scene.add(ground);

    const chest = new THREE.Group();
    scene.add(chest);
    const body = roundedBox(1.5, 0.72, 0.96, wood, 0.09);
    body.position.set(0, 0.49, 0);
    chest.add(body);

    for (let i = 0; i < 5; i += 1) {
      const panel = roundedBox(0.275, 0.57, 0.035, i % 2 ? woodLight : woodDark, 0.025);
      panel.position.set(-0.6 + i * 0.3, 0.48, 0.493);
      chest.add(panel);
    }

    for (const x of [-0.57, 0.57]) {
      const strap = roundedBox(0.09, 0.73, 0.055, gold, 0.025);
      strap.position.set(x, 0.49, 0.518);
      chest.add(strap);
      const rivet = new THREE.Mesh(new THREE.SphereGeometry(0.035, 10, 8), goldLight);
      rivet.position.set(x, 0.22, 0.557);
      chest.add(rivet);
      const rivetTop = rivet.clone();
      rivetTop.position.y = 0.75;
      chest.add(rivetTop);
    }

    const lowerBand = roundedBox(1.48, 0.08, 1.0, darkGold, 0.025);
    lowerBand.position.set(0, 0.19, 0);
    chest.add(lowerBand);
    const topBand = roundedBox(1.48, 0.085, 0.99, gold, 0.025);
    topBand.position.set(0, 0.81, 0.005);
    chest.add(topBand);

    const lockGroup = new THREE.Group();
    lockGroup.position.set(0, 0.73, 0.56);
    chest.add(lockGroup);
    const lockPlate = roundedBox(0.31, 0.31, 0.1, goldLight, 0.07);
    lockGroup.add(lockPlate);
    const shackle = new THREE.Mesh(new THREE.TorusGeometry(0.09, 0.027, 8, 14, Math.PI), goldLight);
    shackle.position.y = 0.18;
    shackle.rotation.z = Math.PI;
    lockGroup.add(shackle);
    const keyhole = new THREE.Mesh(new THREE.CircleGeometry(0.037, 12), darkGold);
    keyhole.position.set(0, -0.02, 0.057);
    lockGroup.add(keyhole);

    const lidPivot = new THREE.Group();
    lidPivot.position.set(0, 0.84, -0.45);
    chest.add(lidPivot);
    const lid = roundedBox(1.5, 0.42, 0.96, woodLight, 0.14);
    lid.position.set(0, 0.22, 0.48);
    lidPivot.add(lid);
    for (let i = 0; i < 5; i += 1) {
      const panel = roundedBox(0.275, 0.31, 0.035, i % 2 ? wood : woodDark, 0.025);
      panel.position.set(-0.6 + i * 0.3, 0.21, 0.976);
      lidPivot.add(panel);
    }
    const lidFrontBand = roundedBox(1.47, 0.075, 0.06, gold, 0.023);
    lidFrontBand.position.set(0, 0.13, 0.98);
    lidPivot.add(lidFrontBand);
    const inner = roundedBox(1.25, 0.055, 0.72, innerWood, 0.035);
    inner.position.set(0, 0.035, 0.48);
    lidPivot.add(inner);

    const glow = new THREE.PointLight(0xffc744, 0.12, 2.5, 1.5);
    glow.position.set(0, 1.18, 0.2);
    chest.add(glow);

    const idleStars: THREE.Mesh[] = [];
    for (let i = 0; i < 5; i += 1) {
      const star = new THREE.Mesh(
        new THREE.OctahedronGeometry(i % 2 ? 0.045 : 0.035, 0),
        new THREE.MeshBasicMaterial({ color: i % 2 ? 0xffd76b : 0x9be9ff, transparent: true, opacity: 0.72 })
      );
      star.userData.phase = i * 1.25;
      star.userData.radius = 1.02 + (i % 2) * 0.18;
      scene.add(star);
      idleStars.push(star);
    }

    const burstMaterial = new THREE.MeshStandardMaterial({ color: 0xffd24d, emissive: 0xff9e1b, emissiveIntensity: 1.7, metalness: 0.5, roughness: 0.25, transparent: true });
    const burstCoins: THREE.Mesh[] = [];
    const burstStars: THREE.Mesh[] = [];
    for (let i = 0; i < 5; i += 1) {
      const coin = new THREE.Mesh(new THREE.CylinderGeometry(0.075, 0.075, 0.025, 16), burstMaterial.clone());
      coin.userData.phase = i / 5;
      coin.visible = false;
      scene.add(coin);
      burstCoins.push(coin);
    }
    const starGeometry = makeStarGeometry();
    for (let i = 0; i < 7; i += 1) {
      const star = new THREE.Mesh(starGeometry, (burstMaterial.clone() as THREE.MeshStandardMaterial));
      star.userData.phase = i / 7;
      star.visible = false;
      scene.add(star);
      burstStars.push(star);
    }

    const resize = () => {
      const width = Math.max(1, canvas.clientWidth);
      const height = Math.max(1, canvas.clientHeight);
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
    };
    const resizeObserver = new ResizeObserver(resize);
    resizeObserver.observe(canvas);
    resize();

    let frame = 0;
    let disposed = false;
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const animate = () => {
      if (disposed) return;
      const now = performance.now();
      const seconds = now * 0.001;
      if (!reducedMotion) {
        chest.position.y = Math.sin(seconds * 1.45) * 0.045 + (hoverRef.current ? Math.sin(seconds * 25) * 0.018 : 0);
        chest.rotation.y = Math.sin(seconds * 0.62) * 0.035 + (hoverRef.current ? Math.sin(seconds * 26) * 0.025 : 0);
      }
      const target = openRef.current ? -1.23 : 0;
      lidPivot.rotation.x += (target - lidPivot.rotation.x) * 0.12;
      lockGroup.visible = lidPivot.rotation.x > -0.32;
      glow.intensity = openRef.current ? 1.6 + Math.sin(seconds * 8) * 0.35 : 0.12;

      idleStars.forEach((star, index) => {
        const phase = star.userData.phase as number;
        const radius = star.userData.radius as number;
        star.position.set(Math.cos(seconds * 0.55 + phase) * radius, 0.85 + Math.sin(seconds * 0.9 + phase) * 0.18, Math.sin(seconds * 0.55 + phase) * 0.62);
        star.rotation.set(seconds * 0.6 + index, seconds * 0.8 + phase, 0);
        const material = star.material as THREE.MeshBasicMaterial;
        material.opacity = 0.45 + (Math.sin(seconds * 2 + phase) + 1) * 0.22;
      });

      const burstAge = burstAtRef.current ? now - burstAtRef.current : Number.POSITIVE_INFINITY;
      const burstProgress = Math.min(1, burstAge / 1150);
      [...burstCoins, ...burstStars].forEach((particle, index) => {
        const active = burstAge < 1150;
        particle.visible = active;
        if (!active) return;
        const phase = particle.userData.phase as number;
        const angle = phase * Math.PI * 2 + (index % 2) * 0.35;
        particle.position.set(Math.cos(angle) * (0.15 + burstProgress * 0.72), 1.0 + burstProgress * (0.9 + (index % 3) * 0.16), Math.sin(angle) * 0.3 + 0.15);
        particle.rotation.set(burstProgress * 5 + phase, burstProgress * 7, burstProgress * 5);
        const scale = Math.max(0.05, 1 - burstProgress * 0.34);
        particle.scale.setScalar(scale);
        const material = particle.material as THREE.MeshStandardMaterial;
        material.opacity = Math.max(0, 1 - burstProgress * 0.72);
      });
      if (burstAge >= 1150) burstAtRef.current = 0;

      renderer.render(scene, camera);
      frame = window.requestAnimationFrame(animate);
    };
    frame = window.requestAnimationFrame(animate);

    return () => {
      disposed = true;
      window.cancelAnimationFrame(frame);
      resizeObserver.disconnect();
      scene.traverse((object) => {
        if (object instanceof THREE.Mesh) {
          object.geometry.dispose();
          const materials = Array.isArray(object.material) ? object.material : [object.material];
          materials.forEach((material) => material.dispose());
        }
      });
      renderer.dispose();
      renderer.forceContextLoss();
    };
  }, [inView]);

  const activate = async () => {
    if (isClaiming) return;
    if (!unlocked) {
      setPopup(requirement);
      hoverRef.current = true;
      window.setTimeout(() => { hoverRef.current = false; }, 500);
      return;
    }
    openRef.current = true;
    setIsOpen(true);
    burstAtRef.current = performance.now();
    if (autoOpenOnly) return;
    if (claimed) {
      setPopup('This chest has already been collected.');
      return;
    }
    if (!canClaim) {
      setPopup('Chest unlocked! Sign in to open it.');
      await onClaim?.();
      return;
    }
    setIsClaiming(true);
    setPopup('Opening your reward…');
    try {
      const result = await onClaim?.();
      if (!result || result.already_claimed) {
        setPopup('This reward was already collected.');
      } else if (result.reward_type === 'xp') {
        setPopup(`Reward claimed! +${result.xp_awarded} XP`);
      } else if (result.reward_type === 'streak_freeze') {
        setPopup(`Streak Freeze added! You have ${result.streak_freezes}.`);
      } else if (result.boost_expires_at) {
        setPopup(`${result.boost_multiplier}× XP active until ${new Date(result.boost_expires_at).toLocaleTimeString()}.`);
      } else {
        setPopup(`${result.reward_title} activated!`);
      }
      if (result && result.pyblocks_awarded > 0) {
        setPopup((message) => `${message ?? 'Chest opened!'} +${result.pyblocks_awarded} PyBlocks!`);
      }
    } catch {
      setPopup('Could not collect this reward. Try again.');
    } finally {
      setIsClaiming(false);
    }
  };

  const closeReward = (event: MouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    setPopup(null);
    openRef.current = false;
    setIsOpen(false);
  };

  return (
    <div ref={stageRef} className="relative flex w-full flex-col items-center">
      {popup && (
        <div role="status" className="absolute bottom-[calc(100%-12px)] z-30 mb-1 w-[min(250px,80vw)] rounded-2xl border-2 border-[#F4C45E] bg-[#142B37]/98 px-3.5 py-3 text-center shadow-[0_8px_0_rgba(7,21,34,0.75),0_16px_36px_rgba(0,0,0,0.42)]">
          <p className="font-silkscreen text-xs font-bold leading-relaxed text-[#FFE9A8]">{popup}</p>
          {isOpen && (
            <button type="button" onClick={closeReward} className="mt-2 rounded-lg border border-[#D9A638]/60 bg-[#785116]/50 px-3 py-1 text-[9px] font-black uppercase tracking-wider text-[#FFF2C4] hover:bg-[#785116]">
              Close chest
            </button>
          )}
        </div>
      )}
      <button
        type="button"
        onClick={() => void activate()}
        onPointerEnter={() => { hoverRef.current = true; }}
        onPointerLeave={() => { hoverRef.current = false; }}
        aria-expanded={isOpen}
        aria-label={unlocked ? claimed ? 'Treasure chest reward already collected' : 'Open treasure chest' : `Locked treasure chest. ${requirement}`}
        className={`relative h-[124px] w-[164px] touch-manipulation rounded-[1.5rem] outline-none transition-[transform,opacity,filter] duration-200 hover:-translate-y-1 focus-visible:ring-2 focus-visible:ring-[#FFE28B] focus-visible:ring-offset-4 focus-visible:ring-offset-[#0C1A24] active:translate-y-0 ${unlocked && !claimed ? 'cursor-pointer' : ''} ${!unlocked ? 'opacity-85 hover:opacity-100' : ''}`}
        style={!unlocked ? { filter: 'grayscale(0.78) saturate(0.28) brightness(0.76)' } : undefined}
      >
        <span aria-hidden="true" className={`pointer-events-none absolute inset-[12%] rounded-full blur-xl transition-opacity ${unlocked ? 'bg-[#FFBD3D]/25 opacity-100' : 'bg-slate-500/10 opacity-50'}`} />
        {inView && !webglUnavailable && <canvas ref={canvasRef} aria-hidden="true" className="relative z-10 h-full w-full" />}
        {(!inView || webglUnavailable) && (
          <span aria-hidden="true" className="absolute inset-x-7 bottom-5 z-10 h-16 rounded-2xl border-4 border-[#E3AA3B] bg-gradient-to-b from-[#C57A36] to-[#71391E] shadow-[inset_0_5px_0_#e8ad5d,0_8px_0_#492514]">
            <span className={`absolute -top-4 -left-1 h-6 w-[calc(100%+8px)] rounded-t-[45%] border-4 border-[#E3AA3B] bg-[#AD612D] shadow-[inset_0_4px_0_#e8ad5d] transition-transform duration-500 ${unlocked ? '-translate-y-2 -rotate-6' : ''}`} />
            <span className="absolute top-4 left-1/2 h-5 w-4 -translate-x-1/2 rounded-md border-2 border-[#FFE18A] bg-[#D89D28]" />
          </span>
        )}
        <span className="pointer-events-none absolute right-1 bottom-1 z-20 rounded-full border border-[#F3C65F]/60 bg-[#102A35]/95 px-2.5 py-1 text-[9px] font-black uppercase tracking-wider text-[#FFE7A2] shadow-md">
          {claimed ? 'Claimed' : unlocked ? 'Open' : 'Locked'}
        </span>
        {isClaiming && <span className="absolute inset-0 z-30 grid place-items-center rounded-[1.5rem] bg-[#06131F]/35 text-[9px] font-black uppercase tracking-widest text-white">Claiming…</span>}
      </button>
    </div>
  );
}
