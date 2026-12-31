/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        canvas: '#E5E8E2',
        surface: '#E5E8EC',
        card: '#EEF1EC',
        sage: {
          DEFAULT: '#789575',
          dark: '#5E785B',
          soft: '#D6DFD4',
          border: '#C5CFC2',
        },
        charcoal: '#303B3B',
        forest: '#4A5A50',
        amberalert: '#C8792C',
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', '-apple-system', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'SFMono-Regular', 'monospace'],
      },
    },
  },
  plugins: [],
}
