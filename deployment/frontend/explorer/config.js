// Default runtime configuration (overridden in production container startup or config/frontend/)
window.__GOA_CONFIG__ = Object.assign(
  {
    API_BASE_URL: "",
    HOMEPAGE_DATA_URL: "/home/assets/data.json",
    ENVIRONMENT: "development",
  },
  window.__GOA_CONFIG__ || {}
);
