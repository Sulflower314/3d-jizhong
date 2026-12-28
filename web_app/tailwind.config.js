/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        serif: [
          '"Noto Serif SC"',
          '"Source Han Serif SC"',
          '"Songti SC"',
          'STSong',
          'SimSun',
          'serif',
        ],
        kai: ['"STKaiti"', 'KaiTi', '"Kaiti SC"', '"Noto Serif SC"', 'SimSun', 'serif'],
        sans: [
          '"PingFang SC"',
          '"Microsoft YaHei"',
          '"Noto Sans SC"',
          'system-ui',
          'sans-serif',
        ],
      },
      colors: {
        jz: {
          red: '#28665b',
          redlight: '#347b67',
          green: '#2e6b50',
          jade: '#3f8f6d',
          gold: '#8cb9a5',
          goldlight: '#d4eddc',
          ink: '#162e29',
          paper: '#f6f7ee',
        },
      },
      boxShadow: {
        glass: '0 10px 40px -12px rgba(8, 14, 26, 0.55)',
      },
    },
  },
  plugins: [],
};
