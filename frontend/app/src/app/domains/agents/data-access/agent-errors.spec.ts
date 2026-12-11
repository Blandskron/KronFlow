import { HttpErrorResponse } from '@angular/common/http';
import { agentErrorMessage } from './agent-errors';

describe('agentErrorMessage', () => {
  const failure = (status: number, detail = 'Invalid internal token') =>
    new HttpErrorResponse({ status, error: { detail, error_code: `AGENT_CORE_${status}_X` } });

  it('never shows backend details, only a message chosen by status', () => {
    expect(agentErrorMessage(failure(502), 'x')).toContain('no está disponible');
    expect(agentErrorMessage(failure(503), 'x')).toContain('no está disponible');
    expect(agentErrorMessage(failure(403), 'x')).toContain('permiso');
    expect(agentErrorMessage(failure(0), 'x')).toContain('conectar');
    expect(agentErrorMessage(failure(500), 'Fallback')).toBe('Fallback');
    expect(agentErrorMessage(failure(422), 'Fallback')).not.toContain('Invalid internal token');
  });

  it('lets each flow explain its own statuses', () => {
    expect(agentErrorMessage(failure(422), 'Fallback', { 422: 'Documento ilegible' })).toBe('Documento ilegible');
    expect(agentErrorMessage(new Error('boom'), 'Fallback')).toBe('Fallback');
  });
});
