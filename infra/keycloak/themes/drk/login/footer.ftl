<#-- Only presentation; all forms, errors, CSRF and authenticators remain upstream. -->
<#macro content>
  <div class="drk-backdrop" aria-hidden="true"><img src="${url.resourcesPath}/img/login-default.png" alt="" /></div>
  <div class="drk-wordmark" role="banner">
    <div class="drk-product"><img src="${url.resourcesPath}/img/rechnung.svg" width="44" height="44" alt="" /><span>Rechnungsverwaltung<small>${msg("drkTogether")}</small><small class="drk-organization"></small></span></div>
    <span class="drk-logo<#if properties.drkBranding != "true"> drk-default-disabled</#if>"><img src="${url.resourcesPath}/img/drk-light.png" width="144" height="48" alt="Organisationslogo" /></span>
  </div>
  <div class="drk-footer">
    <p>${msg("drkPurpose")}</p>
  </div>
</#macro>
