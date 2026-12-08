import { useQuery } from "@tanstack/react-query";

async function probe(endpoint: string) {
  const response = await fetch("/api/v1/health/" + endpoint, {
    signal: AbortSignal.timeout(10000),
  });
  const result = await response.json();
  if (endpoint === "ready" && result.dependencies) {
    return ["postgres", "neo4j"]
      .map(
        (name) =>
          name +
          " " +
          (result.dependencies[name] === true ? "connected" : "unavailable"),
      )
      .join(" · ");
  }
  if (!response.ok || result.status !== "live")
    throw new Error("Unexpected health response");
  return "Operational";
}

function HealthRow({ name, endpoint }: { name: string; endpoint: string }) {
  const query = useQuery({
    queryKey: ["health", endpoint],
    queryFn: () => probe(endpoint),
    retry: false,
    refetchInterval: 30000,
  });
  return (
    <div className="health">
      <strong>{name}</strong>
      <span>
        {query.isError ? "Status unavailable" : (query.data ?? "Checking…")}
      </span>
    </div>
  );
}

export function SystemStatus() {
  return (
    <section aria-label="System status">
      <h2>System status</h2>
      <HealthRow name="Application" endpoint="live" />
      <HealthRow name="Databases" endpoint="ready" />
    </section>
  );
}
