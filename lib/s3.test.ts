import { afterEach, describe, expect, it, vi } from "vitest";

const { client } = vi.hoisted(() => ({ client: vi.fn() }));
vi.mock("@aws-sdk/client-s3", () => ({
  S3Client: class { constructor(config: unknown) { client(config); } },
  PutObjectCommand: class {}, GetObjectCommand: class {},
}));

describe("S3 credential configuration", () => {
  afterEach(() => { vi.unstubAllEnvs(); vi.resetModules(); client.mockReset(); });

  it.each([["", ""], ["key", ""], ["", "secret"]])("uses the default chain when either key is missing", async (key, secret) => {
    vi.stubEnv("AWS_ACCESS_KEY_ID", key);
    vi.stubEnv("AWS_SECRET_ACCESS_KEY", secret);
    await import("./s3");
    expect(client.mock.calls[0][0]).not.toHaveProperty("credentials");
  });

  it("uses explicit credentials when both keys are set", async () => {
    vi.stubEnv("AWS_ACCESS_KEY_ID", "key");
    vi.stubEnv("AWS_SECRET_ACCESS_KEY", "secret");
    await import("./s3");
    expect(client.mock.calls[0][0]).toHaveProperty("credentials", { accessKeyId: "key", secretAccessKey: "secret" });
  });
});
