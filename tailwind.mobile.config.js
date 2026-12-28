/** @type {import('tailwindcss').Config} */
/*
 * Mobile home (375px-first) design tokens.
 * Prefix `hm-` keeps every utility isolated from the existing app.css
 * (which uses Tailwind classes without a prefix on every other page).
 */
const token = (name) => `rgb(var(--hm-${name}) / <alpha-value>)`;

const colorTokens = [
  'success',
  'on-success',
  'warning',
  'on-warning',
  'accent-cobalt',
  'accent-emerald',
  'accent-violet',
  'accent-amber',
  'accent-crimson',
  'light-primary',
  'light-on-primary',
  'light-primary-container',
  'light-on-primary-container',
  'light-secondary',
  'light-on-secondary',
  'light-secondary-container',
  'light-on-secondary-container',
  'light-tertiary',
  'light-on-tertiary',
  'light-tertiary-container',
  'light-on-tertiary-container',
  'light-error',
  'light-on-error',
  'light-error-container',
  'light-on-error-container',
  'light-background',
  'light-on-background',
  'light-surface',
  'light-surface-dim',
  'light-surface-bright',
  'light-surface-container-lowest',
  'light-surface-container-low',
  'light-surface-container',
  'light-surface-container-high',
  'light-surface-container-highest',
  'light-on-surface',
  'light-on-surface-variant',
  'light-outline',
  'light-outline-variant',
  'light-inverse-surface',
  'light-inverse-on-surface',
];

const colors = {};
for (const name of colorTokens) {
  colors[name] = token(name);
}

module.exports = {
  prefix: 'hm-',
  content: [
    './core/templates/core/_dashboard_mobile.html',
    './core/templates/core/dashboard.html',
    './core/templates/core/_customer_report_mobile.html',
    './static/js/customer-report-mobile.js',
  ],
  theme: {
    extend: {
      colors,
      borderRadius: {
        sm: '6px',
        DEFAULT: '10px',
        md: '14px',
        lg: '20px',
        xl: '24px',
        full: '9999px',
      },
      spacing: {
        xs: '4px',
        sm: '8px',
        md: '12px',
        lg: '16px',
        xl: '24px',
        '2xl': '32px',
        '3xl': '48px',
      },
      fontFamily: {
        display: ['"Hanken Grotesk"', 'sans-serif'],
        headline: ['"Hanken Grotesk"', 'sans-serif'],
        title: ['"Hanken Grotesk"', 'sans-serif'],
        body: ['"Hanken Grotesk"', 'sans-serif'],
        label: ['"Hanken Grotesk"', 'sans-serif'],
        mono: ['"PT Mono"', 'monospace'],
      },
      fontSize: {
        'display-lg': ['36px', { lineHeight: '42px', letterSpacing: '-0.75px', fontWeight: '700' }],
        'display-lg-mobile': ['26px', { lineHeight: '32px', letterSpacing: '-0.5px', fontWeight: '700' }],
        'headline-lg': ['28px', { lineHeight: '34px', letterSpacing: '-0.5px', fontWeight: '700' }],
        'headline-md': ['22px', { lineHeight: '28px', letterSpacing: '-0.25px', fontWeight: '700' }],
        'title-lg': ['18px', { lineHeight: '24px', letterSpacing: '-0.15px', fontWeight: '700' }],
        'title-md': ['16px', { lineHeight: '22px', letterSpacing: '0px', fontWeight: '700' }],
        'body-lg': ['15px', { lineHeight: '22px', letterSpacing: '0px', fontWeight: '400' }],
        'body-md': ['14px', { lineHeight: '20px', letterSpacing: '0px', fontWeight: '400' }],
        'label-lg': ['14px', { lineHeight: '20px', letterSpacing: '0px', fontWeight: '600' }],
        'label-md': ['12px', { lineHeight: '16px', letterSpacing: '0.2px', fontWeight: '600' }],
        'label-sm': ['12px', { lineHeight: '14px', letterSpacing: '0.3px', fontWeight: '600' }],
        'mono-label': ['12px', { lineHeight: '16px', letterSpacing: '0.8px', fontWeight: '700' }],
        'mono-value': ['13px', { lineHeight: '18px', letterSpacing: '0px', fontWeight: '400' }],
      },
      transitionDuration: {
        'state-change': '150ms',
        'card-lift': '180ms',
        'surface-enter': '240ms',
      },
      transitionDelay: {
        'state-change': '0ms',
        'card-lift': '0ms',
        'surface-enter': '0ms',
      },
      transitionTimingFunction: {
        'state-change': 'cubic-bezier(0.2, 0, 0, 1)',
        'card-lift': 'cubic-bezier(0.2, 0.8, 0.2, 1)',
        'surface-enter': 'cubic-bezier(0.2, 0, 0, 1)',
      },
    },
  },
  plugins: [],
};
