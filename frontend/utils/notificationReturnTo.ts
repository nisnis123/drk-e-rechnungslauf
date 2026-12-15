/** Only known internal notification destinations may survive the login flow. */
export function notificationReturnTo(value: unknown): string {
  return typeof value === 'string' && /^\/(?:startseite|posteingang(?:\?document=[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})?|rechnungen\/(?:RechnungseingangEinzelansicht|RechnungsausgangEinzelansicht|RechnungsDetails)\?id=(?:[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}|[1-9][0-9]{0,9})|rechnungen\/zuordnungsregeln|rechnungen\/stornos\?case=(?:[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}|[1-9][0-9]{0,9})|budget\/buchungen\?budget=[1-9][0-9]{0,17})$/.test(value) ? value : '/startseite';
}
