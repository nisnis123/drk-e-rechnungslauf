export function useBoardName() {
  const { access } = useAccess();
  return computed(() => access.value?.board_name || 'Oberstes Gremium');
}
