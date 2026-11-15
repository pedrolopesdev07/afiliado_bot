import { describe, expect, it } from "vitest";
import { sortQueueItems, type QueueOrderItem } from "./publication-order";

const item = (
  id: string,
  title: string,
  current_price: string,
  changes: Partial<QueueOrderItem> = {},
): QueueOrderItem => ({
  id,
  title,
  current_price,
  marketplace: "shopee",
  priority: 0,
  status: "pending",
  created_at: `2026-01-0${id}T12:00:00Z`,
  ...changes,
});

describe("sortQueueItems", () => {
  it("orders by price in either direction", () => {
    const items = [item("1", "A", "25"), item("2", "B", "10")];
    expect(sortQueueItems(items, "price_asc").map(({ id }) => id)).toEqual(["2", "1"]);
    expect(sortQueueItems(items, "price_desc").map(({ id }) => id)).toEqual(["1", "2"]);
  });

  it("prioritizes gender keywords in title or category", () => {
    const items = [
      item("1", "Bolsa", "10"),
      item("2", "Camisa masculina", "10"),
      item("3", "Calçado", "10", { category: "Moda feminina" }),
    ];
    expect(sortQueueItems(items, "masculine")[0].id).toBe("2");
    expect(sortQueueItems(items, "feminine")[0].id).toBe("3");
  });

  it("keeps manual priority and scheduled times ahead of the selected order", () => {
    const items = [
      item("1", "Mais barato", "1"),
      item("2", "Prioridade alta", "99", { priority: 100 }),
    ];
    expect(sortQueueItems(items, "price_asc")[0].id).toBe("2");
    expect(
      sortQueueItems(
        [
          item("1", "Depois", "1", { scheduled_for: "2099-01-02T00:00:00Z" }),
          item("2", "Antes", "99", { scheduled_for: "2099-01-01T00:00:00Z" }),
        ],
        "price_asc",
      )[0].id,
    ).toBe("2");
  });

  it("keeps the random order stable while the queue is unchanged", () => {
    const items = [item("1", "A", "1"), item("2", "B", "2"), item("3", "C", "3")];
    expect(sortQueueItems(items, "random").map(({ id }) => id)).toEqual(
      sortQueueItems([...items].reverse(), "random").map(({ id }) => id),
    );
  });
});


it("uses the saved seed for stable, distinct shuffle versions", () => {
  const items = Array.from({ length: 30 }, (_, n) => item(String(n), "Produto", "10"));
  const ordered = (seed: string) => sortQueueItems(items, "random", "none", seed).map(x => x.id);
  expect(ordered("first")).toEqual(ordered("first"));
  expect(ordered("first")).not.toEqual(ordered("second"));
});
