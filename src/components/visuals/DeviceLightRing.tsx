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
  | "steam_machine"
  | "rog_ally"
  | "legion_go"
  | "msi_claw"
  | "stick_left"
  | "stick_right"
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
const RING_BLOOM = 0.48;
const RING_NEON = 0.95;
const DEVICE_DANCE = 0.09;
const DEVICE_LIGHT = 0.34;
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
    case "steam_machine":
      return "steam_machine";
    case "rog_ally":
      return "rog_ally";
    case "legion_go":
      return "legion_go";
    case "msi_claw":
      return "msi_claw";
    case "stick_left":
      return "stick_left";
    case "stick_right":
      return "stick_right";
    default:
      break;
  }

  // Name-based heuristic fallback for controllers reporting generic "accessory" / "virtual"
  if (/(left\s*stick|stick\s*izquierdo|lstick|stick_left)/.test(rawName)) {
    return "stick_left";
  }
  if (/(right\s*stick|stick\s*derecho|rstick|stick_right)/.test(rawName)) {
    return "stick_right";
  }
  if (/(steam\s*machine|valve.*bar|fremont)/.test(rawName)) {
    return "steam_machine";
  }
  if (/(rog\s*(xbox\s*)?ally|rc71|rc72|rc73)/.test(rawName)) {
    return "rog_ally";
  }
  if (/(legion\s*go|83e1|83l3|83n0)/.test(rawName)) {
    return "legion_go";
  }
  if (/(msi\s*claw|\bclaw\s*[78]?\b|a2vm)/.test(rawName)) {
    return "msi_claw";
  }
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

function drawFanBlades(
  c: CanvasRenderingContext2D,
  cx: number,
  cy: number,
  outerR: number,
  hubR: number,
  bladeCount: number,
  rotationOffset = 0
): void {
  for (let i = 0; i < bladeCount; i++) {
    const a = (i / bladeCount) * TAU - Math.PI * 0.25 + rotationOffset;
    c.save();
    c.translate(cx, cy);
    c.rotate(a);
    c.beginPath();
    c.moveTo(hubR * 0.35, -hubR * 0.85);
    c.bezierCurveTo(
      outerR * 0.45,
      -outerR * 0.72,
      outerR * 0.92,
      -outerR * 0.38,
      outerR * 0.96,
      outerR * 0.1
    );
    c.bezierCurveTo(
      outerR * 0.65,
      outerR * 0.26,
      outerR * 0.32,
      outerR * 0.08,
      hubR * 0.6,
      hubR * 0.45
    );
    c.closePath();
    c.fill();
    c.restore();
  }
  c.beginPath();
  c.arc(cx, cy, hubR, 0, TAU);
  c.fill();
}

/**
 * Draws a crisp, solid-white front-view hardware icon into a 256x256 offscreen buffer
 * using destination-out cutouts with refined geometric proportions.
 */
function drawCategoryIconToBuffer(
  c: CanvasRenderingContext2D,
  category: LightRingIconCategory,
  fanAngle = 0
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
    case "ram": {
      // Sleek DIMM module with side latch notches, 4 tall IC chips, and split bottom pins
      fillRoundedRect(c, 6, 19.5, 52, 22, 2.5);
      // Bottom gold-finger contact teeth (split left & right around key notch)
      [8.5, 13, 17.5, 22, 26.5, 34.5, 39, 43.5, 48, 52.5].forEach((x) =>
        fillRoundedRect(c, x, 41, 2.6, 4.5, 0.6)
      );
      cutStart();
      // Left & right latch notches
      c.beginPath();
      c.arc(6, 30.5, 2.6, 0, TAU);
      c.arc(58, 30.5, 2.6, 0, TAU);
      c.fill();
      // Center bottom key notch
      fillRoundedRect(c, 30.5, 39.2, 2.8, 3.5, 1);
      // 4 crisp DRAM IC chip cutouts
      [10.5, 21.3, 34.7, 45.5].forEach((x) => fillRoundedRect(c, x, 24, 8, 12.5, 1.4));
      break;
    }

    case "motherboard": {
      // Main PCB body
      fillRoundedRect(c, 12, 10, 41, 44, 3.8);
      // Left protruding rear I/O ports
      fillRoundedRect(c, 9.5, 15, 3, 5.5, 1);
      fillRoundedRect(c, 9.5, 22.5, 3, 7, 1);
      cutStart();
      // Top-left I/O shield seam
      fillRoundedRect(c, 14.5, 14, 4.5, 15, 1.2);
      // Center-upper CPU socket cavity with fine perimeter pin notches
      fillRoundedRect(c, 22.5, 15, 13, 13, 1.8);
      // Socket perimeter pin ticks (top, bottom, left, right)
      [24.8, 28.1, 31.4].forEach((px) => {
        c.fillRect(px, 12.8, 1.6, 2.2);
        c.fillRect(px, 28, 1.6, 2.2);
      });
      [17.3, 20.6, 23.9].forEach((py) => {
        c.fillRect(20.3, py, 2.2, 1.6);
        c.fillRect(35.5, py, 2.2, 1.6);
      });
      // Dual vertical RAM slots on right
      fillRoundedRect(c, 41, 14, 2.8, 17, 0.9);
      fillRoundedRect(c, 46.2, 14, 2.8, 17, 0.9);
      // 3 horizontal PCIe slots bottom-left
      fillRoundedRect(c, 16, 36, 20, 2.8, 1);
      fillRoundedRect(c, 16, 41.2, 20, 2.8, 1);
      fillRoundedRect(c, 16, 46.4, 13, 2.6, 1);
      // Chipset heatsink bottom-right
      fillRoundedRect(c, 40.5, 37, 8.5, 10, 1.6);
      solidStart();
      // Inner CPU silicon die
      fillRoundedRect(c, 25.5, 18, 7, 7, 1.2);
      break;
    }

    case "gpu": {
      // Rear L-shaped PCI I/O bracket
      fillRoundedRect(c, 3.5, 15.5, 6.5, 3, 1);
      fillRoundedRect(c, 7, 15.5, 3.2, 32, 1);
      // Main dual-fan shroud
      fillRoundedRect(c, 10, 19, 48.5, 22.5, 3.6);
      // Bottom PCIe gold-finger connector tab
      fillRoundedRect(c, 14.5, 41.2, 18.5, 3.8, 1);
      cutStart();
      // Dual circular fan cutouts
      c.beginPath();
      c.arc(23, 30.2, 8.2, 0, TAU);
      c.fill();
      c.beginPath();
      c.arc(45, 30.2, 8.2, 0, TAU);
      c.fill();
      // Small PCIe key notch
      c.fillRect(19.5, 42.6, 1.8, 2.8);
      solidStart();
      // Detailed curved fan blades + hub inside both fans (animated smoothly)
      drawFanBlades(c, 23, 30.2, 7.3, 2.3, 6, fanAngle);
      drawFanBlades(c, 45, 30.2, 7.3, 2.3, 6, fanAngle);
      break;
    }

    case "cooler": {
      // Clean ARGB square fan housing
      fillRoundedRect(c, 10, 10, 44, 44, 6);
      cutStart();
      // 4 corner mounting screw holes
      (
        [
          [15, 15],
          [49, 15],
          [15, 49],
          [49, 49],
        ] as const
      ).forEach(([sx, sy]) => {
        c.beginPath();
        c.arc(sx, sy, 2.1, 0, TAU);
        c.fill();
      });
      // Circular fan frame aperture
      c.beginPath();
      c.arc(32, 32, 18.2, 0, TAU);
      c.fill();
      solidStart();
      // 5 bold sweeping fan blades + center hub (animated smoothly)
      drawFanBlades(c, 32, 32, 16.8, 4.6, 5, fanAngle);
      break;
    }

    case "ledstrip": {
      // Left & right solder-pad connector teeth (3 per side)
      [27, 31.1, 35.2].forEach((y) => {
        fillRoundedRect(c, 3.8, y, 4.8, 1.8, 0.7);
        fillRoundedRect(c, 55.4, y, 4.8, 1.8, 0.7);
      });
      // Main flexible ARGB strip body
      fillRoundedRect(c, 8, 24.5, 48, 15, 2.2);
      cutStart();
      // 5 crisp square SMD LED package cavities
      [11, 20, 29, 38, 47].forEach((x) => fillRoundedRect(c, x, 28, 6.2, 8, 1.2));
      solidStart();
      // Centered square LED diode cores
      [12.5, 21.5, 30.5, 39.5, 48.5].forEach((x) => fillRoundedRect(c, x, 30.1, 3.2, 3.8, 0.7));
      break;
    }

    case "keyboard": {
      // Clean compact mechanical keyboard
      fillRoundedRect(c, 5, 20, 54, 24, 4.2);
      cutStart();
      // Row 1: 6 neat keys
      [9.5, 17, 24.5, 32, 39.5, 47].forEach((x, idx) =>
        fillRoundedRect(c, x, 24.2, idx === 5 ? 7.5 : 5.6, 4.1, 1)
      );
      // Row 2: 6 keys
      [9.5, 18.2, 25.7, 33.2, 40.7, 48.2].forEach((x, idx) =>
        fillRoundedRect(c, x, 30, idx === 0 ? 6.8 : idx === 5 ? 6.3 : 5.6, 4.1, 1)
      );
      // Row 3: modifier + wide spacebar + arrows/modifiers
      fillRoundedRect(c, 9.5, 35.8, 6.8, 4.1, 1);
      fillRoundedRect(c, 18.2, 35.8, 22.8, 4.1, 1);
      fillRoundedRect(c, 42.9, 35.8, 5.2, 4.1, 1);
      fillRoundedRect(c, 49.6, 35.8, 4.9, 4.1, 1);
      break;
    }

    case "mouse": {
      // Sculpted ergonomic gaming mouse silhouette (curved waist + rounded palm)
      c.beginPath();
      c.moveTo(32, 8);
      c.bezierCurveTo(43.5, 8, 46.5, 15.5, 45.8, 26);
      c.bezierCurveTo(45.2, 33.5, 47.2, 41.5, 45.2, 48.5);
      c.bezierCurveTo(43.2, 54.5, 38.2, 56.5, 32, 56.5);
      c.bezierCurveTo(25.8, 56.5, 20.8, 54.5, 18.8, 48.5);
      c.bezierCurveTo(16.8, 41.5, 18.8, 33.5, 18.2, 26);
      c.bezierCurveTo(17.5, 15.5, 20.5, 8, 32, 8);
      c.closePath();
      c.fill();
      cutStart();
      // Vertical left/right button split seam
      c.fillRect(31.1, 7.5, 1.8, 19);
      // Tall rounded scroll wheel cavity
      fillRoundedRect(c, 29.1, 13.5, 5.8, 11.2, 2.9);
      solidStart();
      // Slim white scroll wheel core inside cavity
      fillRoundedRect(c, 31.0, 15.8, 2.0, 6.6, 1);
      break;
    }

    case "mousemat": {
      // S-curved USB cable emerging from top-left controller box
      c.lineWidth = 2.0;
      c.lineCap = "round";
      c.beginPath();
      c.moveTo(19, 20);
      c.bezierCurveTo(19, 13.5, 28, 15.5, 33, 12.2);
      c.bezierCurveTo(35.5, 10.6, 36.5, 9.5, 37.5, 8.8);
      c.stroke();
      // Small USB RGB controller module on top-left edge
      fillRoundedRect(c, 14.5, 19.2, 9, 4.4, 1.4);
      // Outer glowing border of wide RGB deskmat
      fillRoundedRect(c, 7.5, 22.2, 49, 27.5, 4.5);
      cutStart();
      // Thin dark border groove
      fillRoundedRect(c, 9.8, 24.5, 44.4, 22.9, 2.8);
      solidStart();
      // Smooth inner deskmat surface
      fillRoundedRect(c, 11.6, 26.3, 40.8, 19.3, 2);
      break;
    }

    case "headset": {
      // Smooth outer headband arch
      c.lineWidth = 4.6;
      c.lineCap = "round";
      c.beginPath();
      c.moveTo(13.5, 35);
      c.lineTo(13.5, 31);
      c.arc(32, 31, 18.5, Math.PI, 0, false);
      c.lineTo(50.5, 35);
      c.stroke();
      // Subtle inner headband comfort strap
      c.lineWidth = 1.6;
      c.beginPath();
      c.arc(32, 31.5, 14.5, Math.PI * 1.15, Math.PI * 1.85, false);
      c.stroke();
      // Ergonomic oval earcups
      fillRoundedRect(c, 8.5, 31, 10.5, 19.5, 5.2);
      fillRoundedRect(c, 45, 31, 10.5, 19.5, 5.2);
      cutStart();
      // Ear cushion seam slots
      fillRoundedRect(c, 15.2, 34.2, 1.8, 13.2, 0.9);
      fillRoundedRect(c, 47.0, 34.2, 1.8, 13.2, 0.9);
      break;
    }

    case "speaker": {
      // Twin studio monitor enclosures
      fillRoundedRect(c, 10, 11, 19.5, 42, 3.6);
      fillRoundedRect(c, 34.5, 11, 19.5, 42, 3.6);
      cutStart();
      // Top tweeters & large lower woofer cavities
      (
        [
          [19.75, 21, 3.5],
          [44.25, 21, 3.5],
          [19.75, 38.5, 7.0],
          [44.25, 38.5, 7.0],
        ] as const
      ).forEach(([cxC, cyC, rad]) => {
        c.beginPath();
        c.arc(cxC, cyC, rad, 0, TAU);
        c.fill();
      });
      solidStart();
      // Tweeter domes & woofer cone rings
      (
        [
          [19.75, 21, 1.4],
          [44.25, 21, 1.4],
          [19.75, 38.5, 4.7],
          [44.25, 38.5, 4.7],
        ] as const
      ).forEach(([cxC, cyC, rad]) => {
        c.beginPath();
        c.arc(cxC, cyC, rad, 0, TAU);
        c.fill();
      });
      cutStart();
      // Inner woofer dustcap cutouts
      (
        [
          [19.75, 38.5, 2.2],
          [44.25, 38.5, 2.2],
        ] as const
      ).forEach(([cxC, cyC, rad]) => {
        c.beginPath();
        c.arc(cxC, cyC, rad, 0, TAU);
        c.fill();
      });
      break;
    }

    case "microphone": {
      // Rounded studio condenser capsule
      fillRoundedRect(c, 23, 7.5, 18, 28, 9);
      // U-shaped cradle yoke
      c.lineWidth = 3.2;
      c.lineCap = "round";
      c.beginPath();
      c.arc(32, 26, 13.5, 0.08 * Math.PI, 0.92 * Math.PI);
      c.stroke();
      // Vertical stand stem
      fillRoundedRect(c, 30.2, 39, 3.6, 11.5, 1);
      // Gently curved studio desktop base
      c.beginPath();
      c.moveTo(20, 54.5);
      c.quadraticCurveTo(32, 48.5, 44, 54.5);
      c.lineTo(44, 55.8);
      c.lineTo(20, 55.8);
      c.closePath();
      c.fill();
      fillRoundedRect(c, 20, 51.5, 24, 4.2, 2.1);
      cutStart();
      // Split left & right horizontal grille slots (preserving clean center spine)
      [13.5, 18.8, 24.1].forEach((y) => {
        fillRoundedRect(c, 22, y, 7.5, 2.1, 1);
        fillRoundedRect(c, 34.5, y, 7.5, 2.1, 1);
      });
      break;
    }

    case "case": {
      // Sleek vertical PC mid-tower chassis with bottom feet
      fillRoundedRect(c, 19.5, 8.5, 25, 44.5, 3.4);
      fillRoundedRect(c, 21.5, 52.5, 4.5, 3, 1);
      fillRoundedRect(c, 38, 52.5, 4.5, 3, 1);
      cutStart();
      // Crisp recessed front-panel bezel outline
      fillRoundedRect(c, 22, 11.2, 20, 39, 2);
      solidStart();
      fillRoundedRect(c, 23.6, 12.8, 16.8, 35.8, 1.4);
      cutStart();
      // Top ODD / front I/O slot
      fillRoundedRect(c, 25.5, 15.8, 13, 2.2, 1);
      // Power button dot + indicator bar
      c.beginPath();
      c.arc(27.5, 21.6, 1.8, 0, TAU);
      c.fill();
      fillRoundedRect(c, 31.2, 20.6, 7.3, 2.0, 1);
      // Clean horizontal intake grille vents
      fillRoundedRect(c, 25.5, 35.5, 13, 2.1, 1);
      fillRoundedRect(c, 25.5, 39.8, 13, 2.1, 1);
      fillRoundedRect(c, 25.5, 44.1, 13, 2.1, 1);
      break;
    }

    case "gamepad": {
      // Modern ergonomic dual-grip controller silhouette (smooth cubic Beziers)
      c.beginPath();
      c.moveTo(21, 18.5);
      c.bezierCurveTo(25, 17.5, 39, 17.5, 43, 18.5);
      c.bezierCurveTo(50.5, 20.5, 55.5, 29, 57, 39.5);
      c.bezierCurveTo(58, 45.5, 54.5, 48.5, 50.5, 47.5);
      c.bezierCurveTo(46.5, 46.5, 43.5, 42.5, 40.5, 39.5);
      c.bezierCurveTo(37.5, 37.5, 26.5, 37.5, 23.5, 39.5);
      c.bezierCurveTo(20.5, 42.5, 17.5, 46.5, 13.5, 47.5);
      c.bezierCurveTo(9.5, 48.5, 6, 45.5, 7, 39.5);
      c.bezierCurveTo(8.5, 29, 13.5, 20.5, 21, 18.5);
      c.closePath();
      c.fill();
      cutStart();
      // Left D-pad cross
      fillRoundedRect(c, 19.2, 24.5, 3.1, 10, 1.1);
      fillRoundedRect(c, 15.8, 28, 10, 3.1, 1.1);
      // Right 4 diamond face buttons
      (
        [
          [43.2, 25.5],
          [43.2, 33.5],
          [39.2, 29.5],
          [47.2, 29.5],
        ] as const
      ).forEach(([bx, by]) => {
        c.beginPath();
        c.arc(bx, by, 2.0, 0, TAU);
        c.fill();
      });
      break;
    }

    case "storage": {
      // Classic M.2 NVMe SSD card with left screw notch and right M-key connector teeth
      fillRoundedRect(c, 7.5, 20.5, 48.5, 23, 2.4);
      cutStart();
      // Left semicircular mounting screw notch
      c.beginPath();
      c.arc(7.5, 32, 3.4, 0, TAU);
      c.fill();
      // Square controller IC & rectangular NAND flash IC
      fillRoundedRect(c, 14.5, 25, 10, 14, 1.4);
      fillRoundedRect(c, 28, 25, 16.5, 14, 1.4);
      // Right M.2 gold-finger pin grooves + M-key slot
      [22.8, 26.2, 29.6, 36.2, 39.6].forEach((y) => fillRoundedRect(c, 50.5, y, 6, 1.7, 0.5));
      fillRoundedRect(c, 49.5, 32.2, 7, 2.6, 0.8);
      break;
    }

    case "steam_machine": {
      // Valve Steam Machine: iconic minimalist compact cube with full-width lower front LED bar
      fillRoundedRect(c, 11, 10, 42, 41, 3.8);
      // Subtle recessed base foot shadow strip
      fillRoundedRect(c, 15, 51, 34, 2.8, 1.2);
      cutStart();
      // Minimalist horizontal top bezel split line
      fillRoundedRect(c, 14, 15.5, 36, 1.8, 0.9);
      // Iconic wide horizontal 17-LED light bar channel across the lower front face
      fillRoundedRect(c, 14.5, 38.5, 35, 6.2, 3.1);
      // Tiny power LED accent above right side of bar
      c.beginPath();
      c.arc(46.5, 32.5, 1.6, 0, TAU);
      c.fill();
      // Subtle Valve minimalist square center emblem / vent line
      fillRoundedRect(c, 26, 23.5, 12, 2.0, 1.0);
      solidStart();
      // Crisp glowing LED diffuser strip inside the lower channel
      fillRoundedRect(c, 17, 40.3, 30, 2.6, 1.3);
      break;
    }

    case "rog_ally": {
      // ASUS ROG Ally / Ally X / Xbox Ally: unmistakable sharp angular chamfered ROG polygon silhouette
      c.beginPath();
      c.moveTo(11, 18);
      c.lineTo(53, 18);
      c.lineTo(59.5, 24.5);
      c.lineTo(59.5, 38.5);
      c.lineTo(54.5, 46.5);
      c.lineTo(45.5, 46.5);
      c.lineTo(42.5, 43.8);
      c.lineTo(21.5, 43.8);
      c.lineTo(18.5, 46.5);
      c.lineTo(9.5, 46.5);
      c.lineTo(4.5, 38.5);
      c.lineTo(4.5, 24.5);
      c.closePath();
      c.fill();
      cutStart();
      // Tight 16:9 widescreen display
      fillRoundedRect(c, 19.2, 21.0, 25.6, 17.5, 1.5);
      // Signature ROG diagonal flanking micro-buttons beside screen
      fillRoundedRect(c, 16.0, 22.8, 1.8, 3.6, 0.7);
      fillRoundedRect(c, 46.2, 22.8, 1.8, 3.6, 0.7);
      // Left upper RGB thumbstick ring + lower circular disc D-pad
      c.beginPath();
      c.arc(10.8, 27.5, 3.7, 0, TAU);
      c.fill();
      c.beginPath();
      c.arc(13.2, 37.8, 3.3, 0, TAU);
      c.fill();
      // Right upper ABXY buttons + lower RGB thumbstick ring
      (
        [
          [53.0, 24.5],
          [53.0, 30.1],
          [50.2, 27.3],
          [55.8, 27.3],
        ] as const
      ).forEach(([bx, by]) => {
        c.beginPath();
        c.arc(bx, by, 1.35, 0, TAU);
        c.fill();
      });
      c.beginPath();
      c.arc(50.8, 37.8, 3.7, 0, TAU);
      c.fill();
      solidStart();
      // Crisp stick caps inside both RGB rings + cross inside disc D-pad
      c.beginPath();
      c.arc(10.8, 27.5, 1.75, 0, TAU);
      c.arc(50.8, 37.8, 1.75, 0, TAU);
      c.fill();
      fillRoundedRect(c, 12.4, 35.4, 1.6, 4.8, 0.5);
      fillRoundedRect(c, 10.8, 37.0, 4.8, 1.6, 0.5);
      break;
    }

    case "legion_go": {
      // Lenovo Legion Go / Go S / Go 2: tall 8.8" tablet display + boxy detachable TrueStrike controllers
      // Left detachable TrueStrike controller
      fillRoundedRect(c, 4.5, 15.5, 11.2, 33, 3.6);
      // Tall rectangular center tablet screen chassis
      fillRoundedRect(c, 17.5, 15.5, 29, 33, 2.0);
      // Right detachable TrueStrike controller
      fillRoundedRect(c, 48.3, 15.5, 11.2, 33, 3.6);
      cutStart();
      // Massive tall edge-to-edge 8.8" screen
      fillRoundedRect(c, 19.6, 17.6, 24.8, 28.8, 1.2);
      // Left controller: upper thumbstick ring + lower D-pad
      c.beginPath();
      c.arc(10.1, 23.8, 3.2, 0, TAU);
      c.fill();
      fillRoundedRect(c, 9.2, 31.2, 1.8, 6.0, 0.6);
      fillRoundedRect(c, 7.1, 33.3, 6.0, 1.8, 0.6);
      // Right controller: upper ABXY + middle thumbstick ring + signature square touchpad below!
      (
        [
          [53.9, 20.8],
          [53.9, 25.4],
          [51.6, 23.1],
          [56.2, 23.1],
        ] as const
      ).forEach(([bx, by]) => {
        c.beginPath();
        c.arc(bx, by, 1.2, 0, TAU);
        c.fill();
      });
      c.beginPath();
      c.arc(53.9, 31.8, 3.2, 0, TAU);
      c.fill();
      // Signature Legion Go square touchpad
      fillRoundedRect(c, 50.8, 38.2, 6.2, 6.2, 1.1);
      solidStart();
      c.beginPath();
      c.arc(10.1, 23.8, 1.5, 0, TAU);
      c.arc(53.9, 31.8, 1.5, 0, TAU);
      c.fill();
      break;
    }

    case "msi_claw": {
      // MSI Claw / Claw 7 AI+ / Claw 8 AI+: deep sculpted ergonomic pistol grips + prominent RGB stick & ABXY rings
      c.beginPath();
      c.moveTo(15, 16.5);
      c.lineTo(49, 16.5);
      // Sculpted shoulder curve into deeply flared ergonomic right grip
      c.bezierCurveTo(58, 16.5, 60.5, 23, 59.8, 34);
      c.bezierCurveTo(59.2, 43.5, 55.8, 50.5, 49.5, 49.5);
      c.bezierCurveTo(45.5, 48.8, 43.5, 43.8, 41.2, 41.8);
      // Concave underside arch below screen
      c.lineTo(22.8, 41.8);
      c.bezierCurveTo(20.5, 43.8, 18.5, 48.8, 14.5, 49.5);
      c.bezierCurveTo(8.2, 50.5, 4.8, 43.5, 4.2, 34);
      c.bezierCurveTo(3.5, 23, 6, 16.5, 15, 16.5);
      c.closePath();
      c.fill();
      cutStart();
      // Wide screen
      fillRoundedRect(c, 20.5, 20.2, 23, 17.5, 2.0);
      // Signature top shoulder claw vent slits
      fillRoundedRect(c, 24, 17.6, 5.5, 1.3, 0.6);
      fillRoundedRect(c, 34.5, 17.6, 5.5, 1.3, 0.6);
      // Left prominent circular RGB stick ring + lower D-pad
      c.beginPath();
      c.arc(12.0, 26.8, 4.1, 0, TAU);
      c.fill();
      fillRoundedRect(c, 13.0, 34.8, 2.1, 6.2, 0.7);
      fillRoundedRect(c, 11.0, 36.9, 6.2, 2.1, 0.7);
      // Signature MSI Claw illuminated circular ring around ABXY cluster + lower right RGB stick ring
      c.beginPath();
      c.arc(52.0, 26.6, 4.2, 0, TAU);
      c.fill();
      c.beginPath();
      c.arc(50.2, 37.8, 4.1, 0, TAU);
      c.fill();
      solidStart();
      // Stick caps inside both large RGB rings
      c.beginPath();
      c.arc(12.0, 26.8, 1.9, 0, TAU);
      c.arc(50.2, 37.8, 1.9, 0, TAU);
      c.fill();
      // 4 crisp white ABXY dots inside the illuminated ABXY ring
      (
        [
          [52.0, 24.4],
          [52.0, 28.8],
          [49.8, 26.6],
          [54.2, 26.6],
        ] as const
      ).forEach(([bx, by]) => {
        c.beginPath();
        c.arc(bx, by, 1.0, 0, TAU);
        c.fill();
      });
      break;
    }

    case "stick_left":
    case "stick_right": {
      // Crisp top-down analog thumbstick cap with outer grip rim + bold centered L or R cutout
      c.beginPath();
      c.arc(32, 32, 22, 0, TAU);
      c.fill();
      cutStart();
      // Outer concave grip channel ring
      c.lineWidth = 2.6;
      c.beginPath();
      c.arc(32, 32, 16.2, 0, TAU);
      c.stroke();
      // Crisp bold geometric L or R emblem centered on the thumbstick cap
      if (category === "stick_left") {
        fillRoundedRect(c, 26.2, 23.0, 3.8, 17.5, 1.1);
        fillRoundedRect(c, 26.2, 36.7, 12.2, 3.8, 1.1);
      } else {
        // R vertical stem
        fillRoundedRect(c, 25.5, 23.0, 3.6, 17.5, 1.0);
        // R upper loop
        c.lineWidth = 3.5;
        c.lineCap = "round";
        c.lineJoin = "round";
        c.beginPath();
        c.moveTo(27.5, 24.8);
        c.lineTo(34.2, 24.8);
        c.arc(34.2, 28.6, 3.8, -Math.PI * 0.5, Math.PI * 0.5, false);
        c.lineTo(27.5, 32.4);
        c.stroke();
        // R diagonal leg
        c.beginPath();
        c.moveTo(32.5, 32.4);
        c.lineTo(38.0, 39.2);
        c.stroke();
      }
      break;
    }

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
  motionFactor: number
): number {
  const deform = 1 - fidelity;
  if (deform <= 0.0001 || motionFactor <= 0.0005) return 0;
  // Smoothly approaches 0.0 when RGB is turned off so the ring settles into a PERFECT circle
  const maxAmp = baseRadius * 0.24 * deform * motionFactor;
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
  const factor = 1 + slubPct * 0.85 * organic;
  return clamp(halfBase * Math.max(0.22, factor), 0.55, baseRadius * 0.18);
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
    let height = 244;
    let dpr = 1;
    let cx = 134;
    let cy = 122;
    let baseRadius = 88;
    let bufSize = 330;
    let bufHalf = 165;

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      width = Math.max(160, Math.floor(rect.width || 268));
      height = Math.max(160, Math.floor(rect.height || 244));
      dpr = clamp(window.devicePixelRatio || 1, 1, 2);

      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);

      cx = width * 0.5;
      cy = height * 0.5;
      // Generous full-square presence while guaranteeing zero bloom/wave clipping on all 4 edges
      baseRadius = clamp(Math.min(width, height) * 0.365, 56, 92);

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
    let fanAngle = 0;
    let stickOffsetX = 0;
    let stickOffsetY = 0;
    let smoothLight = isOffRef.current ? 0.0 : 1.0;
    let smoothContrast = 0.0;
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

        // 1. Sample target live hardware LEDs into 36 angular ring stops with crisp smooth interpolation
        const targetLeds = targetLedsRef.current;
        const n = targetLeds.length || 1;
        // Snappy tracking preserves fast comets (Chase, Chase Fade, Cyclop) without smearing peaks
        const colorSmooth = initializedColors ? 1 - Math.exp(-dt * 28.0) : 1.0;

        let peakSum = 0;
        let maxStopLum = 0;
        let avgR = 0;
        let avgG = 0;
        let avgB = 0;

        for (let s = 0; s < RING_STOPS; s++) {
          let tr = 0;
          let tg = 0;
          let tb = 0;
          if (!isOffRef.current) {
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
          }

          const nr = lerp(curR[s] ?? 0, tr, colorSmooth);
          const ng = lerp(curG[s] ?? 0, tg, colorSmooth);
          const nb = lerp(curB[s] ?? 0, tb, colorSmooth);
          curR[s] = nr;
          curG[s] = ng;
          curB[s] = nb;

          const m = Math.max(nr, ng, nb) / 255;
          peakSum += m;
          if (m > maxStopLum) maxStopLum = m;
          avgR += nr;
          avgG += ng;
          avgB += nb;
        }
        initializedColors = true;

        const meanRf = avgR / RING_STOPS;
        const meanGf = avgG / RING_STOPS;
        const meanBf = avgB / RING_STOPS;
        const meanR = Math.round(meanRf);
        const meanG = Math.round(meanGf);
        const meanB = Math.round(meanBf);
        const avgStopLum = clamp(peakSum / RING_STOPS, 0, 1);

        // Use PEAK stop luminance (not average!) so sparse comet effects (Chase, Chase Fade,
        // Cyclop, low-% Download Bar) stay vivid and never wash out into the gray off-state,
        // while turning all LEDs off still glides smoothly into a PERFECT circle.
        const targetLight = isOffRef.current ? 0 : clamp(maxStopLum, 0, 1);
        smoothLight = lerp(smoothLight, targetLight, 1 - Math.exp(-dt * 6.5));
        if (targetLight <= 0.001 && smoothLight < 0.004) smoothLight = 0;

        // Compute spatial RGB contrast across the ring:
        // - 0 when off or uniform single color (flamé disappears completely)
        // - Intensifies strongly with chromatic / brightness contrast across LEDs
        let sumSqDist = 0;
        let maxPairDist = 0;
        for (let s = 0; s < RING_STOPS; s++) {
          const dr = (curR[s] ?? 0) - meanRf;
          const dg = (curG[s] ?? 0) - meanGf;
          const db = (curB[s] ?? 0) - meanBf;
          sumSqDist += dr * dr + dg * dg + db * db;
          const opp = (s + (RING_STOPS >> 1)) % RING_STOPS;
          const pr = (curR[s] ?? 0) - (curR[opp] ?? 0);
          const pg = (curG[s] ?? 0) - (curG[opp] ?? 0);
          const pb = (curB[s] ?? 0) - (curB[opp] ?? 0);
          const pd = Math.sqrt(pr * pr + pg * pg + pb * pb) / 441.67;
          if (pd > maxPairDist) maxPairDist = pd;
        }
        const rmsDist = Math.sqrt(sumSqDist / RING_STOPS) / 255;
        const rawContrast = clamp((rmsDist * 1.9 + maxPairDist * 0.65) * smoothLight, 0, 1);
        smoothContrast = lerp(smoothContrast, rawContrast, 1 - Math.exp(-dt * 5.5));
        if (smoothLight <= 0.004 && smoothContrast < 0.004) smoothContrast = 0;

        const effectiveSlub = smoothLight <= 0.004 ? 0 : clamp(smoothContrast * 1.4, 0, 1.35);
        const isFullyOff = smoothLight <= 0.004;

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

        // Advance organic phases smoothly in proportion to light level
        if (smoothLight > 0.002) {
          const speedScale = 0.25 + 0.75 * smoothLight;
          wavePhase += dt * (1.28 * WAVE_SPEED + 0.08) * speedScale;
          slubPhase += dt * (0.95 * WAVE_SPEED + 0.06) * speedScale;
          dancePhase += dt * (1.15 * WAVE_SPEED + 0.22) * speedScale;
        }

        // Smooth continuous fan rotation for GPU & Cooler/Fan icons
        if (renderedCategory === "gpu" || renderedCategory === "cooler") {
          const fanSpeed = isFullyOff ? 0.6 : 1.6 + 2.2 * smoothLight;
          fanAngle = (fanAngle + dt * fanSpeed) % TAU;
        }

        // Live damped analog thumbstick tracking (any connected gamepad) for Left Stick & Right Stick
        let targetStickX = 0;
        let targetStickY = 0;
        if (renderedCategory === "stick_left" || renderedCategory === "stick_right") {
          try {
            const pads = typeof navigator !== "undefined" && navigator.getGamepads ? navigator.getGamepads() : [];
            const axX = renderedCategory === "stick_left" ? 0 : 2;
            const axY = renderedCategory === "stick_left" ? 1 : 3;
            for (let p = 0; p < pads.length; p++) {
              const pad = pads[p];
              if (!pad || !pad.connected || !pad.axes) continue;
              const rawX = pad.axes[axX] ?? 0;
              const rawY = pad.axes[axY] ?? 0;
              const mag = Math.hypot(rawX, rawY);
              if (mag > 0.12) {
                const clampedMag = clamp((mag - 0.12) / 0.88, 0, 1);
                targetStickX = (rawX / mag) * clampedMag;
                targetStickY = (rawY / mag) * clampedMag;
                break;
              }
            }
          } catch {
            // Gamepad API unavailable in headless environment
          }
        }
        // Slow, weighted damped follow so the stick moves smoothly without touching the RGB ring line
        const stickFollow = 1 - Math.exp(-dt * 4.0);
        stickOffsetX = lerp(stickOffsetX, targetStickX, stickFollow);
        stickOffsetY = lerp(stickOffsetY, targetStickY, stickFollow);
        if (Math.abs(stickOffsetX) < 0.002 && targetStickX === 0) stickOffsetX = 0;
        if (Math.abs(stickOffsetY) < 0.002 && targetStickY === 0) stickOffsetY = 0;

        // Transparent clear so SteamOS QAM background blends naturally
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, width, height);

        const thickness = clamp(baseRadius * (9.0 / 150.0), 4.0, 6.2);

        // LAYER 1: Luminous micro-dot matrix reactive to ring wave & live colors
        const halfExtent = Math.min(baseRadius * 1.38, Math.min(width, height) * 0.49);
        const step = clamp(Math.round(baseRadius * 0.145), 11, 16);
        const gridCount = Math.floor(halfExtent / step);

        ctx.save();
        for (let gy = -gridCount; gy <= gridCount; gy++) {
          const dy = gy * step;
          const fadeY = 1 - smoothstep(0.56, 1.0, Math.abs(dy) / halfExtent);
          if (fadeY <= 0.01) continue;

          for (let gx = -gridCount; gx <= gridCount; gx++) {
            const dx = gx * step;
            const fadeX = 1 - smoothstep(0.56, 1.0, Math.abs(dx) / halfExtent);
            const squareFade = fadeX * fadeY;
            if (squareFade <= 0.015) continue;

            const dist = Math.hypot(dx, dy);
            const theta = Math.atan2(dy, dx);
            const waveR = waveOffset(theta, wavePhase, baseRadius, RING_FIDELITY, smoothLight);
            const radialDisp =
              waveR * 0.30 * Math.exp(-Math.pow((dist - baseRadius) / (baseRadius * 0.72), 2));
            const px = cx + Math.cos(theta) * (dist + radialDisp);
            const py = cy + Math.sin(theta) * (dist + radialDisp);

            const proximity = Math.exp(-Math.pow((dist - baseRadius) / (baseRadius * 0.50), 2));
            const [sr, sg, sb] = isFullyOff ? [0, 0, 0] : sampleStopRgb(theta);
            const localLum = Math.max(sr, sg, sb) / 255;
            // Dots NEVER disappear into black: they stay cleanly visible in neutral gray when
            // dark/off and smoothly transition into the live RGB color when illuminated.
            const colorMix = isFullyOff ? 0 : clamp(localLum * smoothLight, 0, 1);
            const localBaseAlpha = 0.095 + 0.32 * colorMix;
            const alpha = clamp(localBaseAlpha * squareFade * (0.50 + 1.10 * proximity), 0, 0.88);
            if (alpha <= 0.01) continue;

            const dotR = 0.95 + 1.05 * proximity * (0.45 + 0.55 * colorMix);
            const lift = 0.28 * proximity * colorMix;
            const dr = Math.round(lerp(195, lerp(sr, 255, lift), colorMix));
            const dg = Math.round(lerp(215, lerp(sg, 255, lift), colorMix));
            const db = Math.round(lerp(238, lerp(sb, 255, lift), colorMix));
            ctx.globalCompositeOperation = colorMix > 0.25 && proximity > 0.35 ? "lighter" : "source-over";
            ctx.fillStyle = `rgba(${dr}, ${dg}, ${db}, ${alpha.toFixed(3)})`;
            ctx.beginPath();
            ctx.arc(px, py, dotR, 0, TAU);
            ctx.fill();
          }
        }
        ctx.restore();

        // LAYER 2: Organic closed slub-ribbon ring in offscreen buffer
        // Relaxes smoothly into a PERFECT circle (wave=0, slub=0) when RGB turns off
        ringBufCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ringBufCtx.clearRect(0, 0, bufSize, bufSize);

        for (let i = 0; i < RIBBON_SEGMENTS; i++) {
          const theta = (i / RIBBON_SEGMENTS) * TAU;
          const r = baseRadius + waveOffset(theta, wavePhase, baseRadius, RING_FIDELITY, smoothLight);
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
          const hw = computeFlamedHalfWidth(theta, slubPhase, thickness, effectiveSlub, baseRadius);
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

        if (isFullyOff) {
          // Crisp, serene neutral circular ring perfectly framing the icon when RGB is off
          ringBufCtx.fillStyle = "rgba(195, 212, 232, 0.24)";
        } else if (supportsConicGradient) {
          const grad = ringBufCtx.createConicGradient(-Math.PI * 0.5, bufHalf, bufHalf);
          const idleMix = clamp(1 - smoothLight * 1.4, 0, 1);
          for (let s = 0; s <= RING_STOPS; s++) {
            const idx = s % RING_STOPS;
            const r = Math.round(lerp(curR[idx] ?? 0, 195, idleMix));
            const g = Math.round(lerp(curG[idx] ?? 0, 212, idleMix));
            const b = Math.round(lerp(curB[idx] ?? 0, 232, idleMix));
            const localLum = Math.max(curR[idx] ?? 0, curG[idx] ?? 0, curB[idx] ?? 0) / 255;
            const stopAlpha = clamp(lerp(0.14 + 0.86 * localLum, 0.24, idleMix), 0, 1);
            grad.addColorStop(s / RING_STOPS, `rgba(${r}, ${g}, ${b}, ${stopAlpha.toFixed(3)})`);
          }
          ringBufCtx.fillStyle = grad;
        } else {
          ringBufCtx.fillStyle = `rgba(${meanR}, ${meanG}, ${meanB}, ${clamp(0.20 + 0.80 * smoothLight, 0, 1).toFixed(3)})`;
        }
        ringBufCtx.fill("evenodd");

        const drawX = cx - bufHalf;
        const drawY = cy - bufHalf;

        // LAYER 3: Multi-pass atmospheric bloom + tight neon gas-discharge halo
        if (!isFullyOff && smoothLight > 0.01) {
          const wideBlur = 12 + RING_BLOOM * 10;
          const midBlur = 4.5 + RING_BLOOM * 4.5;
          drawBloomPass(drawX, drawY, bufSize, wideBlur, Math.min(0.58, 0.24 * RING_BLOOM * smoothLight));
          drawBloomPass(drawX, drawY, bufSize, midBlur, Math.min(0.70, 0.34 * RING_BLOOM * smoothLight));
          drawBloomPass(drawX, drawY, bufSize, 2.2 + RING_NEON * 2.4, Math.min(0.84, 0.50 * RING_NEON * smoothLight));
        }

        // Crisp main ribbon
        ctx.drawImage(ringBuffer, drawX, drawY, bufSize, bufSize);

        // Incandescent white neon centerline filament (scaled by average fill so sparse comets keep crisp contrast)
        if (!isFullyOff && smoothLight > 0.02) {
          const coreAlpha = clamp(0.64 * RING_NEON * smoothLight * (0.22 + 0.78 * avgStopLum), 0, 0.90);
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
          const isStickIcon = renderedCategory === "stick_left" || renderedCategory === "stick_right";
          const deviceDrawSize = baseRadius * 1.12;
          // Smoothly ease dance motion back to exact center when RGB is off
          const danceAmp = DEVICE_DANCE * smoothLight * (isStickIcon ? 0.35 : 1.0);
          // Safe circular travel radius guarantees the stick cap NEVER touches the RGB ring line
          const maxStickTravel = baseRadius * 0.24;
          const stickDx = isStickIcon ? stickOffsetX * maxStickTravel : 0;
          const stickDy = isStickIcon ? stickOffsetY * maxStickTravel : 0;
          const offsetX = Math.sin(dancePhase * 0.85) * (baseRadius * 0.045) * danceAmp + stickDx;
          const offsetY = Math.cos(dancePhase * 1.15) * (baseRadius * 0.055) * danceAmp + stickDy;
          const deviceRot = Math.sin(dancePhase * 0.7) * 0.095 * danceAmp;
          const deviceScale =
            (1 + Math.sin(dancePhase * 1.35) * 0.045 * danceAmp) * (0.88 + 0.12 * iconPresence);
          const deviceX = cx + offsetX;
          const deviceY = cy + offsetY;

          const devGlowStrength = DEVICE_LIGHT * smoothLight;
          if (!isFullyOff && devGlowStrength > 0.006) {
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

          // Redraw clean white hardware icon (with live fan rotation for GPU & Cooler) and apply subtle rim tint
          drawCategoryIconToBuffer(deviceBufCtx, renderedCategory, fanAngle);
          if (!isFullyOff && devGlowStrength > 0.008) {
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
          if (!isFullyOff && devGlowStrength > 0.008) {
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
        height: "244px",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        overflow: "visible",
        margin: "0",
        pointerEvents: "none",
      }}
    >
      <canvas
        ref={canvasRef}
        aria-label={device ? device.name : "DeckyRGB"}
        style={{
          width: "100%",
          height: "244px",
          display: "block",
        }}
      />
    </div>
  );
};
