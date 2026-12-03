import bcrypt from "bcryptjs";
import { PrismaClient } from "@prisma/client";
import { paperTradingConfig } from "../src/modules/paperTrading/paper-trading.config.js";

const prisma = new PrismaClient();

async function seedDemoWallet() {
  const email = process.env.PAPER_DEMO_EMAIL?.trim().toLowerCase();
  const password = process.env.PAPER_DEMO_PASSWORD;
  if (!email || !password) {
    throw new Error(
      "Set PAPER_DEMO_EMAIL and PAPER_DEMO_PASSWORD before seeding the demo wallet."
    );
  }

  const passwordHash = await bcrypt.hash(password, 10);
  const user = await prisma.user.upsert({
    where: { email },
    update: {},
    create: {
      fullName: "Paper Trading Demo",
      email,
      password: passwordHash,
      wallet: {
        create: {
          balance: paperTradingConfig.startingCapital,
          startingCapital: paperTradingConfig.startingCapital,
        },
      },
    },
    include: { wallet: true },
  });

  if (!user.wallet) {
    await prisma.wallet.create({
      data: {
        userId: user.id,
        balance: paperTradingConfig.startingCapital,
        startingCapital: paperTradingConfig.startingCapital,
      },
    });
  }
}

seedDemoWallet()
  .catch((error: unknown) => {
    console.error("Could not seed the paper demo wallet.", {
      errorType: error instanceof Error ? error.name : "UnknownError",
    });
    process.exitCode = 1;
  })
  .finally(async () => prisma.$disconnect());
