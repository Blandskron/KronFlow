import { createHash } from "node:crypto";

type Entry<T> = { fingerprint: string; result: Promise<T>; expiresAt: number };

export class IdempotencyConflictError extends Error {}

/**
 * Bounded in-process replay guard for side effects keyed by a caller-supplied idempotency key.
 *
 * A retry with the same key and payload joins the original attempt (in flight or settled) instead of
 * repeating the effect. Failures that `isRetryable` marks as "definitely not performed" are forgotten so
 * the caller may try again; any other failure stays cached because the effect may already have happened.
 * The cache lives in memory: the durable guard remains the caller's outbox state machine.
 */
export class IdempotencyCache<T> {
  private readonly entries = new Map<string, Entry<T>>();

  constructor(
    private readonly isRetryable: (error: unknown) => boolean,
    private readonly capacity = 1024,
    private readonly ttlMs = 24 * 60 * 60 * 1000,
    private readonly now = () => Date.now()
  ) {}

  get size() { return this.entries.size; }

  run(key: string, payload: string, effect: () => Promise<T>): Promise<T> {
    this.evictExpired();
    const fingerprint = createHash("sha256").update(payload).digest("hex");
    const existing = this.entries.get(key);
    if (existing) {
      if (existing.fingerprint !== fingerprint) {
        return Promise.reject(new IdempotencyConflictError("Idempotency key reused with a different payload"));
      }
      return existing.result;
    }
    if (this.entries.size >= this.capacity) {
      // Map iteration order is insertion order: drop the oldest entry.
      const oldest = this.entries.keys().next().value;
      if (oldest !== undefined) this.entries.delete(oldest);
    }
    const result = effect();
    const entry = { fingerprint, result, expiresAt: this.now() + this.ttlMs };
    this.entries.set(key, entry);
    result.catch((error: unknown) => {
      if (this.isRetryable(error) && this.entries.get(key) === entry) this.entries.delete(key);
    });
    return result;
  }

  private evictExpired() {
    const now = this.now();
    for (const [key, entry] of this.entries) {
      if (entry.expiresAt > now) break;
      this.entries.delete(key);
    }
  }
}
