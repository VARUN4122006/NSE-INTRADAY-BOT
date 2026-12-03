import { Request, Response, NextFunction } from "express";
import { ZodError } from "zod";

export const errorHandler = (
  err: any,
  req: Request,
  res: Response,
  next: NextFunction
) => {
  console.error(err);

  const status =
    err instanceof ZodError
      ? 400
      : Number.isInteger(err.statusCode)
        ? err.statusCode
        : err.status || 500;

  res.status(status).json({
    success: false,
    message: status >= 500 ? "Internal Server Error" : err.message || "Request failed",
  });
};