import { Prisma } from "@prisma/client";
import { decimal, money } from "./math";

type ValuedLot = {
  productId: string;
  unit?: string;
  receivedAt: Date | string;
  expiryStatus: string | null;
  onHand: Prisma.Decimal.Value;
  available: Prisma.Decimal.Value;
  reserved: Prisma.Decimal.Value;
  unitCost: Prisma.Decimal.Value;
  salePrice: Prisma.Decimal.Value;
  reservedSaleValue: Prisma.Decimal.Value;
};

export function inventoryValuation(lots: ValuedLot[], asOf = new Date()) {
  const bucket = () => ({
    cost: decimal(0),
    saleValue: decimal(0),
    quantities: {} as Record<string, Prisma.Decimal>,
  });
  const free = bucket(),
    reserved = bucket(),
    expired = bucket();
  const products = new Set<string>();
  let lotCount = 0;
  const add = (
    b: ReturnType<typeof bucket>,
    l: ValuedLot,
    quantity: Prisma.Decimal,
    sale: Prisma.Decimal,
  ) => {
    const unit = l.unit ?? "lb";
    b.quantities[unit] = (b.quantities[unit] ?? decimal(0)).add(quantity);
    b.cost = b.cost.add(quantity.mul(l.unitCost));
    b.saleValue = b.saleValue.add(sale);
  };
  for (const lot of lots) {
    const quantity = decimal(lot.onHand);
    if (quantity.lte(0) || new Date(lot.receivedAt) > asOf) continue;
    if (lot.expiryStatus === "EXPIRED") {
      add(expired, lot, quantity, decimal(0));
      continue;
    }
    products.add(lot.productId);
    lotCount++;
    add(
      free,
      lot,
      decimal(lot.available),
      decimal(lot.available).mul(lot.salePrice),
    );
    add(reserved, lot, decimal(lot.reserved), decimal(lot.reservedSaleValue));
  }
  const view = (b: ReturnType<typeof bucket>) => ({
    cost: money(b.cost),
    saleValue: money(b.saleValue),
    margin: money(decimal(money(b.saleValue)).sub(money(b.cost))),
    quantities: Object.fromEntries(
      Object.entries(b.quantities).map(([u, q]) => [u, q.toString()]),
    ),
  });
  const f = view(free),
    r = view(reserved),
    e = view(expired);
  // Round the actual total once, assigning a shared residual cent to extras.
  // Rounding two half-cent buckets independently would overstate the asset.
  const cost = decimal(money(free.cost.add(reserved.cost)));
  const sale = decimal(money(free.saleValue.add(reserved.saleValue)));
  f.cost = money(cost.sub(r.cost));
  f.saleValue = money(sale.sub(r.saleValue));
  f.margin = money(decimal(f.saleValue).sub(f.cost));
  const physical = decimal(
    money(free.cost.add(reserved.cost).add(expired.cost)),
  );
  e.cost = money(physical.sub(cost));
  e.margin = money(decimal(e.cost).neg());
  const units = new Set([
    ...Object.keys(f.quantities),
    ...Object.keys(r.quantities),
  ]);
  return {
    asOf,
    free: f,
    reserved: r,
    total: {
      cost: money(cost),
      saleValue: money(sale),
      margin: money(sale.sub(cost)),
      quantities: Object.fromEntries(
        [...units].map((u) => [
          u,
          decimal(f.quantities[u] ?? 0)
            .add(r.quantities[u] ?? 0)
            .toString(),
        ]),
      ),
    },
    expired: e,
    physicalCost: money(physical),
    productCount: products.size,
    lotCount,
  };
}
