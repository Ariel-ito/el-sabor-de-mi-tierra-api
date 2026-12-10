import { BadRequestException } from "@nestjs/common";
import { decimal, money, saleTotal } from "./math";
import type { Prisma } from "@prisma/client";

// Receipt creation is immutable; the user may backdate its actual arrival.
// Explicit stock choices and legacy preorders keep their existing behavior.
export function acceptsReceipt(
  item: { source: string; supplyAfter?: Date | string | null },
  recordedAt: Date | string,
) {
  return (
    item.source === "STOCK" ||
    !item.supplyAfter ||
    new Date(recordedAt).getTime() > new Date(item.supplyAfter).getTime()
  );
}

export function splitSupply(
  item: {
    quantity: Prisma.Decimal.Value;
    unitPrice: Prisma.Decimal.Value;
    totalAmount?: Prisma.Decimal.Value | null;
  },
  delivered: Prisma.Decimal.Value,
  requested: string,
) {
  const quantity = decimal(item.quantity),
    moved = decimal(requested);
  if (moved.lte(0) || moved.gt(quantity.sub(delivered)))
    throw new BadRequestException(
      "Solo puedes cambiar cantidades pendientes de entregar.",
    );
  const total = decimal(saleTotal(item));
  const keptQuantity = quantity.sub(moved);
  const movedAmount = decimal(money(total.mul(moved).div(quantity)));
  return { keptQuantity, movedAmount, keptAmount: total.sub(movedAmount) };
}
