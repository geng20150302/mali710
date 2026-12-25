#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Turn the pinned upstream APK into a side-by-side PanVK diagnostic build.
set -eu

OLD=dev.idroid.panel
NEW=dev.idroid.panel.panvk

# Give the test build its own provider authorities and task affinity. Java package names
# deliberately stay dev.idroid.panel; AAPT2 renames only the final manifest package.
sed -i \
  -e "s|android:authorities=\"$OLD.logs\"|android:authorities=\"$NEW.logs\"|" \
  -e "s|android:authorities=\"$OLD.privilege\"|android:authorities=\"$NEW.privilege\"|" \
  -e "s|android:authorities=\"$OLD.shizuku\"|android:authorities=\"$NEW.shizuku\"|" \
  -e "s|android:authorities=\"$OLD.files\"|android:authorities=\"$NEW.files\"|" \
  -e "s|android:taskAffinity=\"$OLD.settings\"|android:taskAffinity=\"$NEW.settings\"|" \
  -e 's|android:label="iDroid"|android:label="iDroid PanVK Test"|' \
  app/AndroidManifest.xml

sed -i "s|AUTHORITY = \"$OLD.logs\"|AUTHORITY = \"$NEW.logs\"|" \
  app/src/dev/idroid/panel/LogProvider.java
sed -i "s|AUTHORITY = \"$OLD.privilege\"|AUTHORITY = \"$NEW.privilege\"|" \
  app/src/dev/idroid/panel/PrivilegeBinderProvider.java
sed -i "s|AUTHORITY = \"$OLD.files\"|AUTHORITY = \"$NEW.files\"|" \
  app/src/dev/idroid/panel/IosFiles.java

sed -i "s|android:targetPackage=\"$OLD\"|android:targetPackage=\"$NEW\"|" app/res/xml/shortcuts.xml

# PanVK's detailed Kbase/physical-device discovery logs are gated by PANVK_DEBUG=startup.
# MESA_LOG_LEVEL=debug alone does not enable these driver-specific startup messages.
sed -i '/"--env", "PAN_I_WANT_A_BROKEN_VULKAN_DRIVER=1",/a\                    "--env", "PANVK_DEBUG=startup",' app/src/dev/idroid/panel/Gpu.java
sed -i '/"--env", "PAN_I_WANT_A_BROKEN_VULKAN_DRIVER=1",/a\                    "--env", "MESA_LOG_LEVEL=debug",' app/src/dev/idroid/panel/Gpu.java
sed -i '/"--env", "PANVK_DEBUG=startup",/a\                    "--env", "IDROID_VULKAN_DRIVER_ABI=icd",' app/src/dev/idroid/panel/Gpu.java

# Keep generated R.java and all Java classes in the upstream namespace while changing the
# installed Android application ID. This is the supported AAPT2 manifest-only rename.
sed -i 's|--manifest app/AndroidManifest.xml --java|--manifest app/AndroidManifest.xml --rename-manifest-package dev.idroid.panel.panvk --java|' \
  scripts/build-apk.sh

grep -q 'android:authorities="dev.idroid.panel.panvk.logs"' app/AndroidManifest.xml
grep -q 'android:authorities="dev.idroid.panel.panvk.privilege"' app/AndroidManifest.xml
grep -q 'android:authorities="dev.idroid.panel.panvk.shizuku"' app/AndroidManifest.xml
grep -q 'android:authorities="dev.idroid.panel.panvk.files"' app/AndroidManifest.xml
grep -q 'AUTHORITY = "dev.idroid.panel.panvk.logs"' app/src/dev/idroid/panel/LogProvider.java
grep -q 'AUTHORITY = "dev.idroid.panel.panvk.privilege"' app/src/dev/idroid/panel/PrivilegeBinderProvider.java
grep -q 'AUTHORITY = "dev.idroid.panel.panvk.files"' app/src/dev/idroid/panel/IosFiles.java
grep -q -- '--rename-manifest-package dev.idroid.panel.panvk' scripts/build-apk.sh
grep -q 'android:taskAffinity="dev.idroid.panel.panvk.settings"' app/AndroidManifest.xml
grep -q 'android:targetPackage="dev.idroid.panel.panvk"' app/res/xml/shortcuts.xml
grep -q '"--env", "MESA_LOG_LEVEL=debug"' app/src/dev/idroid/panel/Gpu.java
grep -q '"--env", "PANVK_DEBUG=startup"' app/src/dev/idroid/panel/Gpu.java
grep -q '"--env", "IDROID_VULKAN_DRIVER_ABI=icd"' app/src/dev/idroid/panel/Gpu.java
! grep -R -n -E 'dev\.idroid\.panel\.(logs|privilege|shizuku|files)' app/AndroidManifest.xml app/src/dev/idroid/panel/LogProvider.java app/src/dev/idroid/panel/PrivilegeBinderProvider.java app/src/dev/idroid/panel/IosFiles.java

echo 'PanVK coexist overlay: package ID and all provider authorities isolated.'
