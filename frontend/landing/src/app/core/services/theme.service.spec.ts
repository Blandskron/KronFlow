// GENERATED from frontend/design-system — edit the source and run `npm run ds:sync`.
import { DOCUMENT } from '@angular/common';
import { TestBed } from '@angular/core/testing';
import { DARK_THEME_COLOR, LIGHT_THEME_COLOR, ThemeService } from './theme.service';

describe('ThemeService', () => {
  let service: ThemeService;
  let doc: Document;
  let meta: HTMLMetaElement;
  let systemDark = false;

  beforeEach(() => {
    localStorage.clear();
    systemDark = false;
    TestBed.configureTestingModule({});
    service = TestBed.inject(ThemeService);
    doc = TestBed.inject(DOCUMENT);
    doc.documentElement.classList.remove('dark');
    Object.defineProperty(doc.defaultView, 'matchMedia', {
      configurable: true,
      value: (query: string) => ({
        matches: query.includes('dark') && systemDark,
        addEventListener: () => undefined,
        removeEventListener: () => undefined
      })
    });
    meta = doc.createElement('meta');
    meta.setAttribute('name', 'theme-color');
    doc.head.appendChild(meta);
  });

  afterEach(() => meta.remove());

  it('follows the OS preference without persisting it when nothing is stored', () => {
    systemDark = true;
    service.initialize();

    expect(service.isDark()).toBe(true);
    expect(doc.documentElement.classList.contains('dark')).toBe(true);
    expect(localStorage.getItem('theme')).toBeNull();
  });

  it('defaults to light when the OS has no dark preference', () => {
    service.initialize();

    expect(service.isDark()).toBe(false);
    expect(meta.getAttribute('content')).toBe(LIGHT_THEME_COLOR);
  });

  it('respects a stored preference over the OS preference', () => {
    systemDark = true;
    localStorage.setItem('theme', 'light');
    service.initialize();

    expect(service.isDark()).toBe(false);
    expect(doc.documentElement.classList.contains('dark')).toBe(false);
  });

  it('toggles and persists the existing localStorage contract', () => {
    service.initialize();
    service.toggle();

    expect(service.isDark()).toBe(true);
    expect(localStorage.getItem('theme')).toBe('dark');
    expect(meta.getAttribute('content')).toBe(DARK_THEME_COLOR);

    service.toggle();
    expect(service.isDark()).toBe(false);
    expect(localStorage.getItem('theme')).toBe('light');
  });

  it('ignores unknown stored values', () => {
    localStorage.setItem('theme', 'sepia');
    service.initialize();

    expect(service.isDark()).toBe(false);
  });
});
