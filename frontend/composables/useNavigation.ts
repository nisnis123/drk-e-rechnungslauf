import { navigationPath, topicEntry, topicForPage, visibleTopics } from '~/utils/navigation';

export const useNavigation = () => {
  const { can } = useAccess();
  const { providerKind } = useAuth();
  const route = useRoute();
  const topics = computed(() => visibleTopics(can, providerKind.value));
  const overview = computed(() => topics.value.find(topic => topic.to === navigationPath(route.path)));
  const currentTopic = computed(() => topicForPage(topics.value, route.path));
  const sectionTopic = computed(() => {
    const topic = currentTopic.value;
    return topic && topic.items.length > 1 ? topic : undefined;
  });
  const linksFor = (group: 'Verein' | 'Administration') => topics.value
    .filter(topic => topic.group === group)
    .map(topic => ({ ...topicEntry(topic), show: true }));

  const groups = computed(() => [
    { label: 'Arbeitsplatz', sections: [
      { label: '', items: [
        { to: '/startseite', label: 'Übersicht', icon: 'home', show: true },
      ] },
      { label: 'Rechnungen', items: [
        { to: '/posteingang', label: 'Posteingang', icon: 'inbox', show: can('invoice.read') },
        { to: '/rechnungen/Rechnungseingang', label: 'Eingangsrechnungen', icon: 'inbox', show: can('invoice.read') },
        { to: '/rechnungen/Rechnungsausgang', label: 'Ausgangsrechnungen', icon: 'send', show: can('invoice.read') },
        { to: '/versand', label: 'Versandkontrolle', icon: 'send', show: can('mail.manage') },
      ] },
      { label: 'Stammdaten', items: [
        { to: '/rechnungen/adressbuch', label: 'Adressbuch', icon: 'user', show: can('invoice.write') || can('contacts.manage') },
        { to: '/rechnungen/vorlagen', label: 'Rechnungsvorlagen', icon: 'document', show: can('invoice.write') || can('templates.manage') },
      ] },
    ] },
    { label: 'Verein', sections: [
      { label: '', items: [
        ...linksFor('Verein'),
        { to: '/organisationseinheit/Organisationseinheit', label: 'Organisation', icon: 'organization', show: can('organization.read') },
        { to: '/auditprotokoll', label: 'Auditprotokoll', icon: 'clipboardList', show: can('audit.read') },
      ] },
    ] },
    { label: 'Administration', sections: [
      { label: '', items: linksFor('Administration') },
    ] },
  ].map(group => ({
    ...group,
    sections: group.sections.map(section => ({
      ...section, items: section.items.filter(item => item.show),
    })).filter(section => section.items.length),
  })).filter(group => group.sections.length));
  return { groups, overview, sectionTopic };
};
