import { BadRequestException, NotFoundException } from "@nestjs/common";
import { Prisma } from "@prisma/client";

export type CollectionScopeInput = {
  scope?: "ALL" | "CURRENT" | "PREVIOUS";
  roundId?: string;
};
export function collectionScopeKey(input: CollectionScopeInput) {
  const scope = input.scope ?? "ALL";
  if (scope !== "ALL" && !input.roundId)
    throw new BadRequestException(
      "Selecciona el ciclo de referencia para este cobro.",
    );
  return { scope, roundId: scope === "ALL" ? null : input.roundId! };
}

export async function collectionScope(
  db: Pick<Prisma.TransactionClient, "round">,
  input: CollectionScopeInput,
): Promise<{
  scope: ReturnType<typeof collectionScopeKey>;
  where: Prisma.OrderWhereInput;
}> {
  const scope = collectionScopeKey(input);
  if (scope.scope === "ALL") return { scope, where: {} };
  const round = await db.round.findUnique({ where: { id: scope.roundId! } });
  if (!round) throw new NotFoundException("Ciclo de referencia no encontrado.");
  return {
    scope,
    where:
      scope.scope === "CURRENT"
        ? { roundId: round.id }
        : {
            round: {
              OR: [
                { opensAt: { lt: round.opensAt } },
                { opensAt: round.opensAt, createdAt: { lt: round.createdAt } },
                {
                  opensAt: round.opensAt,
                  createdAt: round.createdAt,
                  id: { lt: round.id },
                },
              ],
            },
          },
  };
}
