// GENERATED from frontend/design-system — edit the source and run `npm run ds:sync`.
import { DOCUMENT } from '@angular/common';
import { Injectable, inject, signal } from '@angular/core';

export const LIGHT_THEME_COLOR = '#ffffff';
export const DARK_THEME_COLOR = '#0d0d0d';

type StoredTheme = 'light' | 'dark';

/**
 * Light/dark theme state shared by the KronFlow apps.
 * Contract: localStorage['theme'] is 'light' | 'dark'. Without a stored choice the OS preference
 * applies and nothing is written until the person toggles the theme.
 */
@Injectable({ providedIn: 'root' })
export class ThemeService {
  private readonly document = inject(DOCUMENT);
  readonly isDark = signal(false);
  private mediaQuery: MediaQueryList | null = null;

  initialize(): void {
    const stored = this.readStoredTheme();
    if (stored) {
      this.apply(stored === 'dark');
      return;
    }
    this.mediaQuery = this.document.defaultView?.matchMedia?.('(prefers-color-scheme: dark)') ?? null;
    this.apply(this.mediaQuery?.matches ?? false);
    this.mediaQuery?.addEventListener?.('change', this.onSystemChange);
  }

  toggle(): void {
    this.mediaQuery?.removeEventListener?.('change', this.onSystemChange);
    this.mediaQuery = null;
    const dark = !this.isDark();
    this.apply(dark);
    this.writeStoredTheme(dark ? 'dark' : 'light');
  }

  private readonly onSystemChange = (event: MediaQueryListEvent): void => this.apply(event.matches);

  private apply(isDark: boolean): void {
    this.isDark.set(isDark);
    this.document.documentElement.classList.toggle('dark', isDark);
    this.document
      .querySelector('meta[name="theme-color"]')
      ?.setAttribute('content', isDark ? DARK_THEME_COLOR : LIGHT_THEME_COLOR);
  }

  private readStoredTheme(): StoredTheme | null {
    try {
      const value = localStorage.getItem('theme');
      return value === 'light' || value === 'dark' ? value : null;
    } catch {
      return null;
    }
  }

  private writeStoredTheme(theme: StoredTheme): void {
    try {
      localStorage.setItem('theme', theme);
    } catch {
      // Storage may be unavailable (private mode or quota); the theme still applies for this visit.
    }
  }
}
