SwaggerUIBundle({
  url: "openapi.json",
  dom_id: "#docs",
  validatorUrl: "none", // otherwise the address of this page is sent to validator.swagger.io
  persistAuthorization: false, // an API key stays in the open page and is gone with it
  deepLinking: true,
  displayRequestDuration: true,
  docExpansion: "list",
  defaultModelsExpandDepth: 0,
});
