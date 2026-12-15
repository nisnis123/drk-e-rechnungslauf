export interface BrandingSettings {
  revision: number;
  drk_branding: boolean;
  custom_background: boolean;
  background_url: string;
  organization_name: string;
  organization_line_1: string;
  organization_line_2: string;
  organization_line_3: string;
  show_organization_name: boolean;
  accent_color: string;
  login_theme: 'dark' | 'light' | 'system';
  login_tint: boolean;
  logo_light_url: string | null;
  logo_dark_url: string | null;
  limits: { upload_bytes: number; upload_pixels: number; background_bytes: number; background_edge: number; background_pixels: number; logo_bytes: number; logo_width: number; logo_height: number };
  processed_image?: { input_bytes: number; output_bytes: number; original_width: number; original_height: number; width: number; height: number; resized: boolean; compressed: boolean };
}

export const useBranding = () => {
  const settings = useState<BrandingSettings | null>('branding', () => null);
  const apply = (value: BrandingSettings) => {
    if (!settings.value || value.revision >= settings.value.revision) settings.value = value;
  };
  const load = async () => { apply(await $fetch<BrandingSettings>('/api/v1/branding')); };
  const enabled = computed(() => settings.value?.drk_branding === true);
  const background = computed(() => settings.value?.background_url || '/branding/login-default.png');
  const organization = computed(() => settings.value?.show_organization_name ? settings.value.organization_name : '');
  const organizationLines = computed(() => settings.value?.show_organization_name
    ? [settings.value.organization_line_1, settings.value.organization_line_2, settings.value.organization_line_3] : []);
  const hasLogo = computed(() => enabled.value || !!settings.value?.logo_light_url || !!settings.value?.logo_dark_url);
  return { settings, enabled, background, organization, organizationLines, hasLogo, apply, load };
};
