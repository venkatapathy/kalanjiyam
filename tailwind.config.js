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
        // Semantic tokens backed by :root CSS custom properties in kalanjiyam/static/css/style.css
        'primary': 'rgb(var(--color-primary-rgb) / <alpha-value>)',
        'primary-hover': 'rgb(var(--color-primary-hover-rgb) / <alpha-value>)',
        'primary-deep': 'rgb(var(--color-primary-deep-rgb) / <alpha-value>)',
        'royalblue': 'rgb(var(--color-primary-rgb) / <alpha-value>)',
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
