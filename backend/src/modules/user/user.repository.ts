import prisma from "../../config/database";
import { paperTradingConfig } from "../paperTrading/paper-trading.config.js";

export class UserRepository {

  async findByEmail(email: string) {
    return prisma.user.findUnique({
      where: {
        email
      }
    });
  }

  async findById(id: string) {
    return prisma.user.findUnique({
      where: {
        id
      },
      include: {
        wallet: true
      }
    });
  }

  async create(data: {
    fullName: string;
    email: string;
    password: string;
    phone?: string;
  }) {

    return prisma.user.create({
      data: {
        fullName: data.fullName,
        email: data.email,
        password: data.password,
       
        wallet: {
          create: {
            balance: paperTradingConfig.startingCapital,
            startingCapital: paperTradingConfig.startingCapital,
          }
        }
      },

      include: {
        wallet: true
      }
    });
  }
}