/** Generate reviewable, never automatically executed Exchange setup commands. */
export interface ExchangeSetupInput {
  clientId: string;
  principalId: string;
  address: string;
  controlAddress: string;
}

const guid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
// Deliberately restrict the command helper to ordinary ASCII mailbox addresses.
// No quotes, PowerShell expansion, OPATH operators, whitespace or wildcards.
const email = /^[a-z0-9](?:[a-z0-9._%+-]{0,62}[a-z0-9])?@(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/i;
const isGuid = (value: string) => guid.test(value) && value !== '00000000-0000-0000-0000-000000000000';
const isEmail = (value: string) => value.length <= 254 && email.test(value) && !value.includes('..');

export function exchangeSetup(input: ExchangeSetupInput): { errors: string[]; setup: string; verify: string } {
  const clientId = input.clientId.trim().toLowerCase();
  const principalId = input.principalId.trim().toLowerCase();
  const address = input.address.trim().toLowerCase();
  const controlAddress = input.controlAddress.trim().toLowerCase();
  const errors: string[] = [];
  if (!isGuid(clientId)) errors.push('Die Anwendungs-ID (Client-ID) der Postfach-App fehlt oder hat nicht das richtige Format.');
  if (!isGuid(principalId)) errors.push('Die Objekt-ID aus der Unternehmensanwendung fehlt oder hat nicht das richtige Format.');
  if (isGuid(clientId) && clientId === principalId) errors.push('Client-ID und Objekt-ID müssen unterschiedliche Kennungen sein.');
  if (!isEmail(address)) errors.push('Für die Befehle wird eine vollständige Rechnungspostfach-Adresse ohne Sonderzeichen wie Anführungszeichen benötigt.');
  if (!isEmail(controlAddress)) errors.push('Eine weitere vorhandene Postfachadresse wird für die Prüfung der Zugriffssperre benötigt.');
  if (address && address === controlAddress) errors.push('Das Kontrollpostfach muss ein anderes Postfach sein.');
  if (errors.length) return { errors, setup: '', verify: '' };

  const scope = `DRK-Mail-${clientId}`;
  const variables = `$appId = '${clientId}'\n  $principalId = '${principalId}'\n  $mailbox = '${address}'\n  $controlMailbox = '${controlAddress}'`;
  return {
    errors,
    setup: `# Einmalige Einrichtung einer eigenen, neuen Postfach-App.
# Zuerst Connect-ExchangeOnline im richtigen Vereinsmandanten ausfuehren.
& {
  $ErrorActionPreference = 'Stop'
  ${variables}
  $scopeName = '${scope}'
  $mailboxId = [guid](Get-Mailbox -Identity $mailbox).ExternalDirectoryObjectId
  $controlId = [guid](Get-Mailbox -Identity $controlMailbox).ExternalDirectoryObjectId
  if ($mailboxId -eq [guid]::Empty -or $controlId -eq [guid]::Empty -or $mailboxId -eq $controlId) {
    throw 'Rechnungs- und Kontrollpostfach muessen unterschiedliche, vorhandene Postfaecher sein.'
  }
  $filter = "ExternalDirectoryObjectId -eq '$mailboxId'"
  $recipients = @(Get-Recipient -Filter $filter)
  if ($recipients.Count -ne 1 -or [guid]$recipients[0].ExternalDirectoryObjectId -ne $mailboxId) {
    throw 'Abbruch: Der Filter muss genau das Rechnungspostfach treffen.'
  }
  if (@(Get-ServicePrincipal | Where-Object { $_.AppId -eq $appId -or $_.ObjectId -eq $principalId }).Count -gt 0 -or
      @(Get-ManagementScope | Where-Object { $_.Name -eq $scopeName }).Count -gt 0) {
    throw 'Die App oder ihr Bereich ist bereits in Exchange eingerichtet. Bestehende Rechte pruefen, nicht erneut anlegen.'
  }
  New-ServicePrincipal -AppId $appId -ObjectId $principalId -DisplayName 'DRK Rechnungspostfach' | Out-Null
  New-ManagementScope -Name $scopeName -RecipientRestrictionFilter $filter | Out-Null
  New-ManagementRoleAssignment -Name '${scope}-ReadWrite' -Role 'Application Mail.ReadWrite' -App $principalId -CustomResourceScope $scopeName | Out-Null
  New-ManagementRoleAssignment -Name '${scope}-Send' -Role 'Application Mail.Send' -App $principalId -CustomResourceScope $scopeName | Out-Null
  Write-Output 'Postfachrechte angelegt. Jetzt beide Zugriffstests ausfuehren.'
}`,
    verify: `# Nur Pruefung; es werden keine Nachrichten gelesen oder versendet.
& {
  $ErrorActionPreference = 'Stop'
  ${variables}
  $mailboxId = [guid](Get-Mailbox -Identity $mailbox).ExternalDirectoryObjectId
  $controlId = [guid](Get-Mailbox -Identity $controlMailbox).ExternalDirectoryObjectId
  if ($mailboxId -eq [guid]::Empty -or $controlId -eq [guid]::Empty -or $mailboxId -eq $controlId) {
    throw 'Ungueltige Postfaecher oder Kontrolladresse ist nur ein Alias desselben Postfachs.'
  }
  Write-Output 'Rechnungspostfach: Mail.ReadWrite und Mail.Send muessen InScope=True zeigen.'
  Test-ServicePrincipalAuthorization -Identity $principalId -Resource $mailbox | Format-Table RoleName, GrantedPermissions, InScope
  Write-Output 'Kontrollpostfach: Jede ausgegebene Berechtigung muss InScope=False zeigen.'
  Test-ServicePrincipalAuthorization -Identity $principalId -Resource $controlMailbox | Format-Table RoleName, GrantedPermissions, InScope
}`,
  };
}
