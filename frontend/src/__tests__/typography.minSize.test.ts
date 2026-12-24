// @vitest-environment node
/**
 * `text-xs`(12px) 미만 임의 글자 크기 금지(frontend/CLAUDE.md 모바일 UI 규칙)를 정적 검사한다(plans/261 A1).
 * Tailwind 임의값 `text-[Npx]`·`text-[Nrem]`만 본다 — SVG 안 `style={{ fontSize }}`는 viewBox 좌표라
 * 픽셀이 아니어서(`MiniDonut`) 대상이 아니다.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(__dirname, "..");
const MIN_PX = 12;
const ARBITRARY_SIZE = /text-\[(\d+(?:\.\d+)?)(px|rem)\]/g;

function collectSources(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) {
      if (name !== "__tests__" && name !== "test") collectSources(p, out);
    } else if ((p.endsWith(".tsx") || p.endsWith(".ts")) && !p.includes(".test.")) {
      out.push(p);
    }
  }
  return out;
}

function tooSmallTextClasses(source: string): string[] {
  const found: string[] = [];
  for (const m of source.matchAll(ARBITRARY_SIZE)) {
    const value = Number(m[1]);
    const px = m[2] === "rem" ? value * 16 : value;
    if (px < MIN_PX) found.push(m[0]);
  }
  return found;
}

describe("12px 미만 글자 크기", () => {
  it("임의값 판정", () => {
    expect(
      tooSmallTextClasses('className="text-[11px] text-[12px] text-[0.7rem] text-[1rem]"'),
    ).toEqual(["text-[11px]", "text-[0.7rem]"]);
  });

  it("소스에 text-xs 미만 임의값이 없다", () => {
    const offenders = collectSources(SRC).flatMap((file) =>
      tooSmallTextClasses(readFileSync(file, "utf8")).map(
        (cls) => `${relative(SRC, file)}: ${cls}`,
      ),
    );
    expect(offenders).toEqual([]);
  });
});
