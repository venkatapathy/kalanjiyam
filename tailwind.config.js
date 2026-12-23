module.exports = {
  content: [
    './kalanjiyam/static/js/*.js',
    './kalanjiyam/templates/**/*.html',
    './kalanjiyam/utils/parse_alignment.py',
    './kalanjiyam/utils/xml.py',
    './kalanjiyam/views/proofing/main.py',
    './kalanjiyam/static/js/proofer.js',
  ],
  safelist: [
      // Used by Flask-admin internally -- include it explicitly
      "pagination",
      // Custom height classes used in proofing interface
      "h-[90vh]",
      // Arbitrary value classes that might be used
      "h-[90vh]",
      "grid-cols-6",
      "grid-cols-8", 
      "grid-cols-10",
      "w-48",
      "w-60",
      "w-80",
  ],
  theme: {
    extend: {
      colors: {
        // BharatGen semantic tokens backed by :root CSS custom properties in kalanjiyam/static/css/style.css
        'primary': 'rgb(var(--color-primary-rgb) / <alpha-value>)',
        'primary-hover': 'rgb(var(--color-primary-hover-rgb) / <alpha-value>)',
        'primary-deep': 'rgb(var(--color-primary-deep-rgb) / <alpha-value>)',
        'royalblue': 'rgb(var(--color-primary-rgb) / <alpha-value>)',
        'neel': 'rgb(var(--color-primary-rgb) / <alpha-value>)',
        'neel-deep': 'rgb(var(--color-primary-deep-rgb) / <alpha-value>)',
        'kesar': 'rgb(var(--color-kesar-rgb) / <alpha-value>)',
        'kesar-ink': 'rgb(var(--color-kesar-ink-rgb) / <alpha-value>)',
        'kesar-title': 'rgb(var(--color-kesar-title-rgb) / <alpha-value>)',
        'ink': 'var(--color-text-primary)',
        'charcoal': 'var(--color-text-heading)',
        'muted': 'var(--color-text-muted)',
        'line': 'var(--color-surface-border)',
        'ground': 'var(--color-surface)',
        'sky-soft': 'rgb(var(--color-surface-soft-rgb) / <alpha-value>)',
        'surface-sky': 'rgb(var(--color-surface-sky-rgb) / <alpha-value>)',
        'surface-tan': 'var(--color-surface-tan)',
        'surface-peach': 'var(--color-surface-peach)',
        'surface-leaf': 'var(--color-surface-leaf)',
        'surface-stone': 'var(--color-surface-stone)',
        'label-brown': 'var(--color-label-brown)',
        'peacock-primary': 'rgb(var(--color-peacock-primary-rgb) / <alpha-value>)',
        'peacock-secondary': 'rgb(var(--color-peacock-secondary-rgb) / <alpha-value>)',
        'peacock-accent': 'rgb(var(--color-peacock-accent-rgb) / <alpha-value>)',
        'peacock-emerald': 'rgb(var(--color-peacock-emerald-rgb) / <alpha-value>)',
        'peacock-gold': 'rgb(var(--color-peacock-gold-rgb) / <alpha-value>)',
      },
    },
  },
  plugins: [
    require('@tailwindcss/typography')({
      className: 'tw-prose',
    }),
  ]
}
