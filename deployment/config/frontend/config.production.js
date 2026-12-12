// Production runtime configuration for Goa Frontend
// When served behind Nginx reverse proxy on the same domain/IP, keep API_BASE_URL as "".
// If hosting frontend and backend on separate origins, set API_BASE_URL to "https://api.your-domain.com".
window.__GOA_CONFIG__ = {
  API_BASE_URL: "",
  HOMEPAGE_DATA_URL: "/home/assets/data.json",
  ENVIRONMENT: "production"
};
