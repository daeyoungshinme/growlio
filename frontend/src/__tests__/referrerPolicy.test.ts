/**
 * 메일 링크 승인 토큰(`/rebalancing/plan-confirm?token=`)이 같은 출처 `/api` 요청의 Referer로 나가지 않게 하는
 * 정책(plans/161 C). `vercel.json` 헤더와 `index.html` meta가 같아야 한다 — 서비스워커가 precache한 index.html로
 * 응답하면 Vercel 헤더가 붙지 않아 meta만 남는다.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const ROOT = join(__dirname, "..", "..");

// 같은 출처에도 경로·쿼리를 보내지 않는 정책만 허용한다
const SAFE_POLICIES = ["no-referrer", "origin", "strict-origin"];

describe("Referrer-Policy", () => {
  const vercel = JSON.parse(readFileSync(join(ROOT, "vercel.json"), "utf8")) as {
    headers: { headers: { key: string; value: string }[] }[];
  };
  const headerValues = vercel.headers
    .flatMap((h) => h.headers)
    .filter((h) => h.key.toLowerCase() === "referrer-policy")
    .map((h) => h.value);
  const meta = /<meta\s+name="referrer"\s+content="([^"]+)"/.exec(
    readFileSync(join(ROOT, "index.html"), "utf8"),
  )?.[1];

  it("vercel.json 헤더가 경로를 보내지 않는다", () => {
    expect(headerValues.length).toBeGreaterThan(0);
    for (const value of headerValues) expect(SAFE_POLICIES).toContain(value);
  });

  it("index.html meta가 헤더와 같다", () => {
    expect(meta).toBeDefined();
    for (const value of headerValues) expect(meta).toBe(value);
  });
});
