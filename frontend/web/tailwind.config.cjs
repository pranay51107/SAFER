module.exports = {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        safer: {
          ink: "#0b1220",
          panel: "#111b2d",
          line: "#24324a",
          cyan: "#4bc5d8",
          green: "#4fc295",
          amber: "#e5aa54",
          red: "#e87878",
        },
      },
    },
  },
  plugins: [],
};
