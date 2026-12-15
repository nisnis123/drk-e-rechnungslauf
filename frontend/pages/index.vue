<script setup>
definePageMeta({
  middleware: 'auth',
});

onMounted(() => {
  // This will either go to startseite (if authenticated)
  // or redirect to login (if not authenticated)
  navigateTo('/startseite');
});
</script>

<template>
  <div class="flex items-center justify-center h-screen">
    <p>Weiterleitung...</p>
  </div>
</template>