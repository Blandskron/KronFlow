import { ChangeDetectionStrategy, Component, OnInit, WritableSignal, computed, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { ActivatedRoute, RouterLink } from '@angular/router';
import { Observable, finalize } from 'rxjs';
import { LucideCopy, LucideRefreshCw, LucideSave, LucideSend, LucideTrash2, LucideUpload } from '@lucide/angular';
import { InviteMemberResponse, Tenant, TenantInvitation, TenantMembership, WorkspaceInfo } from '@domains/auth/domain/auth.model';
import { AuthService } from '@domains/auth/data-access/auth-api.service';
import { TenantService } from '@domains/auth/data-access/tenant.service';
import { WorkspaceStateService } from '@core/services/workspace-state.service';
import { extractHttpErrorMessage } from '@core/utils/http-error';
import { AccountDataComponent } from '@domains/settings/ui/account-data.component';
import { PageHeaderComponent } from '@shared/ui';

type SettingsTab = 'company' | 'profile' | 'team' | 'channels';
type AlertKind = 'success' | 'error' | 'info';

interface AlertState {
  kind: AlertKind;
  text: string;
}

@Component({
  selector: 'kronflow-settings-page',
  changeDetection: ChangeDetectionStrategy.OnPush,
  imports: [AccountDataComponent, ReactiveFormsModule, RouterLink, LucideCopy, LucideRefreshCw, LucideSave, LucideSend, LucideTrash2, LucideUpload, PageHeaderComponent],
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

  readonly workspaceInfo = signal<WorkspaceInfo | null>(null);
  readonly workspaceAlert = signal<AlertState | null>(null);
  readonly confirmingKey = signal(false);
  readonly rotatingKey = signal(false);
  readonly ingestKey = signal('');

  readonly profileInitial = computed(() => this.auth.displayName().charAt(0).toUpperCase());
  readonly tenantInitial = computed(() => (this.auth.currentTenant()?.name || 'X').charAt(0).toUpperCase());
  readonly canManageTenant = computed(() => this.auth.hasPermission('tenants.manage'));
  readonly canManageMembers = computed(() => this.auth.hasPermission('members.manage'));

  readonly tabs: { id: SettingsTab; label: string }[] = [
    { id: 'company', label: 'Empresa' },
    { id: 'profile', label: 'Mi Perfil' },
    { id: 'team', label: 'Equipo' },
    { id: 'channels', label: 'Canales' }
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
    privacy_policy_url: ['']
  });

  /** Only what belongs to KronFlow: the rest is of KronIAM. */
  readonly profileForm = this.fb.nonNullable.group({
    phone: ['', Validators.pattern(/^[0-9+()\-\s]{0,32}$/)],
    timezone: ['', Validators.required],
    locale: ['', [Validators.required, Validators.pattern(/^[a-z]{2}(-[A-Z]{2})?$/)]]
  });

  readonly inviteForm = this.fb.nonNullable.group({
    email: ['', [Validators.required, Validators.email]],
    roleCode: ['VENDEDOR', Validators.required]
  });

  ngOnInit(): void {
    const tab = this.route.snapshot.queryParamMap.get('tab');
    if (this.tabs.some(({ id }) => id === tab)) {
      this.setTab(tab as SettingsTab);
    }

    this.profileForm.disable();
    this.patchCompanyForm();
    this.loadCompany();
    this.loadProfile();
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
    // Shown once: leaving the section forgets it.
    this.ingestKey.set('');
    this.confirmingKey.set(false);
    if (tab === 'channels') {
      this.loadWorkspace();
    }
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
    this.tenants.updateCompany(this.companyForm.getRawValue()).subscribe({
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

  /** Closed until it has what is stored, as the one of the company. */
  loadProfile(): void {
    this.profileAlert.set(null);
    this.auth.getProfile().subscribe({
      next: (profile) => {
        this.profileForm.patchValue(profile);
        this.profileForm.enable();
      },
      error: (error) => this.profileAlert.set({ kind: 'error', text: extractHttpErrorMessage(error, 'No pudimos cargar tu perfil.') })
    });
  }

  saveProfile(): void {
    if (this.profileForm.invalid) {
      this.profileForm.markAllAsTouched();
      this.profileAlert.set({ kind: 'error', text: 'Revisa el teléfono, la zona horaria y el idioma.' });
      return;
    }
    this.save(this.savingProfile, this.profileAlert, this.auth.updateProfile(this.profileForm.getRawValue()), 'Perfil actualizado.', (profile) =>
      this.profileForm.patchValue(profile)
    );
  }

  changeAvatar(event: Event | null): void {
    const file = event && this.fileFromEvent(event);
    if (!event || file) {
      this.save(this.uploadingAvatar, this.profileAlert, this.auth.setAvatar(file), file ? 'Foto actualizada.' : 'Foto quitada.');
    }
  }

  changeLogo(event: Event | null): void {
    const file = event && this.fileFromEvent(event);
    if (!event || file) {
      this.save(this.uploadingLogo, this.companyAlert, this.tenants.setLogo(file), file ? 'Logo actualizado.' : 'Logo quitado.', (company) =>
        this.updateCurrentTenant(company)
      );
    }
  }

  loadWorkspace(): void {
    this.workspaceAlert.set(null);
    this.tenants.getWorkspace().subscribe({
      next: (info) => this.workspaceInfo.set(info),
      error: (error) => this.workspaceAlert.set({ kind: 'error', text: extractHttpErrorMessage(error, 'No pudimos cargar los datos de los canales.') })
    });
  }

  /** The second press confirms: the key in use stops working at once. */
  rotateKey(): void {
    if (!this.confirmingKey()) {
      this.confirmingKey.set(true);
      return;
    }
    this.confirmingKey.set(false);
    this.save(this.rotatingKey, this.workspaceAlert, this.tenants.rotateIngestKey(), 'Clave nueva creada. Cópiala ahora: no se vuelve a mostrar.', (made) =>
      this.ingestKey.set(made.ingest_key)
    );
  }

  private save<T>(
    busy: WritableSignal<boolean>,
    alert: WritableSignal<AlertState | null>,
    request: Observable<T>,
    text: string,
    done?: (value: T) => void
  ): void {
    busy.set(true);
    alert.set(null);
    request.pipe(finalize(() => busy.set(false))).subscribe({
      next: (value) => {
        done?.(value);
        alert.set({ kind: 'success', text });
      },
      error: (error) => alert.set({ kind: 'error', text: extractHttpErrorMessage(error, 'No pudimos guardar el cambio.') })
    });
  }

  loadTeam(): void {
    if (!this.canManageMembers()) {
      return;
    }

    this.teamLoading.set(true);
    this.teamAlert.set(null);
    this.tenants.listMembers().subscribe({
      next: (members) => {
        this.members.set(members);
        this.pendingRoles.set(Object.fromEntries(members.map((member) => [member.id, this.primaryRole(member)])));
        this.loadInvitations();
      },
      error: () => {
        this.teamAlert.set({ kind: 'error', text: 'No pudimos cargar el equipo.' });
        this.teamLoading.set(false);
      }
    });
  }

  inviteMember(): void {
    if (this.inviteForm.invalid) {
      this.inviteForm.markAllAsTouched();
      return;
    }

    const value = this.inviteForm.getRawValue();
    this.inviting.set(true);
    this.teamAlert.set(null);
    this.lastInviteUrl.set('');
    this.tenants
      .inviteMember({
        email: value.email,
        role_code: value.roleCode,
        expires_in_days: 7
      })
      .subscribe({
        next: (result) => this.handleInviteResult(result),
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

    this.tenants.updateMember(member.id, { role_codes: [roleCode] }).subscribe({
      next: (updated) => {
        this.members.update((members) => members.map((item) => (item.id === updated.id ? updated : item)));
        this.teamAlert.set({ kind: 'success', text: 'Rol actualizado.' });
      },
      error: (error) => this.teamAlert.set({ kind: 'error', text: extractHttpErrorMessage(error, 'No pudimos actualizar el rol.') })
    });
  }

  removeMember(member: TenantMembership): void {
    if (this.isCurrentUser(member)) {
      return;
    }

    this.tenants.removeMember(member.id).subscribe({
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
    this.copy(this.lastInviteUrl());
    this.teamAlert.set({ kind: 'info', text: 'Enlace copiado.' });
  }

  copyKey(): void {
    this.copy(this.ingestKey());
    this.workspaceAlert.set({ kind: 'info', text: 'Clave copiada.' });
  }

  private copy(value: string): void {
    void navigator.clipboard?.writeText(value);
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

  private loadInvitations(): void {
    this.tenants.listInvitations().subscribe({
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

  private handleInviteResult(result: InviteMemberResponse): void {
    this.inviteForm.reset({ email: '', roleCode: 'VENDEDOR' });
    this.invitations.update((invitations) => [result.invitation, ...invitations.filter((item) => item.id !== result.invitation.id)]);
    if (result.invite_url) {
      this.lastInviteUrl.set(result.invite_url);
      this.teamAlert.set({ kind: 'info', text: 'Invitación creada. Si el correo no llega, comparte este enlace: solo se muestra una vez.' });
    } else {
      this.teamAlert.set({ kind: 'success', text: result.email_sent ? 'Invitación enviada.' : 'Invitación creada.' });
    }
    this.inviting.set(false);
    this.loadInvitations();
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
      privacy_policy_url: tenant.privacy_policy_url || ''
    });
  }

  private fileFromEvent(event: Event): File | null {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0] ?? null;
    input.value = '';
    return file;
  }
}
