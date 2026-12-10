-- Existing orders retain their original allocations and supply policy.
ALTER TABLE "OrderItem" ADD COLUMN "supplyAfter" TIMESTAMP(3);
