import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { API_BASE_URL } from '@core/config/api.config';
import { ResetPasswordComponent } from './reset-password-page.component';

describe('ResetPasswordComponent', () => {
  function setup() {
    TestBed.configureTestingModule({
      imports: [ResetPasswordComponent],
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()]
    });
    const fixture = TestBed.createComponent(ResetPasswordComponent);
    return { component: fixture.componentInstance, httpMock: TestBed.inject(HttpTestingController) };
  }

  it('accepts the emailed code with or without separator', () => {
    const { component } = setup();
    for (const code of ['123-456', '123456', ' 123 456 ']) {
      component.form.controls.token.setValue(code);
      expect(component.form.controls.token.valid).toBe(true);
    }
    component.form.controls.token.setValue('12-3456x');
    expect(component.form.controls.token.valid).toBe(false);
  });

  it('sends email, normalized code and password', () => {
    const { component, httpMock } = setup();
    component.form.setValue({
      email: 'person@example.test',
      token: '123456',
      password: 'new-pass-phrase',
      confirmPassword: 'new-pass-phrase'
    });
    component.reset();

    const req = httpMock.expectOne(`${API_BASE_URL}/auth/password/reset/`);
    expect(req.request.body).toEqual({ email: 'person@example.test', token: '123-456', new_password: 'new-pass-phrase' });
    req.flush({ data: { reset: true } });
    httpMock.verify();
  });
});
