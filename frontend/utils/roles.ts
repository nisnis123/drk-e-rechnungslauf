export const applicationRoles = [
  { id: 'auditor', label: 'Auditprotokoll', description: 'Systemweite Rechnungs-, Buchungs- und Sicherheitsereignisse lesen und exportieren. Keine Freigabe- oder Bearbeitungsrechte.' },
  { id: 'org_reader', label: 'Organisation lesen', description: 'Die gesamte Organisationsstruktur ansehen.' },
  { id: 'org_editor', label: 'Organisation bearbeiten', description: 'Organisationseinheiten anlegen und ändern. Mitgliederzuordnung bleibt bei der Administration.' },
  { id: 'secretary', label: 'Sekretariat', description: 'Eingang und Rechnungen aller Organisationseinheiten bearbeiten.' },
  { id: 'treasurer', label: 'Kasse', description: 'Alle Budgets und Rechnungen verwalten; Eingänge und Fremdwährungen mit zwei Personen; eigene EUR-Ausgänge direkt versenden.' },
  { id: 'admin', label: 'Administration', description: 'Anmeldung, Benutzer, Rechte und Organisation verwalten. Finanzrechte werden gesondert vergeben.' },
];
export const roleName = (id: string) => applicationRoles.find(role => role.id === id)?.label || id;
