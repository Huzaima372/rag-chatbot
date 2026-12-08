// URL of your backend (Hugging Face Space or Render service) — no trailing slash.
// Examples:
//   "https://your-username-medirag-api.hf.space"
//   "https://medirag-api.onrender.com"
// Leave empty ("") when the frontend is served by the backend itself.
// On Vercel you can instead set the API_BASE_URL environment variable;
// it overwrites this value at build time.
window.APP_CONFIG = {
  API_BASE_URL: ""
};
