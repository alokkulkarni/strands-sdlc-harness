# syntax=docker/dockerfile:1.7
# The build host image (SDD §6.5, REQ-RUN-005; D-89, D-100): M07's Linux stand-in for a macOS build host, a key-only
# sshd whose admin account may run only the host's helper, `sdlc-runuser`, which creates and removes one user and
# folder per run. The run users' commands come in through the Strands SSH sandbox. No credential is in the image: the
# admin's public key is mounted at start (`/run/secrets/build-host-admin.pub`) and each run user's comes with `create`.
#
# Build with docker/build-host/build.sh <tag> <admin user>, which passes the base image and the apt snapshot from
# docker/versions.env (carried SH-ADR-0010) and the admin user (the host's `adminUser` in governance/build-hosts.yaml).
ARG UBUNTU_IMAGE
FROM ${UBUNTU_IMAGE}
ARG UBUNTU_SNAPSHOT
ARG ADMIN_USER

COPY docker/runner/apt-install.sh /usr/local/lib/sdlc/apt-install.sh
RUN test -n "${UBUNTU_SNAPSHOT}" \
    && bash /usr/local/lib/sdlc/apt-install.sh "${UBUNTU_SNAPSHOT}" openssh-server sudo procps git \
    && rm -rf /usr/local/lib/sdlc

# The admin, in the admin group sshd allows; run users go in `sdlc-run`, under /home/runs, which no user may list. The
# base image's own `ubuntu` user goes. `*` is no password, not a locked account, so key logins still work. Every key
# is in root's /etc/ssh/authorized_keys, outside the homes; an ssh session's umask is 077.
RUN test -n "${ADMIN_USER}" \
    && userdel --remove ubuntu \
    && groupadd --system sdlc-admin \
    && groupadd --system sdlc-run \
    && useradd --create-home --shell /bin/bash --groups sdlc-admin "${ADMIN_USER}" \
    && usermod --password '*' "${ADMIN_USER}" \
    && install -d -m 0711 /home/runs \
    && install -d -m 0755 /etc/ssh/authorized_keys \
    && install -d -m 0700 /var/lib/sdlc-runuser \
    && echo 'session optional pam_umask.so umask=0077 nousergroups' >> /etc/pam.d/sshd \
    && echo "${ADMIN_USER} ALL=(root) NOPASSWD: /usr/local/sbin/sdlc-runuser" > /etc/sudoers.d/sdlc-admin \
    && chmod 0440 /etc/sudoers.d/sdlc-admin \
    && visudo --check --quiet \
    && rm -f /etc/ssh/ssh_host_*
ENV SDLC_ADMIN_USER=${ADMIN_USER}

COPY --chmod=0644 docker/build-host/sshd_config /etc/ssh/sshd_config.d/00-sdlc.conf
COPY --chmod=0755 docker/build-host/sdlc-runuser /usr/local/sbin/sdlc-runuser
COPY --chmod=0755 docker/build-host/entrypoint.sh /usr/local/sbin/sdlc-build-host

EXPOSE 22
ENTRYPOINT ["/usr/local/sbin/sdlc-build-host"]
