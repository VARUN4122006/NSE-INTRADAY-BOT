import bcrypt from "bcryptjs";
import { UserRepository } from "../user/user.repository.js";
import { generateToken } from "../../utils/jwt.js";

const createInvalidCredentialsError = () =>
  Object.assign(new Error("Invalid email or password"), { statusCode: 401 });

export class AuthService {
  private userRepository = new UserRepository();

  async register(data: {
    fullName: string;
    email: string;
    password: string;
    phone?: string;
  }) {
    const existingUser = await this.userRepository.findByEmail(data.email);

    if (existingUser) {
      const error = new Error("Email already exists") as Error & { statusCode?: number };
      error.statusCode = 409;
      throw error;
    }

    const hashedPassword = await bcrypt.hash(data.password, 10);

    const user = await this.userRepository.create({
      ...data,
      password: hashedPassword
    });

    return {
      id: user.id,
      fullName: user.fullName,
      email: user.email
    };
  }

  async login(data: {
    email: string;
    password: string;
  }) {
    const user = await this.userRepository.findByEmail(data.email);

    if (!user) {
      throw createInvalidCredentialsError();
    }

    const isMatch = await bcrypt.compare(data.password, user.password);

    if (!isMatch) {
      throw createInvalidCredentialsError();
    }

    const token = generateToken(user.id);

    return {
      token,
      user: {
        id: user.id,
        fullName: user.fullName,
        email: user.email
      }
    };
  }

  async getProfile(userId: string) {
    const user = await this.userRepository.findById(userId);

    if (!user) {
      throw new Error("User not found");
    }

    return {
      id: user.id,
      fullName: user.fullName,
      email: user.email,
      role: user.role
    };
  }
}
