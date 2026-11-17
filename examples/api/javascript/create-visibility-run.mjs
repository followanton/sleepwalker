const apiKey = process.env.SLEEPWALKER_API_KEY;
const apiBaseUrl = (process.env.SLEEPWALKER_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");

if (!apiKey) {
  throw new Error("Set SLEEPWALKER_API_KEY first.");
}

const response = await fetch(`${apiBaseUrl}/v1/visibility/runs`, {
  method: "POST",
  headers: {
    Authorization: `Bearer ${apiKey}`,
    "Content-Type": "application/json",
  },
  body: JSON.stringify({
    url: "https://www.example.com",
    target_entity: "Acme Outdoor",
    prompts: ["What are the best waterproof hiking jackets?"],
    platforms: ["perplexity"],
    idempotency_key: "acme-weekly-1",
  }),
});

if (!response.ok) {
  throw new Error(`Sleepwalker API error: ${response.status} ${await response.text()}`);
}

console.log(JSON.stringify(await response.json(), null, 2));
