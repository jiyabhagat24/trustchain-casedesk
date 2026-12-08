/** The browser only talks to Next; Next forwards /api to FastAPI. No keys ever reach the browser. */
const api = process.env.API_URL || "http://127.0.0.1:8000";

export default {
  turbopack: { root: import.meta.dirname },
  devIndicators: false, // the corner badge covers the side menu
  redirects() {
    return ["/review", "/audit"].map((source) => ({ source, destination: "/", permanent: false }));
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${api}/:path*` }];
  },
};
