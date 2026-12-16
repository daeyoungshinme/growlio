import "@testing-library/jest-dom/vitest";
import { vi } from "vitest";

// jsdom 31.2부터 matchMedia가 생겨 useMediaQuery가 null 대신 한쪽(모바일/데스크톱)만 고른다 — 테스트 기본값은
// "없음"(둘 다 렌더)으로 고정하고, 화면 폭이 필요한 테스트만 직접 정의한다(node 환경 테스트도 있어 globalThis)
delete (globalThis as { matchMedia?: unknown }).matchMedia;

// Global recharts mock — prevents canvas/SVG errors in jsdom
vi.mock("recharts", () => ({
  ResponsiveContainer: ({ children }: { children: React.ReactNode }) => (
    <div data-testid="recharts-container">{children}</div>
  ),
  PieChart: ({ children }: { children: React.ReactNode }) => (
    <div data-testid="pie-chart">{children}</div>
  ),
  BarChart: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  LineChart: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  AreaChart: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  Pie: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  Bar: () => null,
  Line: () => null,
  Area: () => null,
  Cell: () => null,
  XAxis: () => null,
  YAxis: () => null,
  CartesianGrid: () => null,
  Tooltip: () => null,
  Legend: () => null,
  ReferenceLine: () => null,
  Treemap: () => null,
}));
