export const auditLabels: Record<string, string> = {
  'inbox.reference_reserved': 'Käuferreferenz für Budget reserviert',
  'mail.diagnostics_enabled': 'Versanddiagnose für 15 Minuten aktiviert',
  'mail.diagnostics_viewed': 'Versanddiagnose eingesehen',
  'workflow.direct_debit_blocked': 'Lastschriftsperre bestätigt',
  'payment.method_changed': 'Zahlungsart geändert',
  'payment.method_migrated': 'Zahlungsart wegen Skonto automatisch korrigiert',
  'invoice.returned_to_draft': 'Rechnung in den Entwurf zurückgesetzt',
  'invoice.dispatch_prepared': 'Versandvorschau erstellt', 'invoice.dispatch_dates_refreshed': 'Versanddaten nach Tageswechsel aktualisiert',
  'invoice.delivery_confirmed': 'Versand bestätigt', 'workflow.SENT2CUSTOMER.MANUAL': 'Rechnung anderweitig versandt',
  'workflow.REMINDER_1_SENT.MANUAL': 'Erste Zahlungserinnerung anderweitig versandt', 'workflow.REMINDER_2_SENT.MANUAL': 'Zweite Zahlungserinnerung anderweitig versandt',
  'manual.book': 'Manuelle Budgetbuchung erfasst', 'manual.reverse': 'Budgetbuchung storniert',
  'branding.updated': 'Erscheinungsbild geändert', 'branding.background_updated': 'Hintergrundbild geändert', 'branding.background_reset': 'Hintergrundbild zurückgesetzt', 'branding.logo_updated': 'Organisationslogo geändert', 'branding.logo_reset': 'Organisationslogo zurückgesetzt',
  'letterhead.draft_saved': 'Briefpapierentwurf gespeichert', 'letterhead.source_uploaded': 'Briefpapiervorlage hochgeladen', 'letterhead.source_removed': 'Briefpapiervorlage entfernt', 'letterhead.published': 'Briefpapier veröffentlicht',
  'issuer.updated': 'Rechnungssteller geändert', 'outgoing.number_reserved': 'Rechnungsnummer reserviert', 'outgoing.recipient_saved': 'Rechnungsempfänger gespeichert', 'outgoing.settings_updated': 'Rechnungsvorgaben geändert', 'outgoing.template_saved': 'Rechnungsvorlage gespeichert', 'outgoing.template_deleted': 'Rechnungsvorlage entfernt',
  'inbox.assigned': 'Posteingang einem Budget zugeordnet', 'inbox.xml_copy_linked': 'XML-Ausfertigung nachträglich zugeordnet', 'inbox.ignored': 'Posteingang zurückgestellt', 'inbox.invoice_created': 'Rechnung aus dem Posteingang erfasst', 'inbox.attachments_resolved': 'Mailanhänge zu Rechnungen zugeordnet', 'inbox.message_disposed': 'Mail abschließend eingeordnet', 'inbox.move_retried': 'Mailverschiebung erneut angefordert', 'inbox.rule_saved': 'Zuordnungsregel gespeichert', 'inbox.ai_classified': 'Zuordnungsvorschlag erstellt',
  'mail.delivery_resolved': 'Versandstatus nach Prüfung geklärt', 'notifications.policy_updated': 'Benachrichtigungsregeln geändert', 'organization.group_assigned': 'Gruppe einer Organisationseinheit zugeordnet', 'organization.group_removed': 'Gruppenzuordnung entfernt',
  'retention.hold_created': 'Aufbewahrungssperre gesetzt', 'retention.hold_released': 'Aufbewahrungssperre aufgehoben', 'retention.policy_updated': 'Aufbewahrungsregeln geändert', 'retention.run_requested': 'Aufbewahrungslauf angefordert', 'retention.standard_adopted': 'Aufbewahrungsstandard übernommen', 'ai.updated': 'Lokale KI konfiguriert', 'ai.tested': 'Lokale KI getestet',
  'process.reauthentication_failed': 'Erneute Anmeldung zur Prozessfreigabe fehlgeschlagen',
  'process.draft_deleted': 'Prozessentwurf gelöscht', 'organization.temporary_responsibility': 'Vertretung befristet zugewiesen',
  'review.ask': 'Rückfrage gestellt', 'review.reply': 'Rückfrage beantwortet', 'review.withdraw': 'Rückfrage zurückgezogen',
  'process.draft_created': 'Prozessentwurf angelegt', 'process.draft_updated': 'Prozessentwurf bearbeitet',
  'process.signed_activated': 'Prozess signiert und aktiviert',
  'process.top_level_approval': 'Freigabe im obersten gewählten Gremium eingerichtet',
  'identity.provider_prepared': 'Anmeldedienst vorbereitet', 'identity.provider_discarded': 'Anmeldeentwurf verworfen',
  'identity.provider_activated': 'Anmeldedienst aktiviert', 'identity.provider_reset': 'Anmeldung durch Betreiber zurückgesetzt',
  'identity.bound': 'Externe Identität zugeordnet', 'identity.local_roles_changed': 'Direkte Rollen geändert',
  'user.suspended': 'Benutzer lokal gesperrt', 'user.suspension_lifted': 'Lokale Benutzersperre aufgehoben',
  'user.profile_updated': 'Benutzerprofil geändert',
  'scim.credential_created': 'SCIM-Schlüssel erzeugt', 'scim.credential_revoked': 'SCIM-Schlüssel widerrufen',
  'scim.group_roles_changed': 'Gruppenrollen geändert', 'scim.created': 'SCIM-Ressource angelegt',
  'scim.replaced': 'SCIM-Ressource ersetzt', 'scim.patched': 'SCIM-Ressource aktualisiert', 'scim.deleted': 'SCIM-Ressource entfernt',

  'budget.limit_approved': 'Zusätzliche Einzelfreigabe erteilt', 'budget.monitoring_state': 'Budgetampel geändert', 'budget.monitoring_policy_updated': 'Budgetregeln geändert', 'budget.updated': 'Budget geändert',
  'mail.delivery_failed': 'E-Mail konnte nicht zugestellt werden',
  'mail.resend_queued': 'Erneuten Versand beauftragt',
  'mail.redelivered': 'Erneuter Versand vom Mailserver bestätigt',
  'mail.resent_manually': 'Erneuten Versand anderweitig dokumentiert',
  'mail.receipt_confirmed': 'Zugang ohne erneuten Versand bestätigt',
  'mail.accepted_by_server': 'Versand vom Mailserver bestätigt', 'workflow.PROCESS_CLOSED': 'Zahlungseingang gebucht und Vorgang abgeschlossen', 'workflow.REMINDER_1_SENT': 'Erste Zahlungserinnerung versandt', 'workflow.REMINDER_2_SENT': 'Zweite Zahlungserinnerung versandt', 'workflow.DUNNING': 'Mahnung veranlasst', 'budget.booked': 'Budgetbuchung erfasst', 'process.treasury_review_required': 'Zusätzliche Leitungsfreigabe für den einzigen Kassier angefordert', 'audit.exported': 'Auditprotokoll exportiert', 'inbox.inline_image_classified': 'Eingebettetes Mailbild eingeordnet', 'invoice.source_changed': 'Rechnungsquelle gewechselt; Erstprüfung erneut erforderlich', 'process.legacy_adopted': 'Bestandsprozess signierter Version zugeordnet', 'invoice.reassigned': 'Budgetzuordnung korrigiert; Freigaben neu angefordert', 'invoice.create': 'Rechnung erfasst', 'invoice.created': 'Rechnung erfasst',
  'invoice.update_invoice': 'Rechnungsdaten geändert', 'invoice.incoming_reviewed': 'Eingangsbeleg erneut geprüft',
  'invoice.regenerated': 'Ausgangsbeleg neu erzeugt', 'invoice.delete_invoice': 'Rechnung verworfen und archiviert',
  'invoice.upload_invoice_file': 'Originaldatei gespeichert', 'invoice.upload_invoice_xml': 'XML gespeichert',
  'workflow.BUDGET_APPROVAL': 'Vom Budget zur Zahlung freigegeben', 'workflow.LEAD_APPROVAL': 'Von übergeordneter Leitung freigegeben', 'workflow.FOREIGN_REVIEW': 'Fremdwährungsrechnung geprüft',
  'workflow.SEND2CHECK': 'Sachliche Erstprüfung bestätigt', 'workflow.INVOICE_OK': 'Durch zweite Person freigegeben',
  'workflow.INVOICE_OK_NOTIFY': 'Durch zweite Person freigegeben', 'workflow.CHECKED': 'Zahlung vorbereitet',
  'workflow.ASSIGNED': 'Sachliche Erstprüfung bestätigt', 'workflow.SEND2CHECK51': 'Sachliche Erstprüfung bestätigt',
  'workflow.CHECKED_BY_BUDGET_OWNER2GL': 'Budgetprüfung abgeschlossen', 'workflow.SEND2GL': 'An Vereinsleitung weitergeleitet',
  'workflow.PENDIG': 'Ausgangsrechnung zur Freigabe gegeben', 'workflow.SENT2CUSTOMER': 'Versand vorgemerkt',
  'workflow.MARK_AS_PAID': 'Zahlung erfasst', 'workflow.paid': 'Zahlung erfasst', 'workflow.declined': 'Rechnung abgelehnt',
  'workflow.cancelled': 'Ausgangsworkflow intern abgebrochen',
  'workflow.cancelled_with_storno': 'Ausgangsworkflow mit Stornorechnung abgebrochen',
  'invoice.supplier_cancelled': 'Durch Lieferantenstorno beendet; Budgetbindung freigegeben',
  'invoice.supplier_refund_requested': 'Lieferantenstorno: Rückzahlungsprüfung für Kasse eröffnet',
  'invoice.refund_received': 'Rückzahlung bestätigt und Budget gutgeschrieben',
  'invoice.refund_not_required': 'Kasse: keine Rückzahlung erforderlich',
  'invoice.supplier_credit': 'Eingehende Teilgutschrift zugeordnet',
  'invoice.customer_credit': 'Ausgehender Korrekturbeleg zugestellt',
  'invoice.customer_refund_submitted': 'Korrektur zur Rückzahlung eingereicht',
  'invoice.customer_refund_revised': 'Teilgutschrift überarbeitet',
  'invoice.customer_refund_queued': 'Korrekturbeleg zum Versand vorgemerkt',
  'invoice.customer_refund_delivered': 'Zustellung des Korrekturbelegs bestätigt',
  'invoice.credit_queued': 'Teilgutschrift zum Versand vorgemerkt',
  'invoice.credit_delivery_documented': 'Zustellung der Teilgutschrift dokumentiert',
  'self_billing.mode_updated': 'Zugriff auf eigenständige Gutschriften geändert',
  'invoice.self_billing_submitted': 'Gutschrift nach § 14 UStG zur Auszahlung eingereicht',
  'invoice.self_billing_queued': 'Gutschrift nach § 14 UStG zum Versand vorgemerkt',
  'invoice.self_billing_delivered': 'Zustellung der Gutschrift nach § 14 UStG bestätigt',
  'invoice.storno_delivered': 'Zustellung der Stornorechnung bestätigt',
  'budget.donation_default': 'Standardbudget für Spenden geändert',
  'bank_import.booked': 'Kontoauszug verbucht',
  'payment.returned': 'Zahlung zurückgegeben · Vorgang wieder geöffnet',
  'payment.return_reviewed': 'Zahlungsrückgabe geprüft',
  'payment.return_remind': 'Zahlungserinnerung nach Rückbuchung erfasst',
  'payment.return_stop': 'Vorgang nach Rückbuchung eingestellt',
  'payment.return_replace': 'Rechnung nach Rückbuchung ersetzt',
  'payment.return_replacement': 'Ersatzrechnung erstellt',
  'payment.return_settled': 'Rückbuchung nach erneutem Zahlungseingang abgeschlossen',
  'bank_import.observed': 'Zahlung vor Freigabe erfasst · Nachprüfung offen',
  'bank_import.reviewed': 'Nachprüfung des Kontoauszugs abgeschlossen',
  'bank_import.settled': 'Zahlung durch Kontoauszug nachgewiesen',
  'invoice.settlement_payment': 'Zahlung erfasst',
  'invoice.settlement_goodwill': 'Restbetrag erlassen',
  'invoice.waiver_requested': 'Restverzicht beantragt',
  'invoice.waiver_withdrawn': 'Antrag auf Restverzicht zurückgezogen',
  'invoice.waiver_rejected': 'Restverzicht abgelehnt',
  'invoice.waiver_partially_approved': 'Restverzicht für einzelne Budgets freigegeben',
  'invoice.waiver_approved': 'Restverzicht freigegeben',
  'invoice.settlement_discount': 'Skonto gewährt',
  'invoice.settlement_refund': 'Rückzahlung erfasst',
  'invoice.settlement_offset': 'Verrechnung erfasst',
  'invoice.settlement_offset_received': 'Mit Gutschrift verrechnet',
  'invoice.balance_settled': 'Rechnung ausgeglichen',
  'invoice.archive_invoice': 'Rechnung archiviert', 'invoice.unarchive_invoice': 'Rechnung aus Archiv geholt' };
export function auditLabel(action: string) { return auditLabels[action] || (action.startsWith('workflow.REVIEW_') ? 'Zusätzliche Prüfung bestätigt' : action); }
export function auditValue(value: unknown): string {
  if (value == null || value === '') return '–';
  if (typeof value === 'boolean') return value ? 'Ja' : 'Nein';
  if (typeof value === 'object') return JSON.stringify(value, null, 2);
  return String(value);
}

export function reauthenticationHint(details: Record<string, unknown>): string {
  const failure = details.failure;
  if (failure === 'SECRET_DECRYPTION_FAILED') return 'Die App konnte gespeicherte Anmeldedaten nicht entschlüsseln. Der Serverbetreiber muss prüfen, ob der ursprüngliche Verschlüsselungsschlüssel in allen Backend-Containern verwendet wird.';
  if (failure === 'DNS_LOOKUP_FAILED') return 'Der Server konnte die Adresse des Anmeldedienstes nicht auflösen. DNS-Konfiguration und Netzwerkzugriff des Backend-Containers prüfen.';
  if (failure === 'TLS_ERROR') return 'Die verschlüsselte Verbindung zum Anmeldedienst ist fehlgeschlagen. Zertifikatsprüfung, Zertifikatsspeicher und gegebenenfalls eine TLS-Prüfung im Firmennetz kontrollieren.';
  if (failure === 'CONNECTION_TIMEOUT' || failure === 'CONNECTION_FAILED') return 'Der Server konnte die Verbindung zum Anmeldedienst nicht abschließen. Ausgehenden HTTPS-Zugriff und Erreichbarkeit aus dem Backend-Container prüfen.';
  if (details.exchange_step === 'provider_metadata') return 'Die App konnte die Anbieterinformationen oder Signaturschlüssel nicht laden. Die Details zeigen die Kategorie des Verbindungs- oder Antwortfehlers.';
  if (details.oauth_error === 'invalid_client') return 'Der Anmeldedienst hat die Zugangsdaten der App abgelehnt. Client-ID, Wert und Ablaufdatum des Client-Geheimnisses in Anmeldung & Identität prüfen. Der Microsoft-Fehlercode steht in den Details.';
  if (details.oauth_error === 'invalid_grant') return 'Der Anmeldedienst hat den Anmeldecode abgelehnt. Mögliche Gründe sind ein abgelaufener oder bereits eingelöster Code oder eine abweichende PKCE-Bestätigung. Die Details helfen, die Ursache zu bestimmen. Den Vorgang neu starten; die Rücksprungadresse nicht erneut laden.';
  if (details.http_status) return `Der Anmeldedienst hat mit HTTP ${details.http_status} geantwortet. In den Details stehen verfügbare OAuth- und Microsoft-Fehlercodes sowie Kennungen zum Abgleich mit den Microsoft-Anmeldeprotokollen.`;
  if (details.exchange_step === 'token_response') return 'Der Anmeldedienst hat geantwortet, die App konnte die Tokenantwort jedoch nicht akzeptieren. Die Fehlerkategorie in den Details nennt die fehlende oder unzulässige Angabe.';
  if (details.stage === 'token_exchange') return 'Der Fehler trat beim Abruf der Anmeldebestätigung auf, noch vor der Prüfung von Anmeldezeitpunkt und Konto. Ältere Ereignisse enthalten nur diesen Prüfschritt; nach einem Diagnose-Update den Vorgang erneut starten.';
  if (details.stage === 'authentication_time') return 'Der Nachweis für eine frische Anmeldung fehlt oder liegt außerhalb des zulässigen Zeitraums. Bei Microsoft den ID-Token-Anspruch auth_time sowie die Serverzeit prüfen.';
  if (details.stage === 'original_session') return 'Die ursprüngliche Browsersitzung war nicht mehr gültig. In der App neu anmelden und die Bestätigung in demselben Browser starten.';
  if (details.stage === 'same_account') return 'Die Bestätigung erfolgte mit einem anderen Konto. Für die Bestätigung das Konto des bearbeitenden Administrators verwenden.';
  if (details.stage === 'administrator_permission') return 'Zum Zeitpunkt der Bestätigung fehlte die Administratorberechtigung. Direkte Rollen und synchronisierte Gruppen prüfen.';
  if (details.stage === 'unchanged_draft') return 'Der gespeicherte Entwurf oder seine Zuständigkeiten haben sich geändert. Den aktuellen Stand neu laden, prüfen und bestätigen.';
  return 'Die Anmeldebestätigung konnte nicht verifiziert werden. Die Details nennen den fehlgeschlagenen Prüfschritt.';
}
