import test from "node:test";
import assert from "node:assert/strict";
import { acceptsReceipt, splitSupply } from "../src/order-supply";

test("new preorders exclude existing receipts while explicit stock and legacy orders keep them", () => {
  const source = {
    source: "PREORDER",
    supplyAfter: new Date("2026-12-10T12:00:00Z"),
  };
  assert.equal(acceptsReceipt(source, "2026-12-09T12:00:00Z"), false);
  assert.equal(acceptsReceipt(source, "2026-12-10T12:00:00Z"), false);
  assert.equal(acceptsReceipt(source, "2026-12-10T12:00:01Z"), true);
  assert.equal(
    acceptsReceipt({ ...source, source: "STOCK" }, "2026-12-09T12:00:00Z"),
    true,
  );
  assert.equal(
    acceptsReceipt({ source: "PREORDER" }, "2026-12-09T12:00:00Z"),
    true,
  );
});
test("split preserves cents of fixed totals and cannot move delivered quantities", () => {
  const item = { quantity: "1.5", unitPrice: "66.67", totalAmount: "100" };
  const split = splitSupply(item, "0.5", "0.5");
  assert.equal(split.keptQuantity.toString(), "1");
  assert.equal(split.movedAmount.toFixed(2), "33.33");
  assert.equal(split.keptAmount.toFixed(2), "66.67");
  assert.equal(split.movedAmount.add(split.keptAmount).toFixed(2), "100.00");
  for (const q of ["0", "-0.5", "1.5"])
    assert.throws(() => splitSupply(item, "0.5", q), /pendientes/);
});
test("a fractional unit-price split preserves the original rounded total", () => {
  const split = splitSupply({ quantity: "1", unitPrice: "53.01" }, "0", "0.5");
  assert.equal(split.movedAmount.toFixed(2), "26.51");
  assert.equal(split.keptAmount.toFixed(2), "26.50");
});
