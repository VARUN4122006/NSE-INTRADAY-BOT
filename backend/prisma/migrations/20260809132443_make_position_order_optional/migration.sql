-- DropForeignKey
ALTER TABLE "Position" DROP CONSTRAINT "Position_orderId_fkey";

-- AlterTable
ALTER TABLE "Position" ALTER COLUMN "orderId" DROP NOT NULL;

-- AddForeignKey
ALTER TABLE "Position" ADD CONSTRAINT "Position_orderId_fkey" FOREIGN KEY ("orderId") REFERENCES "Order"("id") ON DELETE SET NULL ON UPDATE CASCADE;
