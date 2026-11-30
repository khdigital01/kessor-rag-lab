import net from "node:net";

/**
 * Starts a TCP forwarder on the port of E2E_BASE_URL (default 18080) that relays to
 * E2E_PROXY_TARGET (rag-proxy:8080). The browser can then use http://localhost:18080, which is the
 * public URL Keycloak and the API use for redirects, from inside the container.
 */
export default async function globalSetup(): Promise<() => Promise<void>> {
  const base = new URL(process.env.E2E_BASE_URL ?? "http://localhost:18080");
  const localPort = Number(base.port || 80);
  const [targetHost, targetPortRaw] = (process.env.E2E_PROXY_TARGET ?? "rag-proxy:8080").split(":");
  const targetPort = Number(targetPortRaw || 80);
  const sockets = new Set<net.Socket>();

  const server = net.createServer((client) => {
    const upstream = net.connect(targetPort, targetHost);
    sockets.add(client);
    sockets.add(upstream);
    client.pipe(upstream).pipe(client);
    const close = () => {
      client.destroy();
      upstream.destroy();
      sockets.delete(client);
      sockets.delete(upstream);
    };
    client.on("error", close);
    upstream.on("error", close);
    client.on("close", close);
    upstream.on("close", close);
  });

  await new Promise<void>((resolve, reject) => {
    server.once("error", () => {
      // IPv6 unavailable: fall back to IPv4 loopback only.
      server.listen(localPort, "127.0.0.1", () => resolve());
    });
    server.listen({ port: localPort, host: "::", ipv6Only: false }, () => resolve());
    setTimeout(() => reject(new Error("forwarder did not start")), 10_000).unref();
  });
  console.log(`[e2e] forwarding localhost:${localPort} -> ${targetHost}:${targetPort}`);

  return async () => {
    for (const s of sockets) s.destroy();
    await new Promise<void>((resolve) => server.close(() => resolve()));
  };
}
