export interface NavigationLink {
  to: string;
  label: string;
  icon: string;
}

export interface TopicPage extends NavigationLink {
  permission: string;
  microsoftOnly?: boolean;
  description: string;
}

export interface NavigationTopic extends NavigationLink {
  group: 'Verein' | 'Administration';
  items: TopicPage[];
}

// Use the original pages as link destinations so bookmarks, history and page guards keep working.
export const navigationTopics: NavigationTopic[] = [
  {
    to: '/themen/budgets', group: 'Verein', label: 'Budgets', icon: 'wallet',
    items: [
      { to: '/budget/Dashboard', label: 'Budgetübersicht', icon: 'chart', permission: 'budget.read',
        description: 'Planwerte, Ausgaben und Einnahmen der Organisationseinheiten vergleichen.' },
      { to: '/budget/buchungen', label: 'Buchungsübersicht', icon: 'journal', permission: 'budget.read',
        description: 'Rechnungen und weitere Buchungen je Budget nachvollziehen.' },
      { to: '/budget/bankimport', label: 'Bankimport', icon: 'swap', permission: 'bank.import',
        description: 'Bankumsätze aus CSV oder camt.053 abgleichen und gesammelt buchen.' },
      { to: '/budget/budgetverwaltung', label: 'Budgets verwalten', icon: 'grid', permission: 'budget.manage',
        description: 'Vorjahresbudgets übertragen, in der Sammelbearbeitung planen und freigeben.' },
    ],
  },
  {
    to: '/themen/rechnungsausstellung', group: 'Administration', label: 'Rechnungsausstellung', icon: 'document',
    items: [
      { to: '/administration/rechnungssteller', label: 'Rechnungssteller', icon: 'building', permission: 'issuer.manage',
        description: 'Anschrift, Steuer- und Kontaktdaten des Vereins für Rechnungen pflegen.' },
      { to: '/administration/ausgangsrechnungen', label: 'Rechnungsvorgaben', icon: 'settings', permission: 'issuer.manage',
        description: 'Nummernkreis, Steuerbehandlung und Zahlungsziel für neue Rechnungen festlegen.' },
      { to: '/administration/steuergruende', label: 'Steuergründe', icon: 'percent', permission: 'issuer.manage',
        description: 'Begründungen für steuerfreie Leistungen verwalten.' },
      { to: '/administration/briefpapier', label: 'PDF-Briefpapier', icon: 'letterhead', permission: 'issuer.manage',
        description: 'Briefpapier hinterlegen und das Seitenlayout der Rechnungs-PDFs prüfen.' },
    ],
  },
  {
    to: '/themen/prozesse-freigaben', group: 'Administration', label: 'Prozesse & Freigaben', icon: 'workflow',
    items: [
      { to: '/administration/prozesse', label: 'Rechnungsprozesse', icon: 'workflow', permission: 'process.thresholds.manage',
        description: 'Prüfschritte und Wertgrenzen festlegen, Freigaben testen und signieren.' },
      { to: '/administration/budgetampel', label: 'Budgetampel', icon: 'signal', permission: 'budget.monitoring.manage',
        description: 'Warnstufen und zusätzliche Freigaben bei Budgetüberschreitungen regeln.' },
      { to: '/administration/rechnungseinstellungen', label: 'Weitere Rechnungseinstellungen', icon: 'settings', permission: 'process.thresholds.manage',
        description: 'Jahreswechsel und Berechtigung für eigenständige Gutschriften verwalten.' },
    ],
  },
  {
    to: '/themen/kommunikation', group: 'Administration', label: 'Kommunikation', icon: 'mail',
    items: [
      { to: '/administration/postfach', label: 'Rechnungspostfach', icon: 'inbox', permission: 'system.manage',
        description: 'Abruf und automatische Zuordnung eingehender Belege einrichten.' },
      { to: '/administration/benachrichtigungen', label: 'Benachrichtigungen', icon: 'bell', permission: 'system.manage',
        description: 'E-Mail-Versand und Benachrichtigungen für den Verein konfigurieren.' },
    ],
  },
  {
    to: '/themen/benutzer-zugriff', group: 'Administration', label: 'Benutzer & Zugriff', icon: 'users',
    items: [
      { to: '/administration/benutzer', label: 'Benutzer & Rechte', icon: 'user', permission: 'users.manage',
        description: 'Konten verwalten, Rollen vergeben und Zugänge sperren.' },
      { to: '/administration/gruppen', label: 'Gruppen', icon: 'users', permission: 'users.manage',
        description: 'Mitgliedschaften und gemeinsame Berechtigungen pflegen.' },
      { to: '/administration/identitaet', label: 'Anmeldung & Identität', icon: 'shield', permission: 'system.manage',
        description: 'Keycloak oder Microsoft Entra als Anmeldedienst einrichten.' },
      { to: '/administration/bereitstellung', label: 'Microsoft-Bereitstellung', icon: 'swap', permission: 'system.manage',
        microsoftOnly: true, description: 'Benutzer und Gruppen mit Microsoft Entra synchronisieren.' },
    ],
  },
  {
    to: '/themen/system-datenschutz', group: 'Administration', label: 'System & Datenschutz', icon: 'settings',
    items: [
      { to: '/administration/erscheinungsbild', label: 'Erscheinungsbild', icon: 'palette', permission: 'system.manage',
        description: 'Logo und Farben der Anwendung an das Vereinsdesign anpassen.' },
      { to: '/administration/lokale-ki', label: 'Lokale KI (experimentell)', icon: 'scan', permission: 'system.manage',
        description: 'Lokale Texterkennung und Datenvorschläge für PDF-Belege einrichten.' },
      { to: '/administration/aufbewahrung', label: 'Aufbewahrung & Löschung', icon: 'archive', permission: 'retention.manage',
        description: 'Aufbewahrungsfristen, Löschsperren und Löschläufe überprüfen.' },
    ],
  },
];

export function navigationPath(path: string) {
  return path.replace(/\/+$/, '').toLowerCase();
}

export function visibleTopics(can: (permission: string) => boolean, provider: string | null) {
  return navigationTopics.map(topic => ({
    ...topic,
    items: topic.items.filter(item => can(item.permission) && (!item.microsoftOnly || provider === 'microsoft')),
  })).filter(topic => topic.items.length > 0);
}

export function topicEntry(topic: NavigationTopic): NavigationLink {
  return topic.items.length === 1 ? topic.items[0]! : topic;
}

export function topicForPage(topics: NavigationTopic[], path: string) {
  const key = navigationPath(path);
  return topics.find(topic => topic.items.some(item => navigationPath(item.to) === key));
}
