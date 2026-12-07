import { useId } from "react";

export function LoginHeroIllustration() {
  const glowId = `login-aura-${useId().replace(/:/g, "")}`;
  return (
    <svg
      viewBox="0 0 540 420"
      width="540"
      height="420"
      role="img"
      aria-label="Clinical supply illustration showing medicine carton, apothecary bottle, capsules, verification shield, and connected facility network pathways"
      style={{
        width: "100%",
        height: "auto",
        maxWidth: "490px",
        display: "block",
      }}
    >
      <defs>
        <radialGradient id={glowId} cx="50%" cy="50%" r="50%">
          <stop
            offset="0%"
            stopColor="var(--login-accent-warm)"
            stopOpacity="0.30"
          />
          <stop
            offset="55%"
            stopColor="var(--login-accent)"
            stopOpacity="0.16"
          />
          <stop
            offset="100%"
            stopColor="var(--login-bg-deep)"
            stopOpacity="0"
          />
        </radialGradient>
      </defs>

      {/* Subtle ambient aura */}
      <circle cx="270" cy="215" r="196" fill={`url(#${glowId})`} />

      {/* Organic dark-aubergine backdrop shapes */}
      <path
        d="M66 238 C46 146 118 76 226 68 C344 58 468 122 478 214 C488 308 386 368 258 358 C132 348 86 330 66 238 Z"
        fill="var(--login-accent)"
        fillOpacity="0.10"
      />
      <path
        d="M112 288 C100 228 158 172 246 164 C346 154 432 204 422 272 C412 340 124 348 112 288 Z"
        fill="var(--login-accent-warm)"
        fillOpacity="0.09"
      />

      {/* Connected facility pathways & node markers */}
      <path
        d="M84 146 C158 92 268 78 394 124"
        fill="none"
        stroke="var(--login-accent)"
        strokeOpacity="0.55"
        strokeWidth="2"
        strokeDasharray="6 6"
      />
      <path
        d="M96 312 C192 346 336 332 456 266"
        fill="none"
        stroke="var(--login-rose)"
        strokeOpacity="0.52"
        strokeWidth="2"
        strokeDasharray="5 6"
      />
      <path
        d="M394 124 C450 158 474 206 456 266"
        fill="none"
        stroke="var(--login-accent-warm)"
        strokeOpacity="0.50"
        strokeWidth="2"
      />
      <circle
        cx="84"
        cy="146"
        r="10"
        fill="var(--login-bg-mid)"
        stroke="var(--login-accent)"
        strokeWidth="2.5"
      />
      <circle cx="84" cy="146" r="3.5" fill="var(--login-accent)" />
      <circle
        cx="394"
        cy="124"
        r="11"
        fill="var(--login-bg-mid)"
        stroke="var(--login-accent-warm)"
        strokeWidth="2.5"
      />
      <circle cx="394" cy="124" r="4" fill="var(--login-accent-warm)" />
      <circle
        cx="456"
        cy="266"
        r="10"
        fill="var(--login-bg-mid)"
        stroke="var(--login-rose)"
        strokeWidth="2.5"
      />
      <circle cx="456" cy="266" r="3.5" fill="var(--login-rose)" />
      <circle
        cx="96"
        cy="312"
        r="9"
        fill="var(--login-bg-mid)"
        stroke="var(--login-healthy)"
        strokeWidth="2.5"
      />
      <circle cx="96" cy="312" r="3.5" fill="var(--login-healthy)" />

      {/* Medicine Carton (Hero Package Left-Center) */}
      <g transform="translate(132, 134)">
        <rect
          x="0"
          y="24"
          width="148"
          height="156"
          rx="18"
          fill="var(--surface-card)"
          stroke="var(--login-accent)"
          strokeWidth="2"
        />
        <rect
          x="0"
          y="24"
          width="148"
          height="32"
          rx="14"
          fill="var(--login-accent)"
          fillOpacity="0.28"
        />
        <rect
          x="18"
          y="4"
          width="112"
          height="22"
          rx="8"
          fill="var(--login-accent-warm)"
          fillOpacity="0.88"
        />
        {/* Medical Cross on Carton */}
        <rect
          x="64"
          y="72"
          width="20"
          height="54"
          rx="4"
          fill="var(--accent)"
        />
        <rect
          x="47"
          y="89"
          width="54"
          height="20"
          rx="4"
          fill="var(--accent)"
        />
        {/* Clean dosage reference rules */}
        <rect
          x="24"
          y="142"
          width="76"
          height="8"
          rx="4"
          fill="var(--ink-muted)"
          fillOpacity="0.45"
        />
        <rect
          x="24"
          y="156"
          width="52"
          height="7"
          rx="3.5"
          fill="var(--ink-muted)"
          fillOpacity="0.32"
        />
      </g>

      {/* Small Medicine Bottle (Right Foreground) */}
      <g transform="translate(292, 168)">
        <rect
          x="22"
          y="0"
          width="64"
          height="20"
          rx="6"
          fill="var(--login-saffron)"
        />
        <rect
          x="10"
          y="22"
          width="88"
          height="122"
          rx="20"
          fill="var(--login-accent-warm)"
          fillOpacity="0.92"
          stroke="var(--surface-opaque)"
          strokeWidth="2"
        />
        <rect
          x="18"
          y="48"
          width="72"
          height="62"
          rx="10"
          fill="var(--surface-opaque)"
        />
        <rect
          x="28"
          y="62"
          width="52"
          height="8"
          rx="4"
          fill="var(--accent)"
          fillOpacity="0.72"
        />
        <rect
          x="28"
          y="78"
          width="38"
          height="6"
          rx="3"
          fill="var(--ink-muted)"
          fillOpacity="0.45"
        />
        <rect
          x="28"
          y="90"
          width="46"
          height="6"
          rx="3"
          fill="var(--ink-muted)"
          fillOpacity="0.35"
        />
      </g>

      {/* Two-Tone Capsules (Bottom Foreground) */}
      <g transform="translate(206, 294) rotate(-18)">
        <rect
          x="0"
          y="0"
          width="56"
          height="24"
          rx="12"
          fill="var(--surface-opaque)"
        />
        <path d="M28 0 H44 A12 12 0 0 1 44 24 H28 Z" fill="var(--login-rose)" />
      </g>
      <g transform="translate(284, 316) rotate(12)">
        <rect
          x="0"
          y="0"
          width="52"
          height="22"
          rx="11"
          fill="var(--surface-opaque)"
        />
        <path d="M26 0 H41 A11 11 0 0 1 41 22 H26 Z" fill="var(--accent)" />
      </g>
      <g transform="translate(154, 326) rotate(8)">
        <rect
          x="0"
          y="0"
          width="44"
          height="19"
          rx="9.5"
          fill="var(--surface-opaque)"
        />
        <path
          d="M22 0 H34.5 A9.5 9.5 0 0 1 34.5 19 H22 Z"
          fill="var(--login-accent-warm)"
        />
      </g>

      {/* Healthcare Verification Shield */}
      <g transform="translate(232, 92)">
        <path
          d="M42 4 L78 18 V44 C78 68 62 84 42 92 C22 84 6 68 6 44 V18 Z"
          fill="var(--login-bg-plum)"
          stroke="var(--login-healthy)"
          strokeWidth="3"
        />
        <path
          d="M27 46 L37 56 L58 34"
          fill="none"
          stroke="var(--login-healthy)"
          strokeWidth="4.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </g>
    </svg>
  );
}
