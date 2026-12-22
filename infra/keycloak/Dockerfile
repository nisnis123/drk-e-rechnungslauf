# Refresh vendor OS errata without adding a package manager to the runtime.
# Pattern: https://www.keycloak.org/server/containers#_installing_additional_rpm_packages
FROM quay.io/keycloak/keycloak:26.8.4 AS vendor
FROM registry.access.redhat.com/ubi9/ubi:9.8 AS updates
COPY --from=vendor / /mnt/rootfs/
COPY infra/keycloak/block_compromised_ca.py /tmp/block_compromised_ca.py
RUN dnf -y update --installroot /mnt/rootfs --releasever 9 \
        --setopt=install_weak_deps=False --nodocs && \
    dnf -y install python3 openssl java-21-openjdk-headless && \
    dnf -y reinstall --installroot /mnt/rootfs --releasever 9 p11-kit p11-kit-trust \
        --setopt=install_weak_deps=False --nodocs && \
    python3 /tmp/block_compromised_ca.py /mnt/rootfs && \
    chroot /mnt/rootfs update-ca-trust extract && \
    python3 /tmp/block_compromised_ca.py /mnt/rootfs --check && \
    dnf --installroot /mnt/rootfs clean all && \
    rm -rf /mnt/rootfs/var/cache/dnf /mnt/rootfs/var/log/dnf*

FROM vendor
COPY --from=updates /mnt/rootfs/ /
COPY --chown=1000:0 infra/keycloak/themes/ /opt/keycloak/themes/
COPY --chown=1000:0 frontend/public/fonts/Merriweather-*.ttf frontend/public/fonts/OFL.txt /opt/keycloak/themes/drk/login/resources/fonts/
COPY --chown=1000:0 frontend/public/branding/rechnung.svg frontend/public/branding/login-default.png frontend/public/branding/drk-light.png frontend/public/branding/drk-dark.png /opt/keycloak/themes/drk/login/resources/img/
COPY --chown=1000:0 frontend/public/favicon.ico /opt/keycloak/themes/drk/login/resources/img/favicon.ico
USER 1000
