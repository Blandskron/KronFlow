import { fetchLatestWaWebVersion, type WAVersion } from "baileys";
import { errorFields, logger } from "./logger.js";

type Fetcher = () => Promise<{ version: WAVersion; isLatest: boolean }>;

const REFRESH_MS = 6 * 60 * 60 * 1000;

/**
 * WhatsApp closes the handshake with status 405 when the advertised WhatsApp Web revision is too old,
 * and the revision bundled in a Baileys release ages quickly. Resolve the current one from
 * web.whatsapp.com (the host the socket already talks to), cache it, and fall back to the bundled
 * default (`undefined`) when the lookup fails so pairing still gets a chance.
 */
export class WaVersionResolver {
  private cached?: { version: WAVersion; at: number };
  private pending?: Promise<WAVersion | undefined>;

  constructor(
    private readonly fetcher: Fetcher = () => fetchLatestWaWebVersion({ signal: AbortSignal.timeout(8000) }),
    private readonly now = () => Date.now()
  ) {}

  resolve(): Promise<WAVersion | undefined> {
    if (this.cached && this.now() - this.cached.at < REFRESH_MS) return Promise.resolve(this.cached.version);
    this.pending ??= this.lookup().finally(() => { this.pending = undefined; });
    return this.pending;
  }

  private async lookup() {
    try {
      const { version, isLatest } = await this.fetcher();
      if (!isLatest) throw new Error("WhatsApp Web revision lookup returned the bundled default");
      this.cached = { version, at: this.now() };
      logger.info({ wa_version: version.join(".") }, "Using current WhatsApp Web revision");
      return version;
    } catch (error) {
      logger.warn(errorFields(error), "Could not resolve the WhatsApp Web revision; using the bundled default");
      // Keep a stale value over the bundled one: it is never older.
      return this.cached?.version;
    }
  }
}

export const waVersion = new WaVersionResolver();
