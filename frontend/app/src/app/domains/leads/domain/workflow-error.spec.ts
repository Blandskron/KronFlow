import { HttpErrorResponse } from '@angular/common/http';

import { workflowErrorMessage } from './workflow-error';

const failure = (error: unknown, status = 422) => new HttpErrorResponse({ status, error });

describe('workflowErrorMessage', () => {
  it('lists the compiler findings from the error envelope', () => {
    const err = failure({
      detail: 'Workflow validation failed',
      error_code: 'OPERATIONAL_422_WORKFLOW_VALIDATION_FAILED',
      errors: [
        { field: null, code: 'invalid', message: 'Workflow must contain exactly one trigger node' },
        { field: null, code: 'invalid', message: "Node 'e1' is unreachable from the trigger" },
      ],
    });

    expect(workflowErrorMessage(err, 'fallback')).toBe(
      "Workflow must contain exactly one trigger node · Node 'e1' is unreachable from the trigger"
    );
  });

  it('still reads the nested shape of older builds', () => {
    const err = failure({ detail: { message: 'Workflow validation failed', errors: ['Missing trigger'] } });
    expect(workflowErrorMessage(err, 'fallback')).toBe('Missing trigger');
  });

  it('falls back to the detail text, then to the caller message', () => {
    expect(workflowErrorMessage(failure({ detail: 'Workflow not found', errors: [] }, 404), 'fallback')).toBe(
      'Workflow not found'
    );
    expect(workflowErrorMessage(failure(null, 0), 'No pudimos publicar.')).toBe('No pudimos publicar.');
  });
});
