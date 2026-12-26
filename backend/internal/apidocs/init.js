// The browser would remember a typed API key like any other text in a form, on disk.
document.addEventListener("focusin", (e) => {
  if (e.target instanceof HTMLInputElement) e.target.autocomplete = "off";
});

SwaggerUIBundle({
  url: "openapi.json",
  dom_id: "#docs",
  validatorUrl: "none", // otherwise the address of this page is sent to validator.swagger.io
  persistAuthorization: false, // a typed key stays in the open page and is gone with it
  deepLinking: true,
  displayRequestDuration: true,
  docExpansion: "list",
  defaultModelsExpandDepth: 0,
});
