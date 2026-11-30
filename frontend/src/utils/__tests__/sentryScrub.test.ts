import { describe, expect, it } from "vitest";

import { redactUrlToken, scrubSentryBreadcrumb, scrubSentryEvent } from "@/lib/sentryScrub";

const TOKEN = "s3cr3t-Token_value";

describe("sentryScrub (plans/160 A4)", () => {
  it("페이지 URL의 token 쿼리와 API 경로 토큰을 가린다", () => {
    expect(redactUrlToken(`https://app.test/rebalancing/plan-confirm?token=${TOKEN}&x=1`)).toBe(
      "https://app.test/rebalancing/plan-confirm?token={token}&x=1",
    );
    expect(redactUrlToken(`/api/v1/rebalancing/plan-actions/${TOKEN}/sell/decision`)).toBe(
      "/api/v1/rebalancing/plan-actions/{token}/sell/decision",
    );
    expect(redactUrlToken("/x?mytoken=abc")).toBe("/x?mytoken=abc");
  });

  it("오류·트랜잭션 이벤트의 URL·헤더·span·breadcrumb를 가린다", () => {
    const event = {
      transaction: `/rebalancing/plan-confirm?token=${TOKEN}`,
      request: {
        url: `https://app.test/rebalancing/plan-confirm?token=${TOKEN}`,
        headers: { Referer: `https://app.test/rebalancing/plan-confirm?token=${TOKEN}` },
      },
      spans: [
        {
          description: `GET /api/v1/rebalancing/plan-actions/${TOKEN}`,
          data: { url: `/plan-actions/${TOKEN}` },
        },
      ],
      contexts: { trace: { data: { "url.full": `https://app.test/x?token=${TOKEN}` } } },
      breadcrumbs: [{ message: "nav", data: { to: `/rebalancing/plan-confirm?token=${TOKEN}` } }],
      level: "error",
    };
    const scrubbed = scrubSentryEvent(event);
    const leftover = JSON.stringify(scrubbed);
    expect(leftover).not.toContain(TOKEN);
    expect(scrubbed.level).toBe("error");
  });

  it("breadcrumb의 fetch URL을 가리고 빈 값은 그대로 둔다", () => {
    const crumb = scrubSentryBreadcrumb({
      category: "fetch",
      data: { url: `/api/v1/rebalancing/plan-actions/${TOKEN}`, status_code: 200 },
    });
    expect(crumb.data.url).toBe("/api/v1/rebalancing/plan-actions/{token}");
    expect(crumb.data.status_code).toBe(200);
    expect(scrubSentryEvent(null)).toBeNull();
  });
});
