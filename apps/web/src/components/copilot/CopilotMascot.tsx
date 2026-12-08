"use client";

import { useId } from "react";

/**
 * Kitchen Copilot's mascot (5 Dec 2026): a small standing robot drawn as
 * layered SVG. Radial gradients, specular highlights and soft glows give
 * it volume; CSS keyframes give it an idle life (a gentle bounce, blinking,
 * swaying arms and a weight shift between the legs). It waves on hover and
 * looks up happily while the chat panel is open. Purely decorative: the
 * launcher button around it carries the label and keyboard behaviour.
 * prefers-reduced-motion stops every animation.
 */
export default function CopilotMascot({ active = false }: { active?: boolean }) {
  // Gradient and filter ids must be unique on the page.
  const id = `kcm${useId().replace(/[^a-zA-Z0-9]/g, "")}`;
  const url = (name: string) => `url(#${id}-${name})`;

  return (
    <span className="mascot" data-active={active || undefined} aria-hidden="true">
      <svg viewBox="0 0 120 150" width="100%" height="100%" focusable="false">
        <defs>
          {/* Pearl-white shell: lit from the top left, silver at the edges. */}
          <radialGradient id={`${id}-shell`} cx="36%" cy="26%" r="80%">
            <stop offset="0%" stopColor="#ffffff" />
            <stop offset="55%" stopColor="#eef2f7" />
            <stop offset="85%" stopColor="#cfd8e3" />
            <stop offset="100%" stopColor="#aab7c6" />
          </radialGradient>
          <linearGradient id={`${id}-silver`} x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="#8d9bad" />
            <stop offset="45%" stopColor="#e2e8f0" />
            <stop offset="100%" stopColor="#8d9bad" />
          </linearGradient>
          <linearGradient id={`${id}-visor`} x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#24324a" />
            <stop offset="100%" stopColor="#0b1220" />
          </linearGradient>
          <radialGradient id={`${id}-eye`} cx="45%" cy="40%" r="65%">
            <stop offset="0%" stopColor="#e0f7ff" />
            <stop offset="45%" stopColor="#5cc8ff" />
            <stop offset="100%" stopColor="#1d7fe0" />
          </radialGradient>
          <radialGradient id={`${id}-belly`} cx="50%" cy="35%" r="75%">
            <stop offset="0%" stopColor="#eaf6ff" />
            <stop offset="100%" stopColor="#8fcdfb" />
          </radialGradient>
          <radialGradient id={`${id}-bulb`} cx="40%" cy="35%" r="70%">
            <stop offset="0%" stopColor="#ffffff" />
            <stop offset="50%" stopColor="#8ee0ff" />
            <stop offset="100%" stopColor="#2f9bff" />
          </radialGradient>
          <radialGradient id={`${id}-shadow`} cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#0f172a" stopOpacity="0.32" />
            <stop offset="100%" stopColor="#0f172a" stopOpacity="0" />
          </radialGradient>
          <filter id={`${id}-glow`} x="-60%" y="-60%" width="220%" height="220%">
            <feGaussianBlur stdDeviation="1.8" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
          <filter id={`${id}-soft`} x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="1.2" />
          </filter>
        </defs>

        {/* Floating shadow: shrinks as the robot rises. */}
        <ellipse className="shadow" cx="60" cy="143" rx="27" ry="5.5" fill={url("shadow")} />

        <g className="bot">
          {/* Legs and feet */}
          <g className="leg leg-left">
            <rect x="45" y="104" width="11" height="22" rx="5.5" fill={url("silver")} />
            <path d="M37 129 q0 -9 11 -9 q11 0 11 9 q0 3 -3 3 h-16 q-3 0 -3 -3z" fill={url("shell")} />
            <rect x="37.5" y="129.5" width="21" height="3" rx="1.5" fill="#5aa9ec" />
          </g>
          <g className="leg leg-right">
            <rect x="64" y="104" width="11" height="22" rx="5.5" fill={url("silver")} />
            <path d="M61 129 q0 -9 11 -9 q11 0 11 9 q0 3 -3 3 h-16 q-3 0 -3 -3z" fill={url("shell")} />
            <rect x="61.5" y="129.5" width="21" height="3" rx="1.5" fill="#5aa9ec" />
          </g>

          {/* Arms (behind the torso at the shoulder) */}
          <g className="arm arm-left">
            <rect x="31" y="80" width="10" height="21" rx="5" fill={url("silver")} />
            <circle cx="36" cy="103" r="6.8" fill={url("shell")} />
            <circle cx="34" cy="101" r="2" fill="#ffffff" opacity="0.9" />
          </g>
          <g className="arm arm-right">
            <rect x="79" y="80" width="10" height="21" rx="5" fill={url("silver")} />
            <circle cx="84" cy="103" r="6.8" fill={url("shell")} />
            <circle cx="82" cy="101" r="2" fill="#ffffff" opacity="0.9" />
          </g>

          {/* Torso */}
          <rect x="37" y="73" width="46" height="40" rx="19" fill={url("shell")} />
          <rect x="48" y="83" width="24" height="18" rx="8" fill={url("belly")} stroke="#a9d6fb" strokeWidth="0.8" />
          <circle className="core" cx="60" cy="92" r="3.6" fill={url("bulb")} filter={url("glow")} />
          <ellipse cx="50" cy="79" rx="8" ry="2.6" fill="#ffffff" opacity="0.8" />

          {/* Neck */}
          <rect x="53" y="67" width="14" height="9" rx="3.5" fill={url("silver")} />

          {/* Head, ears, antenna and face move together */}
          <g className="head">
            <rect x="58.5" y="9" width="3" height="15" rx="1.5" fill={url("silver")} />
            <ellipse cx="60" cy="23.5" rx="6.5" ry="2.6" fill={url("silver")} />
            <circle className="bulb" cx="60" cy="8.5" r="5.2" fill={url("bulb")} filter={url("glow")} />

            <ellipse cx="22.5" cy="48" rx="6.5" ry="10" fill={url("silver")} />
            <ellipse cx="21" cy="48" rx="2.6" ry="5" fill="#5aa9ec" />
            <ellipse cx="97.5" cy="48" rx="6.5" ry="10" fill={url("silver")} />
            <ellipse cx="99" cy="48" rx="2.6" ry="5" fill="#5aa9ec" />

            <rect x="24" y="22" width="72" height="52" rx="25" fill={url("shell")} />
            <ellipse cx="42" cy="30" rx="13" ry="4.5" fill="#ffffff" opacity="0.85" transform="rotate(-14 42 30)" />

            <rect x="32" y="32" width="56" height="34" rx="16.5" fill={url("visor")} />
            <path d="M40 36 q20 -4 40 0" stroke="#ffffff" strokeOpacity="0.16" strokeWidth="3" strokeLinecap="round" fill="none" />

            <ellipse cx="40" cy="58" rx="4.4" ry="2.4" fill="#ff9ccf" opacity="0.55" filter={url("soft")} />
            <ellipse cx="80" cy="58" rx="4.4" ry="2.4" fill="#ff9ccf" opacity="0.55" filter={url("soft")} />

            <g className="eyes">
              <g className="eye">
                <ellipse cx="47.5" cy="47" rx="6.6" ry="8" fill={url("eye")} filter={url("glow")} />
                <circle cx="49.6" cy="43.8" r="2.2" fill="#ffffff" />
                <circle cx="45.4" cy="50.2" r="1" fill="#ffffff" opacity="0.8" />
              </g>
              <g className="eye">
                <ellipse cx="72.5" cy="47" rx="6.6" ry="8" fill={url("eye")} filter={url("glow")} />
                <circle cx="74.6" cy="43.8" r="2.2" fill="#ffffff" />
                <circle cx="70.4" cy="50.2" r="1" fill="#ffffff" opacity="0.8" />
              </g>
            </g>
            <path className="smile" d="M53.5 57.5 q6.5 5.5 13 0" stroke="#7dd3fc" strokeWidth="2.4" strokeLinecap="round" fill="none" />
          </g>
        </g>
      </svg>

      <style jsx>{`
        .mascot {
          display: block;
          width: 100%;
          height: 100%;
          filter: drop-shadow(0 6px 8px rgb(15 23 42 / 0.16));
        }
        .mascot :global(.bot),
        .mascot :global(.shadow),
        .mascot :global(.leg),
        .mascot :global(.arm),
        .mascot :global(.head),
        .mascot :global(.eye),
        .mascot :global(.bulb),
        .mascot :global(.core),
        .mascot :global(.smile) {
          transform-box: fill-box;
        }
        .mascot :global(.bot) {
          transform-origin: 50% 100%;
          animation: kcm-bounce 2.8s ease-in-out infinite;
        }
        .mascot :global(.shadow) {
          transform-origin: 50% 50%;
          animation: kcm-shadow 2.8s ease-in-out infinite;
        }
        .mascot :global(.head) {
          transform-origin: 50% 100%;
          animation: kcm-tilt 5.6s ease-in-out infinite;
        }
        .mascot :global(.eye) {
          transform-origin: 50% 50%;
          animation: kcm-blink 4.8s ease-in-out infinite;
        }
        .mascot :global(.bulb) {
          transform-origin: 50% 50%;
          animation: kcm-pulse 2.2s ease-in-out infinite;
        }
        .mascot :global(.core) {
          animation: kcm-core 2.2s ease-in-out infinite;
        }
        .mascot :global(.arm) {
          transform-origin: 50% 6%;
        }
        .mascot :global(.arm-left) {
          animation: kcm-arm-left 2.8s ease-in-out infinite;
        }
        .mascot :global(.arm-right) {
          animation: kcm-arm-right 2.8s ease-in-out infinite;
        }
        .mascot :global(.leg) {
          transform-origin: 50% 0%;
        }
        .mascot :global(.leg-left) {
          animation: kcm-leg-left 2.8s ease-in-out infinite;
        }
        .mascot :global(.leg-right) {
          animation: kcm-leg-right 2.8s ease-in-out infinite;
        }
        .mascot :global(.smile) {
          transform-origin: 50% 0%;
          transition: transform 200ms ease;
        }

        /* A wave hello on hover or keyboard focus of the launcher. */
        :global(button:hover) > .mascot :global(.arm-right),
        :global(button:focus-visible) > .mascot :global(.arm-right) {
          animation: kcm-wave 0.9s ease-in-out infinite;
        }
        :global(button:hover) > .mascot :global(.smile),
        :global(button:focus-visible) > .mascot :global(.smile),
        .mascot[data-active] :global(.smile) {
          transform: scale(1.18, 1.35);
        }
        /* Chat open: looks up toward the panel, a little livelier. */
        .mascot[data-active] :global(.head) {
          animation: kcm-look 2.8s ease-in-out infinite;
        }

        @keyframes kcm-bounce {
          0%, 100% { transform: translateY(0) scale(1, 1); }
          45% { transform: translateY(-3.5px) scale(0.99, 1.01); }
          90% { transform: translateY(0.4px) scale(1.01, 0.99); }
        }
        @keyframes kcm-shadow {
          0%, 100% { transform: scaleX(1); opacity: 1; }
          45% { transform: scaleX(0.82); opacity: 0.65; }
        }
        @keyframes kcm-tilt {
          0%, 100% { transform: rotate(0deg); }
          30% { transform: rotate(-2.5deg); }
          65% { transform: rotate(2deg); }
        }
        @keyframes kcm-look {
          0%, 100% { transform: rotate(-4deg) translateY(-1px); }
          50% { transform: rotate(-6deg) translateY(-2px); }
        }
        @keyframes kcm-blink {
          0%, 90%, 100% { transform: scaleY(1); }
          93% { transform: scaleY(0.1); }
          96% { transform: scaleY(1); }
        }
        @keyframes kcm-pulse {
          0%, 100% { transform: scale(1); opacity: 0.9; }
          50% { transform: scale(1.12); opacity: 1; }
        }
        @keyframes kcm-core {
          0%, 100% { opacity: 0.75; }
          50% { opacity: 1; }
        }
        @keyframes kcm-arm-left {
          0%, 100% { transform: rotate(8deg); }
          50% { transform: rotate(-4deg); }
        }
        @keyframes kcm-arm-right {
          0%, 100% { transform: rotate(-8deg); }
          50% { transform: rotate(4deg); }
        }
        @keyframes kcm-wave {
          0%, 100% { transform: rotate(-95deg); }
          50% { transform: rotate(-125deg); }
        }
        @keyframes kcm-leg-left {
          0%, 100% { transform: rotate(0deg); }
          50% { transform: rotate(2.5deg); }
        }
        @keyframes kcm-leg-right {
          0%, 100% { transform: rotate(0deg); }
          50% { transform: rotate(-2.5deg); }
        }

        @media (prefers-reduced-motion: reduce) {
          .mascot :global(*) {
            animation: none !important;
            transition: none !important;
          }
        }
      `}</style>
    </span>
  );
}
