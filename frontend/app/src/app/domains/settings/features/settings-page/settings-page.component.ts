import { ChangeDetectionStrategy, Component, OnInit, computed, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { finalize } from 'rxjs';
import { LucideCopy, LucideRefreshCw, LucideSave, LucideSend, LucideTrash2, LucideUpload } from '@lucide/angular';
import { InviteMemberResponse, Tenant, TenantInvitation, TenantMembership } from '@domains/auth/domain/auth.model';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { TenantService } from '@domains/auth/data-access/tenant.service';
import { WorkspaceStateService } from '@core/services/workspace-state.service';
import { extractHttpErrorMessage } from '@core/utils/http-error';
import { PageHeaderComponent } from '@shared/ui';

type SettingsTab = 'company' | 'profile' | 'team';
type AlertKind = 'success' | 'error' | 'info';

interface AlertState {
  kind: AlertKind;
  text: string;
}

@Component({
  selector: 'kronflow-settings-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [ReactiveFormsModule, RouterLink, LucideCopy, LucideRefreshCw, LucideSave, LucideSend, LucideTrash2, LucideUpload, PageHeaderComponent],
  templateUrl: './settings-page.component.html',
  styleUrl: './settings-page.component.css'
})
export class SettingsPageComponent implements OnInit {
  readonly workspace = inject(WorkspaceStateService);
  readonly auth = inject(AuthService);
  private readonly tenants = inject(TenantService);
  private readonly route = inject(ActivatedRoute);
  private readonly fb = inject(FormBuilder);

  readonly activeTab = signal<SettingsTab>('company');
  readonly members = signal<TenantMembership[]>([]);
  readonly invitations = signal<TenantInvitation[]>([]);
  readonly companyAlert = signal<AlertState | null>(null);
  readonly profileAlert = signal<AlertState | null>(null);
  readonly teamAlert = signal<AlertState | null>(null);
  readonly lastInviteUrl = signal('');
  readonly teamLoading = signal(false);
  readonly savingCompany = signal(false);
  readonly savingProfile = signal(false);
  readonly uploadingLogo = signal(false);
  readonly uploadingAvatar = signal(false);
  readonly inviting = signal(false);
  readonly answering = signal(false);
  readonly pendingRoles = signal<Record<number, string>>({});
  readonly mfaBusy = signal(false);
  readonly mfaAlert = signal<AlertState | null>(null);
  readonly mfaSetupData = signal<{ secret: string; otpauth_uri: string } | null>(null);
  readonly mfaRecoveryCodes = signal<string[]>([]);

  readonly profileInitial = computed(() => this.auth.displayName().charAt(0).toUpperCase());
  readonly tenantInitial = computed(() => (this.auth.currentTenant()?.name || 'X').charAt(0).toUpperCase());
  readonly canManageTenant = computed(() => this.auth.hasPermission('tenants.manage'));
  readonly canManageMembers = computed(() => this.auth.hasPermission('members.manage'));

  readonly tabs: { id: SettingsTab; label: string }[] = [
    { id: 'company', label: 'Empresa' },
    { id: 'profile', label: 'Mi Perfil' },
    { id: 'team', label: 'Equipo' }
  ];

  readonly isOwner = computed(() => this.auth.hasRole('TENANT_OWNER'));

  /** Only an owner can give or change the first one. */
  readonly roleOptions = [
    { code: 'TENANT_OWNER', label: 'Propietario' },
    { code: 'VENDEDOR', label: 'Vendedor' },
    { code: 'TENANT_ADMIN', label: 'Administrador' },
    { code: 'MANAGER', label: 'Manager' },
    { code: 'AGENT_SUPERVISOR', label: 'Supervisor' },
    { code: 'AGENT_OPERATOR', label: 'Operador' },
    { code: 'VIEWER', label: 'Lector' }
  ];

  readonly jurisdictionOptions = [
    { code: 'CL', label: 'Chile (Ley 21.719 / 19.628)' },
    { code: 'EU', label: 'Unión Europea (GDPR)' },
    { code: 'LATAM', label: 'LATAM' }
  ] as const;

  readonly companyForm = this.fb.nonNullable.group({
    name: ['', Validators.required],
    legal_name: [''],
    tax_id: [''],
    country: ['CL', [Validators.maxLength(2)]],
    privacy_jurisdiction: ['CL' as 'CL' | 'EU' | 'LATAM', Validators.required],
    dpo_contact_email: ['', Validators.email],
    privacy_policy_url: [''],
    logo_url: ['']
  });

  readonly profileForm = this.fb.nonNullable.group({
    display_name: [''],
    first_name: [''],
    last_name: [''],
    phone: [''],
    timezone: ['America/Santiago'],
    locale: ['es-CL'],
    avatar_url: ['']
  });

  readonly inviteForm = this.fb.nonNullable.group({
    email: ['', [Validators.required, Validators.email]],
    roleCode: ['VENDEDOR', Validators.required]
  });

  readonly mfaConfirmForm = this.fb.nonNullable.group({
    code: ['', [Validators.required, Validators.pattern(/^\d{6}$/)]]
  });

  ngOnInit(): void {
    const tab = this.route.snapshot.queryParamMap.get('tab');
    if (tab === 'company' || tab === 'profile' || tab === 'team') {
      this.activeTab.set(tab);
    }

    this.patchCompanyForm();
    this.patchProfileForm();
    if (this.auth.externalSession()) {
      this.loadCompany();
    }
    if (this.canManageMembers()) {
      this.loadTeam();
    }
  }

  /** The form stays closed until it has every field: saving a half one would erase the rest. */
  loadCompany(): void {
    this.companyForm.disable();
    this.companyAlert.set(null);
    this.tenants.getCompany().subscribe({
      next: (company) => {
        this.updateCurrentTenant(company);
        this.companyForm.enable();
      },
      error: (error) =>
        this.companyAlert.set({ kind: 'error', text: extractHttpErrorMessage(error, 'No pudimos cargar los datos de la empresa.') })
    });
  }

  private updateCurrentTenant(company: Partial<Tenant>): void {
    const current = this.auth.currentTenant();
    if (current) {
      this.auth.setCurrentTenant({ ...current, ...company });
      this.patchCompanyForm();
    }
  }

  setTab(tab: SettingsTab): void {
    this.activeTab.set(tab);
    if (tab === 'team' && this.canManageMembers() && !this.members().length) {
      this.loadTeam();
    }
  }

  saveCompany(): void {
    const tenant = this.auth.currentTenant();
    if (!tenant || !this.canManageTenant()) {
      this.companyAlert.set({ kind: 'error', text: 'Tu rol actual no permite modificar la empresa.' });
      return;
    }
    if (this.companyForm.invalid) {
      this.companyForm.markAllAsTouched();
      return;
    }

    this.savingCompany.set(true);
    this.companyAlert.set(null);
    const { logo_url, ...fields } = this.companyForm.getRawValue();
    this.tenants.updateTenant(tenant.id, this.auth.externalSession() ? fields : { ...fields, logo_url }).subscribe({
      next: (updated) => {
        this.updateCurrentTenant(updated);
        this.companyAlert.set({ kind: 'success', text: 'Empresa actualizada.' });
        this.savingCompany.set(false);
      },
      error: () => {
        this.companyAlert.set({ kind: 'error', text: 'No pudimos actualizar la empresa. Revisa los datos.' });
        this.savingCompany.set(false);
      }
    });
  }

  saveProfile(): void {
    if (this.profileForm.invalid) {
      this.profileForm.markAllAsTouched();
      return;
    }

    this.savingProfile.set(true);
    this.profileAlert.set(null);
    this.auth.updateProfile(this.profileForm.getRawValue()).subscribe({
      next: () => {
        this.patchProfileForm();
        this.profileAlert.set({ kind: 'success', text: 'Perfil actualizado.' });
        this.savingProfile.set(false);
      },
      error: () => {
        this.profileAlert.set({ kind: 'error', text: 'No pudimos actualizar tu perfil.' });
        this.savingProfile.set(false);
      }
    });
  }

  uploadCompanyLogo(event: Event): void {
    const tenant = this.auth.currentTenant();
    const file = this.fileFromEvent(event);
    if (!tenant || !file) {
      return;
    }

    this.uploadingLogo.set(true);
    this.companyAlert.set(null);
    this.tenants.uploadTenantLogo(tenant.id, file).subscribe({
      next: (updated) => {
        this.auth.setCurrentTenant(updated);
        this.patchCompanyForm();
        this.companyAlert.set({ kind: 'success', text: 'Logo actualizado.' });
        this.uploadingLogo.set(false);
      },
      error: () => {
        this.companyAlert.set({ kind: 'error', text: 'No pudimos subir el logo.' });
        this.uploadingLogo.set(false);
      }
    });
  }

  uploadAvatar(event: Event): void {
    const file = this.fileFromEvent(event);
    if (!file) {
      return;
    }

    this.uploadingAvatar.set(true);
    this.profileAlert.set(null);
    this.auth.uploadAvatar(file).subscribe({
      next: () => {
        this.patchProfileForm();
        this.profileAlert.set({ kind: 'success', text: 'Foto actualizada.' });
        this.uploadingAvatar.set(false);
      },
      error: () => {
        this.profileAlert.set({ kind: 'error', text: 'No pudimos subir la foto.' });
        this.uploadingAvatar.set(false);
      }
    });
  }

  loadTeam(): void {
    const tenantId = this.auth.getTenantId();
    if (!tenantId || !this.canManageMembers()) {
      return;
    }

    this.teamLoading.set(true);
    this.teamAlert.set(null);
    this.tenants.listMembers(tenantId).subscribe({
      next: (members) => {
        this.members.set(members);
        this.pendingRoles.set(Object.fromEntries(members.map((member) => [member.id, this.primaryRole(member)])));
        this.loadInvitations(tenantId);
      },
      error: () => {
        this.teamAlert.set({ kind: 'error', text: 'No pudimos cargar el equipo.' });
        this.teamLoading.set(false);
      }
    });
  }

  inviteMember(): void {
    const tenantId = this.auth.getTenantId();
    if (!tenantId || this.inviteForm.invalid) {
      this.inviteForm.markAllAsTouched();
      return;
    }

    const value = this.inviteForm.getRawValue();
    this.inviting.set(true);
    this.teamAlert.set(null);
    this.lastInviteUrl.set('');
    this.tenants
      .inviteMember(tenantId, {
        email: value.email,
        role_code: value.roleCode,
        expires_in_days: 7
      })
      .subscribe({
        next: (result) => this.handleInviteResult(result, tenantId),
        error: (error) => {
          this.teamAlert.set({ kind: 'error', text: extractHttpErrorMessage(error, 'No pudimos crear la invitación.') });
          this.inviting.set(false);
        }
      });
  }

  setPendingRole(memberId: number, event: Event): void {
    const select = event.target as HTMLSelectElement;
    this.pendingRoles.update((roles) => ({ ...roles, [memberId]: select.value }));
  }

  saveMemberRole(member: TenantMembership): void {
    const tenantId = this.auth.getTenantId();
    const roleCode = this.pendingRoles()[member.id] || this.primaryRole(member);
    if (!tenantId || this.isCurrentUser(member)) {
      return;
    }

    this.tenants.updateMember(tenantId, member.id, { role_codes: [roleCode] }).subscribe({
      next: (updated) => {
        this.members.update((members) => members.map((item) => (item.id === updated.id ? updated : item)));
        this.teamAlert.set({ kind: 'success', text: 'Rol actualizado.' });
      },
      error: (error) => this.teamAlert.set({ kind: 'error', text: extractHttpErrorMessage(error, 'No pudimos actualizar el rol.') })
    });
  }

  removeMember(member: TenantMembership): void {
    const tenantId = this.auth.getTenantId();
    if (!tenantId || this.isCurrentUser(member)) {
      return;
    }

    this.tenants.removeMember(tenantId, member.id).subscribe({
      next: (updated) => {
        this.members.update((members) => members.map((item) => (item.id === updated.id ? updated : item)));
        this.teamAlert.set({ kind: 'success', text: 'Miembro revocado.' });
      },
      error: (error) => this.teamAlert.set({ kind: 'error', text: extractHttpErrorMessage(error, 'No pudimos revocar al miembro.') })
    });
  }

  /** Lets in someone who could not prove their email, or closes an invitation. */
  answerInvitation(invitation: TenantInvitation, action: 'approve' | 'revoke'): void {
    if (this.answering()) {
      return;
    }
    this.answering.set(true);
    this.teamAlert.set(null);
    const answer = action === 'approve' ? this.tenants.approveInvitation(invitation.id) : this.tenants.revokeInvitation(invitation.id);
    answer.pipe(finalize(() => this.answering.set(false))).subscribe({
      next: () => {
        this.lastInviteUrl.set('');
        this.loadTeam();
        this.teamAlert.set({ kind: 'success', text: action === 'approve' ? 'Ya está en el equipo.' : 'Invitación anulada.' });
      },
      error: (error) => this.teamAlert.set({ kind: 'error', text: extractHttpErrorMessage(error, 'No pudimos cambiar la invitación.') })
    });
  }

  /** Whoever is not an owner cannot change one. */
  isLocked(member: TenantMembership): boolean {
    return this.isCurrentUser(member) || member.status === 'revoked' || (!this.isOwner() && this.primaryRole(member) === 'TENANT_OWNER');
  }

  copyInviteUrl(): void {
    const value = this.lastInviteUrl();
    if (!value || !navigator.clipboard) {
      return;
    }
    void navigator.clipboard.writeText(value);
    this.teamAlert.set({ kind: 'info', text: 'Enlace copiado.' });
  }

  primaryRole(member: TenantMembership): string {
    return member.role_codes?.[0] || 'VIEWER';
  }

  roleLabel(roleCode: string): string {
    return this.roleOptions.find((role) => role.code === roleCode)?.label || roleCode;
  }

  memberInitial(member: TenantMembership): string {
    return (member.display_name || member.user_email || '?').charAt(0).toUpperCase();
  }

  isCurrentUser(member: TenantMembership): boolean {
    return member.user === this.auth.currentUser()?.id;
  }

  private loadInvitations(tenantId: number): void {
    this.tenants.listInvitations(tenantId).subscribe({
      next: (invitations) => {
        this.invitations.set(invitations);
        this.teamLoading.set(false);
      },
      error: () => {
        this.teamAlert.set({ kind: 'error', text: 'No pudimos cargar las invitaciones.' });
        this.teamLoading.set(false);
      }
    });
  }

  private handleInviteResult(result: InviteMemberResponse, tenantId: number): void {
    this.inviteForm.reset({ email: '', roleCode: 'VENDEDOR' });
    this.invitations.update((invitations) => [result.invitation, ...invitations.filter((item) => item.id !== result.invitation.id)]);
    if (result.invite_url) {
      this.lastInviteUrl.set(result.invite_url);
      this.teamAlert.set({ kind: 'info', text: 'Invitación creada. Si el correo no llega, comparte este enlace: solo se muestra una vez.' });
    } else {
      this.teamAlert.set({ kind: 'success', text: result.email_sent ? 'Invitación enviada.' : 'Invitación creada.' });
    }
    this.inviting.set(false);
    this.loadInvitations(tenantId);
  }

  private patchCompanyForm(): void {
    const tenant = this.auth.currentTenant();
    if (!tenant) {
      return;
    }
    this.companyForm.patchValue({
      name: tenant.name || '',
      legal_name: tenant.legal_name || '',
      tax_id: tenant.tax_id || '',
      country: tenant.country || 'CL',
      privacy_jurisdiction: tenant.privacy_jurisdiction || 'CL',
      dpo_contact_email: tenant.dpo_contact_email || '',
      privacy_policy_url: tenant.privacy_policy_url || '',
      logo_url: tenant.logo_url || ''
    });
  }

  private patchProfileForm(): void {
    const user = this.auth.currentUser();
    if (!user) {
      return;
    }
    this.profileForm.patchValue({
      display_name: user.profile.display_name || '',
      first_name: user.first_name || '',
      last_name: user.last_name || '',
      phone: user.profile.phone || '',
      timezone: user.profile.timezone || 'America/Santiago',
      locale: user.profile.locale || 'es-CL',
      avatar_url: user.profile.avatar_url || ''
    });
  }

  startMfaSetup(): void {
    if (this.mfaBusy()) return;
    this.mfaBusy.set(true);
    this.mfaAlert.set(null);
    this.auth.setupMfa().subscribe({
      next: (data) => {
        this.mfaSetupData.set(data);
        this.mfaRecoveryCodes.set([]);
        this.mfaBusy.set(false);
        this.mfaAlert.set({ kind: 'info', text: 'Escanea el secreto en tu app autenticadora y confirma el código.' });
      },
      error: () => {
        this.mfaBusy.set(false);
        this.mfaAlert.set({ kind: 'error', text: 'No pudimos iniciar la configuración MFA.' });
      }
    });
  }

  confirmMfaSetup(): void {
    if (this.mfaBusy() || this.mfaConfirmForm.invalid) {
      this.mfaConfirmForm.markAllAsTouched();
      return;
    }
    this.mfaBusy.set(true);
    this.mfaAlert.set(null);
    this.auth.confirmMfa(this.mfaConfirmForm.getRawValue().code.trim()).subscribe({
      next: (res) => {
        this.mfaBusy.set(false);
        this.mfaSetupData.set(null);
        this.mfaRecoveryCodes.set(res.recovery_codes || []);
        this.mfaConfirmForm.reset({ code: '' });
        this.mfaAlert.set({ kind: 'success', text: 'MFA activado. Guarda tus códigos de recuperación en un lugar seguro.' });
      },
      error: () => {
        this.mfaBusy.set(false);
        this.mfaAlert.set({ kind: 'error', text: 'Código MFA inválido o expirado.' });
      }
    });
  }

  private fileFromEvent(event: Event): File | null {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0] ?? null;
    input.value = '';
    return file;
  }
}
