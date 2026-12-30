import React, { useEffect, useRef } from "react";
import type { RGBDeviceInfo } from "../../types/models";

export type LightRingIconCategory =
  | "ram"
  | "motherboard"
  | "gpu"
  | "cooler"
  | "ledstrip"
  | "keyboard"
  | "mouse"
  | "mousemat"
  | "headset"
  | "speaker"
  | "microphone"
  | "case"
  | "gamepad"
  | "storage"
  | "deckyrgb";

export interface DeviceLightRingProps {
  selectedId: string;
  device?: RGBDeviceInfo;
  liveLeds: string[];
  fallbackHex?: string;
  isOff?: boolean;
}

const TAU = Math.PI * 2;
const RIBBON_SEGMENTS = 200;
const RING_STOPS = 36;

// Visual defaults inspired directly by anillo_de_luz.html
const RING_FIDELITY = 0.69;
const RING_SLUB = 1.0;
const RING_BLOOM = 0.45;
const RING_NEON = 0.95;
const DEVICE_DANCE = 0.09;
const DEVICE_LIGHT = 0.32;
const WAVE_SPEED = 0.55;

function clamp(v: number, min: number, max: number): number {
  return v < min ? min : v > max ? max : v;
}

function smoothstep(edge0: number, edge1: number, x: number): number {
  const t = clamp((x - edge0) / (edge1 - edge0), 0, 1);
  return t * t * (3 - 2 * t);
}

function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

function parseHexColor(hex: string): [number, number, number] {
  const cleaned = hex.trim().replace(/^#/, "");
  if (cleaned.length !== 6) return [0, 0, 0];
  const r = parseInt(cleaned.slice(0, 2), 16);
  const g = parseInt(cleaned.slice(2, 4), 16);
  const b = parseInt(cleaned.slice(4, 6), 16);
  if (Number.isNaN(r) || Number.isNaN(g) || Number.isNaN(b)) return [0, 0, 0];
  return [r, g, b];
}

export function resolveDeviceIconCategory(
  selectedId: string,
  device?: RGBDeviceInfo
): LightRingIconCategory {
  if (selectedId === "ALL" || !device) {
    return "deckyrgb";
  }

  const rawType = (device.type || "").trim().toLowerCase();
  const rawName = (device.name || "").trim().toLowerCase();

  switch (rawType) {
    case "ram":
      return "ram";
    case "motherboard":
      return "motherboard";
    case "gpu":
      return "gpu";
    case "cooler":
      return "cooler";
    case "ledstrip":
    case "light":
      return "ledstrip";
    case "keyboard":
    case "keypad":
      return "keyboard";
    case "mouse":
      return "mouse";
    case "mousemat":
      return "mousemat";
    case "headset":
    case "headset_stand":
      return "headset";
    case "speaker":
      return "speaker";
    case "microphone":
      return "microphone";
    case "case":
      return "case";
    case "gamepad":
      return "gamepad";
    case "storage":
      return "storage";
    default:
      break;
  }

  // Name-based heuristic fallback for controllers reporting generic "accessory" / "virtual"
  if (/(dram|dimm|\bram\b|memory|vengeance|trident|fury|dominator|ballistix)/.test(rawName)) {
    return "ram";
  }
  if (/(motherboard|mainboard|aura|mystic\s*light|polychrome|rgb\s*fusion|b650|x670|z790|b550)/.test(rawName)) {
    return "motherboard";
  }
  if (/(geforce|radeon|\brtx\b|\bgtx\b|\brx\s*\d|intel\s*arc|\bgpu\b)/.test(rawName)) {
    return "gpu";
  }
  if (/(cooler|kraken|\baio\b|\bfan\b|pump|liquid|commander|icue\s*link)/.test(rawName)) {
    return "cooler";
  }
  if (/(strip|light\s*bar|steam\s*machine|valve|neon|argb)/.test(rawName)) {
    return "ledstrip";
  }
  if (/(keyboard|keychron|huntsman|blackwidow|apex\s*pro|wooting|k70|k95)/.test(rawName)) {
    return "keyboard";
  }
  if (/(mousemat|mousepad|firefly|goliathus|qck\s*prism)/.test(rawName)) {
    return "mousemat";
  }
  if (/(mouse|deathadder|viper|basilisk|g502|superlight|aerox|rival)/.test(rawName)) {
    return "mouse";
  }
  if (/(headset|headphone|arctis|kraken\s*v|virtuoso|void\s*rgb|blackshark)/.test(rawName)) {
    return "headset";
  }
  if (/(speaker|nommo|katana|g560)/.test(rawName)) {
    return "speaker";
  }
  if (/(micro|quadcast|seiren|yeti|wave:)/.test(rawName)) {
    return "microphone";
  }
  if (/(gamepad|controller|rog\s*ally|legion\s*go|msi\s*claw|dualsense|xbox)/.test(rawName)) {
    return "gamepad";
  }
  if (/(nvme|\bssd\b|storage)/.test(rawName)) {
    return "storage";
  }
  if (/(\bcase\b|chassis|tower|o11|lian\s*li|h510|h710)/.test(rawName)) {
    return "case";
  }

  return "deckyrgb";
}

function pathRoundedRect(
  c: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number
): void {
  const radius = Math.min(r, w * 0.5, h * 0.5);
  c.beginPath();
  c.moveTo(x + radius, y);
  c.lineTo(x + w - radius, y);
  c.quadraticCurveTo(x + w, y, x + w, y + radius);
  c.lineTo(x + w, y + h - radius);
  c.quadraticCurveTo(x + w, y + h, x + w - radius, y + h);
  c.lineTo(x + radius, y + h);
  c.quadraticCurveTo(x, y + h, x, y + h - radius);
  c.lineTo(x, y + radius);
  c.quadraticCurveTo(x, y, x + radius, y);
  c.closePath();
}

function fillRoundedRect(
  c: CanvasRenderingContext2D,
  x: number,
  y: number,
  w: number,
  h: number,
  r: number
): void {
  pathRoundedRect(c, x, y, w, h, r);
  c.fill();
}

/**
 * Draws a crisp, solid-white front-view hardware icon into a 256x256 offscreen buffer
 * using destination-out cutouts (matching the exact visual language of anillo_de_luz.html).
 */
function drawCategoryIconToBuffer(
  c: CanvasRenderingContext2D,
  category: LightRingIconCategory
): void {
  c.save();
  c.setTransform(1, 0, 0, 1, 0, 0);
  c.clearRect(0, 0, 256, 256);
  c.scale(4, 4);
  c.globalCompositeOperation = "source-over";
  c.fillStyle = "#ffffff";
  c.strokeStyle = "#ffffff";

  const cutStart = () => {
    c.globalCompositeOperation = "destination-out";
    c.fillStyle = "#000000";
    c.strokeStyle = "#000000";
  };
  const solidStart = () => {
    c.globalCompositeOperation = "source-over";
    c.fillStyle = "#ffffff";
    c.strokeStyle = "#ffffff";
  };

  switch (category) {
    case "ram":
      fillRoundedRect(c, 6, 19, 52, 24, 3);
      [11, 18, 25, 36, 43].forEach((x) => fillRoundedRect(c, x, 43, 5, 5, 1));
      fillRoundedRect(c, 50, 43, 4, 5, 1);
      cutStart();
      c.beginPath();
      c.arc(6, 31, 3, 0, TAU);
      c.arc(58, 31, 3, 0, TAU);
      c.fill();
      [11, 22, 34, 45].forEach((x) => fillRoundedRect(c, x, 24, 8, 11, 1.5));
      break;

    case "motherboard":
      fillRoundedRect(c, 10, 8, 44, 48, 4.5);
      cutStart();
      // Rear I/O block
      fillRoundedRect(c, 14, 12, 8, 15, 1.5);
      // CPU socket cutout
      fillRoundedRect(c, 25, 14, 13, 13, 2);
      // Dual RAM slots
      fillRoundedRect(c, 42, 12, 3, 18, 1);
      fillRoundedRect(c, 47, 12, 3, 18, 1);
      // PCIe slots
      fillRoundedRect(c, 15, 34, 24, 3.2, 1.2);
      fillRoundedRect(c, 15, 41, 24, 3.2, 1.2);
      fillRoundedRect(c, 15, 48, 16, 3.0, 1.2);
      // Chipset square
      fillRoundedRect(c, 42, 37, 8, 10, 1.6);
      solidStart();
      // CPU inner die
      fillRoundedRect(c, 28, 17, 7, 7, 1.2);
      break;

    case "gpu":
      // Rear bracket tab
      fillRoundedRect(c, 6, 17, 4, 30, 1.5);
      // Main shroud
      fillRoundedRect(c, 10, 18, 48, 26, 4);
      // Bottom PCIe connector
      fillRoundedRect(c, 16, 44, 22, 4, 1.2);
      cutStart();
      c.beginPath();
      c.arc(23.5, 31, 8.2, 0, TAU);
      c.fill();
      c.beginPath();
      c.arc(44.5, 31, 8.2, 0, TAU);
      c.fill();
      solidStart();
      c.beginPath();
      c.arc(23.5, 31, 3.1, 0, TAU);
      c.fill();
      c.beginPath();
      c.arc(44.5, 31, 3.1, 0, TAU);
      c.fill();
      break;

    case "cooler":
      // ARGB Cooling Fan frame
      fillRoundedRect(c, 9, 9, 46, 46, 7);
      cutStart();
      // 4 mounting holes
      (
        [
          [14.5, 14.5],
          [49.5, 14.5],
          [14.5, 49.5],
          [49.5, 49.5],
        ] as const
      ).forEach(([sx, sy]) => {
        c.beginPath();
        c.arc(sx, sy, 2.3, 0, TAU);
        c.fill();
      });
      // Circular fan opening
      c.beginPath();
      c.arc(32, 32, 18, 0, TAU);
      c.fill();
      solidStart();
      // 5 curved blades + hub
      for (let i = 0; i < 5; i++) {
        const a = (i / 5) * TAU;
        c.save();
        c.translate(32, 32);
        c.rotate(a);
        c.beginPath();
        c.moveTo(0, -4);
        c.quadraticCurveTo(10, -7, 15.5, -1);
        c.quadraticCurveTo(12, 5, 3, 2);
        c.closePath();
        c.fill();
        c.restore();
      }
      c.beginPath();
      c.arc(32, 32, 5.5, 0, TAU);
      c.fill();
      break;

    case "ledstrip":
      // Sleek horizontal ARGB light strip with 5 LED diode cells
      fillRoundedRect(c, 6, 23, 52, 18, 4.5);
      cutStart();
      [11, 20, 29, 38, 47].forEach((x) => fillRoundedRect(c, x, 27.5, 6, 9, 1.6));
      solidStart();
      [12.7, 21.7, 30.7, 39.7, 48.7].forEach((x) => fillRoundedRect(c, x, 30.2, 2.6, 3.6, 0.8));
      break;

    case "keyboard":
      fillRoundedRect(c, 5, 19, 54, 26, 4.5);
      cutStart();
      [10, 17, 24, 31, 38].forEach((x) => fillRoundedRect(c, x, 24, 5, 4.2, 1));
      fillRoundedRect(c, 45, 24, 9, 4.2, 1);
      fillRoundedRect(c, 10, 30.2, 7, 4.2, 1);
      [19, 26, 33, 40].forEach((x) => fillRoundedRect(c, x, 30.2, 5, 4.2, 1));
      fillRoundedRect(c, 47, 30.2, 7, 4.2, 1);
      fillRoundedRect(c, 10, 36.4, 6, 4.2, 1);
      fillRoundedRect(c, 18, 36.4, 24, 4.2, 1);
      fillRoundedRect(c, 44, 36.4, 10, 4.2, 1);
      break;

    case "mouse":
      fillRoundedRect(c, 18, 7, 28, 50, 14);
      cutStart();
      c.fillRect(30.9, 7, 2.2, 19);
      c.fillRect(18, 25, 28, 2.2);
      fillRoundedRect(c, 29.5, 13.5, 5, 9, 2.5);
      break;

    case "mousemat":
      // Wide RGB deskmat with stitched border cutout + top-left USB controller nub
      fillRoundedRect(c, 14, 13, 10, 4.5, 1.8);
      fillRoundedRect(c, 6, 17, 52, 32, 5);
      cutStart();
      fillRoundedRect(c, 11, 22, 42, 22, 2.6);
      solidStart();
      fillRoundedRect(c, 14, 25, 36, 16, 1.8);
      break;

    case "headset":
      c.lineWidth = 6.5;
      c.lineCap = "round";
      c.beginPath();
      c.moveTo(14, 34);
      c.lineTo(14, 30);
      c.arc(32, 30, 18, Math.PI, 0, false);
      c.lineTo(50, 34);
      c.stroke();
      fillRoundedRect(c, 8, 28, 13, 24, 6.5);
      fillRoundedRect(c, 43, 28, 13, 24, 6.5);
      cutStart();
      fillRoundedRect(c, 16.5, 32, 2.2, 16, 1.1);
      fillRoundedRect(c, 45.3, 32, 2.2, 16, 1.1);
      break;

    case "speaker":
      fillRoundedRect(c, 9, 10, 20, 44, 4);
      fillRoundedRect(c, 35, 10, 20, 44, 4);
      cutStart();
      (
        [
          [19, 21, 3.6],
          [45, 21, 3.6],
          [19, 39, 6.8],
          [45, 39, 6.8],
        ] as const
      ).forEach(([cxC, cyC, rad]) => {
        c.beginPath();
        c.arc(cxC, cyC, rad, 0, TAU);
        c.fill();
      });
      solidStart();
      (
        [
          [19, 39, 2.7],
          [45, 39, 2.7],
        ] as const
      ).forEach(([cxC, cyC, rad]) => {
        c.beginPath();
        c.arc(cxC, cyC, rad, 0, TAU);
        c.fill();
      });
      break;

    case "microphone":
      fillRoundedRect(c, 22, 6, 20, 30, 10);
      c.lineWidth = 4.5;
      c.lineCap = "round";
      c.beginPath();
      c.arc(32, 27, 16, 0, Math.PI);
      c.stroke();
      fillRoundedRect(c, 29.5, 42, 5, 10, 0.5);
      fillRoundedRect(c, 19, 51, 26, 6, 3);
      cutStart();
      fillRoundedRect(c, 26, 13, 12, 2.2, 1.1);
      fillRoundedRect(c, 26, 18.5, 12, 2.2, 1.1);
      fillRoundedRect(c, 26, 24, 12, 2.2, 1.1);
      break;

    case "case":
      fillRoundedRect(c, 19, 7, 26, 50, 5);
      cutStart();
      fillRoundedRect(c, 24, 13, 16, 2.4, 1.2);
      c.beginPath();
      c.arc(26.5, 20, 2.2, 0, TAU);
      c.fill();
      fillRoundedRect(c, 31.5, 18.8, 8.5, 2.2, 1);
      fillRoundedRect(c, 24, 34, 16, 2.3, 1.15);
      fillRoundedRect(c, 24, 39, 16, 2.3, 1.15);
      fillRoundedRect(c, 24, 44, 16, 2.3, 1.15);
      fillRoundedRect(c, 24, 49, 16, 2.3, 1.15);
      break;

    case "gamepad":
      // Ergonomic controller silhouette with D-pad & 4 face buttons
      fillRoundedRect(c, 12, 18, 40, 23, 11);
      c.beginPath();
      c.arc(17, 37, 10.5, 0, TAU);
      c.fill();
      c.beginPath();
      c.arc(47, 37, 10.5, 0, TAU);
      c.fill();
      cutStart();
      // Left D-pad cross
      fillRoundedRect(c, 18.2, 24, 3.2, 10.5, 1.2);
      fillRoundedRect(c, 14.5, 27.7, 10.5, 3.2, 1.2);
      // Right 4 face buttons
      (
        [
          [44.5, 25],
          [44.5, 33.5],
          [40.2, 29.2],
          [48.8, 29.2],
        ] as const
      ).forEach(([bx, by]) => {
        c.beginPath();
        c.arc(bx, by, 2.2, 0, TAU);
        c.fill();
      });
      break;

    case "storage":
      // M.2 NVMe SSD
      fillRoundedRect(c, 9, 21, 46, 22, 3);
      cutStart();
      // Right mounting semi-notch
      c.beginPath();
      c.arc(55, 32, 3.2, 0, TAU);
      c.fill();
      // Controller + NAND chip cutouts
      fillRoundedRect(c, 17, 25.5, 10, 13, 1.6);
      fillRoundedRect(c, 31, 25.5, 16, 13, 1.6);
      // Left gold-finger notch
      fillRoundedRect(c, 9, 34, 5, 2.5, 0.8);
      break;

    case "deckyrgb":
    default: {
      // Exact DeckyRGB monochrome bulb logo (qam-icon.svg scaled cleanly to 64x64)
      c.save();
      c.translate(8, 8);
      c.scale(2.0, 2.0);
      const bulbPath = new Path2D(
        "M12 2.25a7.25 7.25 0 0 0-4.27 13.11c.52.38.86.96.95 1.6l.06.42c.1.68.68 1.18 1.37 1.18h3.78c.69 0 1.27-.5 1.37-1.18l.06-.42c.09-.64.43-1.22.95-1.6A7.25 7.25 0 0 0 12 2.25Zm0 3.75a3.5 3.5 0 0 1 2.13 6.28 1.5 1.5 0 0 0-.59 1.19v.53h-3.08v-.53a1.5 1.5 0 0 0-.59-1.19A3.5 3.5 0 0 1 12 6Zm-2.5 13.75a.85.85 0 0 0 0 1.7h5a.85.85 0 0 0 0-1.7h-5Zm1 2.4a.75.75 0 0 0 0 1.5h3a.75.75 0 0 0 0-1.5h-3Z"
      );
      c.fill(bulbPath, "evenodd");
      c.restore();
      break;
    }
  }

  c.restore();
}

function waveOffset(
  theta: number,
  phase: number,
  baseRadius: number,
  fidelity: number,
  effectiveLight: number
): number {
  const deform = 1 - fidelity;
  if (deform <= 0.0001) return 0;
  const motionAmp = 0.28 + 0.72 * effectiveLight;
  const maxAmp = baseRadius * 0.24 * deform * motionAmp;
  const w =
    0.46 * Math.sin(3 * theta - phase * 1.05) +
    0.30 * Math.sin(5 * theta + phase * 1.48 + 1.1) +
    0.18 * Math.sin(2 * theta + phase * 0.68 - 0.5) +
    0.10 * Math.sin(7 * theta - phase * 2.15 + 2.3);
  return maxAmp * w;
}

function computeFlamedHalfWidth(
  theta: number,
  slubPhase: number,
  baseThickness: number,
  slubPct: number,
  baseRadius: number
): number {
  const halfBase = baseThickness * 0.5;
  if (slubPct <= 0.001) return halfBase;
  const organic =
    0.48 * Math.sin(2 * theta + slubPhase * 1.15) +
    0.34 * Math.sin(3 * theta - slubPhase * 1.72 + 0.9) +
    0.18 * Math.sin(5 * theta + slubPhase * 2.35 + 2.1);
  const factor = 1 + slubPct * 0.78 * organic;
  return clamp(halfBase * Math.max(0.26, factor), 0.55, baseRadius * 0.16);
}

export const DeviceLightRing: React.FC<DeviceLightRingProps> = ({
  selectedId,
  device,
  liveLeds,
  fallbackHex = "59BDE9",
  isOff = false,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const targetLedsRef = useRef<Array<[number, number, number]>>([]);
  const categoryRef = useRef<LightRingIconCategory>("deckyrgb");
  const isOffRef = useRef<boolean>(false);

  const iconCategory = resolveDeviceIconCategory(selectedId, device);

  useEffect(() => {
    categoryRef.current = iconCategory;
  }, [iconCategory]);

  useEffect(() => {
    isOffRef.current = Boolean(isOff);
  }, [isOff]);

  useEffect(() => {
    if (isOff) {
      targetLedsRef.current = [[0, 0, 0]];
      return;
    }
    if (liveLeds && liveLeds.length > 0) {
      targetLedsRef.current = liveLeds.map(parseHexColor);
      return;
    }
    targetLedsRef.current = [parseHexColor(fallbackHex)];
  }, [liveLeds, fallbackHex, isOff]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const ringBuffer = document.createElement("canvas");
    const ringBufCtx = ringBuffer.getContext("2d");
    const deviceBuffer = document.createElement("canvas");
    deviceBuffer.width = 256;
    deviceBuffer.height = 256;
    const deviceBufCtx = deviceBuffer.getContext("2d");
    const blurScratchA = document.createElement("canvas");
    const blurScratchACtx = blurScratchA.getContext("2d");
    const blurScratchB = document.createElement("canvas");
    const blurScratchBCtx = blurScratchB.getContext("2d");

    if (!ringBufCtx || !deviceBufCtx || !blurScratchACtx || !blurScratchBCtx) {
      return;
    }

    const supportsCanvasFilter = typeof ctx.filter === "string";
    const supportsConicGradient = typeof ctx.createConicGradient === "function";

    // Reusable typed arrays (zero per-frame heap allocations)
    const ribbonBaseX = new Float32Array(RIBBON_SEGMENTS);
    const ribbonBaseY = new Float32Array(RIBBON_SEGMENTS);
    const ribbonOuterX = new Float32Array(RIBBON_SEGMENTS);
    const ribbonOuterY = new Float32Array(RIBBON_SEGMENTS);
    const ribbonInnerX = new Float32Array(RIBBON_SEGMENTS);
    const ribbonInnerY = new Float32Array(RIBBON_SEGMENTS);

    // Smoothed 36-stop angular RGB ring state
    const curR = new Float32Array(RING_STOPS);
    const curG = new Float32Array(RING_STOPS);
    const curB = new Float32Array(RING_STOPS);
    let initializedColors = false;

    let width = 268;
    let height = 256;
    let dpr = 1;
    let cx = 134;
    let cy = 128;
    let baseRadius = 88;
    let bufSize = 330;
    let bufHalf = 165;

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      width = Math.max(160, Math.floor(rect.width || 268));
      height = Math.max(160, Math.floor(rect.height || 256));
      dpr = clamp(window.devicePixelRatio || 1, 1, 2);

      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);

      cx = width * 0.5;
      cy = height * 0.5;
      // Generous full-square presence while guaranteeing zero bloom/wave clipping on all 4 edges
      baseRadius = clamp(Math.min(width, height) * 0.355, 56, 94);

      bufSize = Math.ceil(baseRadius * 3.8);
      bufHalf = bufSize * 0.5;

      ringBuffer.width = Math.floor(bufSize * dpr);
      ringBuffer.height = Math.floor(bufSize * dpr);
      blurScratchA.width = Math.max(32, Math.floor(bufSize * 0.45));
      blurScratchA.height = Math.max(32, Math.floor(bufSize * 0.45));
      blurScratchB.width = Math.max(16, Math.floor(bufSize * 0.22));
      blurScratchB.height = Math.max(16, Math.floor(bufSize * 0.22));
    };

    resize();
    let resizeObs: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined") {
      resizeObs = new ResizeObserver(() => resize());
      resizeObs.observe(canvas);
    }

    let lastTime = performance.now();
    let wavePhase = 0;
    let slubPhase = 0;
    let dancePhase = 0;
    let renderedCategory: LightRingIconCategory = categoryRef.current;
    let iconPresence = 1.0;
    let switchingTo: LightRingIconCategory | null = null;
    let rafId = 0;
    let unmounted = false;

    drawCategoryIconToBuffer(deviceBufCtx, renderedCategory);

    const sampleStopRgb = (thetaRad: number): [number, number, number] => {
      // Shift by +PI/2 so stop 0 sits at the top (12 o'clock)
      const norm = (((thetaRad + Math.PI * 0.5) % TAU) + TAU) % TAU;
      const fIdx = (norm / TAU) * RING_STOPS;
      const i0 = Math.floor(fIdx) % RING_STOPS;
      const i1 = (i0 + 1) % RING_STOPS;
      const frac = fIdx - Math.floor(fIdx);
      return [
        Math.round(lerp(curR[i0] ?? 0, curR[i1] ?? 0, frac)),
        Math.round(lerp(curG[i0] ?? 0, curG[i1] ?? 0, frac)),
        Math.round(lerp(curB[i0] ?? 0, curB[i1] ?? 0, frac)),
      ];
    };

    const drawDownscaledBloom = (
      drawX: number,
      drawY: number,
      drawSize: number,
      alpha: number,
      compositeOp: GlobalCompositeOperation,
      wide: boolean
    ) => {
      if (alpha <= 0.005) return;
      blurScratchACtx.clearRect(0, 0, blurScratchA.width, blurScratchA.height);
      blurScratchACtx.drawImage(ringBuffer, 0, 0, blurScratchA.width, blurScratchA.height);
      let src: HTMLCanvasElement = blurScratchA;
      if (wide) {
        blurScratchBCtx.clearRect(0, 0, blurScratchB.width, blurScratchB.height);
        blurScratchBCtx.drawImage(blurScratchA, 0, 0, blurScratchB.width, blurScratchB.height);
        src = blurScratchB;
      }
      ctx.save();
      ctx.globalCompositeOperation = compositeOp;
      ctx.globalAlpha = clamp(alpha, 0, 1);
      ctx.imageSmoothingEnabled = true;
      ctx.drawImage(src, drawX, drawY, drawSize, drawSize);
      ctx.restore();
    };

    const drawBloomPass = (
      drawX: number,
      drawY: number,
      drawSize: number,
      blurPx: number,
      neonAlpha: number
    ) => {
      if (neonAlpha <= 0.006) return;
      if (supportsCanvasFilter) {
        ctx.save();
        ctx.globalCompositeOperation = "lighter";
        ctx.globalAlpha = clamp(neonAlpha, 0, 1);
        ctx.filter = `blur(${blurPx.toFixed(1)}px)`;
        ctx.drawImage(ringBuffer, drawX, drawY, drawSize, drawSize);
        ctx.restore();
      } else {
        drawDownscaledBloom(drawX, drawY, drawSize, neonAlpha, "lighter", blurPx >= 14);
      }
    };

    const render = (now: number) => {
      if (unmounted) return;
      try {
        const dt = clamp((now - lastTime) / 1000, 0, 0.05);
        lastTime = now;

        // 1. Sample target live hardware LEDs into 36 angular ring stops with smooth interpolation
        const targetLeds = targetLedsRef.current;
        const n = targetLeds.length || 1;
        const colorSmooth = initializedColors ? 1 - Math.exp(-dt * 16.0) : 1.0;

        let peakSum = 0;
        let avgR = 0;
        let avgG = 0;
        let avgB = 0;

        for (let s = 0; s < RING_STOPS; s++) {
          let tr = 0;
          let tg = 0;
          let tb = 0;
          if (n === 1) {
            [tr, tg, tb] = targetLeds[0] ?? [0, 0, 0];
          } else {
            // Map linear LED strip [0..n-1] smoothly around the closed circle
            const pos = (s / RING_STOPS) * n;
            const i0 = Math.floor(pos) % n;
            const i1 = (i0 + 1) % n;
            const frac = pos - Math.floor(pos);
            const c0 = targetLeds[i0] ?? [0, 0, 0];
            const c1 = targetLeds[i1] ?? [0, 0, 0];
            tr = lerp(c0[0], c1[0], frac);
            tg = lerp(c0[1], c1[1], frac);
            tb = lerp(c0[2], c1[2], frac);
          }

          const nr = lerp(curR[s] ?? 0, tr, colorSmooth);
          const ng = lerp(curG[s] ?? 0, tg, colorSmooth);
          const nb = lerp(curB[s] ?? 0, tb, colorSmooth);
          curR[s] = nr;
          curG[s] = ng;
          curB[s] = nb;

          const m = Math.max(nr, ng, nb) / 255;
          peakSum += m;
          avgR += nr;
          avgG += ng;
          avgB += nb;
        }
        initializedColors = true;

        const effectiveLight = isOffRef.current ? 0 : clamp(peakSum / RING_STOPS, 0, 1);
        const isFrozen = effectiveLight <= 0.006;
        const meanR = Math.round(avgR / RING_STOPS);
        const meanG = Math.round(avgG / RING_STOPS);
        const meanB = Math.round(avgB / RING_STOPS);

        // Smooth icon crossfade when switching devices
        const desiredCat = categoryRef.current;
        if (desiredCat !== renderedCategory && switchingTo !== desiredCat) {
          switchingTo = desiredCat;
        }
        if (switchingTo !== null) {
          iconPresence = Math.max(0, iconPresence - dt * 9.0);
          if (iconPresence <= 0.02) {
            renderedCategory = switchingTo;
            switchingTo = null;
            drawCategoryIconToBuffer(deviceBufCtx, renderedCategory);
          }
        } else if (iconPresence < 1.0) {
          iconPresence = Math.min(1.0, iconPresence + dt * 8.0);
        }

        // Advance organic phases (freezes smoothly when LEDs are physically off)
        if (!isFrozen) {
          wavePhase += dt * (1.28 * WAVE_SPEED + 0.08);
          slubPhase += dt * (0.95 * WAVE_SPEED + 0.06);
          dancePhase += dt * (1.15 * WAVE_SPEED + 0.22);
        }

        // Transparent clear so SteamOS QAM background blends naturally
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, width, height);

        const thickness = clamp(baseRadius * (9.0 / 150.0), 4.0, 6.2);

        // LAYER 1: Subtle faded micro-dot field reactive to waves & live colors (fades to 0 before canvas edge)
        const halfExtent = Math.min(baseRadius * 1.36, Math.min(width, height) * 0.49);
        const step = clamp(Math.round(baseRadius * 0.145), 11, 16);
        const gridCount = Math.floor(halfExtent / step);
        const dotBaseAlpha = isFrozen ? 0.032 : 0.035 + 0.11 * effectiveLight;

        for (let gy = -gridCount; gy <= gridCount; gy++) {
          const dy = gy * step;
          const fadeY = 1 - smoothstep(0.54, 1.0, Math.abs(dy) / halfExtent);
          if (fadeY <= 0.01) continue;

          for (let gx = -gridCount; gx <= gridCount; gx++) {
            const dx = gx * step;
            const fadeX = 1 - smoothstep(0.54, 1.0, Math.abs(dx) / halfExtent);
            const squareFade = fadeX * fadeY;
            if (squareFade <= 0.015) continue;

            const dist = Math.hypot(dx, dy);
            const theta = Math.atan2(dy, dx);
            const waveR = waveOffset(theta, wavePhase, baseRadius, RING_FIDELITY, effectiveLight);
            const radialDisp =
              waveR * 0.26 * Math.exp(-Math.pow((dist - baseRadius) / (baseRadius * 0.72), 2));
            const px = cx + Math.cos(theta) * (dist + radialDisp);
            const py = cy + Math.sin(theta) * (dist + radialDisp);

            const proximity = Math.exp(-Math.pow((dist - baseRadius) / (baseRadius * 0.46), 2));
            const alpha = dotBaseAlpha * squareFade * (0.45 + 0.9 * proximity);
            if (alpha <= 0.008) continue;

            const dotR = 0.72 + 0.55 * proximity;
            if (isFrozen) {
              ctx.fillStyle = `rgba(180, 200, 220, ${alpha.toFixed(3)})`;
            } else {
              const [dr, dg, db] = sampleStopRgb(theta);
              ctx.fillStyle = `rgba(${dr}, ${dg}, ${db}, ${alpha.toFixed(3)})`;
            }
            ctx.beginPath();
            ctx.arc(px, py, dotR, 0, TAU);
            ctx.fill();
          }
        }

        // LAYER 2: Organic closed slub-ribbon ring in offscreen buffer
        ringBufCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ringBufCtx.clearRect(0, 0, bufSize, bufSize);

        for (let i = 0; i < RIBBON_SEGMENTS; i++) {
          const theta = (i / RIBBON_SEGMENTS) * TAU;
          const r = baseRadius + waveOffset(theta, wavePhase, baseRadius, RING_FIDELITY, effectiveLight);
          ribbonBaseX[i] = bufHalf + Math.cos(theta) * r;
          ribbonBaseY[i] = bufHalf + Math.sin(theta) * r;
        }
        for (let i = 0; i < RIBBON_SEGMENTS; i++) {
          const prev = (i - 1 + RIBBON_SEGMENTS) % RIBBON_SEGMENTS;
          const next = (i + 1) % RIBBON_SEGMENTS;
          const bx = ribbonBaseX[i] ?? bufHalf;
          const by = ribbonBaseY[i] ?? bufHalf;
          const tx = (ribbonBaseX[next] ?? bufHalf) - (ribbonBaseX[prev] ?? bufHalf);
          const ty = (ribbonBaseY[next] ?? bufHalf) - (ribbonBaseY[prev] ?? bufHalf);
          const len = Math.hypot(tx, ty) || 1;
          const nx = ty / len;
          const ny = -tx / len;

          const theta = (i / RIBBON_SEGMENTS) * TAU;
          const hw = computeFlamedHalfWidth(theta, slubPhase, thickness, RING_SLUB, baseRadius);
          ribbonOuterX[i] = bx + nx * hw;
          ribbonOuterY[i] = by + ny * hw;
          ribbonInnerX[i] = bx - nx * hw;
          ribbonInnerY[i] = by - ny * hw;
        }

        ringBufCtx.beginPath();
        ringBufCtx.moveTo(ribbonOuterX[0] ?? bufHalf, ribbonOuterY[0] ?? bufHalf);
        for (let i = 1; i < RIBBON_SEGMENTS; i++) {
          ringBufCtx.lineTo(ribbonOuterX[i] ?? bufHalf, ribbonOuterY[i] ?? bufHalf);
        }
        ringBufCtx.closePath();
        ringBufCtx.moveTo(ribbonInnerX[0] ?? bufHalf, ribbonInnerY[0] ?? bufHalf);
        for (let i = RIBBON_SEGMENTS - 1; i >= 0; i--) {
          ringBufCtx.lineTo(ribbonInnerX[i] ?? bufHalf, ribbonInnerY[i] ?? bufHalf);
        }
        ringBufCtx.closePath();

        if (isFrozen) {
          ringBufCtx.fillStyle = "rgba(180, 200, 220, 0.10)";
        } else if (supportsConicGradient) {
          // Start at -PI/2 (12 o'clock) so LED index 0 starts at top and wraps smoothly clockwise
          const grad = ringBufCtx.createConicGradient(-Math.PI * 0.5, bufHalf, bufHalf);
          for (let s = 0; s <= RING_STOPS; s++) {
            const idx = s % RING_STOPS;
            const r = Math.round(curR[idx] ?? 0);
            const g = Math.round(curG[idx] ?? 0);
            const b = Math.round(curB[idx] ?? 0);
            const localLum = Math.max(r, g, b) / 255;
            const stopAlpha = clamp(0.12 + 0.88 * localLum, 0, 1);
            grad.addColorStop(s / RING_STOPS, `rgba(${r}, ${g}, ${b}, ${stopAlpha.toFixed(3)})`);
          }
          ringBufCtx.fillStyle = grad;
        } else {
          ringBufCtx.fillStyle = `rgba(${meanR}, ${meanG}, ${meanB}, ${clamp(0.16 + 0.84 * effectiveLight, 0, 1).toFixed(3)})`;
        }
        ringBufCtx.fill("evenodd");

        const drawX = cx - bufHalf;
        const drawY = cy - bufHalf;

        // LAYER 3: Multi-pass atmospheric bloom + tight neon gas-discharge halo
        if (!isFrozen && effectiveLight > 0.01) {
          const wideBlur = 12 + RING_BLOOM * 10;
          const midBlur = 4.5 + RING_BLOOM * 4.5;
          drawBloomPass(drawX, drawY, bufSize, wideBlur, Math.min(0.56, 0.24 * RING_BLOOM * effectiveLight));
          drawBloomPass(drawX, drawY, bufSize, midBlur, Math.min(0.68, 0.32 * RING_BLOOM * effectiveLight));
          drawBloomPass(drawX, drawY, bufSize, 2.2 + RING_NEON * 2.4, Math.min(0.82, 0.48 * RING_NEON * effectiveLight));
        }

        // Crisp main ribbon
        ctx.drawImage(ringBuffer, drawX, drawY, bufSize, bufSize);

        // Incandescent white neon centerline filament
        if (!isFrozen && effectiveLight > 0.02) {
          const coreAlpha = clamp(0.64 * RING_NEON * effectiveLight, 0, 0.90);
          const coreWidth = clamp(thickness * 0.29, 0.9, 2.2);
          ctx.save();
          ctx.translate(drawX, drawY);
          ctx.globalCompositeOperation = "lighter";
          ctx.beginPath();
          ctx.moveTo(ribbonBaseX[0] ?? bufHalf, ribbonBaseY[0] ?? bufHalf);
          for (let i = 1; i < RIBBON_SEGMENTS; i++) {
            ctx.lineTo(ribbonBaseX[i] ?? bufHalf, ribbonBaseY[i] ?? bufHalf);
          }
          ctx.closePath();
          ctx.strokeStyle = `rgba(255, 255, 255, ${coreAlpha.toFixed(3)})`;
          ctx.lineWidth = coreWidth;
          ctx.lineJoin = "round";
          ctx.stroke();
          ctx.restore();
        }

        // LAYER 4: Ambient radial back-glow + centered crisp white hardware icon
        if (iconPresence > 0.01) {
          const deviceDrawSize = baseRadius * 1.12;
          const offsetX = Math.sin(dancePhase * 0.85) * (baseRadius * 0.045) * DEVICE_DANCE;
          const offsetY = Math.cos(dancePhase * 1.15) * (baseRadius * 0.055) * DEVICE_DANCE;
          const deviceRot = Math.sin(dancePhase * 0.7) * 0.095 * DEVICE_DANCE;
          const deviceScale =
            (1 + Math.sin(dancePhase * 1.35) * 0.045 * DEVICE_DANCE) * (0.88 + 0.12 * iconPresence);
          const deviceX = cx + offsetX;
          const deviceY = cy + offsetY;

          const devGlowStrength = DEVICE_LIGHT * effectiveLight;
          if (!isFrozen && devGlowStrength > 0.006) {
            const glowRadius = Math.max(30, deviceDrawSize * 0.88);
            const grad = ctx.createRadialGradient(
              deviceX,
              deviceY,
              glowRadius * 0.08,
              deviceX,
              deviceY,
              glowRadius
            );
            const [c2r, c2g, c2b] = sampleStopRgb(TAU / 3);
            const innerA = clamp(0.28 * devGlowStrength, 0, 0.55);
            const midA = clamp(0.12 * devGlowStrength, 0, 0.30);
            grad.addColorStop(0, `rgba(${meanR}, ${meanG}, ${meanB}, ${innerA.toFixed(3)})`);
            grad.addColorStop(0.55, `rgba(${c2r}, ${c2g}, ${c2b}, ${midA.toFixed(3)})`);
            grad.addColorStop(1, "rgba(0, 0, 0, 0)");

            ctx.save();
            ctx.globalAlpha = iconPresence;
            ctx.fillStyle = grad;
            ctx.beginPath();
            ctx.arc(deviceX, deviceY, glowRadius, 0, TAU);
            ctx.fill();
            ctx.restore();
          }

          // Redraw clean white hardware icon and apply subtle colored rim tint
          drawCategoryIconToBuffer(deviceBufCtx, renderedCategory);
          if (!isFrozen && devGlowStrength > 0.008) {
            const tintAlpha = clamp(0.32 * devGlowStrength, 0, 0.60);
            const tintGrad = deviceBufCtx.createRadialGradient(128, 128, 22, 128, 128, 122);
            tintGrad.addColorStop(0, "rgba(255, 255, 255, 0)");
            tintGrad.addColorStop(1, `rgba(${meanR}, ${meanG}, ${meanB}, ${tintAlpha.toFixed(3)})`);

            deviceBufCtx.save();
            deviceBufCtx.globalCompositeOperation = "source-atop";
            deviceBufCtx.fillStyle = tintGrad;
            deviceBufCtx.fillRect(0, 0, 256, 256);
            deviceBufCtx.restore();
          }

          ctx.save();
          ctx.globalAlpha = iconPresence;
          ctx.translate(deviceX, deviceY);
          ctx.rotate(deviceRot);
          ctx.scale(deviceScale, deviceScale);
          if (!isFrozen && devGlowStrength > 0.008) {
            const shadowAlpha = clamp(0.36 * devGlowStrength, 0, 0.72);
            ctx.shadowColor = `rgba(${meanR}, ${meanG}, ${meanB}, ${shadowAlpha.toFixed(3)})`;
            ctx.shadowBlur = Math.min(24, Math.round(12 * devGlowStrength + 4));
          }
          ctx.drawImage(
            deviceBuffer,
            -deviceDrawSize * 0.5,
            -deviceDrawSize * 0.5,
            deviceDrawSize,
            deviceDrawSize
          );
          ctx.restore();
        }
      } catch {
        // Isolate rendering errors so QAM UI remains rock-solid
      }

      rafId = requestAnimationFrame(render);
    };

    rafId = requestAnimationFrame(render);

    return () => {
      unmounted = true;
      cancelAnimationFrame(rafId);
      resizeObs?.disconnect();
    };
  }, []);

  return (
    <div
      style={{
        width: "100%",
        height: "256px",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        overflow: "visible",
        margin: "4px 0 6px 0",
        pointerEvents: "none",
      }}
    >
      <canvas
        ref={canvasRef}
        aria-label={device ? device.name : "DeckyRGB"}
        style={{
          width: "100%",
          height: "256px",
          display: "block",
        }}
      />
    </div>
  );
};
