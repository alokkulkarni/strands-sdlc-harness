// HTTP endpoints a symbol exposes (Spring and JAX-RS annotations, ASP.NET attributes, Express-style and minimal-API
// routes) and outbound HTTP calls (fetch, axios, RestTemplate, WebClient/RestClient, HttpClient, Dart http/dio).
import type { Annotation } from "./spec.js";

export interface Route {
  method: string;
  path: string;
  framework: string;
}

const SPRING: Record<string, string> = {
  GetMapping: "GET",
  PostMapping: "POST",
  PutMapping: "PUT",
  DeleteMapping: "DELETE",
  PatchMapping: "PATCH",
};
const JAXRS = new Set(["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"]);
const ASPNET: Record<string, string> = {
  HttpGet: "GET",
  HttpPost: "POST",
  HttpPut: "PUT",
  HttpDelete: "DELETE",
  HttpPatch: "PATCH",
};

/** `/api/` + `{id}` → `/api/{id}`; always one leading slash, no trailing slash, no doubled slashes. */
export function joinPath(...parts: string[]): string {
  const p = parts
    .filter(Boolean)
    .join("/")
    .replace(/\/{2,}/g, "/")
    .replace(/\/$/, "");
  return p.startsWith("/") ? p || "/" : `/${p}`;
}

const pathOf = (a: Annotation | undefined): string =>
  a ? (a.pairs["value"] ?? a.pairs["path"] ?? a.args[0] ?? "") : "";

/** Routes from a method's annotations, under its class's (Spring, JAX-RS, ASP.NET). */
export function annotatedRoutes(
  classAnns: Annotation[],
  methodAnns: Annotation[],
  className: string,
): Route[] {
  const routes: Route[] = [];
  const springBase = pathOf(classAnns.find((a) => a.name === "RequestMapping"));
  for (const a of methodAnns) {
    const spring = SPRING[a.name];
    if (spring)
      routes.push({ method: spring, path: joinPath(springBase, pathOf(a)), framework: "spring" });
    else if (a.name === "RequestMapping") {
      const m =
        /(GET|POST|PUT|DELETE|PATCH|HEAD|OPTIONS)/.exec(a.pairs["method"] ?? "")?.[1] ?? "ANY";
      routes.push({ method: m, path: joinPath(springBase, pathOf(a)), framework: "spring" });
    }
  }
  const jaxBase = classAnns.find((a) => a.name === "Path");
  const jaxVerb = methodAnns.find((a) => JAXRS.has(a.name));
  if (jaxVerb && (jaxBase || methodAnns.some((a) => a.name === "Path")))
    routes.push({
      method: jaxVerb.name,
      path: joinPath(pathOf(jaxBase), pathOf(methodAnns.find((a) => a.name === "Path"))),
      framework: "jax-rs",
    });
  const controller = className.replace(/Controller$/, "");
  const route = (a: Annotation | undefined): string =>
    pathOf(a).replace(/\[controller\]/gi, controller.toLowerCase());
  const netBase = route(classAnns.find((a) => a.name === "Route"));
  const methodRoute = methodAnns.find((a) => a.name === "Route");
  for (const a of methodAnns) {
    const verb = ASPNET[a.name];
    if (verb)
      routes.push({
        method: verb,
        path: joinPath(netBase, route(a) || route(methodRoute)),
        framework: "aspnet",
      });
  }
  return routes;
}

const EXPRESS_RECEIVER = /^(app|router|server|fastify)$|Router$/;
const EXPRESS_VERBS = new Set(["get", "post", "put", "delete", "patch", "all", "head", "options"]);
const MINIMAL: Record<string, string> = {
  MapGet: "GET",
  MapPost: "POST",
  MapPut: "PUT",
  MapDelete: "DELETE",
  MapPatch: "PATCH",
};

/** A route registered by a call: `app.get("/x", handler)`, `app.MapGet("/x", …)`. */
export function callRoute(
  name: string,
  receiver: string | undefined,
  path: string | undefined,
  args: number,
): Route | undefined {
  if (path === undefined || !path.startsWith("/")) return undefined;
  const minimal = MINIMAL[name];
  if (minimal) return { method: minimal, path: joinPath(path), framework: "aspnet-minimal" };
  if (receiver && EXPRESS_RECEIVER.test(receiver) && EXPRESS_VERBS.has(name) && args >= 2)
    return {
      method: name === "all" ? "ANY" : name.toUpperCase(),
      path: joinPath(path),
      framework: "express",
    };
  return undefined;
}

const VERB = /^(get|post|put|delete|patch|head)/i;
const CLIENT_METHODS: Record<string, string> = {
  // RestTemplate
  getForObject: "GET",
  getForEntity: "GET",
  postForObject: "POST",
  postForEntity: "POST",
  postForLocation: "POST",
  exchange: "ANY",
  // .NET HttpClient
  GetAsync: "GET",
  GetStringAsync: "GET",
  GetFromJsonAsync: "GET",
  GetByteArrayAsync: "GET",
  GetStreamAsync: "GET",
  PostAsync: "POST",
  PostAsJsonAsync: "POST",
  PutAsync: "PUT",
  PutAsJsonAsync: "PUT",
  DeleteAsync: "DELETE",
  PatchAsync: "PATCH",
};
const VERB_CLIENTS = /^(axios|http|https|dio|client|httpClient|restTemplate|ky|superagent|got)$/;

/** An outbound HTTP call: the method and the URL as written (interpolations as `{}`), or undefined. */
export function clientCall(
  name: string,
  receiver: string | undefined,
  url: string | undefined,
  argsText = "",
): { method: string; url: string } | undefined {
  if (url === undefined || !/^(\/|https?:\/\/)/.test(url)) return undefined;
  if (name === "fetch" || (name === "axios" && !receiver)) {
    const m = /\bmethod\s*:\s*["'`]([A-Za-z]+)["'`]/.exec(argsText)?.[1];
    return { method: (m ?? "GET").toUpperCase(), url };
  }
  const fixed = CLIENT_METHODS[name];
  if (fixed) return { method: fixed, url };
  if (
    receiver &&
    VERB_CLIENTS.test(receiver.split(".").pop() ?? "") &&
    VERB.test(name) &&
    name.length <= 6
  )
    return { method: name.toUpperCase(), url };
  if (name === "uri") {
    // WebClient / RestClient: client.get().uri("…")
    const m = /\b(get|post|put|delete|patch)\(\)\s*$/i.exec(receiver ?? "")?.[1];
    return { method: (m ?? "ANY").toUpperCase(), url };
  }
  if (name === "URL") return { method: "ANY", url }; // Swift URL(string:)
  return undefined;
}
