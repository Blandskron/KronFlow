import { TestBed } from '@angular/core/testing';
import { vi } from 'vitest';
import { NetworkStatusService } from './network-status.service';

describe('NetworkStatusService', () => {
  it('follows the browser online and offline events', () => {
    const service = TestBed.inject(NetworkStatusService);
    const onLine = vi.spyOn(window.navigator, 'onLine', 'get');

    onLine.mockReturnValue(false);
    window.dispatchEvent(new Event('offline'));
    expect(service.online()).toBe(false);

    onLine.mockReturnValue(true);
    window.dispatchEvent(new Event('online'));
    expect(service.online()).toBe(true);
    onLine.mockRestore();
  });
});
